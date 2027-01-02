"""Universal Director Laws & MMR Clip-Selection Engine (ZE-29.7).

Implements classical film-editing principles and short-form retention heuristics
for all 33 ZezEdit editing styles on CPU in sub-millisecond time:
  - Maximal Marginal Relevance (MMR) diversity selection: lambda*Q_i - (1-lambda)*max Sim(i,j)
  - Walter Murch's Rule of Six weights (Emotion 51%, Story 23%, Rhythm 10%, Eye-Trace 7%, 2D 5%, 3D 4%)
    parameterized by style category
  - 30-degree / shot-scale alternation & anti-jump-cut cooldown
  - Match-on-action / motion-continuation tie-breaking
  - Retention arc (3-second high-arousal hook + Hook -> Breathe -> Buildup -> Climax -> Payoff)
  - J-Cut / L-Cut split-audio edge hints for dialogue & storytelling styles
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.universal_moment_index import MomentIndexEntry

# Canonical Walter Murch Rule of Six baseline (sums to 1.00)
DEFAULT_MURCH_WEIGHTS: Dict[str, float] = {
    "emotion": 0.51,
    "story": 0.23,
    "rhythm": 0.10,
    "eye_trace": 0.07,
    "plane_2d": 0.05,
    "space_3d": 0.04,
}

CATEGORY_MURCH_WEIGHTS: Dict[str, Dict[str, float]] = {
    "action": {
        "emotion": 0.24,
        "story": 0.12,
        "rhythm": 0.30,
        "eye_trace": 0.18,
        "plane_2d": 0.10,
        "space_3d": 0.06,
    },
    "music": {
        "emotion": 0.28,
        "story": 0.10,
        "rhythm": 0.34,
        "eye_trace": 0.14,
        "plane_2d": 0.08,
        "space_3d": 0.06,
    },
    "story": {
        "emotion": 0.48,
        "story": 0.30,
        "rhythm": 0.08,
        "eye_trace": 0.06,
        "plane_2d": 0.04,
        "space_3d": 0.04,
    },
    "emotional": {
        "emotion": 0.56,
        "story": 0.20,
        "rhythm": 0.09,
        "eye_trace": 0.06,
        "plane_2d": 0.05,
        "space_3d": 0.04,
    },
    "dialogue": {
        "emotion": 0.34,
        "story": 0.40,
        "rhythm": 0.08,
        "eye_trace": 0.06,
        "plane_2d": 0.07,
        "space_3d": 0.05,
    },
    "scenic": {
        "emotion": 0.42,
        "story": 0.14,
        "rhythm": 0.16,
        "eye_trace": 0.12,
        "plane_2d": 0.08,
        "space_3d": 0.08,
    },
}

_SHOT_SCALE_ORDER = {
    "extreme_wide": 0,
    "wide": 1,
    "establishing": 1,
    "medium_wide": 2,
    "medium": 3,
    "ots": 3,
    "medium_closeup": 4,
    "closeup": 5,
    "extreme_closeup": 6,
}

_DIALOGUE_CATEGORIES = {"dialogue", "story", "educational", "commentary"}


def resolve_style_archetype(style_id: Optional[str], category: Optional[str] = None) -> str:
    """Map any of the 33 canonical style IDs or registry categories to a Murch weight profile."""
    sid = (style_id or "").lower()
    cat = (category or "").lower()
    if any(k in sid for k in ("velocity", "action", "fight", "anime", "amv", "sfx_amv", "aura_sigma", "vs_crossover", "sports", "gaming", "season_round")):
        return "action"
    if any(k in sid for k in ("beat_sync", "music_driven", "transition_based", "sound_design")):
        return "music"
    if any(k in sid for k in ("emotion", "sad", "cinematic", "nostalg")):
        return "emotional"
    if any(k in sid for k in ("twixtor", "travel", "aesthetic")):
        return "scenic"
    if any(k in sid for k in ("transcript", "explainer", "commentary", "presenter", "comedy", "meme")):
        return "dialogue"
    if any(k in sid for k in ("story", "trailer", "character", "two_phase", "highlight")):
        return "story"
    if cat in CATEGORY_MURCH_WEIGHTS:
        return cat
    return "default"


def get_murch_weights(style_id: Optional[str] = None, category: Optional[str] = None) -> Dict[str, float]:
    arch = resolve_style_archetype(style_id, category)
    return dict(CATEGORY_MURCH_WEIGHTS.get(arch, DEFAULT_MURCH_WEIGHTS))


def _dict_cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    if not common:
        return 0.0
    dot = sum(float(a[k]) * float(b[k]) for k in common)
    na = math.sqrt(sum(float(v) * float(v) for v in a.values()))
    nb = math.sqrt(sum(float(v) * float(v) for v in b.values()))
    if na <= 1e-8 or nb <= 1e-8:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _shot_scale_rank(shot: Optional[str]) -> int:
    key = (shot or "medium").strip().lower().replace("-", "_").replace(" ", "_")
    return _SHOT_SCALE_ORDER.get(key, 3)


def compute_moment_murch_score(
    m: MomentIndexEntry,
    weights: Dict[str, float],
    *,
    base_affinity: float = 0.0,
) -> float:
    """Compute a normalized [0, 1] quality score Q_i using Walter Murch's Rule of Six."""
    emo_peak = max([0.1, *[float(v) for v in (m.emotions or {}).values()]])
    story_cue = 0.55 if (m.summary_text and not m.summary_text.lower().startswith("scene ")) else 0.25
    if m.interaction_mode in ("dialogue", "confrontation", "action"):
        story_cue = min(1.0, story_cue + 0.25)
    if base_affinity > 0.0:
        story_cue = min(1.0, max(story_cue, float(base_affinity)))

    eff_motion = float(m.anime_action_score) if m.anime_action_score is not None else float(m.motion_score)
    has_hits = bool(m.flash_timestamps or m.audio_impact_timestamps or m.lighting_burst_timestamps)
    rhythm_cue = min(1.0, eff_motion * 0.75 + (0.25 if has_hits else 0.0))

    # Eye-trace / crispness bonus for concise cuts & active framing
    dur_factor = 1.0 if 1.2 <= m.duration <= 6.5 else (0.75 if m.duration <= 10.0 else 0.55)
    eye_trace_cue = min(1.0, eff_motion * 0.6 + dur_factor * 0.4)
    if m.camera_pan_suspect and not has_hits:
        eye_trace_cue *= 0.45

    plane_2d = 0.85 if _shot_scale_rank(m.camera_shot) in (1, 3, 4, 5, 6) else 0.65
    space_3d = 0.80 if m.character_count > 0 else 0.55

    score = (
        weights.get("emotion", 0.51) * min(1.0, emo_peak)
        + weights.get("story", 0.23) * story_cue
        + weights.get("rhythm", 0.10) * rhythm_cue
        + weights.get("eye_trace", 0.07) * eye_trace_cue
        + weights.get("plane_2d", 0.05) * plane_2d
        + weights.get("space_3d", 0.04) * space_3d
    )
    return round(max(0.0, min(1.0, score)), 4)


