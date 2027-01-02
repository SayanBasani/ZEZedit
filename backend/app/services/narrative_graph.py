"""Narrative Scene-Beat Graph & Coherence Rejection Gate for MMNME v2 (Task 4.4)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.services.narrative_taxonomy import (
    SignalClassification,
    classify_text_signals,
    get_direction_affinities,
    infer_interaction_mode,
)

logger = logging.getLogger("zezedit.narrative_graph")

_STOPWORDS: Set[str] = {
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "can", "to", "of", "in", "on", "at", "for", "with",
    "from", "by", "as", "into", "this", "that", "these", "those", "it", "its", "he",
    "she", "they", "we", "you", "i", "me", "him", "her", "them", "us", "my", "your",
    "our", "their", "so", "if", "then", "than", "just", "very", "too", "also", "not",
    "no", "yes", "well", "like", "just", "right", "here", "there", "now", "what",
    "when", "where", "who", "which", "one", "two", "some", "all", "about", "shot",
    "scene", "visual", "frame", "keyframe", "speaker", "person", "people",
    # Heuristic fallback telemetry boilerplate (prevents false topical edges between unrelated shots)
    "multi", "strip", "motion", "emotion", "activity", "neutral", "calm", "minimal",
    "ambient", "scenic", "detected", "local", "subject", "subjects", "medium", "wide",
    # Common Hindi stopwords
    "और", "है", "हैं", "था", "थे", "थी", "को", "का", "की", "के", "में", "से",
    "पर", "यह", "वह", "जो", "तो", "भी", "ही", "कर", "हो", "नहीं", "एक", "इस", "उस",
}

_CONTENT_TOKEN_RE = re.compile(r"[a-zA-Z]{3,}|[\u0900-\u097f]{2,}|[\u3040-\u30ff\u4e00-\u9fff]{2,}")
_BOILERPLATE_SUMMARY_RE = re.compile(
    r"multi-frame strip\s*\([^)]*\)\.?|visual keyframe at\s+[0-9.]+s:[^.]*\.?|scene\s+\d+\s*\([^)]*\):\s*motion=[^[]*",
    re.IGNORECASE,
)

_SETUP_CUES = ("?", "why", "how", "what", "who", "listen", "look", "wait", "if ", "unless", "suspect", "warning")
_PAYOFF_CUES = ("because", "therefore", "that's why", "so that", "finally", "truth", "proved", "won", "escaped", "!")

# Emotion families that transition smoothly vs jarring unrelated swaps
_EMOTION_FAMILIES: Dict[str, Set[str]] = {
    "high_conflict": {"anger", "fear_tension", "confidence_attitude", "surprise"},
    "deep_emotion": {"sadness", "compassion", "fear_tension"},
    "positive_energy": {"joy", "confidence_attitude", "surprise", "compassion"},
    "explanatory": {"neutral_calm", "confidence_attitude", "surprise"},
}


def extract_content_tokens(text: str) -> Set[str]:
    """Extract normalized topical tokens across Latin, Devanagari (Hindi), and CJK scripts, ignoring boilerplate."""
    cleaned = _BOILERPLATE_SUMMARY_RE.sub(" ", text or "")
    words = _CONTENT_TOKEN_RE.findall(cleaned.lower())
    return {w for w in words if w not in _STOPWORDS}


@dataclass
class NarrativeBeatNode:
    """Enriched scene or beat representation in the video's narrative graph."""

    node_id: str
    scene_index: int
    start_time: float
    end_time: float
    duration: float
    text: str = ""
    character_ids: Set[str] = field(default_factory=set)
    speaker_labels: Set[str] = field(default_factory=set)
    interaction_mode: str = "scenery"
    camera_shot: str = "medium"
    narrative_role_hint: str = "escalation"
    motion_score: float = 0.0
    energy_level: str = "moderate"
    signals: SignalClassification = field(default_factory=SignalClassification)
    topic_tokens: Set[str] = field(default_factory=set)
    has_setup_cue: bool = False
    has_payoff_cue: bool = False
    base_score: float = 50.0


@dataclass
class NarrativeEdge:
    """Directed continuity relationship between two scene/beat nodes."""

    source_id: str
    target_id: str
    source_scene_index: int
    target_scene_index: int
    character_continuity: float
    causal_topic_score: float
    emotion_arc_score: float
    direction_fit: float
    total_coherence: float
    is_coherent: bool
    relation_reason: str


