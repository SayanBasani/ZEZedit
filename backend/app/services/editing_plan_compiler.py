"""Unified EditingPlan -> TimelineRecord Compiler & Multi-Style Plan Cache (ZE-1.2, ZE-1.3).

Translates any candidate or explicit segment sequence + ResolvedStyleConfig into a
validated, editable TimelineRecord rendered by the existing TimelineRenderer.
"""

from __future__ import annotations

import datetime
import json
import logging
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.timeline import (
    AddTextOverlayRequest,
    AudioProps,
    ClipType,
    ColorGradingProps,
    CreateTimelineRequest,
    CreateTrackRequest,
    CreateTransitionRequest,
    InsertClipRequest,
    MotionProps,
    SpeedSegment,
    TimelineRecord,
    TrackSubtype,
    TrackType,
    TransformProps,
    TransitionAlignment,
    TransitionType,
    UpdateTrackRequest,
    VideoEffectProps,
    VideoProps,
)
from app.services.canvas_layouts import resolve_layout_geometry
from app.services.style_registry import (
    ResolvedStyleConfig,
    StyleRegistry,
    StyleResolutionRequest,
)
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_service import TimelineService

logger = logging.getLogger("zezedit.editing_plan_compiler")

_TRANSITION_MAP: Dict[str, TransitionType] = {t.value: t for t in TransitionType}


class EditingPlanSegment(BaseModel):
    """Single source clip segment placed on the unified timeline."""

    source_media_id: str
    source_in: float = Field(ge=0.0)
    source_out: float = Field(gt=0.0)
    label: str = ""
    speed: float = Field(default=1.0, ge=0.1, le=8.0)
    speed_segments: List[SpeedSegment] = Field(default_factory=list)
    volume: float = Field(default=1.0, ge=0.0, le=2.0)
    track_slot: str = "main"  # "main" | "secondary" (for split-screen / PiP overlays)
    timeline_start_override: Optional[float] = Field(default=None, ge=0.0)
    layout_box: Optional[str] = None  # "box:W:H:X:Y"
    transition_in: Optional[str] = None
    transition_duration_sec: float = Field(default=0.0, ge=0.0, le=5.0)
    effects_override: Optional[Dict[str, Any]] = None
    color_override: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @property
    def source_duration(self) -> float:
        return max(0.05, self.source_out - self.source_in)

    @property
    def timeline_duration(self) -> float:
        if self.speed_segments:
            warped = sum(
                max(0.01, s.end_offset - s.start_offset) / max(0.1, s.speed)
                for s in self.speed_segments
            )
            return max(0.05, round(warped, 3))
        return max(0.05, self.source_duration / max(0.1, self.speed))


class EditingPlanSfxEvent(BaseModel):
    """Sound-effect event layered on an SFX audio track."""

    media_asset_id: str
    timeline_start: float = Field(ge=0.0)
    duration: float = Field(default=0.8, gt=0.05, le=10.0)
    label: str = "SFX"
    volume: float = Field(default=0.85, ge=0.0, le=2.0)


class EditingPlanVoiceover(BaseModel):
    """Spoken AI voiceover track layered on TrackSubtype.VOICEOVER."""

    media_asset_id: str
    timeline_start: float = Field(default=0.0, ge=0.0)
    duration: float = Field(gt=0.05)
    label: str = "AI Voiceover"
    volume: float = Field(default=1.0, ge=0.0, le=2.5)
    fade_in: float = Field(default=0.05, ge=0.0, le=2.0)
    fade_out: float = Field(default=0.10, ge=0.0, le=2.0)


class EditingPlanStickerOverlay(BaseModel):
    """Optional transparent PNG sticker/icon overlay (ZE-15.5)."""

    media_asset_id: str
    timeline_start: float = Field(default=0.0, ge=0.0)
    duration: float = Field(default=2.0, gt=0.05)
    label: str = "Sticker"
    layout_box: str = "box:160:160:860:72"