def compute_moment_similarity(
    a: MomentIndexEntry,
    b: MomentIndexEntry,
    *,
    video_span_sec: float = 1200.0,
) -> float:
    """Estimate pairwise redundancy Sim(a, b) ∈ [0, 1] across time, scale, character, action & emotion."""
    sim_time = 0.0
    if a.media_asset_id == b.media_asset_id:
        dist = abs(((a.start_time + a.end_time) * 0.5) - ((b.start_time + b.end_time) * 0.5))
        # Very close clips (<18s apart) strongly look like the same scene/setup
        if dist < 18.0:
            sim_time = 1.0 - (dist / 18.0) * 0.35
        else:
            sim_time = max(0.0, 0.35 * (1.0 - min(1.0, dist / max(120.0, video_span_sec * 0.25))))

    ca = set(a.character_ids or [])
    cb = set(b.character_ids or [])
    sim_char = (len(ca & cb) / len(ca | cb)) if (ca and cb) else 0.0

    scale_diff = abs(_shot_scale_rank(a.camera_shot) - _shot_scale_rank(b.camera_shot))
    sim_scale = 1.0 if scale_diff == 0 else (0.45 if scale_diff == 1 else 0.0)

    sim_act = _dict_cosine(a.actions or {}, b.actions or {})
    sim_emo = _dict_cosine(a.emotions or {}, b.emotions or {})

    sim = (
        0.38 * sim_time
        + 0.20 * sim_char
        + 0.14 * sim_scale
        + 0.16 * sim_act
        + 0.12 * sim_emo
    )
    return max(0.0, min(1.0, sim))