def build_narrative_node(
    *,
    node_id: str,
    scene_index: int,
    start_time: float,
    end_time: float,
    text: str = "",
    character_ids: Optional[Iterable[str]] = None,
    speaker_labels: Optional[Iterable[str]] = None,
    camera_shot: str = "medium",
    narrative_role_hint: str = "escalation",
    motion_score: float = 0.0,
    energy_level: str = "moderate",
    signals_dict: Optional[Dict[str, Any]] = None,
    prosody_dict: Optional[Dict[str, Any]] = None,
    base_score: float = 50.0,
) -> NarrativeBeatNode:
    """Construct a normalized NarrativeBeatNode fusing visual, character, prosody & text signals."""
    sig = SignalClassification.from_dict(signals_dict) if signals_dict else classify_text_signals(text)
    if text:
        text_sig = classify_text_signals(text)
        for grp_name in ("emotions", "actions", "genres"):
            dst = getattr(sig, grp_name)
            src = getattr(text_sig, grp_name)
            for k, v in src.items():
                dst[k] = max(dst.get(k, 0.0), v)
    if prosody_dict:
        p_emos = prosody_dict.get("prosody_emotions") or {}
        for k, v in p_emos.items():
            sig.emotions[str(k)] = max(sig.emotions.get(str(k), 0.0), float(v))
        if prosody_dict.get("energy_level"):
            energy_level = str(prosody_dict["energy_level"])

    if motion_score >= 0.50:
        sig.actions["physical_action_combat"] = max(sig.actions.get("physical_action_combat", 0.0), round(motion_score, 4))
        sig.genres["action"] = max(sig.genres.get("action", 0.0), round(motion_score * 0.9, 4))

    if sig.emotions:
        sig.primary_emotion = max(sig.emotions, key=sig.emotions.get)
    if sig.actions:
        sig.primary_action = max(sig.actions, key=sig.actions.get)
    if sig.genres:
        sig.primary_genre = max(sig.genres, key=sig.genres.get)

    char_set = {str(c) for c in (character_ids or sig.character_ids or []) if str(c).strip()}
    sig.character_ids = sorted(char_set)
    char_count = max(len(char_set), int(sig.character_count or 0))
    sig.character_count = char_count
    sig.interaction_mode = infer_interaction_mode(char_count)

    spk_set = {str(s) for s in (speaker_labels or []) if str(s).strip() and str(s) not in ("Visual", "Dialogue")}
    lower_txt = (text or "").lower()
    has_setup = any(c in lower_txt for c in _SETUP_CUES) or narrative_role_hint == "setup"
    has_payoff = any(c in lower_txt for c in _PAYOFF_CUES) or narrative_role_hint in ("climax", "payoff")

    return NarrativeBeatNode(
        node_id=node_id,
        scene_index=scene_index,
        start_time=float(start_time),
        end_time=float(end_time),
        duration=max(0.1, float(end_time) - float(start_time)),
        text=text,
        character_ids=char_set,
        speaker_labels=spk_set,
        interaction_mode=sig.interaction_mode,
        camera_shot=camera_shot,
        narrative_role_hint=narrative_role_hint,
        motion_score=float(motion_score),
        energy_level=energy_level,
        signals=sig,
        topic_tokens=extract_content_tokens(text),
        has_setup_cue=has_setup,
        has_payoff_cue=has_payoff,
        base_score=float(base_score),
    )


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a.intersection(b))
    union = len(a.union(b))
    return inter / float(union) if union > 0 else 0.0


def _emotion_compatibility(node_a: NarrativeBeatNode, node_b: NarrativeBeatNode) -> float:
    emo_a = node_a.signals.primary_emotion
    emo_b = node_b.signals.primary_emotion
    act_overlap = _jaccard(set(node_a.signals.actions.keys()), set(node_b.signals.actions.keys()))
    gen_overlap = _jaccard(set(node_a.signals.genres.keys()), set(node_b.signals.genres.keys()))

    if emo_a == emo_b:
        base = 0.85 if emo_a != "neutral_calm" else 0.60
    else:
        shared_fam = any(emo_a in fam and emo_b in fam for fam in _EMOTION_FAMILIES.values())
        if shared_fam:
            base = 0.68
        elif emo_a == "neutral_calm" or emo_b == "neutral_calm":
            # Calm setup -> intense escalation is natural; intense -> dead calm without shared char is weak
            base = 0.50 if node_a.start_time <= node_b.start_time else 0.35
        else:
            # E.g. comedy/joy juxtaposed abruptly with grief/sadness
            base = 0.15

    return round(min(1.0, base * 0.65 + act_overlap * 0.20 + gen_overlap * 0.15), 4)