class EditingPlanTextOverlay(BaseModel):
    """Optional text/hook overlay (subtitles remain OFF by default)."""

    text: str
    timeline_start: float = Field(ge=0.0)
    duration: float = Field(default=3.0, gt=0.0)
    font_size: int = 48
    color: str = "#FFFFFF"
    alignment: str = "center"
    x: float = 0.0
    y: float = 0.0


class CreativeEditingPlan(BaseModel):
    """Serializable, validated editing plan IR independent of rendering implementation."""

    id: str = Field(default_factory=lambda: f"cep_{uuid.uuid4().hex[:12]}")
    project_id: str
    media_asset_id: str
    analysis_run_id: Optional[str] = None
    candidate_id: Optional[str] = None
    timeline_id: Optional[str] = None
    title: str = "Creative Edit"
    style: ResolvedStyleConfig
    segments: List[EditingPlanSegment] = Field(min_length=1)
    text_overlays: List[EditingPlanTextOverlay] = Field(default_factory=list)
    sticker_overlays: List[EditingPlanStickerOverlay] = Field(default_factory=list)
    sfx_events: List[EditingPlanSfxEvent] = Field(default_factory=list)
    voiceover_clips: List[EditingPlanVoiceover] = Field(default_factory=list)
    music_media_id: Optional[str] = None
    music_track_id: Optional[str] = None
    music_mode: str = "none"  # "none" | "auto" | "specific"
    music_hook_id: Optional[str] = None
    music_hook_source: Optional[str] = None
    music_mood: Optional[str] = None
    music_match_reason: Optional[str] = None
    music_start_time: Optional[float] = None
    music_end_time: Optional[float] = None
    music_volume: float = Field(default=0.35, ge=0.0, le=2.0)
    canvas_width: int = 1080
    canvas_height: int = 1920
    layout_template: Optional[str] = None
    fps: int = 30
    total_duration_seconds: float = 0.0
    status: str = "draft"
    created_at: str = ""
    updated_at: str = ""


class CompilePlanRequest(BaseModel):
    """API request payload for compiling a style + candidate/segments into a timeline."""

    project_id: str
    media_asset_id: str
    primary_style_id: str
    modifier_ids: List[str] = Field(default_factory=list)
    overrides: Dict[str, Any] = Field(default_factory=dict)
    candidate_id: Optional[str] = None
    segments: Optional[List[EditingPlanSegment]] = None
    text_overlays: List[EditingPlanTextOverlay] = Field(default_factory=list)
    title: Optional[str] = None
    music_media_id: Optional[str] = None
    music_track_id: Optional[str] = None
    music_mode: str = "none"  # "none" | "auto" | "specific"
    music_hook_id: Optional[str] = None
    music_hook_source: Optional[str] = None
    music_mood: Optional[str] = None
    music_match_reason: Optional[str] = None
    music_start_time: Optional[float] = None
    music_end_time: Optional[float] = None
    music_volume: float = Field(default=0.35, ge=0.0, le=2.0)
    canvas_width: int = 1080
    canvas_height: int = 1920
    layout_template: Optional[str] = None
    fps: int = 30
    save_to_db: bool = True


