"""Scene-Type Classification & Per-Shot Effect Suitability Gate (ZE-29.5).

Classifies each video scene/shot deterministically in sub-millisecond CPU time
using existing analysis signals (`camera_shot`, `interaction_mode`, `anime_action_score`,
`camera_pan_suspect`, `flash_timestamps`, `audio_impact_timestamps`,
`lighting_burst_timestamps`, `emotions`, `actions`, and `speech_density`) into six
canonical shot types with explicit effect permissions:

  1. ``combat_sakuga_impact``   -> velocity ramp (0.35-0.75s peak), flash/shake on hit, capped optical flow, ducked audio
  2. ``hero_reaction_closeup``  -> brief slow-mo (0.40-0.60s) or subtle zoom/B&W freeze (no heavy shake/flash)
  3. ``dialogue_static_talking`` -> exclude from action/AMV/velocity edits; 1.0x hard cut in story/commentary
  4. ``establishing_or_pan``    -> 1.0x normal speed / breathing room only (no velocity/flash/shake)
  5. ``scenic_emotional_mood``  -> gentle uniform 0.75-0.85x + dissolve + color grade (no whip-ramp/shake)
  6. ``rapid_montage_micro``    -> (<0.75s slot) hard beat-locked cut (1.0x) only
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, Field

from app.db.connection import sqlite_session
from app.services.universal_moment_index import MomentIndexEntry

logger = logging.getLogger("zezedit.shot_suitability")

ShotType = Literal[
    "combat_sakuga_impact",
    "hero_reaction_closeup",
    "dialogue_static_talking",
    "establishing_or_pan",
    "scenic_emotional_mood",
    "rapid_montage_micro",
]

SlowMoMode = Literal["none", "impact_valley", "brief_reaction", "gentle_uniform"]

_COMBAT_ACTION_KEYS = (
    "physical_action_combat",
    "explosion_impact",
    "transformation_reveal",
    "chase_motion",
    "sports_play",
    "gameplay_event",
    "action",
)
_WIDE_SHOTS = {"extreme_wide", "wide", "establishing"}
_CLOSEUP_SHOTS = {"closeup", "medium_closeup", "extreme_closeup"}
_DIALOGUE_MODES = {"dialogue", "conversation", "monologue"}
_ACTION_MODES = {"action", "fight", "combat", "battle", "chase"}
_SCENIC_EMOTION_KEYS = {
    "sad",
    "melancholy",
    "nostalgia",
    "wonder",
    "awe",
    "peaceful",
    "calm",
    "joy",
    "love",
    "hopeful",
    "emotional",
    "grief",
    "lonely",
    "tension",
}
_SCENIC_SLOW_STYLES = {
    "emotional_montage",
    "cinematic_mood",
    "twixtor_scenic_aesthetic",
    "sad_edit",
    "nostalgic_edit",
    "aesthetic_montage",
}
_VIRAL_MICRO_FLASH_STYLES = {
    "sfx_amv_flash",
    "vs_crossover_blur",
    "two_phase_narrative_drop",
    "season_round_progression",
    "aura_sigma_freeze",
}
_FREEZE_OUTRO_STYLES = {"aura_sigma_freeze", "meme_card_comedy"}


class ShotSuitabilityResult(BaseModel):
    """Per-shot classification and explicit effect suitability contract."""

    shot_type: ShotType
    source_shot_type: ShotType
    reason: str
    speech_density: float = 0.0
    exclude_from_action: bool = False
    allow_velocity_ramp: bool = False
    allow_slow_mo: bool = False
    slow_mo_mode: SlowMoMode = "none"
    recommended_speed: float = 1.0
    slow_valley_min_sec: float = 0.0
    slow_valley_max_sec: float = 0.0
    allow_flash: bool = False
    allow_shake: bool = False
    allow_optical_flow: bool = False
    allow_bw_freeze: bool = False
    allow_dissolve: bool = False
    duck_source_audio_in_ramp: bool = False
    is_raw_fallback: bool = False
    signals: Dict[str, Any] = Field(default_factory=dict)


def load_speech_intervals_for_assets(
    db_path: Path,
    media_asset_ids: Sequence[str],
) -> Dict[str, List[Tuple[float, float]]]:
    """Load transcript speech intervals keyed by media_asset_id (empty if unavailable)."""
    ids = list({str(m).strip() for m in media_asset_ids if m and str(m).strip()})
    if not ids:
        return {}
    out: Dict[str, List[Tuple[float, float]]] = {}
    try:
        ph = ",".join("?" for _ in ids)
        with sqlite_session(db_path) as conn:
            for row in conn.execute(
                f"SELECT media_asset_id, start_time, end_time FROM transcript_segments WHERE media_asset_id IN ({ph})",
                ids,
            ).fetchall():
                st = float(row[1] or 0.0)
                et = float(row[2] or 0.0)
                if et > st:
                    out.setdefault(str(row[0]), []).append((st, et))
    except Exception:
        return {}
    return out


def compute_speech_density(
    start_time: float,
    end_time: float,
    intervals: Sequence[Tuple[float, float]],
) -> float:
    """Fraction [0, 1] of [start_time, end_time] covered by spoken transcript segments."""
    if not intervals:
        return 0.0
    dur = max(0.01, float(end_time) - float(start_time))
    ov = sum(
        max(0.0, min(float(end_time), float(se)) - max(float(start_time), float(ss)))
        for ss, se in intervals
    )
    return round(min(1.0, ov / dur), 3)


def _classify_source_scene(
    moment: MomentIndexEntry,
    speech_density: float,
) -> ShotSuitabilityResult:
    cam = (moment.camera_shot or "").strip().lower()
    mode = (moment.interaction_mode or "").strip().lower()
    motion = float(moment.motion_score or 0.0)
    anime_score = float(moment.anime_action_score) if moment.anime_action_score is not None else -1.0
    has_anime = anime_score >= 0.0
    is_pan = bool(moment.camera_pan_suspect)
    has_flash = bool(moment.flash_timestamps)
    has_burst = bool(moment.lighting_burst_timestamps)
    has_audio_hit = bool(moment.audio_impact_timestamps)
    has_visual_hit = has_flash or has_burst
    combat_act = max([float(moment.actions.get(k, 0.0)) for k in _COMBAT_ACTION_KEYS], default=0.0)
    max_emo = max([float(v) for v in (moment.emotions or {}).values()], default=0.0)
    scenic_emo = max([float((moment.emotions or {}).get(k, 0.0)) for k in _SCENIC_EMOTION_KEYS], default=0.0)
    sp = max(0.0, min(1.0, float(speech_density)))

    sig = {
        "camera_shot": cam or "unknown",
        "interaction_mode": mode or "unknown",
        "motion": round(motion, 3),
        "anime_action_score": round(anime_score, 3) if has_anime else None,
        "camera_pan_suspect": is_pan,
        "has_flash": has_flash,
        "has_burst": has_burst,
        "has_audio_hit": has_audio_hit,
        "combat_act": round(combat_act, 3),
        "max_emo": round(max_emo, 3),
        "speech_density": round(sp, 3),
    }

    # Graceful fallback for bare video_scenes-only records (no narrative metadata & no Phase 25 telemetry)
    is_bare_scene = (
        cam in ("", "unknown")
        and mode in ("", "unknown")
        and not has_anime
        and not is_pan
        and not has_flash
        and not has_burst
        and not has_audio_hit
        and combat_act <= 0.0
        and max_emo <= 0.0
        and sp <= 0.0
    )
    if is_bare_scene:
        if motion >= 0.50:
            return ShotSuitabilityResult(
                shot_type="combat_sakuga_impact",
                source_shot_type="combat_sakuga_impact",
                reason=f"raw_scene_fallback: motion={motion:.2f} >= 0.50",
                speech_density=sp,
                exclude_from_action=False,
                allow_velocity_ramp=True,
                allow_slow_mo=True,
                slow_mo_mode="impact_valley",
                recommended_speed=1.0,
                slow_valley_min_sec=0.35,
                slow_valley_max_sec=0.75,
                allow_flash=True,
                allow_shake=True,
                allow_optical_flow=True,
                allow_bw_freeze=True,
                allow_dissolve=False,
                duck_source_audio_in_ramp=True,
                is_raw_fallback=True,
                signals=sig,
            )
        return ShotSuitabilityResult(
            shot_type="scenic_emotional_mood",
            source_shot_type="scenic_emotional_mood",
            reason=f"raw_scene_fallback: motion={motion:.2f} < 0.50",
            speech_density=sp,
            exclude_from_action=False,
            allow_velocity_ramp=False,
            allow_slow_mo=True,
            slow_mo_mode="gentle_uniform",
            recommended_speed=0.80,
            allow_flash=False,
            allow_shake=False,
            allow_optical_flow=False,
            allow_bw_freeze=False,
            allow_dissolve=True,
            duck_source_audio_in_ramp=False,
            is_raw_fallback=True,
            signals=sig,
        )

    # Guard against pan-without-visual-hit or OP/ED credits/fade transitions masquerading as combat
    op_ed_act = max(
        float(moment.actions.get("op_ed_credits", 0.0)),
        float(moment.actions.get("fade_transition", 0.0)),
        float(moment.actions.get("camera_pan", 0.0)),
    )
    reaction_act = float(moment.actions.get("reaction_gesture", 0.0))
    pan_blocks_combat = (is_pan and not has_visual_hit) or op_ed_act >= 0.40
    # Guard against talking scenes with expressive gestures or incidental flashes masquerading as combat
    speech_blocks_combat = sp >= 0.55 and not (
        (has_anime and anime_score >= 0.78)
        or (has_flash and has_audio_hit and anime_score >= 0.72)
    )

    # 1. combat_sakuga_impact: selective peak action/sakuga/impact choreography (calibrated on real Mashle quantiles)
    if has_anime:
        is_combat_signal = (
            anime_score >= 0.72
            or (anime_score >= 0.60 and (has_flash or has_burst or has_audio_hit))
            or (has_flash and has_audio_hit and anime_score >= 0.52)
        )
    else:
        is_combat_signal = (
            has_flash
            or (has_burst and motion >= 0.45)
            or (combat_act >= 0.55 and sp < 0.55)
            or (mode in _ACTION_MODES and motion >= 0.45 and sp < 0.50)
        )
    is_combat = (not pan_blocks_combat) and (not speech_blocks_combat) and is_combat_signal
    if is_combat:
        reasons = []
        if has_flash:
            reasons.append("flash_hit")
        if has_burst and (not has_anime or anime_score >= 0.55):
            reasons.append("lighting_burst")
        if has_audio_hit:
            reasons.append("audio_hit")
        if has_anime and anime_score >= 0.52:
            reasons.append(f"anime={anime_score:.2f}")
        if not has_anime and combat_act >= 0.55:
            reasons.append(f"combat_act={combat_act:.2f}")
        if mode in _ACTION_MODES:
            reasons.append(f"mode={mode}")
        if not reasons:
            reasons.append(f"motion={motion:.2f}")
        return ShotSuitabilityResult(
            shot_type="combat_sakuga_impact",
            source_shot_type="combat_sakuga_impact",
            reason=f"combat_sakuga_impact ({', '.join(reasons)}, sp={sp:.2f})",
            speech_density=sp,
            exclude_from_action=False,
            allow_velocity_ramp=True,
            allow_slow_mo=True,
            slow_mo_mode="impact_valley",
            recommended_speed=1.0,
            slow_valley_min_sec=0.35,
            slow_valley_max_sec=0.75,
            allow_flash=True,
            allow_shake=True,
            allow_optical_flow=True,
            allow_bw_freeze=True,
            allow_dissolve=False,
            duck_source_audio_in_ramp=True,
            signals=sig,
        )

    # 2. establishing_or_pan: pan suspect, OP/ED credits, or fade transitions without real combat
    if pan_blocks_combat:
        why = f"op_ed/fade/pan_act={op_ed_act:.2f}" if op_ed_act >= 0.40 else f"camera_pan_suspect without visual hit"
        return ShotSuitabilityResult(
            shot_type="establishing_or_pan",
            source_shot_type="establishing_or_pan",
            reason=f"{why} (motion={motion:.2f}, anime={anime_score:.2f})",
            speech_density=sp,
            exclude_from_action=True,
            allow_velocity_ramp=False,
            allow_slow_mo=False,
            slow_mo_mode="none",
            recommended_speed=1.0,
            allow_flash=False,
            allow_shake=False,
            allow_optical_flow=False,
            allow_bw_freeze=False,
            allow_dissolve=True,
            duck_source_audio_in_ramp=False,
            signals=sig,
        )

    # 3. dialogue_static_talking: speech-heavy or dialogue-mode scene without peak combat hit
    if sp >= 0.50 or (mode in _DIALOGUE_MODES and not (has_flash and anime_score >= 0.72)):
        return ShotSuitabilityResult(
            shot_type="dialogue_static_talking",
            source_shot_type="dialogue_static_talking",
            reason=f"dialogue_static_talking (mode={mode or 'unknown'}, sp={sp:.2f}, flash={has_flash}, anime={anime_score:.2f})",
            speech_density=sp,
            exclude_from_action=True,
            allow_velocity_ramp=False,
            allow_slow_mo=False,
            slow_mo_mode="none",
            recommended_speed=1.0,
            allow_flash=False,
            allow_shake=False,
            allow_optical_flow=False,
            allow_bw_freeze=False,
            allow_dissolve=False,
            duck_source_audio_in_ramp=False,
            signals=sig,
        )

    # 4. wide/establishing calm shot OR calm low-energy scenery shot (when camera_shot defaults to 'medium')
    is_calm_establishing = (
        (cam in _WIDE_SHOTS and (anime_score < 0.45) and combat_act < 0.45 and scenic_emo < 0.55 and not has_flash)
        or (
            mode == "scenery"
            and (has_anime and anime_score < 0.42)
            and motion < 0.45
            and scenic_emo < 0.45
            and not has_flash
        )
    )
    if is_calm_establishing:
        return ShotSuitabilityResult(
            shot_type="establishing_or_pan",
            source_shot_type="establishing_or_pan",
            reason=f"establishing calm shot (cam={cam}, mode={mode}, anime={anime_score:.2f}, emo={scenic_emo:.2f})",
            speech_density=sp,
            exclude_from_action=True,
            allow_velocity_ramp=False,
            allow_slow_mo=False,
            slow_mo_mode="none",
            recommended_speed=1.0,
            allow_flash=False,
            allow_shake=False,
            allow_optical_flow=False,
            allow_bw_freeze=False,
            allow_dissolve=True,
            duck_source_audio_in_ramp=False,
            signals=sig,
        )

    # 5. hero_reaction_closeup: closeup OR explicit reaction_gesture OR expressive solo/duo non-dialogue character beat
    if (
        (cam in _CLOSEUP_SHOTS and (max_emo >= 0.40 or has_visual_hit or anime_score >= 0.30 or moment.character_count in (1, 2)))
        or reaction_act >= 0.35
        or (mode in ("solo", "duo") and (max_emo >= 0.35 or (has_visual_hit and sp < 0.35)))
    ):
        return ShotSuitabilityResult(
            shot_type="hero_reaction_closeup",
            source_shot_type="hero_reaction_closeup",
            reason=f"hero_reaction_closeup (cam={cam}, emo={max_emo:.2f}, chars={moment.character_count}, sp={sp:.2f})",
            speech_density=sp,
            exclude_from_action=False,
            allow_velocity_ramp=False,
            allow_slow_mo=True,
            slow_mo_mode="brief_reaction",
            recommended_speed=0.80,
            slow_valley_min_sec=0.40,
            slow_valley_max_sec=0.60,
            allow_flash=False,
            allow_shake=False,
            allow_optical_flow=True,
            allow_bw_freeze=True,
            allow_dissolve=True,
            duck_source_audio_in_ramp=False,
            signals=sig,
        )

    # 6. scenic_emotional_mood: atmospheric/scenic/emotional moments
    if max_emo >= 0.42 or mode == "scenery" or cam in _WIDE_SHOTS or cam in ("medium_wide", "medium"):
        return ShotSuitabilityResult(
            shot_type="scenic_emotional_mood",
            source_shot_type="scenic_emotional_mood",
            reason=f"scenic_emotional_mood (cam={cam or 'unknown'}, mode={mode or 'unknown'}, emo={max_emo:.2f}, sp={sp:.2f})",
            speech_density=sp,
            exclude_from_action=False,
            allow_velocity_ramp=False,
            allow_slow_mo=True,
            slow_mo_mode="gentle_uniform",
            recommended_speed=0.80,
            allow_flash=False,
            allow_shake=False,
            allow_optical_flow=False,
            allow_bw_freeze=False,
            allow_dissolve=True,
            duck_source_audio_in_ramp=False,
            signals=sig,
        )

    # Conservative fallback: 1.0x clean cut without flashy FX
    return ShotSuitabilityResult(
        shot_type="establishing_or_pan",
        source_shot_type="establishing_or_pan",
        reason=f"conservative_fallback (cam={cam or 'unknown'}, mode={mode or 'unknown'}, sp={sp:.2f})",
        speech_density=sp,
        exclude_from_action=True,
        allow_velocity_ramp=False,
        allow_slow_mo=False,
        slow_mo_mode="none",
        recommended_speed=1.0,
        allow_flash=False,
        allow_shake=False,
        allow_optical_flow=False,
        allow_bw_freeze=False,
        allow_dissolve=True,
        duck_source_audio_in_ramp=False,
        signals=sig,
    )


def classify_shot_and_effect_suitability(
    moment: MomentIndexEntry,
    speech_density: float = 0.0,
    *,
    slot_duration_sec: Optional[float] = None,
) -> ShotSuitabilityResult:
    """Classify a scene moment (and optional sliced slot duration) into its effect suitability policy."""
    base = _classify_source_scene(moment, speech_density)
    eff_dur = float(slot_duration_sec) if slot_duration_sec is not None else float(moment.duration or 0.0)
    if 0.0 < eff_dur < 0.75:
        return base.model_copy(
            update={
                "shot_type": "rapid_montage_micro",
                "reason": f"rapid_montage_micro (slot={eff_dur:.2f}s < 0.75s; source={base.source_shot_type})",
                "allow_velocity_ramp": False,
                "allow_slow_mo": False,
                "slow_mo_mode": "none",
                "recommended_speed": 1.0,
                "slow_valley_min_sec": 0.0,
                "slow_valley_max_sec": 0.0,
                "allow_flash": False,
                "allow_shake": False,
                "allow_optical_flow": False,
                "allow_bw_freeze": False,
                "allow_dissolve": False,
                "duck_source_audio_in_ramp": False,
            }
        )
    return base


def _match_moment_for_segment(
    seg: Any,
    moments_by_media: Dict[str, List[MomentIndexEntry]],
    moments_by_media_scene: Dict[Tuple[str, int], MomentIndexEntry],
) -> Optional[MomentIndexEntry]:
    mid = str(getattr(seg, "source_media_id", "") or "")
    meta = getattr(seg, "metadata", None) or {}
    sc_idx = meta.get("scene_index")
    if sc_idx is not None and (mid, int(sc_idx)) in moments_by_media_scene:
        return moments_by_media_scene[(mid, int(sc_idx))]
    cands = moments_by_media.get(mid) or []
    if not cands:
        return None
    s_in = float(getattr(seg, "source_in", 0.0))
    s_out = float(getattr(seg, "source_out", s_in))
    best_m: Optional[MomentIndexEntry] = None
    best_ov = 0.0
    for m in cands:
        ov = max(0.0, min(s_out, float(m.end_time)) - max(s_in, float(m.start_time)))
        if ov > best_ov:
            best_ov = ov
            best_m = m
    return best_m


def annotate_segments_with_suitability(
    segments: Sequence[Any],
    pool: Sequence[MomentIndexEntry],
    speech_by_asset: Optional[Dict[str, List[Tuple[float, float]]]] = None,
    *,
    respect_slot_micro: bool = True,
) -> Dict[str, int]:
    """Attach ``shot_type`` and ``shot_suitability`` metadata onto every main-track segment."""
    if not segments or not pool:
        return {}
    speech_map = speech_by_asset or {}
    by_media: Dict[str, List[MomentIndexEntry]] = {}
    by_key: Dict[Tuple[str, int], MomentIndexEntry] = {}
    for m in pool:
        by_media.setdefault(m.media_asset_id, []).append(m)
        by_key[(m.media_asset_id, int(m.scene_index))] = m

    counts: Dict[str, int] = {}
    for seg in segments:
        if getattr(seg, "track_slot", "main") == "secondary":
            continue
        m = _match_moment_for_segment(seg, by_media, by_key)
        if m is None:
            continue
        sp = compute_speech_density(m.start_time, m.end_time, speech_map.get(m.media_asset_id) or [])
        meta = dict(getattr(seg, "metadata", None) or {})
        slot_dur = None
        if respect_slot_micro:
            slot_dur = float(meta.get("slot_duration_sec") or getattr(seg, "timeline_duration", m.duration))
        res = classify_shot_and_effect_suitability(m, sp, slot_duration_sec=slot_dur)
        meta["shot_type"] = res.shot_type
        meta["shot_suitability"] = res.model_dump()
        seg.metadata = meta
        counts[res.shot_type] = counts.get(res.shot_type, 0) + 1
    return counts


def enforce_effect_suitability_gate(
    segments: Sequence[Any],
    *,
    style_id: Optional[str] = None,
    allow_viral_micro_flash: Optional[bool] = None,
    preserve_ending_freeze: Optional[bool] = None,
) -> List[str]:
    """Enforce per-shot effect suitability rules across already-planned segments and return logs."""
    sid = (style_id or "").strip().lower()
    if allow_viral_micro_flash is None:
        allow_viral_micro_flash = sid in _VIRAL_MICRO_FLASH_STYLES
    if preserve_ending_freeze is None:
        preserve_ending_freeze = sid in _FREEZE_OUTRO_STYLES
    apply_gentle_scenic_speed = sid in _SCENIC_SLOW_STYLES

    gate_logs: List[str] = []
    main_segs = [s for s in segments if getattr(s, "track_slot", "main") != "secondary"]
    last_main_idx = len(main_segs) - 1

    for idx, seg in enumerate(main_segs):
        meta = dict(getattr(seg, "metadata", None) or {})
        suit_dict = meta.get("shot_suitability")
        if not isinstance(suit_dict, dict):
            continue
        shot_type = str(suit_dict.get("shot_type") or "")
        src_type = str(suit_dict.get("source_shot_type") or shot_type)
        is_last = idx == last_main_idx
        fx = dict(getattr(seg, "effects_override", None) or {})
        actions: List[str] = []

        if shot_type == "dialogue_static_talking":
            for k in ("impact_flash_duration_sec", "impact_flash_mode", "shake_intensity", "shake_duration_sec", "rgb_split_px", "smooth_slowmo"):
                if k in fx:
                    fx.pop(k, None)
                    actions.append(f"strip_{k}")
            if not (preserve_ending_freeze and is_last):
                for k in ("bw_freeze_hold_sec", "bw_freeze_at_sec"):
                    if k in fx:
                        fx.pop(k, None)
                        actions.append(f"strip_{k}")
            if getattr(seg, "speed_segments", None):
                seg.speed_segments = []
                actions.append("clear_velocity_ramps")
            if abs(float(getattr(seg, "speed", 1.0) or 1.0) - 1.0) > 0.01:
                seg.speed = 1.0
                actions.append("reset_speed_1.0x")
            if getattr(seg, "transition_in", None):
                seg.transition_in = None
                seg.transition_duration_sec = 0.0
                actions.append("hard_cut")

        elif shot_type == "establishing_or_pan":
            for k in ("impact_flash_duration_sec", "impact_flash_mode", "shake_intensity", "shake_duration_sec", "rgb_split_px", "smooth_slowmo"):
                if k in fx:
                    fx.pop(k, None)
                    actions.append(f"strip_{k}")
            if not (preserve_ending_freeze and is_last):
                for k in ("bw_freeze_hold_sec", "bw_freeze_at_sec"):
                    if k in fx:
                        fx.pop(k, None)
                        actions.append(f"strip_{k}")
            if getattr(seg, "speed_segments", None):
                seg.speed_segments = []
                actions.append("clear_velocity_ramps")
            if abs(float(getattr(seg, "speed", 1.0) or 1.0) - 1.0) > 0.01:
                seg.speed = 1.0
                actions.append("reset_speed_1.0x")

        elif shot_type == "hero_reaction_closeup":
            for k in ("impact_flash_duration_sec", "impact_flash_mode", "shake_intensity", "shake_duration_sec", "rgb_split_px"):
                if k in fx:
                    fx.pop(k, None)
                    actions.append(f"strip_{k}")

        elif shot_type == "scenic_emotional_mood":
            for k in ("impact_flash_duration_sec", "impact_flash_mode", "shake_intensity", "shake_duration_sec", "rgb_split_px"):
                if k in fx:
                    fx.pop(k, None)
                    actions.append(f"strip_{k}")
            if not (preserve_ending_freeze and is_last):
                for k in ("bw_freeze_hold_sec", "bw_freeze_at_sec"):
                    if k in fx:
                        fx.pop(k, None)
                        actions.append(f"strip_{k}")
            if getattr(seg, "speed_segments", None):
                seg.speed_segments = []
                actions.append("clear_whip_ramp")
            if apply_gentle_scenic_speed and not meta.get("beat_locked"):
                cur_spd = float(getattr(seg, "speed", 1.0) or 1.0)
                if cur_spd > 0.88 or cur_spd < 0.70:
                    seg.speed = 0.80
                    actions.append("gentle_slow_0.80x")

        elif shot_type == "rapid_montage_micro":
            # Hard beat-locked cut (1.0x) only — no velocity ramps or slow-mo
            if getattr(seg, "speed_segments", None):
                seg.speed_segments = []
                actions.append("clear_velocity_ramps")
            # Preserve intentional Twixtor micro slow-mo ONLY on eligible non-dialogue/non-pan shots
            allow_speed_keep = sid == "twixtor_scenic_aesthetic" and src_type not in ("dialogue_static_talking", "establishing_or_pan")
            if "smooth_slowmo" in fx and not allow_speed_keep:
                fx.pop("smooth_slowmo", None)
                actions.append("strip_smooth_slowmo")
            if not allow_speed_keep and abs(float(getattr(seg, "speed", 1.0) or 1.0) - 1.0) > 0.01:
                seg.speed = 1.0
                actions.append("reset_speed_1.0x")
            allow_hit_fx = allow_viral_micro_flash and src_type == "combat_sakuga_impact"
            if not allow_hit_fx:
                for k in ("impact_flash_duration_sec", "impact_flash_mode", "shake_intensity", "shake_duration_sec", "rgb_split_px"):
                    if k in fx:
                        fx.pop(k, None)
                        actions.append(f"strip_{k}")
            if not (preserve_ending_freeze and is_last):
                for k in ("bw_freeze_hold_sec", "bw_freeze_at_sec"):
                    if k in fx:
                        fx.pop(k, None)
                        actions.append(f"strip_{k}")

        # combat_sakuga_impact keeps velocity ramp, hit flash/shake, capped optical flow, and ducked audio

        if actions:
            seg.effects_override = fx if fx else None
            meta["suitability_gate_actions"] = actions
            seg.metadata = meta
            msg = f"seg[{idx}] {shot_type} (src={src_type}): {', '.join(actions)}"
            gate_logs.append(msg)

    if gate_logs:
        logger.info("[ZE-29.5] Suitability gate adjusted %d/%d segment(s) for style='%s': %s", len(gate_logs), len(main_segs), sid or "unknown", " | ".join(gate_logs[:8]))
    return gate_logs
