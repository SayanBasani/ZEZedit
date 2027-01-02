"""Music-to-Visual Matcher & Beat-Grid Cut Snapper (ZE-3.3).

Pairs candidate visual clips to musical sections (intro/buildup/drop/breakdown/outro),
snaps cut boundaries selectively onto beats/downbeats/drops (never cutting on every
single beat arbitrarily), and compiles into an editable TimelineRecord via EditingPlanCompiler.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import ValidationError
from app.core.storage import StorageLayout
from app.models.timeline import TimelineRecord
from app.services.editing_plan_compiler import (
    CreativeEditingPlan,
    EditingPlanCompiler,
    EditingPlanSegment,
)
from app.services.music_analyzer import (
    MusicAnalyzerService,
    MusicTrackAnalysis,
)
from app.services.music_import_service import MusicImportService
from app.services.style_registry import StyleRegistry, StyleResolutionRequest

logger = logging.getLogger("zezedit.beat_sync_planner")


class BeatSyncClipInput(BaseModel):
    source_media_id: str
    source_in: float = Field(ge=0.0)
    source_out: float = Field(gt=0.0)
    label: str = ""
    motion_score: float = Field(default=0.5, ge=0.0, le=1.0)
    emotional_score: float = Field(default=0.4, ge=0.0, le=1.0)
    peak_offset_sec: Optional[float] = Field(default=None, ge=0.0)  # ZE-15.2 action-impact peak relative to source_in
    peak_offsets_sec: List[float] = Field(default_factory=list)  # ZE-28.5 multiple impact peaks relative to source_in


class BeatSyncPlanRequest(BaseModel):
    project_id: str
    media_asset_id: str
    music_track_id: str
    primary_style_id: str = "action_music_sync"
    modifier_ids: List[str] = Field(default_factory=list)
    overrides: Dict[str, Any] = Field(default_factory=dict)
    clips: List[BeatSyncClipInput] = Field(min_length=1)
    music_start_time: Optional[float] = Field(default=None, ge=0.0)
    music_end_time: Optional[float] = Field(default=None, gt=0.0)
    target_duration_sec: float = Field(default=24.0, ge=3.0, le=90.0)
    beat_sensitivity: float = Field(default=0.75, ge=0.0, le=1.0)
    cut_density: str = "medium"  # "low" | "medium" | "high"
    music_volume: float = Field(default=0.45, ge=0.0, le=2.0)
    preserve_original_audio: Optional[bool] = None
    title: Optional[str] = None
    canvas_width: int = 1080
    canvas_height: int = 1920
    fps: int = 30
    compile_timeline: bool = True


def _pick_beat_anchor_grid(
    analysis: MusicTrackAnalysis,
    win_start: float,
    win_end: float,
    *,
    cut_density: str,
    beat_sensitivity: float,
) -> List[float]:
    """Select meaningful musical cut boundaries inside [win_start, win_end].

    Respects section energy: calmer intro/breakdown hold longer clips (2-4 bars /
    every 4th or 8th beat), drops & choruses allow tighter beat/half-bar accents.
    Never cuts mechanically on every single beat unless cut_density=='high' & high energy.
    """
    local_beats = [b for b in analysis.beats if win_start - 0.05 <= b <= win_end + 0.05]
    if len(local_beats) < 2 or beat_sensitivity <= 0.05:
        step = (
            0.65
            if cut_density == "micro"
            else (4.0 if cut_density == "low" else (2.5 if cut_density == "medium" else 1.5))
        )
        pts = [round(win_start, 3)]
        t = win_start + step
        while t < win_end - 0.35:
            pts.append(round(t, 3))
            t += step
        pts.append(round(win_end, 3))
        return pts

    local_drops = {round(d.timestamp, 3) for d in analysis.drops if win_start <= d.timestamp <= win_end}
    local_downs = {round(db, 3) for db in analysis.downbeats}

    def _section_at(ts: float) -> str:
        for sec in analysis.sections:
            if sec.start_time <= ts <= sec.end_time:
                return sec.label
        return "verse"

    # Decide beat stride based on density + sensitivity + section energy
    if cut_density == "micro":
        # ZE-15.2: Viral sub-second pacing (0.35s - 0.85s median cuts locked to beats/drops)
        base_stride = 1 if beat_sensitivity >= 0.65 else 2
        min_gap = 0.35
    else:
        base_stride = {"low": 8, "medium": 4, "high": 2}.get(cut_density, 4)
        min_gap = 1.6 if cut_density == "low" else (0.9 if cut_density == "medium" else 0.55)

    anchors = [round(win_start, 3)]
    beats_since_last = 0
    for bt in local_beats:
        if bt - win_start < (0.35 if cut_density == "micro" else 0.45) or win_end - bt < 0.35:
            continue
        beats_since_last += 1
        r_bt = round(bt, 3)
        sec_lbl = _section_at(bt)

        # Drops/downbeats take priority when close to natural cadence
        is_drop = any(abs(r_bt - dt) <= 0.12 for dt in local_drops)
        is_down = any(abs(r_bt - db) <= 0.12 for db in local_downs)

        sec_stride = base_stride
        if sec_lbl in {"drop", "chorus"} and beat_sensitivity >= 0.5:
            sec_stride = 1 if cut_density == "micro" else max(1, base_stride // 2)
        elif sec_lbl in {"intro", "breakdown", "outro"}:
            sec_stride = max(base_stride, 2 if cut_density == "micro" else 4)

        elapsed = r_bt - anchors[-1]
        if (is_drop and elapsed >= min_gap) or (
            beats_since_last >= sec_stride
            and elapsed >= min_gap
            and (is_down or beat_sensitivity >= 0.4 or cut_density == "micro")
        ):
            anchors.append(r_bt)
            beats_since_last = 0

    if win_end - anchors[-1] < 0.35 and len(anchors) >= 2:
        anchors[-1] = round(win_end, 3)
    else:
        anchors.append(round(win_end, 3))
    return anchors


def solve_beat_locked_source_duration(
    slot_dur: float,
    *,
    speed: float = 1.0,
    speed_fractions: Optional[List[Tuple[float, float, float]]] = None,
    timeline_integral: bool = False,
) -> float:
    """Solve source_duration so rendered timeline duration equals ``slot_dur`` exactly.

    - Constant speed: ``src_dur = slot_dur * speed``
    - ``speed_fractions`` as ``[(f0, f1, spd), ...]`` summing to 1.0:
      - If ``timeline_integral=True`` (fractions of output timeline): ``src_dur = slot_dur * sum((f1-f0)*spd)``
      - If ``timeline_integral=False`` (fractions of source clip): ``src_dur = slot_dur / sum((f1-f0)/spd)``
    """
    t_dur = max(0.05, float(slot_dur))
    if speed_fractions:
        if timeline_integral:
            factor = sum(max(0.0, float(f1) - float(f0)) * max(0.1, float(spd)) for f0, f1, spd in speed_fractions)
            return round(max(0.05, t_dur * max(0.1, factor)), 3)
        inv_rate = sum(max(0.0, float(f1) - float(f0)) / max(0.1, float(spd)) for f0, f1, spd in speed_fractions)
        if inv_rate > 1e-6:
            return round(max(0.05, t_dur / inv_rate), 3)
    return round(max(0.05, t_dur * max(0.1, float(speed))), 3)


def _subtract_intervals(
    start: float,
    end: float,
    used: List[Tuple[float, float]],
    *,
    min_gap: float = 0.18,
) -> List[Tuple[float, float]]:
    """Return unconsumed sub-intervals inside ``[start, end]`` excluding ``used``."""
    free: List[Tuple[float, float]] = [(start, end)]
    for u0, u1 in used:
        if u1 <= start or u0 >= end:
            continue
        nxt: List[Tuple[float, float]] = []
        for f0, f1 in free:
            if u1 <= f0 or u0 >= f1:
                nxt.append((f0, f1))
                continue
            if u0 - f0 >= min_gap:
                nxt.append((f0, u0))
            if f1 - u1 >= min_gap:
                nxt.append((u1, f1))
        free = nxt
        if not free:
            break
    return free


def _overlap_duration(a0: float, a1: float, used: List[Tuple[float, float]]) -> float:
    total = 0.0
    for u0, u1 in used:
        ov = min(a1, u1) - max(a0, u0)
        if ov > 0.0:
            total += ov
    return total


def _pick_non_repeating_subwindow(
    clip: BeatSyncClipInput,
    desired_src_dur: float,
    used_windows: List[Tuple[float, float]],
) -> Tuple[float, float, bool]:
    """Return ``(seg_in, seg_out, is_reused_fallback)`` avoiding already consumed frames."""
    c_in = float(clip.source_in)
    c_out = float(clip.source_out)
    avail = max(0.05, c_out - c_in)
    use_dur = min(avail, max(0.15, desired_src_dur))

    # Candidate peak offsets (multi-peak list + primary peak_offset_sec)
    peak_offs: List[float] = []
    if clip.peak_offsets_sec:
        peak_offs.extend(float(p) for p in clip.peak_offsets_sec if 0.0 <= float(p) <= avail)
    if clip.peak_offset_sec is not None and 0.0 <= float(clip.peak_offset_sec) <= avail:
        peak_offs.append(float(clip.peak_offset_sec))

    if not used_windows:
        if peak_offs and avail > use_dur + 0.05:
            pk = peak_offs[0]
            seg_in = max(c_in, min(c_out - use_dur, c_in + max(0.0, pk - use_dur * 0.35)))
        else:
            seg_in = c_in
        return round(seg_in, 3), round(seg_in + use_dur, 3), False

    free = _subtract_intervals(c_in, c_out, used_windows, min_gap=max(0.18, use_dur * 0.75))
    # First priority: an unconsumed sub-window centered on an unused impact peak
    for pk in peak_offs:
        pk_abs = c_in + pk
        cand_in = max(c_in, min(c_out - use_dur, pk_abs - use_dur * 0.35))
        cand_out = cand_in + use_dur
        if _overlap_duration(cand_in, cand_out, used_windows) <= 0.02:
            return round(cand_in, 3), round(cand_out, 3), False
    # Check if any free gap fits use_dur (or at least 75% of use_dur)
    if free:
        best_gap = max(free, key=lambda g: g[1] - g[0])
        g0, g1 = best_gap
        g_len = g1 - g0
        if g_len >= use_dur - 0.02:
            # Prefer a peak inside this gap if one exists
            gap_peaks = [c_in + pk for pk in peak_offs if g0 <= c_in + pk <= g1]
            if gap_peaks:
                pk_abs = gap_peaks[0]
                seg_in = max(g0, min(g1 - use_dur, pk_abs - use_dur * 0.35))
            else:
                seg_in = g0
            return round(seg_in, 3), round(min(g1, seg_in + use_dur), 3), False
        # Partial unused slice (>= 0.18s) if we want non-repeating frames before wrapping
        if g_len >= max(0.18, use_dur * 0.65):
            return round(g0, 3), round(g1, 3), False

    # All unique intervals on this clip are exhausted -> signal fallback
    # Choose the offset inside [c_in, c_out - use_dur] with minimal overlap
    if avail > use_dur + 0.05:
        steps = max(2, min(8, int(avail / max(0.25, use_dur * 0.5))))
        best_in = c_in
        best_ov = float("inf")
        for s_i in range(steps):
            cand_in = c_in + (avail - use_dur) * (s_i / float(steps - 1))
            ov = _overlap_duration(cand_in, cand_in + use_dur, used_windows)
            if ov < best_ov:
                best_ov = ov
                best_in = cand_in
        return round(best_in, 3), round(best_in + use_dur, 3), True
    return round(c_in, 3), round(c_in + use_dur, 3), True


def match_clips_to_music_sections(
    clips: List[BeatSyncClipInput],
    analysis: MusicTrackAnalysis,
    *,
    music_start_time: Optional[float] = None,
    music_end_time: Optional[float] = None,
    target_duration_sec: float = 24.0,
    style_energy: str = "high",
    beat_sensitivity: float = 0.75,
    cut_density: str = "medium",
    target_speed: float = 1.0,
) -> Tuple[float, float, List[EditingPlanSegment]]:
    """Pair candidate clips to musical slots aligned on beats/drops without repeating frames.

    ZE-28.5:
    - Tracks consumed source intervals per media asset and carves fresh peak-centered
      sub-windows when slot count exceeds clip count (replacing ``pool[slot_idx % len(pool)]``).
    - Solves ``source_out - source_in = slot_dur * speed`` so slow-mo / sped-up clips
      remain locked to exact beat boundaries.
    """
    if not clips:
        raise ValidationError("At least one clip is required for beat synchronization.")

    # Resolve music window from explicit bounds or recommended segment
    if music_start_time is not None and music_end_time is not None:
        m_start = float(music_start_time)
        m_end = min(analysis.duration_seconds or float(music_end_time), float(music_end_time))
    else:
        rec = (
            analysis.recommendations.get(style_energy)
            or analysis.recommendations.get("high")
            or analysis.recommendations.get("medium")
        )
        if rec and music_start_time is None:
            m_start = rec.start_time
            m_end = min(rec.end_time, m_start + target_duration_sec)
        else:
            m_start = float(music_start_time or 0.0)
            m_end = min(analysis.duration_seconds or (m_start + target_duration_sec), m_start + target_duration_sec)

    if m_end <= m_start + 0.5:
        m_start = 0.0
        m_end = max(1.0, min(target_duration_sec, analysis.duration_seconds or target_duration_sec))

    anchors = _pick_beat_anchor_grid(
        analysis,
        m_start,
        m_end,
        cut_density=cut_density,
        beat_sensitivity=beat_sensitivity,
    )

    drop_times = [d.timestamp for d in analysis.drops if m_start <= d.timestamp <= m_end]

    def _slot_energy(s_t: float, e_t: float) -> Tuple[float, bool]:
        has_drop = any(abs(s_t - dt) <= 0.25 or (s_t <= dt <= e_t) for dt in drop_times)
        if not analysis.energy_curve:
            return (0.8 if has_drop else 0.5), has_drop
        b0 = max(0, int(s_t / 0.5))
        b1 = min(len(analysis.energy_curve), max(b0 + 1, int(e_t / 0.5)))
        val = sum(analysis.energy_curve[b0:b1]) / max(1, b1 - b0)
        return val, has_drop

    # Build slots with energy targets and assign best unused clip (then wrap safely only if needed)
    slots: List[Tuple[int, float, float, float, bool]] = []
    for idx in range(len(anchors) - 1):
        s_t, e_t = anchors[idx], anchors[idx + 1]
        slot_dur = round(e_t - s_t, 3)
        if slot_dur < 0.35:
            continue
        en, has_drop = _slot_energy(s_t, e_t)
        slots.append((idx, s_t, e_t, en, has_drop))

    eff_speed = max(0.25, min(4.0, float(target_speed or 1.0)))
    # Prioritize filling drop/high-energy slots with highest motion clips first
    ranked_slots = sorted(slots, key=lambda x: (1 if x[4] else 0, x[3]), reverse=True)
    ranked_clips = sorted(clips, key=lambda c: c.motion_score, reverse=True)
    calm_clips = sorted(clips, key=lambda c: (c.emotional_score - c.motion_score * 0.4), reverse=True)

    # ZE-28.5: Non-repeating sub-window slicer tracking consumed intervals per media_asset_id
    assigned_windows: Dict[int, Tuple[BeatSyncClipInput, float, float, float, bool, int]] = {}
    used_indices: set[int] = set()
    consumed_by_media: Dict[str, List[Tuple[float, float]]] = {}
    reuse_counts: Dict[int, int] = {i: 0 for i in range(len(clips))}
    slot_dur_by_idx = {idx: round(e_t - s_t, 3) for idx, s_t, e_t, _en, _dr in slots}
    id_to_orig_idx = {id(c): i for i, c in enumerate(clips)}

    for slot_idx, _s, _e, en, is_drop in ranked_slots:
        pool = ranked_clips if (is_drop or en >= 0.45 or style_energy in {"high", "explosive"}) else calm_clips
        slot_dur = slot_dur_by_idx[slot_idx]
        desired_src_dur = solve_beat_locked_source_duration(slot_dur, speed=eff_speed)

        chosen_clip: Optional[BeatSyncClipInput] = None
        chosen_in = 0.0
        chosen_out = 0.0
        chosen_reused = False

        # Pass 1: pick a completely unused clip (preferring unused frames even if clips overlap in time)
        for c in pool:
            orig_idx = id_to_orig_idx[id(c)]
            if orig_idx in used_indices:
                continue
            s_in, s_out, _fb = _pick_non_repeating_subwindow(
                c, desired_src_dur, consumed_by_media.get(c.source_media_id, [])
            )
            chosen_clip, chosen_in, chosen_out, chosen_reused = c, s_in, s_out, False
            used_indices.add(orig_idx)
            reuse_counts[orig_idx] += 1
            break

        # Pass 2: carve fresh non-overlapping sub-windows from remaining footage before EVER repeating
        if chosen_clip is None:
            best_fresh: Optional[Tuple[float, int, BeatSyncClipInput, float, float]] = None
            for c in pool:
                orig_idx = id_to_orig_idx[id(c)]
                used_m = consumed_by_media.get(c.source_media_id, [])
                free_gaps = _subtract_intervals(c.source_in, c.source_out, used_m, min_gap=max(0.18, desired_src_dur * 0.65))
                if not free_gaps:
                    continue
                s_in, s_out, is_fb = _pick_non_repeating_subwindow(c, desired_src_dur, used_m)
                if not is_fb:
                    span_ok = s_out - s_in
                    # Prefer full-length fresh windows from higher-ranked / less-reused clips
                    rank_val = (1 if span_ok >= desired_src_dur - 0.05 else 0, -reuse_counts[orig_idx], c.motion_score)
                    if best_fresh is None or rank_val > (best_fresh[0], best_fresh[1], best_fresh[2].motion_score):
                        best_fresh = (rank_val[0], rank_val[1], c, s_in, s_out)
            if best_fresh is not None:
                _, _, chosen_clip, chosen_in, chosen_out = best_fresh
                chosen_reused = False
                reuse_counts[id_to_orig_idx[id(chosen_clip)]] += 1

        # Pass 3: true exhaustion fallback (all unique frames consumed) -> least-used, least-overlapping offset
        if chosen_clip is None:
            fallback_pool = sorted(pool, key=lambda c: (reuse_counts[id_to_orig_idx[id(c)]], -c.motion_score))
            chosen_clip = fallback_pool[0]
            used_m = consumed_by_media.get(chosen_clip.source_media_id, [])
            chosen_in, chosen_out, chosen_reused = _pick_non_repeating_subwindow(chosen_clip, desired_src_dur, used_m)
            reuse_counts[id_to_orig_idx[id(chosen_clip)]] += 1

        clip_speed = eff_speed
        consumed_by_media.setdefault(chosen_clip.source_media_id, []).append((chosen_in, chosen_out))
        assigned_windows[slot_idx] = (
            chosen_clip,
            chosen_in,
            chosen_out,
            clip_speed,
            chosen_reused,
            reuse_counts[id_to_orig_idx[id(chosen_clip)]],
        )

    segments: List[EditingPlanSegment] = []
    beats_list = analysis.beats or []
    for slot_idx, s_t, e_t, en, is_drop in slots:
        clip, seg_in, seg_out, clip_speed, is_reused, slice_num = assigned_windows[slot_idx]
        slot_dur = round(e_t - s_t, 3)
        seg_out = max(round(seg_in + 0.15, 3), round(seg_out, 3))
        base_lbl = clip.label or f"Beat Slot {slot_idx + 1}"
        seg_lbl = base_lbl if slice_num <= 1 else f"{base_lbl} #{slice_num}"

        beat_locked = any(abs(s_t - bt) <= 0.12 for bt in beats_list)
        segments.append(
            EditingPlanSegment(
                source_media_id=clip.source_media_id,
                source_in=round(seg_in, 3),
                source_out=seg_out,
                speed=round(clip_speed, 3),
                label=seg_lbl,
                metadata={
                    "music_offset": round(s_t - m_start, 3),
                    "music_timestamp": round(s_t, 3),
                    "slot_duration_sec": slot_dur,
                    "slot_energy": round(en, 3),
                    "on_drop": is_drop,
                    "beat_locked": beat_locked,
                    "micro_paced": cut_density == "micro",
                    "should_flash": bool(is_drop or (cut_density == "micro" and en >= 0.68)),
                    "reused_fallback": is_reused,
                },
            )
        )

    actual_end = round(m_start + sum(s.timeline_duration for s in segments), 3)
    return round(m_start, 3), actual_end, segments


class BeatSyncPlannerService:
    """High-level coordinator uniting MusicImport + MusicAnalyzer + EditingPlanCompiler."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.importer = MusicImportService(self.settings, self.db_path)
        self.analyzer = MusicAnalyzerService(self.settings, self.db_path)
        self.compiler = EditingPlanCompiler(self.settings, self.db_path)
        self.registry = StyleRegistry()

    def build_beat_synced_plan(
        self,
        req: BeatSyncPlanRequest,
    ) -> Tuple[MusicTrackAnalysis, CreativeEditingPlan, Optional[TimelineRecord]]:
        track = self.importer.get_track(req.music_track_id)
        analysis = self.analyzer.analyze_track(
            track.id,
            window_duration=req.target_duration_sec,
        )

        overrides = dict(req.overrides or {})
        if req.preserve_original_audio is not None:
            overrides["preserve_original_audio"] = req.preserve_original_audio

        style_cfg = self.registry.resolve(
            StyleResolutionRequest(
                primary_style_id=req.primary_style_id,
                modifier_ids=req.modifier_ids,
                overrides=overrides,
            )
        )

        m_start, m_end, segments = match_clips_to_music_sections(
            req.clips,
            analysis,
            music_start_time=req.music_start_time,
            music_end_time=req.music_end_time,
            target_duration_sec=req.target_duration_sec,
            style_energy=style_cfg.energy,
            beat_sensitivity=req.beat_sensitivity,
            cut_density=req.cut_density,
        )

        # Apply selective style transition only on select downbeats/drops, not every cut
        for i, seg in enumerate(segments):
            if i > 0 and style_cfg.transition_type != "none" and (seg.metadata.get("on_drop") or i % 2 == 1):
                seg.transition_in = style_cfg.transition_type
                seg.transition_duration_sec = min(0.15, style_cfg.transition_duration_sec or 0.12)

        plan = CreativeEditingPlan(
            project_id=req.project_id,
            media_asset_id=req.media_asset_id,
            analysis_run_id=self.compiler.find_reusable_analysis_run(req.media_asset_id),
            title=req.title or f"{style_cfg.primary_style_name} ({analysis.bpm:.0f} BPM)",
            style=style_cfg,
            segments=segments,
            music_media_id=track.media_asset_id,
            music_start_time=m_start,
            music_end_time=m_end,
            music_volume=req.music_volume,
            canvas_width=req.canvas_width,
            canvas_height=req.canvas_height,
            fps=req.fps,
            total_duration_seconds=round(sum(s.timeline_duration for s in segments), 3),
        )

        timeline: Optional[TimelineRecord] = None
        if req.compile_timeline:
            plan, timeline = self.compiler.compile_to_timeline(plan, save_plan=True)

        return analysis, plan, timeline