def _direction_compatibility(node_a: NarrativeBeatNode, node_b: NarrativeBeatNode, creative_direction: str) -> float:
    aff = get_direction_affinities(creative_direction)
    target_emos = set(aff["emotions"])
    target_acts = set(aff["actions"])
    target_gens = set(aff["genres"])

    def _node_fit(n: NarrativeBeatNode) -> float:
        e_hit = max((n.signals.emotions.get(k, 0.0) for k in target_emos), default=0.0)
        a_hit = max((n.signals.actions.get(k, 0.0) for k in target_acts), default=0.0)
        g_hit = max((n.signals.genres.get(k, 0.0) for k in target_gens), default=0.0)
        best = max(e_hit, a_hit, g_hit)
        if best > 0.0:
            return min(1.0, 0.40 + best * 0.60)
        if creative_direction == "best_overall":
            return 0.55
        return 0.25

    return round((_node_fit(node_a) + _node_fit(node_b)) * 0.5, 4)


class NarrativeGraphEngine:
    """Builds scene-beat continuity graphs and enforces strict narrative coherence gates."""

    def __init__(self, min_edge_coherence: float = 0.42) -> None:
        self.min_edge_coherence = min_edge_coherence

    def score_pair(
        self,
        node_a: NarrativeBeatNode,
        node_b: NarrativeBeatNode,
        *,
        creative_direction: str = "best_overall",
        story_mode: str = "auto",
    ) -> NarrativeEdge:
        """Compute directed narrative continuity between node_a and node_b."""
        reasons: List[str] = []

        # 1. Character & Speaker continuity
        char_mismatch = False
        if node_a.character_ids and node_b.character_ids:
            shared_chars = node_a.character_ids.intersection(node_b.character_ids)
            if shared_chars:
                char_score = min(1.0, 0.65 + 0.35 * _jaccard(node_a.character_ids, node_b.character_ids))
                reasons.append(f"shared characters ({', '.join(sorted(shared_chars))})")
            else:
                char_score = 0.0
                char_mismatch = True
                reasons.append("disjoint character sets")
        elif node_a.speaker_labels and node_b.speaker_labels:
            shared_spk = node_a.speaker_labels.intersection(node_b.speaker_labels)
            if shared_spk:
                char_score = 0.72
                reasons.append(f"speaker continuity ({', '.join(sorted(shared_spk))})")
            else:
                # Two distinct speakers in sequential dialogue exchange is plausible if close in time
                gap = abs(node_b.start_time - node_a.end_time)
                char_score = 0.55 if gap <= 12.0 else 0.22
        elif (node_a.character_ids or node_b.character_ids) and (
            node_a.interaction_mode == "scenery" or node_b.interaction_mode == "scenery"
        ):
            # Establishing scenery shot next to character beat is moderately compatible
            char_score = 0.45
        else:
            char_score = 0.40  # neutral baseline when Re-ID had no clear faces in synthetic/audio clips

        # 2. Causal & Topic Continuity — require topical, character/speaker, or temporal proximity bridge for setup->payoff
        topic_jaccard = _jaccard(node_a.topic_tokens, node_b.topic_tokens)
        has_shared_char = bool(node_a.character_ids and node_b.character_ids and node_a.character_ids.intersection(node_b.character_ids))
        has_shared_spk = bool(node_a.speaker_labels and node_b.speaker_labels and node_a.speaker_labels.intersection(node_b.speaker_labels))
        pair_gap = max(0.0, node_b.start_time - node_a.end_time)
        causal_bonus = 0.0
        if (
            node_a.has_setup_cue
            and node_b.has_payoff_cue
            and node_b.start_time >= node_a.start_time
            and (
                topic_jaccard > 0.0
                or has_shared_char
                or has_shared_spk
                or (not char_mismatch and pair_gap <= 30.0)
            )
        ):
            causal_bonus += 0.38
            reasons.append("setup -> payoff progression")
        elif (node_a.has_setup_cue or node_b.has_payoff_cue) and topic_jaccard > 0.0:
            causal_bonus += 0.18
        if node_a.speaker_labels and node_b.speaker_labels and abs(node_b.start_time - node_a.end_time) <= 25.0:
            causal_bonus += 0.15

        causal_topic = min(1.0, topic_jaccard * 1.45 + causal_bonus + (0.20 if topic_jaccard >= 0.08 else 0.0))
        if topic_jaccard >= 0.12:
            reasons.append("shared topical keywords")

        # 3. Emotional & Action Arc Compatibility
        emotion_arc = _emotion_compatibility(node_a, node_b)
        if emotion_arc >= 0.68:
            reasons.append(f"coherent tone ({node_a.signals.primary_emotion} -> {node_b.signals.primary_emotion})")

        # 4. Requested Creative Direction Fit
        dir_fit = _direction_compatibility(node_a, node_b, creative_direction)

        # Blend weights by story_mode
        if story_mode == "storyline":
            w_c, w_t, w_e, w_d = 0.42, 0.34, 0.16, 0.08
        elif story_mode == "thematic":
            w_c, w_t, w_e, w_d = 0.22, 0.22, 0.36, 0.20
        else:
            w_c, w_t, w_e, w_d = 0.34, 0.30, 0.22, 0.14

        total = (char_score * w_c) + (causal_topic * w_t) + (emotion_arc * w_e) + (dir_fit * w_d)

        # Strict mismatch penalty: completely different characters AND no shared topic -> reject
        if char_mismatch and topic_jaccard < 0.08 and causal_bonus < 0.25:
            total *= 0.45
            reasons.append("rejected: disjoint characters & zero topical bridge")

        # Strong penalty when BOTH character/speaker AND topical/causal evidence are completely absent
        if char_score <= 0.25 and causal_topic <= 0.10:
            total *= 0.60

        total = round(max(0.0, min(1.0, total)), 4)

        # Chapter-locality constraint: penalize and reject jumps across distant chapters (>4 min apart) unless thematic mode
        temporal_gap = max(0.0, max(node_a.start_time, node_b.start_time) - min(node_a.end_time, node_b.end_time))
        chapter_ok = True
        if story_mode != "thematic" and temporal_gap > 210.0:
            total = round(total * (0.42 if temporal_gap > 360.0 else 0.65), 4)
            reasons.append("chapter distance penalty")
            if temporal_gap > 240.0:
                chapter_ok = False

        coherent = bool(
            chapter_ok
            and total >= self.min_edge_coherence
            and not (char_mismatch and topic_jaccard < 0.05 and emotion_arc < 0.55)
        )

        return NarrativeEdge(
            source_id=node_a.node_id,
            target_id=node_b.node_id,
            source_scene_index=node_a.scene_index,
            target_scene_index=node_b.scene_index,
            character_continuity=round(char_score, 4),
            causal_topic_score=round(causal_topic, 4),
            emotion_arc_score=round(emotion_arc, 4),
            direction_fit=round(dir_fit, 4),
            total_coherence=total,
            is_coherent=coherent,
            relation_reason="; ".join(reasons) if reasons else "general narrative alignment",
        )

    def build_scene_graph(
        self,
        nodes: Sequence[NarrativeBeatNode],
        *,
        creative_direction: str = "best_overall",
        story_mode: str = "auto",
    ) -> List[NarrativeEdge]:
        """Build chronological and top non-contiguous narrative continuity edges across all scenes."""
        edges: List[NarrativeEdge] = []
        ordered = sorted(nodes, key=lambda n: (n.start_time, n.scene_index))
        for i in range(len(ordered)):
            for j in range(i + 1, min(len(ordered), i + 12)):
                edges.append(
                    self.score_pair(
                        ordered[i],
                        ordered[j],
                        creative_direction=creative_direction,
                        story_mode=story_mode,
                    )
                )
        return edges

    def select_coherent_montage_threads(
        self,
        nodes: Sequence[NarrativeBeatNode],
        *,
        target_count: int = 3,
        min_duration: float = 12.0,
        max_duration: float = 60.0,
        creative_direction: str = "best_overall",
        story_mode: str = "auto",
        min_thread_coherence: Optional[float] = None,
        chapter_window_sec: Optional[float] = None,
    ) -> List[Tuple[List[NarrativeBeatNode], float, List[NarrativeEdge]]]:
        """Greedily grow chapter-local chronological montage threads and reject disconnected clips."""
        if len(nodes) < 2:
            return []

        threshold = self.min_edge_coherence if min_thread_coherence is None else min_thread_coherence
        ranked_anchors = sorted(nodes, key=lambda n: n.base_score, reverse=True)
        used_node_ids: Set[str] = set()
        used_intervals: List[Tuple[float, float]] = []
        threads: List[Tuple[List[NarrativeBeatNode], float, List[NarrativeEdge]]] = []
        target_dur = min(max_duration, max(min_duration, (min_duration + max_duration) * 0.65))

        media_span = max(n.end_time for n in nodes) - min(n.start_time for n in nodes)
        if chapter_window_sec is not None:
            eff_chapter_window = float(chapter_window_sec)
        elif story_mode != "thematic" and media_span > 180.0:
            # Keep long-episode stories inside a single focused narrative chapter (~2.5-3.5 min)
            eff_chapter_window = min(210.0, max(120.0, max_duration * 2.5))
        else:
            eff_chapter_window = max(210.0, media_span)

        def _overlaps_used(n: NarrativeBeatNode) -> bool:
            if n.node_id in used_node_ids:
                return True
            n_dur = max(0.001, n.end_time - n.start_time)
            for u0, u1 in used_intervals:
                inter = min(n.end_time, u1) - max(n.start_time, u0)
                if inter <= 0.0:
                    continue
                shorter = min(n_dur, max(0.001, u1 - u0))
                if (inter / shorter) >= 0.25:
                    return True
            return False

        for anchor in ranked_anchors:
            if len(threads) >= target_count:
                break
            if _overlaps_used(anchor):
                continue

            chosen: List[NarrativeBeatNode] = [anchor]
            chosen_edges: List[NarrativeEdge] = []
            acc_dur = anchor.duration

            while len(chosen) < 7 and acc_dur < target_dur:
                best_candidate: Optional[NarrativeBeatNode] = None
                best_pair_edges: List[NarrativeEdge] = []
                best_gain = -1.0
                win_start = min(c.start_time for c in chosen)
                win_end = max(c.end_time for c in chosen)

                for cand in ranked_anchors:
                    if _overlaps_used(cand) or any(c.node_id == cand.node_id for c in chosen):
                        continue
                    # Reject temporally overlapping cuts
                    if any(not (cand.end_time <= c.start_time + 0.5 or cand.start_time >= c.end_time - 0.5) for c in chosen):
                        continue
                    if acc_dur + cand.duration > max_duration and len(chosen) >= 2:
                        continue
                    # Enforce localized chapter containment so story beats stay inside one contiguous narrative chapter
                    new_span = max(win_end, cand.end_time) - min(win_start, cand.start_time)
                    if new_span > eff_chapter_window:
                        continue

                    # Evaluate coherence against ALL already selected beats in thread
                    pair_edges = [
                        self.score_pair(
                            c if c.start_time <= cand.start_time else cand,
                            cand if c.start_time <= cand.start_time else c,
                            creative_direction=creative_direction,
                            story_mode=story_mode,
                        )
                        for c in chosen
                    ]
                    if not all(e.is_coherent for e in pair_edges):
                        continue
                    avg_coh = sum(e.total_coherence for e in pair_edges) / float(len(pair_edges))
                    if avg_coh < threshold:
                        continue

                    # Locality preference: closer sequential beats within the same chapter score higher
                    min_gap = min(
                        max(0.0, cand.start_time - c.end_time) if cand.start_time >= c.end_time else max(0.0, c.start_time - cand.end_time)
                        for c in chosen
                    )
                    proximity_score = max(0.0, 1.0 - (min_gap / max(60.0, eff_chapter_window)))
                    gain = avg_coh * 0.52 + min(1.0, cand.base_score / 100.0) * 0.28 + proximity_score * 0.20
                    if gain > best_gain:
                        best_gain = gain
                        best_candidate = cand
                        best_pair_edges = list(pair_edges)

                if best_candidate is None or not best_pair_edges:
                    break
                chosen.append(best_candidate)
                # Accumulate ALL pairwise edges across the thread (never just the last edge)
                chosen_edges.extend(best_pair_edges)
                acc_dur += best_candidate.duration

            if len(chosen) < 2:
                # Reject isolated beat rather than emitting a broken or unrelated clip
                continue

            thread_coherence = round(
                sum(e.total_coherence for e in chosen_edges) / float(len(chosen_edges)),
                4,
            )
            if thread_coherence < threshold:
                continue

            for c in chosen:
                used_node_ids.add(c.node_id)
                used_intervals.append((c.start_time, c.end_time))
            ordered_chosen = sorted(chosen, key=lambda n: (n.start_time, n.end_time))
            threads.append((ordered_chosen, thread_coherence, chosen_edges))

        return threads