def _is_jump_cut_risk(prev: MomentIndexEntry, cand: MomentIndexEntry) -> bool:
    """30-degree / anti-jump-cut check: same asset, near timestamp, identical shot scale."""
    if prev.media_asset_id != cand.media_asset_id:
        return False
    gap = min(
        abs(cand.start_time - prev.end_time),
        abs(prev.start_time - cand.end_time),
    )
    same_scale = _shot_scale_rank(prev.camera_shot) == _shot_scale_rank(cand.camera_shot)
    return same_scale and gap < 8.0


def _energy_key(m: MomentIndexEntry) -> float:
    eff_motion = float(m.anime_action_score) if m.anime_action_score is not None else float(m.motion_score)
    has_hits = 0.15 if (m.flash_timestamps or m.audio_impact_timestamps or m.lighting_burst_timestamps) else 0.0
    emo_max = max([0.0, *[float(v) for v in (m.emotions or {}).values()]])
    return eff_motion * 0.65 + emo_max * 0.20 + has_hits


def order_with_retention_arc(
    moments: Sequence[MomentIndexEntry],
    *,
    enforce_hook_first: bool = True,
    enforce_arc: bool = True,
) -> List[MomentIndexEntry]:
    """Arrange selected clips into Hook (0-3s) -> Breathe -> Buildup -> Climax -> Payoff."""
    items = list(moments)
    if len(items) <= 2:
        return sorted(items, key=_energy_key, reverse=True) if enforce_hook_first else items

    if not enforce_arc:
        if enforce_hook_first:
            ranked = sorted(items, key=_energy_key, reverse=True)
            return [ranked[0]] + sorted(ranked[1:], key=lambda m: (m.media_asset_id, m.start_time))
        return items

    by_energy = sorted(items, key=_energy_key, reverse=True)
    hook = by_energy[0] if enforce_hook_first else None
    rest = by_energy[1:] if hook else by_energy

    if len(rest) < 3:
        return ([hook] if hook else []) + rest

    # Second-highest energy becomes climax near the end; lowest becomes brief breather after hook
    climax = rest[0]
    breathe = rest[-1]
    middle = sorted(rest[1:-1], key=_energy_key)  # ascending buildup toward climax

    # Apply shot-scale alternation gently across middle buildup
    ordered_middle: List[MomentIndexEntry] = []
    remaining = list(middle)
    last_scale = _shot_scale_rank(breathe.camera_shot)
    while remaining:
        pick_idx = 0
        for idx, cand in enumerate(remaining):
            if _shot_scale_rank(cand.camera_shot) != last_scale:
                pick_idx = idx
                break
        chosen = remaining.pop(pick_idx)
        ordered_middle.append(chosen)
        last_scale = _shot_scale_rank(chosen.camera_shot)

    out: List[MomentIndexEntry] = []
    if hook:
        out.append(hook)
    out.append(breathe)
    out.extend(ordered_middle)
    out.append(climax)
    return out


