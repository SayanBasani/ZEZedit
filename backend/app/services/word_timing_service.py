"""Word-level timing validation and conditioning service for speech transcripts and karaoke captions.

Enforces deterministic duration rules, repairs zero-duration Whisper artifacts (e.g. 50Hz quantization),
handles inter-word pauses, protects segment boundaries, and provides non-destructive metadata.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("zezedit.word_timing")

# Rendering targets and thresholds
DEFAULT_MIN_WORD_DURATION: float = 0.080   # 80 milliseconds rendering minimum target
ABSOLUTE_MIN_WORD_DURATION: float = 0.040  # 40 milliseconds absolute minimum floor
MAX_INTER_WORD_GAP_SLACK: float = 0.250    # Gaps <= 250ms can be borrowed for duration slack
CHAR_DURATION_ESTIMATE: float = 0.025      # 25ms per character for synthetic duration estimation


@dataclass
class ConditionedWord:
    word: str
    start: float                       # Conditioned start time (seconds)
    end: float                         # Conditioned end time (seconds)
    probability: float = 1.0           # Whisper or alignment confidence
    is_estimated: bool = False         # True if duration was synthesized or expanded
    conditioning_reason: Optional[str] = None
    original_start: float = 0.0
    original_end: float = 0.0

    @property
    def duration(self) -> float:
        return max(0.0, round(self.end - self.start, 4))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "word": self.word,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "duration": round(self.duration, 3),
            "probability": round(self.probability, 3),
            "is_estimated": self.is_estimated,
            "conditioning_reason": self.conditioning_reason,
            "original_start": round(self.original_start, 3),
            "original_end": round(self.original_end, 3),
        }


@dataclass
class TimingConditioningResult:
    words: List[ConditionedWord] = field(default_factory=list)
    total_words: int = 0
    zero_duration_fixed: int = 0
    estimated_count: int = 0
    adjusted_gaps: int = 0
    warnings: List[str] = field(default_factory=list)


def condition_word_timings(
    raw_words: List[Dict[str, Any]],
    segment_start: float = 0.0,
    segment_end: Optional[float] = None,
    min_word_duration: float = DEFAULT_MIN_WORD_DURATION,
) -> TimingConditioningResult:
    """Validate and condition raw word timings from Faster-Whisper or transcript JSON.

    Parameters:
        raw_words: List of dicts with 'word', 'start', 'end', and optional 'probability'
        segment_start: Segment start boundary
        segment_end: Optional segment end boundary (if None, unbounded)
        min_word_duration: Minimum duration target in seconds (default 0.080s)

    Returns:
        TimingConditioningResult containing conditioned words and repair metrics.
    """
    result = TimingConditioningResult()
    if not raw_words:
        return result

    result.total_words = len(raw_words)

    # Step 1: Preliminary sanitization and sorting
    cleaned: List[Dict[str, Any]] = []
    for idx, w in enumerate(raw_words):
        w_text = str(w.get("word", "")).strip()
        if not w_text:
            continue

        raw_st = float(w.get("start", segment_start))
        raw_et = float(w.get("end", raw_st))
        prob = float(w.get("probability", 1.0))

        # Clamp nonnegative
        st = max(0.0, raw_st)
        et = max(st, raw_et)

        cleaned.append({
            "word": w_text,
            "start": st,
            "end": et,
            "orig_start": raw_st,
            "orig_end": raw_et,
            "prob": prob,
            "idx": idx,
        })

    if not cleaned:
        return result

    # Sort stably by start time
    cleaned.sort(key=lambda item: item["start"])

    # Step 2: Sequential conditioning pass
    conditioned_list: List[ConditionedWord] = []
    n = len(cleaned)

    for i in range(n):
        item = cleaned[i]
        curr_start = item["start"]
        curr_end = item["end"]
        raw_dur = curr_end - curr_start
        orig_st = item["orig_start"]
        orig_et = item["orig_end"]
        w_text = item["word"]
        prob = item["prob"]

        is_estimated = False
        reason: Optional[str] = None

        # Determine next word boundary or segment ceiling
        next_start = cleaned[i + 1]["start"] if i + 1 < n else (segment_end if segment_end is not None else curr_end + 1.0)

        # Check for zero duration or duration below threshold
        if raw_dur < min_word_duration:
            if raw_dur == 0.0:
                result.zero_duration_fixed += 1
                reason = "zero_duration_quantization"
            else:
                reason = "sub_threshold_duration"

            is_estimated = True

            # Strategy A: Check available forward slack up to next_start
            forward_slack = max(0.0, next_start - curr_start)
            if forward_slack >= min_word_duration:
                # We can cleanly expand curr_end forward without overlapping next word
                curr_end = curr_start + min_word_duration
            elif forward_slack >= ABSOLUTE_MIN_WORD_DURATION:
                # We can expand partially up to next word boundary
                curr_end = curr_start + forward_slack
                result.adjusted_gaps += 1
            else:
                # Strategy B: Insufficient forward slack; check if preceding word ended earlier
                if conditioned_list and curr_start > conditioned_list[-1].end:
                    backward_slack = curr_start - conditioned_list[-1].end
                    borrow_back = min(backward_slack, min_word_duration - forward_slack)
                    curr_start -= borrow_back
                    forward_slack = max(0.0, next_start - curr_start)
                    curr_end = curr_start + min(forward_slack, min_word_duration)
                    result.adjusted_gaps += 1
                else:
                    # Strategy C: Dense speech cluster with no slack; allocate proportional time
                    # based on character length
                    char_dur = max(ABSOLUTE_MIN_WORD_DURATION, len(w_text) * CHAR_DURATION_ESTIMATE)
                    curr_end = curr_start + min(forward_slack if forward_slack > 0 else char_dur, min_word_duration)
                    reason = "dense_cluster_slack_allocated"

            result.estimated_count += 1

        # Enforce strict positive duration floor
        if curr_end <= curr_start:
            curr_end = curr_start + ABSOLUTE_MIN_WORD_DURATION
            is_estimated = True
            reason = "absolute_floor_enforced"
            result.estimated_count += 1

        conditioned_list.append(ConditionedWord(
            word=w_text,
            start=round(curr_start, 4),
            end=round(curr_end, 4),
            probability=round(prob, 4),
            is_estimated=is_estimated,
            conditioning_reason=reason,
            original_start=orig_st,
            original_end=orig_et,
        ))

    # Step 3: Backward adjustment to guarantee strictly non-overlapping boundaries
    for j in range(len(conditioned_list) - 1):
        c_curr = conditioned_list[j]
        c_next = conditioned_list[j + 1]
        if c_curr.end > c_next.start:
            # Shift end to next start, but maintain absolute floor
            overlap = c_curr.end - c_next.start
            c_curr.end = max(c_curr.start + ABSOLUTE_MIN_WORD_DURATION, c_next.start)
            if c_curr.end > c_next.start:
                # Push next start forward slightly if needed
                c_next.start = c_curr.end
                c_next.end = max(c_next.end, c_next.start + ABSOLUTE_MIN_WORD_DURATION)
                c_next.is_estimated = True
                c_next.conditioning_reason = "pushed_forward_to_resolve_overlap"

    result.words = conditioned_list
    return result
