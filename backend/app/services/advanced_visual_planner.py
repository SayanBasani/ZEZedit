"""Phase 5 Advanced Visual Editing Planners & SFX Utility (ZE-5.1 to ZE-5.4).

Implements reusable planning helpers for:
- Style 6: Velocity Edit (beat-aligned SpeedSegment ramps, no forced interpolation)
- Style 7: Cinematic Mood Edit (15 genuine FFmpeg color-grading presets)
- Style 10: Emotional Montage (14 emotional themes & progression templates)
- Style 16: Transition-Based Edit (optical-flow match-cut pairing + selective xfade)
- Style 11: Typography-Based Edit (optional hook/statement text overlays)
- Style 17: Sound Design Edit (synthesized/user WAV SFX track mixing)
- Style 15: Parallel Cut / Comparison Edit (split-screen, side-by-side, PiP, sequential)
- Style 19: Trailer / Teaser Edit (hook-first spoiler-guarded rising tension + booms)
"""

from __future__ import annotations

import sqlite3
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.timeline import SpeedInterpolation, SpeedSegment
from app.services.editing_plan_compiler import (
    EditingPlanSegment,
    EditingPlanSfxEvent,
    EditingPlanTextOverlay,
)
from app.services.motion_continuity import (
    compute_match_cut_score,
    extract_continuity_signature_from_video,
)
from app.services.music_analyzer import MusicTrackAnalysis
from app.services.style_registry import ResolvedStyleConfig, StyleColorDefaults
from app.services.universal_moment_index import MomentIndexEntry

# ---------------------------------------------------------------------------
# ZE-5.2: 15 Real FFmpeg Color Grading Mood Presets
# ---------------------------------------------------------------------------

CINEMATIC_MOOD_PRESETS: Dict[str, Tuple[StyleColorDefaults, str, float]] = {
    # mood -> (color_defaults, preferred_transition, transition_dur)
    "dark_cinematic": (
        StyleColorDefaults(brightness=-0.06, contrast=1.22, saturation=0.72, gamma=0.92, temperature=-0.16, vignette=0.38, sharpen=0.3),
        "fadeblack",
        0.30,
    ),
    "warm_cinematic": (
        StyleColorDefaults(brightness=0.02, contrast=1.10, saturation=1.14, gamma=1.02, temperature=0.28, tint=0.04, vignette=0.18),
        "dissolve",
        0.35,
    ),
    "cool_cinematic": (
        StyleColorDefaults(brightness=-0.02, contrast=1.12, saturation=0.95, gamma=1.0, temperature=-0.26, vignette=0.22),
        "dissolve",
        0.30,
    ),
    "moody": (
        StyleColorDefaults(brightness=-0.05, contrast=1.16, saturation=0.68, gamma=0.95, temperature=-0.12, vignette=0.32),
        "fade",
        0.35,
    ),
    "dreamy": (
        StyleColorDefaults(brightness=0.05, contrast=0.94, saturation=1.10, gamma=1.08, temperature=0.14, blur=0.8, vignette=0.15),
        "dissolve",
        0.45,
    ),
    "dramatic": (
        StyleColorDefaults(brightness=-0.03, contrast=1.24, saturation=0.88, gamma=0.94, temperature=-0.08, vignette=0.35, sharpen=0.35),
        "fadeblack",
        0.25,
    ),
    "suspenseful": (
        StyleColorDefaults(brightness=-0.07, contrast=1.20, saturation=0.64, gamma=0.90, temperature=-0.22, tint=-0.08, vignette=0.42),
        "fadeblack",
        0.30,
    ),
    "nostalgic": (
        StyleColorDefaults(brightness=0.02, contrast=1.02, saturation=0.82, gamma=1.06, temperature=0.30, tint=0.06, vignette=0.30),
        "dissolve",
        0.45,
    ),
    "romantic": (
        StyleColorDefaults(brightness=0.04, contrast=1.03, saturation=1.15, gamma=1.05, temperature=0.24, tint=0.12, vignette=0.16),
        "dissolve",
        0.45,
    ),
    "epic": (
        StyleColorDefaults(brightness=-0.01, contrast=1.20, saturation=1.16, gamma=0.96, temperature=0.06, vignette=0.24, sharpen=0.45),
        "fade",
        0.20,
    ),
    "minimal": (
        StyleColorDefaults(brightness=0.01, contrast=1.02, saturation=0.85, gamma=1.0, temperature=-0.02, vignette=0.0),
        "none",
        0.0,
    ),
    "vintage": (
        StyleColorDefaults(brightness=0.02, contrast=0.96, saturation=0.62, gamma=1.12, temperature=0.34, tint=0.10, vignette=0.40),
        "dissolve",
        0.35,
    ),
    "futuristic": (
        StyleColorDefaults(brightness=-0.02, contrast=1.22, saturation=1.28, gamma=0.94, temperature=-0.32, tint=0.16, sharpen=0.4),
        "hblur",
        0.20,
    ),
    "documentary": (
        StyleColorDefaults(brightness=0.0, contrast=1.06, saturation=0.96, gamma=1.0, temperature=0.0, sharpen=0.2),
        "fade",
        0.15,
    ),
    "atmospheric": (
        StyleColorDefaults(brightness=-0.03, contrast=1.08, saturation=0.78, gamma=0.98, temperature=-0.16, blur=0.4, vignette=0.28),
        "dissolve",
        0.40,
    ),
}

