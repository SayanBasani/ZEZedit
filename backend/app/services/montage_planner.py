"""Senior-Videographer Editorial Montage Planner & Transition Sequencer (Task 4.5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.narrative_graph import NarrativeBeatNode


@dataclass
class EditorialSegmentPlan:
    """Single planned editorial cut with pacing role, refined boundaries, and transition metadata."""

    order: int
    role: str  # hook, buildup, reaction, climax
    node: NarrativeBeatNode
    beat: Any
    start_time: float
    end_time: float
    duration: float
    transition_type: str = "hard_cut"  # hard_cut, audio_bridge, dissolve
    transition_duration: float = 0.025
    boundary_reason: str = "natural_cut"
    shot_scale: str = "medium"
    character_ids: List[str] = field(default_factory=list)


def refine_segment_speech_boundaries(
    start_time: float,
    end_time: float,
    words: Sequence[Dict[str, Any]],
    *,
    min_bound: float = 0.0,
    max_bound: Optional[float] = None,
) -> Tuple[float, float, str]:
    """Snap a montage cut slightly onto clean consonant lead-in and sentence/phrase tail boundaries."""
    s0 = max(min_bound, float(start_time))
    e0 = float(end_time)
    if max_bound is not None:
        e0 = min(float(max_bound), e0)
    if not words:
        return round(s0, 3), round(max(s0 + 0.5, e0), 3), "scene_boundary"

    reason = "speech_turn"
    near_start = [w for w in words if "start" in w and abs(float(w["start"]) - s0) <= 0.8]
    if near_start:
        first_w = min(near_start, key=lambda w: abs(float(w["start"]) - s0))
        candidate_s = max(min_bound, float(first_w["start"]) - 0.12)
        if candidate_s < e0 - 1.0:
            s0 = candidate_s
            reason = "word_lead_in"

    near_end = [w for w in words if "end" in w and abs(float(w["end"]) - e0) <= 1.0]
    if near_end:
        punct = [w for w in near_end if str(w.get("word", "")).strip().endswith((".", "!", "?"))]
        target_w = min(punct, key=lambda w: abs(float(w["end"]) - e0)) if punct else max(near_end, key=lambda w: float(w["end"]))
        candidate_e = float(target_w["end"]) + 0.25
        if max_bound is not None:
            candidate_e = min(float(max_bound), candidate_e)
        if candidate_e > s0 + 1.2:
            e0 = candidate_e
            reason = "sentence_closure" if punct else "word_tail"

    return round(s0, 3), round(max(s0 + 0.5, e0), 3), reason


def compute_shot_variety_score(scales: Sequence[str]) -> float:
    """Evaluate visual shot-scale variety across ordered montage cuts (0.0-1.0)."""
    if len(scales) <= 1:
        return 1.0
    unique_ratio = len(set(scales)) / float(min(3, len(scales)))
    transitions = sum(1 for i in range(1, len(scales)) if scales[i] != scales[i - 1])
    change_ratio = transitions / float(len(scales) - 1)
    return round(min(1.0, unique_ratio * 0.45 + change_ratio * 0.55), 4)


def _assign_transition(
    prev_node: NarrativeBeatNode,
    next_node: NarrativeBeatNode,
    *,
    artistic_style: str,
    prev_duration: float,
    next_duration: float,
) -> Tuple[str, float]:
    """Choose senior-editor transition type and safe transition duration between two cuts."""
    safe_cap = min(prev_duration, next_duration) * 0.18
    if artistic_style == "emotional_sad" or prev_node.signals.primary_emotion in ("sadness", "compassion"):
        dur = round(min(0.28, max(0.08, safe_cap)), 3)
        return "dissolve", dur

    shared_chars = bool(prev_node.character_ids.intersection(next_node.character_ids))
    shared_spk = bool(prev_node.speaker_labels.intersection(next_node.speaker_labels))
    if shared_chars or shared_spk:
        # Smooth conversational audio bridge blend (concat + gentle micro fades, exact sync)
        return "audio_bridge", round(min(0.045, max(0.02, safe_cap)), 3)

    if artistic_style in ("attitude_edit", "viral_punchy") or prev_node.signals.primary_genre == "action":
        return "hard_cut", round(min(0.025, max(0.015, safe_cap)), 3)

    return "hard_cut", round(min(0.03, max(0.02, safe_cap)), 3)


def _order_buildup_for_shot_rhythm(
    buildup_pairs: List[Tuple[Any, NarrativeBeatNode]],
    hook_scale: str,
) -> List[Tuple[Any, NarrativeBeatNode]]:
    """Preserve chronological causal progression while breaking identical consecutive shot scales where possible."""
    ordered = sorted(buildup_pairs, key=lambda pair: pair[0].start_time)
    if len(ordered) <= 1:
        return ordered

    # Only locally swap two adjacent buildup beats if it eliminates a duplicate scale AND keeps same setup polarity
    result = list(ordered)
    prev_scale = hook_scale
    idx = 0
    while idx < len(result) - 1:
        cur_beat, cur_node = result[idx]
        nxt_beat, nxt_node = result[idx + 1]
        if (
            cur_node.camera_shot == prev_scale
            and nxt_node.camera_shot != prev_scale
            and not (cur_node.has_setup_cue and nxt_node.has_payoff_cue)
        ):
            result[idx], result[idx + 1] = result[idx + 1], result[idx]
        prev_scale = result[idx][1].camera_shot
        idx += 1
    return result


def plan_senior_editorial_montage(
    chosen_beats: Sequence[Any],
    node_by_id: Dict[str, NarrativeBeatNode],
    *,
    words: Sequence[Dict[str, Any]] = (),
    artistic_style: str = "natural",
    media_duration: Optional[float] = None,
    chronological: bool = False,
) -> Tuple[List[EditorialSegmentPlan], float]:
    """Sequence coherent beats (strictly chronological chapter flow when chronological=True) + Transitions."""
    if len(chosen_beats) < 2:
        return [], 0.0

    full_sequence: List[Tuple[str, Any, NarrativeBeatNode]] = []
    if chronological:
        ordered_beats = sorted(chosen_beats, key=lambda b: (float(b.start_time), float(b.end_time)))
        for idx, b_item in enumerate(ordered_beats):
            n_item = node_by_id.get(b_item.id) or NarrativeBeatNode(
                node_id=b_item.id,
                scene_index=idx,
                start_time=b_item.start_time,
                end_time=b_item.end_time,
                duration=b_item.duration,
            )
            if idx == 0:
                role = "hook"
            elif idx == len(ordered_beats) - 1:
                role = "climax"
            elif n_item.narrative_role_hint == "reaction":
                role = "reaction"
            else:
                role = "buildup"
            full_sequence.append((role, b_item, n_item))
    else:
        # 1. Pick strongest visual/attention Hook
        hook_beat = max(
            chosen_beats,
            key=lambda b: (
                b.score_breakdown.hook_strength * 0.55
                + b.score_breakdown.visual_interest * 0.25
                + (12.0 if (b.id in node_by_id and node_by_id[b.id].has_setup_cue) else 0.0)
                + b.score_breakdown.total_score * 0.15
            ),
        )
        remaining = [b for b in chosen_beats if b.id != hook_beat.id]

        # 2. Pick strongest emotional/action Climax / Payoff
        climax_beat = max(
            remaining,
            key=lambda b: (
                b.score_breakdown.emotional_intensity * 0.42
                + b.score_breakdown.action_motion * 0.33
                + (10.0 if (b.id in node_by_id and node_by_id[b.id].has_payoff_cue) else 0.0)
                + b.score_breakdown.total_score * 0.20
            ),
        )

        hook_node = node_by_id.get(hook_beat.id) or NarrativeBeatNode(
            node_id=hook_beat.id, scene_index=0, start_time=hook_beat.start_time, end_time=hook_beat.end_time, duration=hook_beat.duration
        )
        buildup_pairs = [
            (b, node_by_id.get(b.id) or NarrativeBeatNode(node_id=b.id, scene_index=i + 1, start_time=b.start_time, end_time=b.end_time, duration=b.duration))
            for i, b in enumerate(remaining)
            if b.id != climax_beat.id
        ]
        ordered_buildup = _order_buildup_for_shot_rhythm(buildup_pairs, hook_node.camera_shot)

        climax_node = node_by_id.get(climax_beat.id) or NarrativeBeatNode(
            node_id=climax_beat.id, scene_index=len(chosen_beats) - 1, start_time=climax_beat.start_time, end_time=climax_beat.end_time, duration=climax_beat.duration
        )

        full_sequence.append(("hook", hook_beat, hook_node))
        for b_item, n_item in ordered_buildup:
            role = "reaction" if n_item.narrative_role_hint == "reaction" else "buildup"
            full_sequence.append((role, b_item, n_item))
        full_sequence.append(("climax", climax_beat, climax_node))

    plans: List[EditorialSegmentPlan] = []
    for idx, (role, beat, node) in enumerate(full_sequence):
        s_ref, e_ref, b_reason = refine_segment_speech_boundaries(
            beat.start_time,
            beat.end_time,
            words,
            max_bound=media_duration,
        )
        # Keep non-overlapping invariant if two close segments expanded near each other
        for prev_plan in plans:
            if prev_plan.start_time < e_ref and s_ref < prev_plan.end_time:
                s_ref = round(beat.start_time, 3)
                e_ref = round(beat.end_time, 3)
                b_reason = "conflict_preserved"
                break

        # Dead-pause / overlap / micro-gap bridge: ensure chronological cuts NEVER overlap and micro-gaps bridge cleanly
        remaining_after = len(full_sequence) - (idx + 1)
        if chronological and plans and (s_ref - plans[-1].end_time) <= 1.2:
            if (plans[-1].duration + max(0.0, e_ref - plans[-1].end_time)) <= 22.0 and (len(plans) + remaining_after) >= 2:
                prev_plan = plans[-1]
                prev_plan.end_time = max(prev_plan.end_time, e_ref)
                prev_plan.duration = round(max(0.5, prev_plan.end_time - prev_plan.start_time), 3)
                prev_plan.boundary_reason = "dead_pause_bridged"
                continue
            s_ref = round(plans[-1].end_time, 3)
            e_ref = round(e_ref, 3)
            if e_ref <= s_ref + 0.5:
                continue
            b_reason = "continuous_flow_join"

        plans.append(
            EditorialSegmentPlan(
                order=len(plans) + 1,
                role=role,
                node=node,
                beat=beat,
                start_time=s_ref,
                end_time=e_ref,
                duration=round(max(0.5, e_ref - s_ref), 3),
                boundary_reason=b_reason,
                shot_scale=node.camera_shot,
                character_ids=sorted(node.character_ids),
            )
        )

    if len(plans) >= 2:
        plans[0].role = "hook"
        plans[-1].role = "climax"

    # 3. Assign pairwise transition style cleanly (stored on incoming segment i -> i+1 as plans[i].transition_type)
    for idx in range(len(plans)):
        if idx < len(plans) - 1:
            t_type, t_dur = _assign_transition(
                plans[idx].node,
                plans[idx + 1].node,
                artistic_style=artistic_style,
                prev_duration=plans[idx].duration,
                next_duration=plans[idx + 1].duration,
            )
            plans[idx].transition_type = t_type
            plans[idx].transition_duration = t_dur
        else:
            plans[idx].transition_type = "end_fade"
            plans[idx].transition_duration = 0.04

    shot_variety = compute_shot_variety_score([p.shot_scale for p in plans])
    return plans, shot_variety