class EditingPlanCompiler:
    """Compiles creative editing plans into editable TimelineRecords and caches them."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.style_registry = StyleRegistry()
        self.timeline_service = TimelineService(self.settings, self.db_path)
        self.command_service = TimelineCommandService(self.settings, self.db_path)

    def find_reusable_analysis_run(self, media_asset_id: str) -> Optional[str]:
        """Return the latest completed analysis_run_id for a media asset to avoid re-analysis."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """
                SELECT id FROM analysis_runs
                WHERE media_asset_id = ? AND status = 'completed'
                ORDER BY created_at DESC LIMIT 1
                """,
                (media_asset_id,),
            ).fetchone()
            return str(row["id"]) if row else None

    def build_plan_from_candidate(
        self,
        project_id: str,
        candidate_id: str,
        style_config: ResolvedStyleConfig,
        *,
        title: Optional[str] = None,
        music_media_id: Optional[str] = None,
        music_start_time: Optional[float] = None,
        music_end_time: Optional[float] = None,
        music_volume: float = 0.35,
        canvas_width: int = 1080,
        canvas_height: int = 1920,
        layout_template: Optional[str] = None,
        fps: int = 30,
        text_overlays: Optional[List[EditingPlanTextOverlay]] = None,
    ) -> CreativeEditingPlan:
        """Build a CreativeEditingPlan from a persisted shorts_candidates row."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cand = conn.execute(
                """
                SELECT * FROM shorts_candidates
                WHERE id = ? AND project_id = ?
                """,
                (candidate_id, project_id),
            ).fetchone()
            if not cand:
                raise NotFoundError(f"Candidate '{candidate_id}' not found in project '{project_id}'.")

        media_asset_id = str(cand["media_asset_id"])
        cand_keys = cand.keys()
        raw_segs = None
        if "ai_explanation_json" in cand_keys and cand["ai_explanation_json"]:
            try:
                ai_expl = (
                    json.loads(cand["ai_explanation_json"])
                    if isinstance(cand["ai_explanation_json"], str)
                    else cand["ai_explanation_json"]
                )
                if isinstance(ai_expl, dict):
                    raw_segs = ai_expl.get("montage_segments") or ai_expl.get("source_segments")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Could not parse ai_explanation_json for %s: %s", candidate_id, exc)
        segments: List[EditingPlanSegment] = []

        if raw_segs:
            try:
                parsed = json.loads(raw_segs) if isinstance(raw_segs, str) else raw_segs
                if isinstance(parsed, list):
                    for idx, seg in enumerate(parsed):
                        s_in = float(seg.get("start_time", seg.get("source_in", 0.0)))
                        s_out = float(seg.get("end_time", seg.get("source_out", s_in)))
                        if s_out <= s_in:
                            continue
                        segments.append(
                            EditingPlanSegment(
                                source_media_id=str(seg.get("source_media_id") or media_asset_id),
                                source_in=s_in,
                                source_out=s_out,
                                label=str(seg.get("label") or seg.get("role") or f"Beat {idx + 1}"),
                                transition_in=(
                                    style_config.transition_type
                                    if idx > 0 and style_config.transition_type != "none"
                                    else None
                                ),
                                transition_duration_sec=(
                                    style_config.transition_duration_sec
                                    if idx > 0 and style_config.transition_type != "none"
                                    else 0.0
                                ),
                            )
                        )
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Could not parse source_segments_json for %s: %s", candidate_id, exc)

        if not segments:
            s_in = float(cand["start_time"])
            s_out = float(cand["end_time"])
            if s_out <= s_in:
                raise ValidationError(f"Candidate '{candidate_id}' has invalid duration bounds.")
            segments.append(
                EditingPlanSegment(
                    source_media_id=media_asset_id,
                    source_in=s_in,
                    source_out=s_out,
                    label=str(cand["title"] or "Main Clip"),
                )
            )

        analysis_run_id = (
            str(cand["analysis_run_id"])
            if "analysis_run_id" in cand_keys and cand["analysis_run_id"]
            else self.find_reusable_analysis_run(media_asset_id)
        )
        total_dur = round(sum(s.timeline_duration for s in segments), 3)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()

        return CreativeEditingPlan(
            project_id=project_id,
            media_asset_id=media_asset_id,
            analysis_run_id=analysis_run_id,
            candidate_id=candidate_id,
            title=title or str(cand["title"] or style_config.primary_style_name),
            style=style_config,
            segments=segments,
            text_overlays=list(text_overlays or []),
            music_media_id=music_media_id,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            music_volume=music_volume,
            canvas_width=canvas_width,
            canvas_height=canvas_height,
            layout_template=layout_template,
            fps=fps,
            total_duration_seconds=total_dur,
            created_at=now,
            updated_at=now,
        )

    def _build_video_props(self, style: ResolvedStyleConfig) -> VideoProps:
        c = style.color
        return VideoProps(
            color_grading=ColorGradingProps(
                brightness=c.brightness,
                contrast=c.contrast,
                saturation=c.saturation,
                gamma=c.gamma,
                temperature=c.temperature,
                tint=c.tint,
            ),
            effects=VideoEffectProps(
                blur=c.blur,
                sharpen=c.sharpen,
                vignette=c.vignette,
                is_grayscale=c.is_grayscale,
                preset_id=style.artistic_preset_id,
            ),
        )

    def compile_to_timeline(
        self,
        plan: CreativeEditingPlan,
        *,
        save_plan: bool = True,
    ) -> Tuple[CreativeEditingPlan, TimelineRecord]:
        """Compile a CreativeEditingPlan into a persisted, editable TimelineRecord."""
        if not plan.segments:
            raise ValidationError("CreativeEditingPlan must contain at least one segment.")

        # Validate source segments
        for seg in plan.segments:
            if seg.source_out <= seg.source_in:
                raise ValidationError(
                    f"Segment '{seg.label}' has invalid bounds ({seg.source_in} -> {seg.source_out})."
                )

        timeline = self.timeline_service.create_timeline(
            plan.project_id,
            CreateTimelineRequest(
                name=plan.title,
                fps=plan.fps,
                canvas_width=plan.canvas_width,
                canvas_height=plan.canvas_height,
                create_default_tracks=True,
            ),
        )

        video_track = next(tr for tr in timeline.tracks if tr.track_type == TrackType.VIDEO)
        has_secondary = any(seg.track_slot == "secondary" for seg in plan.segments)
        secondary_video_track = None
        if has_secondary:
            secondary_video_track = self.timeline_service.add_track(
                timeline.id,
                CreateTrackRequest(
                    name="V1B - Comparison Overlay",
                    track_type=TrackType.VIDEO,
                    track_subtype=TrackSubtype.SECONDARY_VIDEO,
                    track_order=1,
                ),
            )
        source_audio_track = next(
            (tr for tr in timeline.tracks if tr.track_subtype == TrackSubtype.SOURCE_AUDIO),
            None,
        )
        bgm_track = next(
            (tr for tr in timeline.tracks if tr.track_subtype == TrackSubtype.BGM),
            None,
        )

        video_props = self._build_video_props(plan.style)
        effective_layout_template = plan.layout_template or getattr(plan.style, "layout_template", None)
        layout_spec = resolve_layout_geometry(
            effective_layout_template,
            plan.canvas_width,
            plan.canvas_height,
        )
        cursor = 0.0
        secondary_cursor = 0.0
        main_end = 0.0
        secondary_end = 0.0
        last_main_clip_id: Optional[str] = None
        last_main_dur: float = 0.0
        # Track cumulative xfade transition overlap intervals [(nominal_cut_t, safe_t_dur)]
        transition_overlaps: List[Tuple[float, float]] = []
        cumulative_overlap: float = 0.0

        # Never produce an unexpectedly silent video when a music_only style runs with NO music & NO voiceover
        effective_preserve_original_audio = bool(plan.style.preserve_original_audio)
        if not effective_preserve_original_audio and not plan.music_media_id and not plan.voiceover_clips:
            effective_preserve_original_audio = True
            logger.info(
                "Style '%s' is music_only but no music/voiceover was attached; falling back to original video audio to prevent silent output.",
                plan.style.primary_style_id,
            )

        for idx, seg in enumerate(plan.segments):
            dur = round(seg.timeline_duration, 3)
            fade = max(0.0, min(plan.style.audio_fade_sec, dur / 4.0))
            is_sec = seg.track_slot == "secondary" and secondary_video_track is not None
            target_v_track = secondary_video_track if is_sec else video_track

            if seg.timeline_start_override is not None:
                clip_start = round(seg.timeline_start_override, 3)
            elif is_sec:
                clip_start = round(secondary_cursor, 3)
            else:
                clip_start = round(cursor, 3)

            eff_speed = (
                round(seg.source_duration / max(0.05, dur), 4)
                if seg.speed_segments
                else seg.speed
            )
            default_layout_ref = layout_spec.secondary_crop_ref if is_sec else layout_spec.main_crop_ref
            eff_crop_ref = seg.layout_box if seg.layout_box is not None else default_layout_ref
            eff_rot = (
                layout_spec.rotation_deg
                if (not is_sec and abs(layout_spec.rotation_deg) > 0.01)
                else 0.0
            )
            t_props = (
                TransformProps(crop_reference=eff_crop_ref, rotation=eff_rot)
                if (eff_crop_ref or abs(eff_rot) > 0.01)
                else None
            )
            m_props = MotionProps(speed_segments=seg.speed_segments) if seg.speed_segments else None

            clip_video_props = video_props
            if seg.effects_override or seg.color_override:
                clip_video_props = video_props.model_copy(deep=True)
                if seg.color_override:
                    merged_c = clip_video_props.color_grading.model_dump()
                    merged_c.update({k: v for k, v in seg.color_override.items() if v is not None})
                    clip_video_props.color_grading = ColorGradingProps(**merged_c)
                if seg.effects_override:
                    merged_fx = clip_video_props.effects.model_dump()
                    merged_fx.update({k: v for k, v in seg.effects_override.items() if v is not None})
                    clip_video_props.effects = VideoEffectProps(**merged_fx)

            v_clip = self.command_service.insert_clip(
                timeline.id,
                InsertClipRequest(
                    track_id=target_v_track.id,
                    source_media_id=seg.source_media_id,
                    candidate_id=plan.candidate_id,
                    clip_type=ClipType.VIDEO,
                    name=seg.label or f"Clip {idx + 1}",
                    timeline_start=clip_start,
                    duration=dur,
                    source_in=round(seg.source_in, 3),
                    speed=eff_speed,
                    volume=seg.volume if effective_preserve_original_audio and not is_sec else 0.0,
                    transform_props=t_props,
                    audio_props=AudioProps(
                        fade_in=fade,
                        fade_out=fade,
                        is_muted=(not plan.style.preserve_original_audio) or is_sec,
                    ),
                    video_props=clip_video_props,
                    motion_props=m_props,
                ),
            )

            if not is_sec:
                # Attach selective xfade transitions between adjacent main video clips
                if last_main_clip_id and seg.transition_in and seg.transition_duration_sec > 0.01:
                    t_type = _TRANSITION_MAP.get(seg.transition_in.lower())
                    if t_type:
                        safe_t_dur = round(min(seg.transition_duration_sec, last_main_dur * 0.35, dur * 0.35), 3)
                        if safe_t_dur >= 0.05:
                            try:
                                self.command_service.create_transition(
                                    timeline.id,
                                    CreateTransitionRequest(
                                        track_id=video_track.id,
                                        from_clip_id=last_main_clip_id,
                                        to_clip_id=v_clip.id,
                                        transition_type=t_type,
                                        duration_seconds=safe_t_dur,
                                        alignment=TransitionAlignment.CENTER,
                                    ),
                                )
                            except Exception as exc:
                                logger.warning("Skipping transition on clip %s: %s", v_clip.id, exc)
                            else:
                                transition_overlaps.append((round(clip_start, 3), safe_t_dur))
                                cumulative_overlap += safe_t_dur
                last_main_clip_id = v_clip.id
                last_main_dur = dur

            # Keep original audio track synced only when preserve_original_audio is True and on main track
            if not is_sec and source_audio_track and effective_preserve_original_audio:
                self.command_service.insert_clip(
                    timeline.id,
                    InsertClipRequest(
                        track_id=source_audio_track.id,
                        source_media_id=seg.source_media_id,
                        candidate_id=plan.candidate_id,
                        clip_type=ClipType.AUDIO,
                        name=f"{seg.label or f'Clip {idx + 1}'} Audio",
                        timeline_start=clip_start,
                        duration=dur,
                        source_in=round(seg.source_in, 3),
                        speed=eff_speed,
                        volume=seg.volume,
                        audio_props=AudioProps(fade_in=fade, fade_out=fade),
                    ),
                )

            if is_sec:
                secondary_cursor = clip_start + dur
                secondary_end = max(secondary_end, secondary_cursor)
            else:
                cursor = clip_start + dur
                main_end = max(main_end, cursor)

        def _map_overlapped_time(nominal_t: float) -> float:
            """Map nominal cursor timestamp onto effective post-xfade playback time."""
            if not transition_overlaps:
                return round(max(0.0, nominal_t), 3)
            shift = 0.0
            for cut_t, ov in transition_overlaps:
                if nominal_t >= cut_t - 0.001:
                    shift += ov
            return round(max(0.0, nominal_t - shift), 3)

        effective_main_end = max(0.0, main_end - cumulative_overlap)
        total_dur = round(max(effective_main_end, secondary_end), 3)

        # Optional Voiceover narration track (Style 13 / 14)
        voiceover_track = None
        if plan.voiceover_clips:
            voiceover_track = self.timeline_service.add_track(
                timeline.id,
                CreateTrackRequest(
                    name="A4 - AI Voiceover",
                    track_type=TrackType.AUDIO,
                    track_subtype=TrackSubtype.VOICEOVER,
                    track_order=5,
                    volume=1.0,
                ),
            )
            for v_idx, vo in enumerate(plan.voiceover_clips):
                mapped_vo_start = _map_overlapped_time(float(vo.timeline_start))
                self.command_service.insert_clip(
                    timeline.id,
                    InsertClipRequest(
                        track_id=voiceover_track.id,
                        source_media_id=vo.media_asset_id,
                        clip_type=ClipType.AUDIO,
                        name=vo.label or f"Voiceover {v_idx + 1}",
                        timeline_start=mapped_vo_start,
                        duration=round(vo.duration, 3),
                        source_in=0.0,
                        speed=1.0,
                        volume=vo.volume,
                        audio_props=AudioProps(fade_in=vo.fade_in, fade_out=vo.fade_out),
                    ),
                )
                total_dur = round(max(total_dur, mapped_vo_start + vo.duration), 3)

        # Optional SFX track (Sound Design / Trailer accents)
        if plan.sfx_events:
            sfx_track = self.timeline_service.add_track(
                timeline.id,
                CreateTrackRequest(
                    name="A3 - Sound Effects",
                    track_type=TrackType.AUDIO,
                    track_subtype=TrackSubtype.SFX,
                    track_order=4,
                    volume=1.0,
                ),
            )
            for s_idx, ev in enumerate(plan.sfx_events):
                mapped_sfx_start = (
                    min(max(0.0, total_dur - 0.05), _map_overlapped_time(float(ev.timeline_start)))
                    if total_dur > 0.1
                    else _map_overlapped_time(float(ev.timeline_start))
                )
                self.command_service.insert_clip(
                    timeline.id,
                    InsertClipRequest(
                        track_id=sfx_track.id,
                        source_media_id=ev.media_asset_id,
                        clip_type=ClipType.AUDIO,
                        name=ev.label or f"SFX {s_idx + 1}",
                        timeline_start=round(mapped_sfx_start, 3),
                        duration=round(ev.duration, 3),
                        source_in=0.0,
                        speed=1.0,
                        volume=ev.volume,
                        audio_props=AudioProps(fade_in=0.01, fade_out=0.04),
                    ),
                )

        # Optional BGM track with sidechain ducking when source audio is preserved
        if plan.music_media_id and bgm_track:
            m_in = float(plan.music_start_time or 0.0)
            m_out = float(plan.music_end_time) if plan.music_end_time is not None else (m_in + total_dur)
            # Play continuously from m_in to fill total_dur instead of looping a tiny 3-6s hook window
            bgm_dur = round(total_dur, 3)
            track_file_dur = 0.0
            try:
                with sqlite_session(self.db_path) as conn_m:
                    rm = conn_m.execute(
                        "SELECT duration_seconds FROM media_assets WHERE id = ?",
                        (plan.music_media_id,),
                    ).fetchone()
                    if rm and rm[0]:
                        track_file_dur = float(rm[0])
            except Exception:
                track_file_dur = 0.0
            if m_out - m_in + 0.25 < total_dur:
                desired_end = m_in + total_dur
                bgm_src_out = round(min(track_file_dur, desired_end) if track_file_dur > 0.5 else desired_end, 3)
            else:
                bgm_src_out = round(min(track_file_dur, m_out) if track_file_dur > 0.5 else m_out, 3)
            self.command_service.insert_clip(
                timeline.id,
                InsertClipRequest(
                    track_id=bgm_track.id,
                    source_media_id=plan.music_media_id,
                    clip_type=ClipType.AUDIO,
                    name="Background Music",
                    timeline_start=0.0,
                    duration=bgm_dur,
                    source_in=round(m_in, 3),
                    source_out=bgm_src_out,
                    speed=1.0,
                    volume=plan.music_volume,
                    audio_props=AudioProps(fade_in=min(0.4, bgm_dur / 4.0), fade_out=min(0.8, bgm_dur / 4.0)),
                ),
            )
            duck_source = voiceover_track or (source_audio_track if effective_preserve_original_audio else None)
            if plan.style.music_ducking_enabled and duck_source is not None:
                self.timeline_service.update_track(
                    bgm_track.id,
                    UpdateTrackRequest(
                        ducking_enabled=True,
                        ducking_target_db=plan.style.music_ducking_db,
                        ducking_source_track_id=duck_source.id,
                    ),
                )

        # Optional text overlays ONLY (never auto-adds subtitles when subtitles_enabled is False)
        for ov in plan.text_overlays:
            mapped_ov_start = _map_overlapped_time(float(ov.timeline_start))
            if total_dur > 0.1 and mapped_ov_start >= total_dur:
                mapped_ov_start = round(max(0.0, total_dur - min(float(ov.duration), total_dur)), 3)
            self.command_service.add_text_overlay(
                timeline.id,
                AddTextOverlayRequest(
                    text=ov.text,
                    timeline_start=mapped_ov_start,
                    duration=ov.duration,
                    font_size=ov.font_size,
                    color=ov.color,
                    alignment=ov.alignment,
                    x=ov.x,
                    y=ov.y,
                ),
            )

        # Optional PNG sticker/badge overlays (ZE-15.5)
        if plan.sticker_overlays:
            gfx_track = self.timeline_service.add_track(
                timeline.id,
                CreateTrackRequest(
                    name="Stickers & Badges",
                    track_type=TrackType.OVERLAY,
                    track_subtype=TrackSubtype.GRAPHICS,
                    track_order=6,
                ),
            )
            for s_idx, stk in enumerate(plan.sticker_overlays):
                mapped_stk_start = _map_overlapped_time(float(stk.timeline_start))
                self.command_service.insert_clip(
                    timeline.id,
                    InsertClipRequest(
                        track_id=gfx_track.id,
                        source_media_id=stk.media_asset_id,
                        clip_type=ClipType.OVERLAY,
                        name=stk.label or f"Sticker {s_idx + 1}",
                        timeline_start=round(mapped_stk_start, 3),
                        duration=round(stk.duration, 3),
                        source_in=0.0,
                        speed=1.0,
                        volume=0.0,
                        transform_props=TransformProps(crop_reference=stk.layout_box),
                    ),
                )

        hydrated = self.timeline_service.get_timeline(timeline.id)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        plan.timeline_id = hydrated.id
        plan.total_duration_seconds = total_dur
        plan.status = "compiled"
        plan.updated_at = now
        if not plan.created_at:
            plan.created_at = now

        if save_plan:
            self.save_plan(plan)

        return plan, hydrated

    def compile_request(self, req: CompilePlanRequest) -> Tuple[CreativeEditingPlan, TimelineRecord]:
        """Resolve styles, reuse cached analysis run, compile to TimelineRecord, and persist."""
        style_cfg = self.style_registry.resolve(
            StyleResolutionRequest(
                primary_style_id=req.primary_style_id,
                modifier_ids=req.modifier_ids,
                overrides=req.overrides,
            )
        )

        if req.candidate_id:
            plan = self.build_plan_from_candidate(
                project_id=req.project_id,
                candidate_id=req.candidate_id,
                style_config=style_cfg,
                title=req.title,
                music_media_id=req.music_media_id,
                music_start_time=req.music_start_time,
                music_end_time=req.music_end_time,
                music_volume=req.music_volume,
                canvas_width=req.canvas_width,
                canvas_height=req.canvas_height,
                layout_template=req.layout_template,
                fps=req.fps,
                text_overlays=req.text_overlays,
            )
        else:
            if not req.segments:
                raise ValidationError("Provide either candidate_id or at least one segment.")
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            plan = CreativeEditingPlan(
                project_id=req.project_id,
                media_asset_id=req.media_asset_id,
                analysis_run_id=self.find_reusable_analysis_run(req.media_asset_id),
                title=req.title or style_cfg.primary_style_name,
                style=style_cfg,
                segments=req.segments,
                text_overlays=req.text_overlays,
                music_media_id=req.music_media_id,
                music_start_time=req.music_start_time,
                music_end_time=req.music_end_time,
                music_volume=req.music_volume,
                canvas_width=req.canvas_width,
                canvas_height=req.canvas_height,
                layout_template=req.layout_template,
                fps=req.fps,
                total_duration_seconds=round(sum(s.timeline_duration for s in req.segments), 3),
                created_at=now,
                updated_at=now,
            )

        return self.compile_to_timeline(plan, save_plan=req.save_to_db)

    # -------------------------------------------------------------------------
    # ZE-1.3 Persistence & Multi-Style Reuse
    # -------------------------------------------------------------------------

    def save_plan(self, plan: CreativeEditingPlan) -> None:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO creative_editing_plans (
                    id, project_id, media_asset_id, analysis_run_id, candidate_id,
                    timeline_id, title, primary_style_id, modifier_ids_json,
                    creative_config_json, music_media_id, music_start_time, music_end_time,
                    plan_json, total_duration_seconds, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    timeline_id = excluded.timeline_id,
                    analysis_run_id = excluded.analysis_run_id,
                    title = excluded.title,
                    modifier_ids_json = excluded.modifier_ids_json,
                    creative_config_json = excluded.creative_config_json,
                    music_media_id = excluded.music_media_id,
                    music_start_time = excluded.music_start_time,
                    music_end_time = excluded.music_end_time,
                    plan_json = excluded.plan_json,
                    total_duration_seconds = excluded.total_duration_seconds,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    plan.id,
                    plan.project_id,
                    plan.media_asset_id,
                    plan.analysis_run_id,
                    plan.candidate_id,
                    plan.timeline_id,
                    plan.title,
                    plan.style.primary_style_id,
                    json.dumps(plan.style.modifier_ids),
                    plan.style.model_dump_json(),
                    plan.music_media_id,
                    plan.music_start_time,
                    plan.music_end_time,
                    plan.model_dump_json(),
                    plan.total_duration_seconds,
                    plan.status,
                    plan.created_at or now,
                    now,
                ),
            )
            conn.commit()

    def get_plan(self, plan_id: str) -> CreativeEditingPlan:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM creative_editing_plans WHERE id = ?",
                (plan_id,),
            ).fetchone()
            if not row:
                raise NotFoundError(f"Creative editing plan '{plan_id}' not found.")
            return CreativeEditingPlan.model_validate_json(row["plan_json"])

    def list_plans_for_project(self, project_id: str) -> List[CreativeEditingPlan]:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT plan_json FROM creative_editing_plans
                WHERE project_id = ?
                ORDER BY created_at DESC
                """,
                (project_id,),
            ).fetchall()
            return [CreativeEditingPlan.model_validate_json(r["plan_json"]) for r in rows]