# 14 Emotional themes for Style 10 (emotional_montage)
EMOTIONAL_THEMES: Dict[str, Tuple[str, ...]] = {
    "sadness": ("sadness", "loneliness", "emotional"),
    "friendship": ("joy", "compassion", "hope", "celebration_triumph"),
    "love": ("romance", "compassion", "joy"),
    "loss": ("sadness", "loneliness", "fear_tension"),
    "hope": ("hope", "determination", "triumph"),
    "revenge": ("anger", "determination", "confrontation_argument"),
    "loneliness": ("loneliness", "sadness", "quiet_contemplation"),
    "sacrifice": ("compassion", "sadness", "determination"),
    "determination": ("determination", "confidence_attitude", "triumph"),
    "triumph": ("triumph", "joy", "celebration_triumph"),
    "memories": ("nostalgia", "joy", "sadness"),
    "nostalgia": ("nostalgia", "hope", "romance"),
    "fear": ("fear_tension", "surprise", "suspense"),
    "suspense": ("fear_tension", "suspense", "surprise"),
}


# ---------------------------------------------------------------------------
# ZE-5.4 Offline SFX Synthesizer & Registry Helper
# ---------------------------------------------------------------------------

def _write_wav_mono(path: Path, samples: np.ndarray, sr: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -0.98, 0.98)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def ensure_builtin_sfx_assets(
    settings: Settings,
    db_path: Path,
    project_id: str,
) -> Dict[str, Tuple[str, Path, float]]:
    """Synthesize clean WAV sound effects in managed storage and register them once."""
    sr = 44100
    layout = StorageLayout.from_root(settings.storage_root)
    sfx_dir = layout.media / "_builtin_sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)

    specs: Dict[str, Tuple[float, np.ndarray]] = {}
    # 1. impact_boom (0.9s): punchy sub-bass drop + snap
    t1 = np.arange(int(0.9 * sr), dtype=np.float32) / float(sr)
    specs["impact_boom"] = (
        0.9,
        0.85 * np.exp(-t1 * 4.8) * np.sin(2.0 * np.pi * (90.0 * np.exp(-t1 * 2.5) + 35.0) * t1),
    )
    # 2. whoosh (0.55s): bandpass noise swell + fade
    rng = np.random.default_rng(42)
    t2 = np.arange(int(0.55 * sr), dtype=np.float32) / float(sr)
    noise = rng.normal(0.0, 1.0, t2.size).astype(np.float32)
    # Simple moving-average lowpass smoothing for warm air whoosh
    win = np.ones(18, dtype=np.float32) / 18.0
    whoosh_body = np.convolve(noise, win, mode="same")
    env2 = np.sin(np.pi * t2 / 0.55) ** 1.6
    specs["whoosh"] = (0.55, 0.75 * env2 * (whoosh_body / max(0.05, float(np.max(np.abs(whoosh_body))))))
    # 3. riser (1.2s): upward pitch & amplitude sweep
    t3 = np.arange(int(1.2 * sr), dtype=np.float32) / float(sr)
    freq3 = 180.0 + 720.0 * (t3 / 1.2) ** 2
    specs["riser"] = (1.2, 0.65 * (t3 / 1.2) ** 1.4 * np.sin(2.0 * np.pi * np.cumsum(freq3) / sr))
    # 4. flash_hit (0.35s): crisp bright transient
    t4 = np.arange(int(0.35 * sr), dtype=np.float32) / float(sr)
    specs["flash_hit"] = (0.35, 0.8 * np.exp(-t4 * 14.0) * np.sin(2.0 * np.pi * 880.0 * t4))

    result: Dict[str, Tuple[str, Path, float]] = {}
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        for key, (dur, arr) in specs.items():
            wav_path = sfx_dir / f"{key}.wav"
            if not wav_path.is_file() or wav_path.stat().st_size == 0:
                _write_wav_mono(wav_path, arr, sr=sr)
            asset_id = f"sfx_{project_id}_{key}"
            existing = conn.execute("SELECT id FROM media_assets WHERE id = ?", (asset_id,)).fetchone()
            if not existing:
                import json
                now = "2026-12-25T18:45:00Z"
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, project_id, original_filename, storage_path, is_external, media_type,
                        file_size_bytes, duration_seconds, audio_codec,
                        availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, 'audio', ?, ?, 'pcm_s16le', 'available', 'extracted', ?, 'none', ?, ?)
                    """,
                    (
                        asset_id,
                        project_id,
                        wav_path.name,
                        str(wav_path),
                        wav_path.stat().st_size,
                        dur,
                        json.dumps({"sample_rate": sr, "channels": 1}),
                        now,
                        now,
                    ),
                )
            result[key] = (asset_id, wav_path, dur)
        conn.commit()
    return result


# ---------------------------------------------------------------------------
# Style 6 (ZE-5.1): Velocity Speed-Ramp Planning
# ---------------------------------------------------------------------------

def apply_velocity_ramps_to_segments(
    segments: List[EditingPlanSegment],
    *,
    music_analysis: Optional[MusicTrackAnalysis] = None,
    slow_mo_intensity: float = 0.7,
    speed_up_intensity: float = 0.7,
) -> List[EditingPlanSegment]:
    """Attach piecewise SpeedSegments (fast entry -> slow-mo peak -> crisp exit) to clips."""
    slow_speed = round(max(0.35, min(0.85, 0.85 - slow_mo_intensity * 0.45)), 2)
    fast_speed = round(max(1.15, min(2.40, 1.15 + speed_up_intensity * 0.85)), 2)
    drop_times = [d.timestamp for d in (music_analysis.drops if music_analysis else [])]

    out: List[EditingPlanSegment] = []
    cursor = 0.0
    for idx, seg in enumerate(segments):
        src_dur = seg.source_duration
        if src_dur < 0.75:
            out.append(seg)
            cursor += seg.timeline_duration
            continue

        on_drop = seg.metadata.get("on_drop", False) or any(
            abs(cursor - dt) <= 0.4 for dt in drop_times
        )
        # 3-phase velocity curve over source offsets: whip-in -> hero slow-mo -> crisp exit
        p1_end = round(src_dur * 0.28, 3)
        p2_end = round(src_dur * 0.76, 3)
        curve = [
            SpeedSegment(
                start_offset=0.0,
                end_offset=p1_end,
                speed=fast_speed,
                interpolation=SpeedInterpolation.LINEAR,
            ),
            SpeedSegment(
                start_offset=p1_end,
                end_offset=p2_end,
                speed=slow_speed if (on_drop or idx % 2 == 0) else min(0.75, slow_speed + 0.15),
                interpolation=SpeedInterpolation.SMOOTH,
            ),
            SpeedSegment(
                start_offset=p2_end,
                end_offset=round(src_dur, 3),
                speed=round(max(1.0, fast_speed * 0.85), 2),
                interpolation=SpeedInterpolation.LINEAR,
            ),
        ]
        cloned = seg.model_copy(update={"speed_segments": curve})
        out.append(cloned)
        cursor += cloned.timeline_duration
    return out


# ---------------------------------------------------------------------------
# Style 16 (ZE-5.3): Match-Cut & Selective Transition Planner
# ---------------------------------------------------------------------------

def plan_match_cut_transitions(
    moments: List[MomentIndexEntry],
    db_path: Path,
    style_cfg: ResolvedStyleConfig,
    *,
    preferred_transition: Optional[str] = None,
    transition_intensity: float = 0.55,
    match_cut_enabled: bool = True,
) -> List[EditingPlanSegment]:
    """Order moments using optional OpenCV continuity pairing & selective transitions."""
    media_paths: Dict[str, Path] = {}
    if match_cut_enabled and moments:
        ids = list({m.media_asset_id for m in moments})
        with sqlite_session(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ph = ",".join("?" for _ in ids)
            for row in conn.execute(
                f"SELECT id, storage_path FROM media_assets WHERE id IN ({ph})",
                ids,
            ).fetchall():
                p = Path(str(row["storage_path"] or ""))
                if p.is_file():
                    media_paths[str(row["id"])] = p

    sigs: Dict[str, Tuple[Any, Any]] = {}
    if media_paths:
        for m in moments:
            vp = media_paths.get(m.media_asset_id)
            if not vp:
                continue
            s_in = extract_continuity_signature_from_video(vp, m.start_time, m.end_time, edge="start")
            s_out = extract_continuity_signature_from_video(vp, m.start_time, m.end_time, edge="end")
            if s_in and s_out:
                sigs[m.id] = (s_in, s_out)

    # Greedy continuity chain when visual signatures exist
    ordered = list(moments)
    pair_scores: Dict[Tuple[str, str], float] = {}
    if len(sigs) >= 2:
        remaining = list(moments)
        chain = [remaining.pop(0)]
        while remaining:
            last = chain[-1]
            if last.id in sigs:
                _, last_out = sigs[last.id]
                best_i = 0
                best_sc = -1.0
                for ri, cand in enumerate(remaining):
                    if cand.id in sigs:
                        sc = compute_match_cut_score(last_out, sigs[cand.id][0]).total_score
                    else:
                        sc = 0.2
                    if sc > best_sc:
                        best_sc = sc
                        best_i = ri
                nxt = remaining.pop(best_i)
                pair_scores[(last.id, nxt.id)] = best_sc
                chain.append(nxt)
            else:
                chain.append(remaining.pop(0))
        ordered = chain

    pack = [preferred_transition] if preferred_transition else ["zoomin", "smoothleft", "dissolve", "fadewhite"]
    # Selective placement: only apply xfade on up to ~50-60% of cuts (or strong match pairs)
    step = 2 if transition_intensity < 0.8 else 1
    segs: List[EditingPlanSegment] = []
    for idx, m in enumerate(ordered):
        prev = ordered[idx - 1] if idx > 0 else None
        mc_score = pair_scores.get((prev.id, m.id), 0.5) if prev else 0.0
        dur = max(0.3, m.end_time - m.start_time)
        allow_tr = (
            idx > 0
            and dur >= 0.7
            and (idx % step == 1 or mc_score >= 0.68)
            and transition_intensity > 0.05
        )
        t_name = pack[idx % len(pack)] if allow_tr else None
        t_dur = min(0.28, dur * 0.25) if allow_tr else 0.0
        segs.append(
            EditingPlanSegment(
                source_media_id=m.media_asset_id,
                source_in=round(m.start_time, 3),
                source_out=round(m.end_time, 3),
                label=m.summary_text[:48] or f"Scene {m.scene_index + 1}",
                transition_in=t_name,
                transition_duration_sec=round(t_dur, 3),
                metadata={"match_cut_score": round(mc_score, 3)},
            )
        )
    return segs


# ---------------------------------------------------------------------------
# Style 15 (ZE-5.4): Parallel Cut / Comparison Layout Planner
# ---------------------------------------------------------------------------

def plan_parallel_comparison_segments(
    pool: List[MomentIndexEntry],
    *,
    layout_mode: str = "split_vertical",  # "split_vertical" | "side_by_side" | "pip" | "sequential"
    canvas_width: int = 1080,
    canvas_height: int = 1920,
    target_duration_sec: float = 12.0,
) -> List[EditingPlanSegment]:
    """Select contrasting/matching comparison pairs and compute split/PiP/sequential boxes."""
    if len(pool) >= 2:
        ranked = sorted(pool, key=lambda m: m.motion_score, reverse=True)
        clip_a = ranked[0]
        # Prefer a clip from a second source or distinct timestamp/emotion
        others = [m for m in ranked[1:] if m.media_asset_id != clip_a.media_asset_id or abs(m.start_time - clip_a.start_time) > 0.8]
        clip_b = others[0] if others else ranked[1]
    else:
        clip_a = pool[0]
        half = max(0.4, clip_a.duration * 0.5)
        clip_b = clip_a.model_copy(
            update={"start_time": round(clip_a.start_time + half, 3), "duration": round(clip_a.duration - half, 3)}
        )

    mode = (layout_mode or "split_vertical").strip().lower()
    if mode == "sequential":
        dur_each = min(target_duration_sec * 0.5, max(0.5, min(clip_a.duration, clip_b.duration)))
        return [
            EditingPlanSegment(
                source_media_id=clip_a.media_asset_id,
                source_in=round(clip_a.start_time, 3),
                source_out=round(clip_a.start_time + dur_each, 3),
                label="Compare A",
            ),
            EditingPlanSegment(
                source_media_id=clip_b.media_asset_id,
                source_in=round(clip_b.start_time, 3),
                source_out=round(clip_b.start_time + dur_each, 3),
                label="Compare B",
                transition_in="wipeleft",
                transition_duration_sec=0.25,
            ),
        ]

    # Synchronized dual-track layout: enforce identical duration on V1 + V1B
    sync_dur = round(min(target_duration_sec, clip_a.duration, clip_b.duration), 3)
    sync_dur = max(0.5, sync_dur)

    cw = (canvas_width // 2) * 2
    ch = (canvas_height // 2) * 2
    if mode == "side_by_side":
        half_w = (cw // 4) * 2
        box_a = f"box:{half_w}:{ch}:0:0"
        box_b = f"box:{half_w}:{ch}:{half_w}:0"
    elif mode == "pip":
        box_a = None  # Main fills full frame
        pip_w = max(64, (int(cw * 0.34) // 2) * 2)
        pip_h = max(64, (int(ch * 0.30) // 2) * 2)
        pad = 24
        box_b = f"box:{pip_w}:{pip_h}:{cw - pip_w - pad}:{pad}"
    else:  # split_vertical (top/bottom)
        half_h = (ch // 4) * 2
        box_a = f"box:{cw}:{half_h}:0:0"
        box_b = f"box:{cw}:{half_h}:0:{half_h}"

    return [
        EditingPlanSegment(
            source_media_id=clip_a.media_asset_id,
            source_in=round(clip_a.start_time, 3),
            source_out=round(clip_a.start_time + sync_dur, 3),
            label="Panel A (Main)",
            track_slot="main",
            timeline_start_override=0.0,
            layout_box=box_a,
        ),
        EditingPlanSegment(
            source_media_id=clip_b.media_asset_id,
            source_in=round(clip_b.start_time, 3),
            source_out=round(clip_b.start_time + sync_dur, 3),
            label="Panel B (Comparison)",
            track_slot="secondary",
            timeline_start_override=0.0,
            layout_box=box_b,
        ),
    ]


# ---------------------------------------------------------------------------
# Style 11 & 17 & 19: Typography Overlays + SFX Events
# ---------------------------------------------------------------------------

def build_typography_overlays(
    segments: List[EditingPlanSegment],
    *,
    hook_text: Optional[str] = None,
    closing_text: Optional[str] = None,
) -> List[EditingPlanTextOverlay]:
    """Generate clean, non-cluttered hook/emphasis typography (never forced subtitles)."""
    overlays: List[EditingPlanTextOverlay] = []
    total_dur = sum(s.timeline_duration for s in segments)
    if total_dur < 0.8:
        return overlays

    hook = (hook_text or (segments[0].label if segments else "")).strip()
    if hook:
        h_dur = round(min(2.6, max(0.8, segments[0].timeline_duration)), 3)
        overlays.append(
            EditingPlanTextOverlay(
                text=hook[:56],
                timeline_start=0.0,
                duration=h_dur,
                font_size=52,
                color="#FFFFFF",
                alignment="center",
            )
        )
    if closing_text and closing_text.strip() and total_dur >= 2.2:
        c_dur = round(min(2.0, max(0.7, segments[-1].timeline_duration)), 3)
        overlays.append(
            EditingPlanTextOverlay(
                text=closing_text.strip()[:56],
                timeline_start=round(max(0.5, total_dur - c_dur), 3),
                duration=c_dur,
                font_size=46,
                color="#FACC15",
                alignment="center",
            )
        )
    return overlays


def build_sfx_events_for_segments(
    segments: List[EditingPlanSegment],
    sfx_assets: Dict[str, Tuple[str, Path, float]],
    *,
    sfx_intensity: float = 0.7,
    include_riser: bool = False,
) -> Tuple[List[EditingPlanSfxEvent], Dict[str, Path]]:
    """Place impact/whoosh/riser sound effects onto key cut points & drops."""
    if not segments or not sfx_assets or sfx_intensity <= 0.05:
        return [], {}

    events: List[EditingPlanSfxEvent] = []
    used_paths: Dict[str, Path] = {}
    vol = round(max(0.2, min(1.2, 0.45 + 0.55 * sfx_intensity)), 2)

    cursor = 0.0
    for idx, seg in enumerate(segments):
        if idx == 0 and include_riser and "riser" in sfx_assets and seg.timeline_duration >= 1.2:
            aid, path, max_d = sfx_assets["riser"]
            d = round(min(max_d, seg.timeline_duration * 0.9), 3)
            events.append(EditingPlanSfxEvent(media_asset_id=aid, timeline_start=0.0, duration=d, label="Riser", volume=vol * 0.85))
            used_paths[aid] = path
        elif idx > 0:
            is_peak = bool(seg.metadata.get("on_drop")) or seg.transition_in in {"fadewhite", "zoomin", "fadeblack"}
            kind = "impact_boom" if is_peak else "whoosh"
            if kind in sfx_assets:
                aid, path, max_d = sfx_assets[kind]
                d = round(min(max_d, max(0.25, seg.timeline_duration * 0.65)), 3)
                t_at = round(max(0.0, cursor - (0.08 if kind == "whoosh" else 0.0)), 3)
                events.append(EditingPlanSfxEvent(media_asset_id=aid, timeline_start=t_at, duration=d, label=kind.replace("_", " ").title(), volume=vol))
                used_paths[aid] = path
        cursor += seg.timeline_duration

    return events, used_paths
