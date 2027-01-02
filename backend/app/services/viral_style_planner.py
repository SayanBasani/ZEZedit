"""ZE-15.4 Viral Style Preset Planner (#26–#33).

Translates the 8 data-backed viral style presets derived from the 17-video
reference audit (`D:/videos/Raw video/AI_STYLE_ANALYSIS_REFERENCE.md`) onto the
shared ZE-15.1 VFX primitives, ZE-15.2 micro-pacing/peak cutter, ZE-15.3 canvas
layout engine, and existing EditingPlanCompiler -> TimelineRenderer pipeline.
Zero duplicate FFmpeg rendering code; subtitles remain strictly OFF by default.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.services.advanced_visual_planner import (
    build_sfx_events_for_segments,
    ensure_builtin_sfx_assets,
)
from app.services.beat_sync_planner import (
    BeatSyncClipInput,
    match_clips_to_music_sections,
)
from app.services.content_style_planner import plan_comedy_meme
from app.services.editing_plan_compiler import (
    EditingPlanSegment,
    EditingPlanSfxEvent,
    EditingPlanTextOverlay,
)
from app.services.music_analyzer import MusicTrackAnalysis
from app.services.shot_suitability_engine import (
    annotate_segments_with_suitability,
    classify_shot_and_effect_suitability,
    compute_speech_density,
    enforce_effect_suitability_gate,
    load_speech_intervals_for_assets,
)
from app.services.style_registry import ResolvedStyleConfig
from app.services.universal_moment_index import (
    MomentIndexEntry,
    find_action_impact_peak,
    find_telemetry_impact_peak,
)

logger = logging.getLogger("zezedit.viral_style_planner")

VIRAL_STYLE_IDS = frozenset(
    {
        "aura_sigma_freeze",
        "sfx_amv_flash",
        "vs_crossover_blur",
        "season_round_progression",
        "split_commentary_presenter",
        "meme_card_comedy",
        "twixtor_scenic_aesthetic",
        "two_phase_narrative_drop",
    }
)


def _lookup_media_paths(db_path: Path, media_ids: List[str]) -> Dict[str, Path]:
    if not media_ids:
        return {}
    placeholders = ",".join("?" for _ in media_ids)
    out: Dict[str, Path] = {}
    try:
        with sqlite_session(db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"SELECT id, storage_path FROM media_assets WHERE id IN ({placeholders})",
                list(set(media_ids)),
            ).fetchall()
            for r in rows:
                p = Path(str(r["storage_path"]))
                if p.exists() and p.stat().st_size > 4096:
                    out[str(r["id"])] = p
    except Exception as exc:
        logger.debug("Media path lookup skipped: %s", exc)
    return out


def _score_impact(m: MomentIndexEntry) -> float:
    action_max = max([0.0, *m.actions.values()])
    emo_max = max([0.0, *m.emotions.values()])
    anime_score = float(m.anime_action_score) if m.anime_action_score is not None else 0.0
    has_hits = bool(m.flash_timestamps or m.audio_impact_timestamps or m.lighting_burst_timestamps)
    if m.anime_action_score is not None:
        base = anime_score * 0.56 + m.motion_score * 0.16 + action_max * 0.20 + emo_max * 0.08
    else:
        base = m.motion_score * 0.55 + action_max * 0.30 + emo_max * 0.15
    if has_hits and not m.camera_pan_suspect:
        base += 0.12
    if m.camera_pan_suspect and not has_hits:
        base -= 0.42
    elif m.camera_pan_suspect:
        base -= 0.22
    # ZE-29.3: Strictly down-weight dialogue scenes lacking real combat hits or strong action score
    if not has_hits and anime_score < 0.45 and m.interaction_mode in ("dialogue", "conversation", "monologue"):
        base -= 0.38
    return round(max(0.0, base), 4)


def _peak_subclip(
    m: MomentIndexEntry,
    media_paths: Dict[str, Path],
    ffmpeg_path: str,
    target_dur: float,
) -> Tuple[float, float, float]:
    """Return (source_in, source_out, peak_offset_sec) locked to real impact telemetry or FFmpeg pixels."""
    tel_peak = find_telemetry_impact_peak(m, target_dur)
    if tel_peak is not None:
        return tel_peak

    if m.duration <= target_dur + 0.08:
        s_in, s_out = round(m.start_time, 3), round(m.end_time, 3)
        return s_in, s_out, round((s_out - s_in) * 0.35, 3)

    path = media_paths.get(m.media_asset_id)
    if path is not None:
        try:
            s_in, s_out, peak_offset = find_action_impact_peak(
                path,
                m.start_time,
                m.end_time,
                window_sec=target_dur,
                ffmpeg_path=ffmpeg_path,
            )
            return s_in, s_out, peak_offset
        except Exception as exc:
            logger.debug("Peak scan fallback on %s: %s", m.id, exc)

    # Fast fallback when media file is absent/synthetic (e.g. unit test fixtures)
    mid = (m.start_time + m.end_time) * 0.5
    s_in = max(m.start_time, mid - target_dur * 0.35)
    s_out = min(m.end_time, s_in + target_dur)
    if s_out - s_in < target_dur and s_out == m.end_time:
        s_in = max(m.start_time, m.end_time - target_dur)
    return round(s_in, 3), round(s_out, 3), round(max(0.0, mid - s_in), 3)


def _expand_micro_candidates(
    ranked: List[MomentIndexEntry],
    target_duration_sec: float,
    clip_len_sec: float,
    *,
    media_paths: Optional[Dict[str, Path]] = None,
    ffmpeg_path: str = "ffmpeg",
) -> List[Tuple[MomentIndexEntry, float, float]]:
    """Expand scenes into strictly non-overlapping peak sub-second windows (ZE-28.5).

    Pass 1 reserves one peak-centered ``clip_len_sec`` window per scene so Pass 2 never
    overlaps Pass 1 when slicing additional unused chunks from longer scenes.
    """
    needed = max(2, int(round(target_duration_sec / max(0.35, clip_len_sec))))
    windows: List[Tuple[MomentIndexEntry, float, float]] = []
    reserved_by_media: Dict[str, List[Tuple[float, float]]] = {}

    def _overlaps(mid: str, a: float, b: float) -> bool:
        return any(min(b, u1) - max(a, u0) > 0.04 for u0, u1 in reserved_by_media.get(mid, []))

    # First pass: one peak-centered window per scene (capped to clip_len_sec so long scenes stay sliceable)
    for m in ranked:
        if len(windows) >= needed:
            break
        s_in, s_out, _ = _peak_subclip(m, media_paths or {}, ffmpeg_path, clip_len_sec)
        if s_out - s_in < 0.15:
            continue
        if _overlaps(m.media_asset_id, s_in, s_out):
            continue
        windows.append((m, s_in, s_out))
        reserved_by_media.setdefault(m.media_asset_id, []).append((s_in, s_out))

    # Second pass: carve non-overlapping unused windows centered on secondary telemetry peaks or gaps
    if len(windows) < needed:
        for m in ranked:
            if m.duration < clip_len_sec * 1.8:
                continue
            hits = sorted(
                set(
                    round(float(ts), 3)
                    for ts in (*(m.flash_timestamps or []), *(m.lighting_burst_timestamps or []), *(m.audio_impact_timestamps or []))
                    if m.start_time <= float(ts) <= m.end_time
                )
            )
            for ts in hits:
                if len(windows) >= needed:
                    break
                c_in = max(m.start_time, min(m.end_time - clip_len_sec, ts - clip_len_sec * 0.35))
                c_out = round(min(m.end_time, c_in + clip_len_sec), 3)
                c_in = round(c_in, 3)
                if c_out - c_in >= 0.18 and not _overlaps(m.media_asset_id, c_in, c_out):
                    windows.append((m, c_in, c_out))
                    reserved_by_media.setdefault(m.media_asset_id, []).append((c_in, c_out))
            # Sweep remaining scene span with zero overlap against Pass 1 & telemetry peaks
            cursor = m.start_time
            while cursor + clip_len_sec <= m.end_time + 0.02 and len(windows) < needed:
                c_in = round(cursor, 3)
                c_out = round(min(m.end_time, cursor + clip_len_sec), 3)
                if c_out - c_in >= 0.18 and not _overlaps(m.media_asset_id, c_in, c_out):
                    windows.append((m, c_in, c_out))
                    reserved_by_media.setdefault(m.media_asset_id, []).append((c_in, c_out))
                cursor += max(0.35, clip_len_sec)
            if len(windows) >= needed:
                break
    return windows


def _build_micro_segments(
    ranked: List[MomentIndexEntry],
    *,
    media_paths: Dict[str, Path],
    ffmpeg_path: str,
    music_analysis: Optional[MusicTrackAnalysis],
    music_start_time: Optional[float],
    music_end_time: Optional[float],
    target_duration_sec: float,
    clip_len_sec: float,
    beat_sensitivity: float,
    label_prefix: str,
    base_vfx: Dict[str, Any],
    flash_every: int = 1,
    alt_flash_mode: Optional[str] = None,
    layout_box: Optional[str] = None,
    speed: float = 1.0,
) -> Tuple[Optional[float], Optional[float], List[EditingPlanSegment]]:
    m_start, m_end = music_start_time, music_end_time
    segments: List[EditingPlanSegment] = []

    if music_analysis is not None:
        inputs: List[BeatSyncClipInput] = []
        for idx, m in enumerate(ranked):
            # Pass full scene bounds plus multi-peak offsets so beat_sync_planner can carve fresh
            # peak-centered non-repeating windows across long scenes without wasting footage!
            s_in, s_out, pk_off = _peak_subclip(
                m,
                media_paths,
                ffmpeg_path,
                max(clip_len_sec * 1.6, 1.2),
            )
            full_in = round(float(m.start_time), 3)
            full_out = round(float(m.end_time), 3)
            raw_peaks = sorted(
                set(
                    round(float(ts) - full_in, 3)
                    for ts in (*(m.flash_timestamps or []), *(m.lighting_burst_timestamps or []), *(m.audio_impact_timestamps or []))
                    if full_in <= float(ts) <= full_out
                )
            )
            primary_peak_rel = round(max(0.0, (s_in + pk_off) - full_in), 3)
            if primary_peak_rel not in raw_peaks:
                raw_peaks.insert(0, primary_peak_rel)
            inputs.append(
                BeatSyncClipInput(
                    source_media_id=m.media_asset_id,
                    source_in=full_in,
                    source_out=full_out,
                    motion_score=max(0.25, min(1.0, _score_impact(m))),
                    emotional_score=max([0.35, *m.emotions.values()]),
                    label=f"{label_prefix} {idx + 1}",
                    peak_offset_sec=primary_peak_rel,
                    peak_offsets_sec=raw_peaks,
                )
            )
        m_start, m_end, matched_segs = match_clips_to_music_sections(
            inputs,
            music_analysis,
            target_duration_sec=target_duration_sec,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            beat_sensitivity=beat_sensitivity,
            cut_density="micro",
            target_speed=speed,
        )
        for idx, seg in enumerate(matched_segs):
            seg_fx: Dict[str, Any] = dict(base_vfx)
            if flash_every > 0 and (idx % flash_every == 0):
                if alt_flash_mode and idx % 2 == 1:
                    seg_fx["impact_flash_mode"] = alt_flash_mode
            else:
                seg_fx.pop("impact_flash_duration_sec", None)
                seg_fx.pop("impact_flash_mode", None)
                seg_fx.pop("rgb_split_px", None)
            seg_fx.pop("bw_freeze_hold_sec", None)
            seg_fx.pop("bw_freeze_at_sec", None)
            seg.effects_override = seg_fx if seg_fx else None
            if layout_box:
                seg.layout_box = layout_box
            segments.append(seg)
    else:
        windows = _expand_micro_candidates(
            ranked,
            target_duration_sec,
            clip_len_sec,
            media_paths=media_paths,
            ffmpeg_path=ffmpeg_path,
        )
        for idx, (m, w_in, w_out) in enumerate(windows):
            s_in, s_out = round(w_in, 3), round(w_out, 3)
            if s_out - s_in < 0.15:
                continue
            seg_fx = dict(base_vfx)
            if flash_every > 0 and (idx % flash_every == 0):
                if alt_flash_mode and idx % 2 == 1:
                    seg_fx["impact_flash_mode"] = alt_flash_mode
            else:
                seg_fx.pop("impact_flash_duration_sec", None)
                seg_fx.pop("impact_flash_mode", None)
                seg_fx.pop("rgb_split_px", None)
            seg_fx.pop("bw_freeze_hold_sec", None)
            seg_fx.pop("bw_freeze_at_sec", None)
            eff_spd = speed if (abs(speed - 1.0) > 0.02 and (s_out - s_in) <= 2.0) else 1.0
            # ZE-28.5: Adjust source_out proportionally for slow-mo/speed so timeline duration never overruns!
            if abs(eff_spd - 1.0) > 0.02:
                target_slot_dur = s_out - s_in
                needed_src = max(0.18, target_slot_dur * eff_spd)
                s_out = round(min(float(m.end_time), s_in + needed_src), 3)
            segments.append(
                EditingPlanSegment(
                    source_media_id=m.media_asset_id,
                    source_in=s_in,
                    source_out=s_out,
                    label=f"{label_prefix} {idx + 1}",
                    speed=eff_spd,
                    layout_box=layout_box,
                    effects_override=seg_fx if seg_fx else None,
                    metadata={"micro_paced": True, "viral_style": True},
                )
            )
    return m_start, m_end, segments


def _apply_bw_freeze_ending(segments: List[EditingPlanSegment], hold_sec: float = 1.2) -> None:
    if not segments or hold_sec <= 0.05:
        return
    last = segments[-1]
    dur = max(0.25, last.timeline_duration)
    fx = dict(last.effects_override or {})
    fx["bw_freeze_at_sec"] = round(max(0.15, dur * 0.65), 3)
    fx["bw_freeze_hold_sec"] = round(min(3.5, hold_sec), 3)
    last.effects_override = fx


def _make_banner_overlay(
    text: str,
    start: float,
    duration: float,
    *,
    font_size: int = 56,
    color: str = "#FFFFFF",
    y: float = -0.78,
) -> EditingPlanTextOverlay:
    return EditingPlanTextOverlay(
        text=text.strip()[:48],
        timeline_start=round(max(0.0, start), 3),
        duration=round(max(0.3, duration), 3),
        font_size=font_size,
        color=color,
        alignment="center",
        x=0.0,
        y=y,
    )


def plan_viral_style(
    *,
    style_cfg: ResolvedStyleConfig,
    pool: List[MomentIndexEntry],
    settings: Settings,
    db_path: Path,
    project_id: str,
    media_asset_ids: List[str],
    music_analysis: Optional[MusicTrackAnalysis],
    music_start_time: Optional[float],
    music_end_time: Optional[float],
    target_duration_sec: float,
    beat_sensitivity: float = 0.80,
    sfx_intensity: float = 0.75,
    hook_text: Optional[str] = None,
    closing_text: Optional[str] = None,
    character_key: Optional[str] = None,
    opponent_character_key: Optional[str] = None,
    theme: Optional[str] = None,
    preserve_setup_sec: float = 1.5,
    layout_template_override: Optional[str] = None,
    canvas_width: int = 1080,
    canvas_height: int = 1920,
    warnings: Optional[List[str]] = None,
) -> Tuple[Optional[float], Optional[float], List[EditingPlanSegment], List[EditingPlanTextOverlay], List[EditingPlanSfxEvent], Optional[str]]:
    """Plan segments, VFX overrides, overlays, SFX, and optional layout template for Styles #26–#33."""
    pid = style_cfg.primary_style_id
    vfx_base = dict(style_cfg.vfx_profile or {})
    media_paths = _lookup_media_paths(db_path, media_asset_ids)
    speech_by_asset = load_speech_intervals_for_assets(db_path, media_asset_ids)
    ranked = sorted(pool, key=_score_impact, reverse=True)
    # ZE-29.5: Exclude talking/panning scenes from action/AMV viral presets when enough suitable shots exist
    if pid in {"aura_sigma_freeze", "sfx_amv_flash", "vs_crossover_blur", "season_round_progression", "two_phase_narrative_drop"}:
        suitable_ranked = [
            m
            for m in ranked
            if not classify_shot_and_effect_suitability(
                m,
                compute_speech_density(m.start_time, m.end_time, speech_by_asset.get(m.media_asset_id) or []),
            ).exclude_from_action
        ]
        if len(suitable_ranked) >= 3:
            ranked = suitable_ranked
        elif suitable_ranked and len(suitable_ranked) < len(ranked) and warnings is not None:
            warnings.append(
                f"ZE-29.5: Only {len(suitable_ranked)} non-talking/non-pan shot(s) available for '{pid}'; retaining ranked fallback."
            )
    m_start, m_end = music_start_time, music_end_time
    segments: List[EditingPlanSegment] = []
    text_overlays: List[EditingPlanTextOverlay] = []
    sfx_events: List[EditingPlanSfxEvent] = []
    layout_template = layout_template_override or style_cfg.layout_template

    if pid == "aura_sigma_freeze":
        freeze_hold = float(vfx_base.get("bw_freeze_hold_sec", 1.2))
        m_start, m_end, segments = _build_micro_segments(
            ranked,
            media_paths=media_paths,
            ffmpeg_path=settings.ffmpeg_path,
            music_analysis=music_analysis,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            target_duration_sec=max(4.0, target_duration_sec - freeze_hold),
            clip_len_sec=0.75,
            beat_sensitivity=beat_sensitivity,
            label_prefix="Aura",
            base_vfx=vfx_base,
            flash_every=2,
        )
        _apply_bw_freeze_ending(segments, hold_sec=freeze_hold)
        if hook_text:
            text_overlays.append(_make_banner_overlay(hook_text, 0.0, 2.2, font_size=58, y=-0.72))
        if closing_text:
            tot = sum(s.timeline_duration for s in segments)
            text_overlays.append(_make_banner_overlay(closing_text, max(0.0, tot - freeze_hold), freeze_hold, font_size=64, y=0.0))

    elif pid == "sfx_amv_flash":
        m_start, m_end, segments = _build_micro_segments(
            ranked,
            media_paths=media_paths,
            ffmpeg_path=settings.ffmpeg_path,
            music_analysis=music_analysis,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            target_duration_sec=target_duration_sec,
            clip_len_sec=0.45,
            beat_sensitivity=max(0.7, beat_sensitivity),
            label_prefix="AMV Impact",
            base_vfx=vfx_base,
            flash_every=1,
            alt_flash_mode="negate",
        )
        if sfx_intensity > 0.05 and segments:
            sfx_map = ensure_builtin_sfx_assets(settings, db_path, project_id)
            sfx_events, _ = build_sfx_events_for_segments(
                segments,
                sfx_map,
                sfx_intensity=max(0.4, sfx_intensity),
                include_riser=False,
            )

    elif pid == "vs_crossover_blur":
        left_name = (character_key or "Fighter A").strip()
        right_name = (opponent_character_key or "Fighter B").strip()
        banner = (hook_text or f"{left_name} VS {right_name}").upper()
        # Interleave across multiple assets when available for true crossover rhythm
        by_asset: Dict[str, List[MomentIndexEntry]] = {}
        for m in ranked:
            by_asset.setdefault(m.media_asset_id, []).append(m)
        interleaved: List[MomentIndexEntry] = []
        if len(by_asset) >= 2:
            keys = list(by_asset.keys())
            max_len = max(len(v) for v in by_asset.values())
            for i in range(max_len):
                for k in keys:
                    if i < len(by_asset[k]):
                        interleaved.append(by_asset[k][i])
        else:
            interleaved = ranked

        m_start, m_end, segments = _build_micro_segments(
            interleaved,
            media_paths=media_paths,
            ffmpeg_path=settings.ffmpeg_path,
            music_analysis=music_analysis,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            target_duration_sec=target_duration_sec,
            clip_len_sec=0.58,
            beat_sensitivity=beat_sensitivity,
            label_prefix="VS Clash",
            base_vfx=vfx_base,
            flash_every=2,
            alt_flash_mode="white",
        )
        tot = sum(s.timeline_duration for s in segments)
        text_overlays.append(_make_banner_overlay(banner, 0.0, max(1.5, tot), font_size=62, y=-0.76))

    elif pid == "season_round_progression":
        mode_word = "SEASON" if (theme or "").strip().lower() == "season" else "ROUND"
        m_start, m_end, segments = _build_micro_segments(
            ranked,
            media_paths=media_paths,
            ffmpeg_path=settings.ffmpeg_path,
            music_analysis=music_analysis,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            target_duration_sec=target_duration_sec,
            clip_len_sec=0.80,
            beat_sensitivity=beat_sensitivity,
            label_prefix=mode_word.title(),
            base_vfx=vfx_base,
            flash_every=3,
        )
        # Partition total timeline into 3 progression chapters + final WIN badge
        n_segs = len(segments)
        cursor = 0.0
        chapter_bounds = [0, max(1, n_segs // 3), max(2, (2 * n_segs) // 3), n_segs]
        for ch_idx in range(3):
            start_i, end_i = chapter_bounds[ch_idx], chapter_bounds[ch_idx + 1]
            if start_i >= end_i:
                continue
            ch_dur = sum(segments[j].timeline_duration for j in range(start_i, end_i))
            text_overlays.append(
                _make_banner_overlay(f"{mode_word} {ch_idx + 1}", cursor, ch_dur, font_size=56, y=-0.74)
            )
            # Stronger flash on chapter entry
            seg_fx = dict(segments[start_i].effects_override or {})
            seg_fx["impact_flash_duration_sec"] = 0.09
            seg_fx["impact_flash_mode"] = "white"
            segments[start_i].effects_override = seg_fx
            cursor += ch_dur
        if segments:
            verdict = (closing_text or "WIN").upper()
            last_dur = max(0.8, segments[-1].timeline_duration)
            text_overlays.append(
                _make_banner_overlay(verdict, max(0.0, cursor - last_dur), last_dur, font_size=68, color="#FACC15", y=0.0)
            )

    elif pid == "meme_card_comedy":
        segments = plan_comedy_meme(
            db_path,
            media_asset_ids,
            pool,
            style_cfg,
            preserve_setup_sec=preserve_setup_sec,
            target_duration_sec=target_duration_sec,
        )
        if not segments and ranked:
            s_in, s_out, _ = _peak_subclip(ranked[0], media_paths, settings.ffmpeg_path, min(6.0, target_duration_sec))
            segments = [
                EditingPlanSegment(
                    source_media_id=ranked[0].media_asset_id,
                    source_in=s_in,
                    source_out=s_out,
                    label="Meme Punchline",
                )
            ]
        _apply_bw_freeze_ending(segments, hold_sec=float(vfx_base.get("bw_freeze_hold_sec", 1.1)))
        tot = sum(s.timeline_duration for s in segments)
        caption = hook_text or "Wait for the ending..."
        text_overlays.append(_make_banner_overlay(caption, 0.0, max(1.0, tot), font_size=46, y=-0.42))
        if sfx_intensity > 0.4 and len(segments) >= 2:
            sfx_map = ensure_builtin_sfx_assets(settings, db_path, project_id)
            sfx_events, _ = build_sfx_events_for_segments(
                segments,
                sfx_map,
                sfx_intensity=min(0.6, sfx_intensity),
                include_riser=False,
            )

    elif pid == "twixtor_scenic_aesthetic":
        m_start, m_end, segments = _build_micro_segments(
            ranked,
            media_paths=media_paths,
            ffmpeg_path=settings.ffmpeg_path,
            music_analysis=music_analysis,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            target_duration_sec=target_duration_sec,
            clip_len_sec=0.58,
            beat_sensitivity=beat_sensitivity,
            label_prefix="Scenic",
            base_vfx={"glow_intensity": float(vfx_base.get("glow_intensity", 0.55)), "smooth_slowmo": True},
            flash_every=0,
            speed=0.72,
        )

    elif pid == "two_phase_narrative_drop":
        setup_budget = max(2.5, target_duration_sec * 0.40)
        drop_budget = max(3.5, target_duration_sec - setup_budget)
        # Phase 1: chronological slower wide/scenic/action setup (blur_stack) excluding static talking shots
        chrono = sorted(pool, key=lambda m: (m.media_asset_id, m.start_time))
        suitable_chrono = [
            m
            for m in chrono
            if not classify_shot_and_effect_suitability(
                m,
                compute_speech_density(m.start_time, m.end_time, speech_by_asset.get(m.media_asset_id) or []),
            ).exclude_from_action
        ]
        setup_candidates = suitable_chrono if len(suitable_chrono) >= (2 if len(chrono) >= 3 else 1) else chrono
        setup_segs: List[EditingPlanSegment] = []
        used = 0.0
        for idx, m in enumerate(setup_candidates):
            if used >= setup_budget:
                break
            take = min(m.duration, max(1.5, min(3.2, setup_budget - used)))
            setup_segs.append(
                EditingPlanSegment(
                    source_media_id=m.media_asset_id,
                    source_in=round(m.start_time, 3),
                    source_out=round(m.start_time + take, 3),
                    label=f"Setup {idx + 1}",
                    layout_box="blur_stack",
                    volume=1.0,
                )
            )
            used += take

        # Phase 2: full-bleed sub-second high-energy drop montage
        m_start, m_end, drop_segs = _build_micro_segments(
            ranked,
            media_paths=media_paths,
            ffmpeg_path=settings.ffmpeg_path,
            music_analysis=music_analysis,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            target_duration_sec=drop_budget,
            clip_len_sec=0.52,
            beat_sensitivity=beat_sensitivity,
            label_prefix="Drop",
            base_vfx=vfx_base,
            flash_every=1,
            alt_flash_mode="negate",
            layout_box=None,
        )
        segments = setup_segs + drop_segs
        if hook_text:
            text_overlays.append(_make_banner_overlay(hook_text, 0.0, min(2.8, used), font_size=52, y=-0.76))

    else:
        if warnings is not None:
            warnings.append(f"Viral planner fallback for '{pid}'.")

    if segments:
        annotate_segments_with_suitability(segments, pool, speech_by_asset, respect_slot_micro=True)
        enforce_effect_suitability_gate(segments, style_id=pid)

    return m_start, m_end, segments, text_overlays, sfx_events, layout_template
