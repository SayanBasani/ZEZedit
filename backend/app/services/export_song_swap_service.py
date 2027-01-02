"""ZE-16.6 Instant Post-Generation Song Swapper (-c:v copy audio-only remux).

Replaces or removes background music on any completed export MP4 in ~0.3–1.5s by
copying the H.264/HEVC video bitstream untouched (`-c:v copy`) and mixing the
chosen track/hook against the immutable `{export_id}_base_no_music.m4a` stem.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError, ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.export_service import ExportRecord, ExportService
from app.services.music_analyzer import MusicAnalyzerService
from app.services.music_hooks_service import MusicHookRecord, MusicHooksService
from app.services.music_import_service import MusicImportService
from app.services.output_validator import OutputValidator
from app.services.viral_assets_service import (
    StyleMusicMatchItem,
    infer_target_mood,
    match_songs_for_style,
)

logger = logging.getLogger("zezedit.song_swap")


class SwapSongRequest(BaseModel):
    music_track_id: Optional[str] = None
    remove_music: bool = False
    music_hook_id: Optional[str] = None
    music_start_time: Optional[float] = Field(default=None, ge=0.0)
    music_end_time: Optional[float] = Field(default=None, gt=0.0)
    music_volume: float = Field(default=0.45, ge=0.0, le=2.0)
    base_audio_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    fade_in_sec: float = Field(default=0.25, ge=0.0, le=3.0)
    fade_out_sec: float = Field(default=0.60, ge=0.0, le=4.0)
    ducking_enabled: bool = True


class SwapSongSuggestionsResponse(BaseModel):
    export_id: str
    title: str
    duration_seconds: float
    style_id: str
    target_mood: str
    has_base_no_music_stem: bool
    current_audio: Dict[str, Any]
    suggestions: List[StyleMusicMatchItem]
    hooks_by_track: Dict[str, List[MusicHookRecord]]


class SwapSongResult(BaseModel):
    export_id: str
    output_path: str
    output_filename: str
    file_size_bytes: int
    duration_seconds: float
    elapsed_ms: int
    video_copied: bool = True
    audio_config: Dict[str, Any]
    validation_status: str


class ExportSongSwapService:
    """Provides AI song/hook ranking and atomic `-c:v copy` audio-only swap for exports."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.export_service = ExportService(settings=self.settings, db_path=self.db_path)
        self.music_importer = MusicImportService(settings=self.settings, db_path=self.db_path)
        self.music_analyzer = MusicAnalyzerService(settings=self.settings, db_path=self.db_path)
        self.music_hooks = MusicHooksService(settings=self.settings, db_path=self.db_path)
        self.validator = OutputValidator(
            ffprobe_path=self.settings.ffprobe_path,
            ffmpeg_path=self.settings.ffmpeg_path,
        )
        self.ffmpeg_path = self.settings.ffmpeg_path or "ffmpeg"

    def _safe_resolve_under_storage(self, raw_path: Optional[str], fallback_dir: Optional[Path] = None) -> Optional[Path]:
        if not raw_path:
            return None
        p = Path(str(raw_path))
        if not p.is_absolute() and fallback_dir is not None:
            p = fallback_dir / p
        try:
            resolved = p.resolve()
        except Exception:
            return None
        if not resolved.is_relative_to(self.layout.root.resolve()):
            return None
        return resolved

    def _resolve_plan_context(self, export: ExportRecord) -> Tuple[str, Optional[str], str]:
        """Return (style_id, saved_mood, context_text) linked to the export's timeline plan."""
        style_id = "multi_clip_storytelling"
        saved_mood = (export.audio_config or {}).get("music_mood")
        context_text = export.title or ""
        if not export.timeline_id:
            return style_id, saved_mood, context_text
        try:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    """
                    SELECT primary_style_id, title, plan_json
                    FROM creative_editing_plans
                    WHERE timeline_id = ?
                    ORDER BY updated_at DESC LIMIT 1
                    """,
                    (export.timeline_id,),
                ).fetchone()
                if row:
                    style_id = str(row["primary_style_id"] or style_id)
                    pdata = json.loads(row["plan_json"] or "{}")
                    if not saved_mood:
                        saved_mood = pdata.get("music_mood")
                    seg_labels = " ".join(str(s.get("label") or "") for s in (pdata.get("segments") or [])[:6])
                    context_text = " ".join(x for x in (row["title"], export.title, seg_labels) if x)
        except Exception as exc:
            logger.debug("Plan context lookup skipped for %s: %s", export.id, exc)
        return style_id, saved_mood, context_text

    def _resolve_base_stem(
        self,
        project_id: str,
        export: ExportRecord,
        video_path: Path,
        *,
        create_if_music_none: bool = False,
    ) -> Optional[Path]:
        acfg = dict(export.audio_config or {})
        raw_stem = acfg.get("base_no_music_stem_path")
        stem_path = self._safe_resolve_under_storage(raw_stem)
        if stem_path and stem_path.is_file() and stem_path.stat().st_size >= 100:
            return stem_path

        # Legacy export without music: lazily extract immutable base_no_music stem once (0.03s)
        m_mode = str(acfg.get("music_mode") or "none").lower()
        has_baked_music = bool(acfg.get("music_track_id") or acfg.get("music_media_id") or m_mode == "custom_timeline")
        if create_if_music_none and not has_baked_music and video_path.is_file():
            stem_dir = self.layout.exports / project_id / "_stems"
            stem_dir.mkdir(parents=True, exist_ok=True)
            out_stem = stem_dir / f"{export.id}_base_no_music.m4a"
            proc = subprocess.run(
                [
                    self.ffmpeg_path, "-y",
                    "-i", str(video_path),
                    "-vn", "-c:a", "copy",
                    str(out_stem),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0 and out_stem.is_file() and out_stem.stat().st_size >= 100:
                return out_stem.resolve()
        return None

    def get_suggestions(self, project_id: str, export_id: str) -> SwapSongSuggestionsResponse:
        export = self.export_service.get_export(project_id, export_id)
        video_path = self._safe_resolve_under_storage(
            export.output_path,
            fallback_dir=self.layout.exports / project_id,
        )
        acfg = dict(export.audio_config or {})
        stem_exists = False
        stem_p = self._safe_resolve_under_storage(acfg.get("base_no_music_stem_path"))
        if stem_p and stem_p.is_file() and stem_p.stat().st_size >= 100:
            stem_exists = True
        elif video_path and video_path.is_file():
            has_baked = bool(acfg.get("music_track_id") or acfg.get("music_media_id") or acfg.get("music_mode") == "custom_timeline")
            stem_exists = not has_baked

        style_id, saved_mood, context_text = self._resolve_plan_context(export)
        target_mood = infer_target_mood(
            style_id=style_id,
            preferred_mood=saved_mood,
            context_text=context_text,
        )
        dur = max(3.0, min(90.0, float(export.duration_seconds or 20.0)))
        suggestions = match_songs_for_style(
            self.settings,
            self.db_path,
            project_id=project_id,
            style_id=style_id,
            target_duration_sec=dur,
            preferred_mood=target_mood,
            context_text=context_text,
            include_global=True,
        )
        hooks_by_track: Dict[str, List[MusicHookRecord]] = {}
        for item in suggestions:
            try:
                hooks_by_track[item.track_id] = self.music_hooks.list_hooks(item.track_id)
            except Exception:
                hooks_by_track[item.track_id] = []

        return SwapSongSuggestionsResponse(
            export_id=export.id,
            title=export.title,
            duration_seconds=float(export.duration_seconds or 0.0),
            style_id=style_id,
            target_mood=target_mood,
            has_base_no_music_stem=stem_exists,
            current_audio=acfg,
            suggestions=suggestions,
            hooks_by_track=hooks_by_track,
        )

    def swap_song(
        self,
        project_id: str,
        export_id: str,
        req: SwapSongRequest,
    ) -> SwapSongResult:
        t0 = time.perf_counter()
        export = self.export_service.get_export(project_id, export_id)
        if export.status != "completed":
            raise AppError(
                code="EXPORT_NOT_READY",
                message=f"Cannot swap song while export status is '{export.status}'. Wait for render completion.",
                status_code=409,
            )

        video_path = self._safe_resolve_under_storage(
            export.output_path,
            fallback_dir=self.layout.exports / project_id,
        )
        if not video_path or not video_path.is_file():
            raise NotFoundError(f"Export video file missing for '{export_id}'.")

        base_stem = self._resolve_base_stem(project_id, export, video_path, create_if_music_none=True)
        removing = bool(req.remove_music or not req.music_track_id)
        if base_stem is None and (removing or req.base_audio_volume > 0.01):
            raise ValidationError(
                "This older export has baked-in music without a saved base_no_music stem. "
                "Set Base Audio to 0% to replace audio completely, or re-render once from Timeline Editor."
            )

        dur = max(0.5, float(export.duration_seconds or 0.0))
        if dur <= 0.5:
            probe_info = self.validator.validate_export(file_path=video_path)
            dur = max(0.5, float(probe_info.duration or 1.0))

        tmp_out = video_path.with_name(f".swap_{uuid.uuid4().hex[:8]}.mp4")
        acfg_prev = dict(export.audio_config or {})
        style_id, saved_mood, _ctx = self._resolve_plan_context(export)
        target_mood = infer_target_mood(style_id=style_id, preferred_mood=saved_mood)

        new_audio_cfg: Dict[str, Any] = {
            **acfg_prev,
            "has_base_no_music_stem": base_stem is not None,
            "base_no_music_stem_path": str(base_stem) if base_stem else acfg_prev.get("base_no_music_stem_path"),
            "swap_count": int(acfg_prev.get("swap_count") or 0) + 1,
            "last_swapped_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            if removing:
                assert base_stem is not None
                cmd: List[str] = [
                    self.ffmpeg_path, "-y",
                    "-i", str(video_path),
                    "-i", str(base_stem),
                    "-map", "0:v:0",
                    "-map", "1:a:0",
                    "-c:v", "copy",
                ]
                if abs(req.base_audio_volume - 1.0) > 0.01:
                    cmd.extend(["-af", f"volume={req.base_audio_volume:.3f}"])
                cmd.extend([
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-movflags", "+faststart",
                    "-t", f"{dur:.3f}",
                    str(tmp_out),
                ])
                new_audio_cfg.update(
                    {
                        "music_mode": "none",
                        "music_track_id": None,
                        "music_media_id": None,
                        "music_title": None,
                        "music_start_time": None,
                        "music_end_time": None,
                        "music_hook_id": None,
                        "music_hook_source": None,
                        "music_match_reason": None,
                        "ducking_enabled": False,
                    }
                )
            else:
                tr = self.music_importer.get_track(req.music_track_id or "")
                song_path, _mime = self.music_hooks.resolve_track_audio_file(tr.id)
                track_dur = max(0.5, float(tr.duration_seconds or 0.0))

                # Resolve selected hook window or top compatible pinned/manual/AI hook
                m_start = req.music_start_time
                m_end = req.music_end_time
                hook_id_used: Optional[str] = None
                hook_src_used: Optional[str] = None
                hook_reason = "Custom window"
                if m_start is None:
                    try:
                        t_hooks = self.music_hooks.list_hooks(tr.id)
                    except Exception:
                        t_hooks = []
                    chosen = None
                    if req.music_hook_id:
                        chosen = next((h for h in t_hooks if h.id == req.music_hook_id), None)
                    if chosen is None:
                        chosen = next(
                            (
                                h for h in t_hooks
                                if (h.is_pinned or h.source == "manual")
                                and (not h.mood_tag or h.mood_tag.lower() == target_mood)
                            ),
                            None,
                        )
                    if chosen is None and t_hooks:
                        chosen = t_hooks[0]
                    if chosen is not None:
                        m_start = float(chosen.start_time)
                        hook_id_used = chosen.id
                        hook_src_used = chosen.source
                        hook_reason = f"{'Pinned' if chosen.is_pinned else chosen.source.upper()} hook '{chosen.label}'"
                    else:
                        try:
                            an = self.music_analyzer.analyze_track(tr.id, window_duration=max(3.0, min(90.0, dur)))
                            rec = an.recommendations.get("high") or an.recommendations.get("medium")
                            m_start = float(rec.start_time) if rec else 0.0
                            hook_src_used = "recommendation"
                            hook_reason = "Recommended window"
                        except Exception:
                            m_start = 0.0
                m_start = max(0.0, min(float(m_start), max(0.0, track_dur - 0.5))) if track_dur > 0.5 else max(0.0, float(m_start))
                if m_end is None:
                    m_end = m_start + dur

                avail_song = max(0.25, track_dur - m_start) if track_dur > 0.5 else dur
                fade_in = min(req.fade_in_sec, dur * 0.4)
                fade_out = min(req.fade_out_sec, dur * 0.4)
                fade_parts: List[str] = []
                if fade_in > 0.02:
                    fade_parts.append(f"afade=t=in:st=0:d={fade_in:.3f}")
                if fade_out > 0.02:
                    fade_parts.append(f"afade=t=out:st={max(0.0, dur - fade_out):.3f}:d={fade_out:.3f}")
                fade_str = ("," + ",".join(fade_parts)) if fade_parts else ""

                loop_prefix = (
                    f"atrim=start={m_start:.3f},asetpts=PTS-STARTPTS,aloop=loop=-1:size=2000000000,atrim=duration={dur:.3f}"
                    if avail_song + 0.05 < dur
                    else f"atrim=start={m_start:.3f}:duration={dur:.3f},asetpts=PTS-STARTPTS"
                )

                use_base = base_stem is not None and req.base_audio_volume > 0.01
                if use_base:
                    assert base_stem is not None
                    music_in_idx = 2
                    fgraph_parts = [
                        f"[1:a:0]apad=whole_dur={dur:.3f},atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,volume={req.base_audio_volume:.3f},aresample=48000,aformat=channel_layouts=stereo[a_base]",
                        f"[{music_in_idx}:a:0]{loop_prefix}{fade_str},aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=11,volume={req.music_volume:.3f}[a_mus]",
                    ]
                    if req.ducking_enabled:
                        fgraph_parts.extend([
                            "[a_base]asplit=2[a_b_main][a_b_sc]",
                            "[a_mus][a_b_sc]sidechaincompress=threshold=0.08:ratio=4:attack=50:release=300[a_m_duck]",
                            "[a_m_duck][a_b_main]amix=inputs=2:normalize=0,alimiter=limit=0.84:level=disabled[a_out]",
                        ])
                    else:
                        fgraph_parts.append(
                            "[a_base][a_mus]amix=inputs=2:normalize=0,alimiter=limit=0.84:level=disabled[a_out]"
                        )
                    cmd = [
                        self.ffmpeg_path, "-y",
                        "-i", str(video_path),
                        "-i", str(base_stem),
                        "-i", str(song_path),
                        "-filter_complex", ";".join(fgraph_parts),
                        "-map", "0:v:0",
                        "-map", "[a_out]",
                        "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                        "-movflags", "+faststart",
                        "-t", f"{dur:.3f}",
                        str(tmp_out),
                    ]
                else:
                    # Base audio muted (0%) or replaced completely without stem
                    fgraph = (
                        f"[1:a:0]{loop_prefix}{fade_str},volume={req.music_volume:.3f},"
                        f"aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=11[a_out]"
                    )
                    cmd = [
                        self.ffmpeg_path, "-y",
                        "-i", str(video_path),
                        "-i", str(song_path),
                        "-filter_complex", fgraph,
                        "-map", "0:v:0",
                        "-map", "[a_out]",
                        "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                        "-movflags", "+faststart",
                        "-t", f"{dur:.3f}",
                        str(tmp_out),
                    ]

                new_audio_cfg.update(
                    {
                        "music_mode": "swapped",
                        "music_track_id": tr.id,
                        "music_media_id": tr.media_asset_id,
                        "music_title": tr.title,
                        "music_start_time": round(m_start, 2),
                        "music_end_time": round(min(track_dur if track_dur > 0.5 else m_end, m_end), 2),
                        "music_volume": round(req.music_volume, 3),
                        "base_audio_volume": round(req.base_audio_volume, 3),
                        "music_hook_id": hook_id_used,
                        "music_hook_source": hook_src_used,
                        "music_mood": (tr.mood_tags[0] if tr.mood_tags else target_mood),
                        "music_match_reason": hook_reason,
                        "ducking_enabled": bool(req.ducking_enabled and use_base),
                    }
                )

            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size < 100:
                tail = (proc.stderr or proc.stdout or "")[-600:]
                raise ProcessingError(f"FFmpeg audio swap failed: {tail}")

            val = self.validator.validate_export(
                file_path=tmp_out,
                expected_duration=dur,
                expected_width=export.target_width,
                expected_height=export.target_height,
            )
            os.replace(str(tmp_out), str(video_path))
            new_size = video_path.stat().st_size

            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    UPDATE exports
                    SET file_size_bytes = ?,
                        duration_seconds = ?,
                        audio_config_json = ?,
                        validation_status = ?,
                        validation_details_json = ?,
                        stream_topology_json = ?,
                        sha256 = NULL
                    WHERE id = ? AND project_id = ?
                    """,
                    (
                        new_size,
                        val.duration or dur,
                        json.dumps(new_audio_cfg),
                        "valid" if val.is_valid else "invalid",
                        json.dumps(val.model_dump()),
                        json.dumps(val.stream_topology or {}),
                        export_id,
                        project_id,
                    ),
                )
                conn.commit()

            elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
            return SwapSongResult(
                export_id=export_id,
                output_path=str(video_path),
                output_filename=export.output_filename,
                file_size_bytes=new_size,
                duration_seconds=round(float(val.duration or dur), 3),
                elapsed_ms=elapsed_ms,
                video_copied=True,
                audio_config=new_audio_cfg,
                validation_status="valid" if val.is_valid else "invalid",
            )
        finally:
            if tmp_out.exists():
                try:
                    tmp_out.unlink()
                except Exception:
                    pass