def select_with_mmr_and_director_laws(
    scored_moments: Sequence[Tuple[MomentIndexEntry, float]],
    target_duration_sec: float,
    *,
    style_id: Optional[str] = None,
    category: Optional[str] = None,
    clip_cap_sec: float = 5.5,
    lambda_relevance: float = 0.68,
    enforce_hook_first: bool = True,
    enforce_arc: bool = True,
    preserve_chronological: bool = False,
) -> List[MomentIndexEntry]:
    """Select diverse, high-quality clips using MMR + Walter Murch Rule of Six + 30° rule."""
    if not scored_moments:
        return []

    weights = get_murch_weights(style_id, category)
    lam = max(0.35, min(0.95, float(lambda_relevance)))
    min_end = min(m.start_time for m, _ in scored_moments)
    max_end = max(m.end_time for m, _ in scored_moments)
    span = max(60.0, max_end - min_end)

    # Fuse caller's domain affinity score with Walter Murch's Rule of Six quality score
    raw_candidates: List[Tuple[MomentIndexEntry, float]] = []
    for m, ext_score in scored_moments:
        murch_q = compute_moment_murch_score(m, weights, base_affinity=min(1.0, max(0.0, float(ext_score))))
        fused_q = 0.55 * float(ext_score) + 0.45 * murch_q
        raw_candidates.append((m, fused_q))

    # Normalize Q_i to [0, 1] across the active candidate pool
    q_max = max(q for _, q in raw_candidates) or 1.0
    candidates: List[Tuple[MomentIndexEntry, float]] = [(m, q / q_max) for m, q in raw_candidates]

    selected: List[MomentIndexEntry] = []
    total_dur = 0.0
    eff_cap = max(0.6, float(clip_cap_sec))
    target = max(1.0, float(target_duration_sec))

    while candidates and total_dur < target:
        best_idx = 0
        best_mmr = -1e9
        prev = selected[-1] if selected else None

        for idx, (cand, q_i) in enumerate(candidates):
            # Reject overlapping intervals on same media asset
            overlaps = any(
                cand.media_asset_id == s.media_asset_id
                and min(cand.end_time, s.end_time) - max(cand.start_time, s.start_time) > 0.25
                for s in selected
            )
            if overlaps:
                continue

            max_sim = max(
                (compute_moment_similarity(cand, s, video_span_sec=span) for s in selected),
                default=0.0,
            )
            mmr = lam * q_i - (1.0 - lam) * max_sim

            # 30-degree / anti-jump-cut penalty against immediately preceding clip
            if prev is not None and _is_jump_cut_risk(prev, cand):
                mmr -= 0.18
            # Gentle shot-scale alternation reward
            elif prev is not None and _shot_scale_rank(prev.camera_shot) != _shot_scale_rank(cand.camera_shot):
                mmr += 0.04

            # Soft cooldown: penalize repeating exact same solo character 3 times in a row
            if len(selected) >= 2 and cand.character_ids:
                c0 = set(cand.character_ids)
                if c0 == set(selected[-1].character_ids or []) == set(selected[-2].character_ids or []):
                    mmr -= 0.08

            if mmr > best_mmr:
                best_mmr = mmr
                best_idx = idx

        if best_mmr <= -1e8:
            break

        picked, _ = candidates.pop(best_idx)
        selected.append(picked)
        total_dur += min(max(0.5, picked.duration), eff_cap)

    if preserve_chronological:
        selected.sort(key=lambda m: (m.media_asset_id, m.start_time))
        return selected

    return order_with_retention_arc(
        selected,
        enforce_hook_first=enforce_hook_first,
        enforce_arc=enforce_arc,
    )


def assign_jl_cut_metadata(
    segments: Sequence[Any],
    *,
    style_id: Optional[str] = None,
    category: Optional[str] = None,
    j_cut_sec: float = 0.25,
    l_cut_sec: float = 0.20,
) -> None:
    """Annotate dialogue/story segment metadata with gentle J-Cut / L-Cut split-audio hints."""
    arch = resolve_style_archetype(style_id, category)
    if arch not in _DIALOGUE_CATEGORIES or len(segments) < 2:
        return
    for i, seg in enumerate(segments):
        meta = getattr(seg, "metadata", None)
        if not isinstance(meta, dict):
            continue
        if i > 0 and i % 2 == 1:
            meta["audio_split_edit"] = "j_cut"
            meta["j_cut_lead_sec"] = round(max(0.1, min(0.5, j_cut_sec)), 2)
        elif i < len(segments) - 1:
            meta["audio_split_edit"] = "l_cut"
            meta["l_cut_tail_sec"] = round(max(0.1, min(0.5, l_cut_sec)), 2)
