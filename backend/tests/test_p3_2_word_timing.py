"""Unit tests for P3.2 Word-Level Timing Conditioning Service."""

import pytest
from app.services.word_timing_service import (
    ABSOLUTE_MIN_WORD_DURATION,
    DEFAULT_MIN_WORD_DURATION,
    condition_word_timings,
)


def test_zero_duration_whisper_quantization_repaired():
    """Verify that 0-duration words (start == end) are conditioned to positive renderable durations."""
    raw = [
        {"word": "So", "start": 5.46, "end": 5.46, "probability": 0.53},
        {"word": "Vijay's", "start": 5.46, "end": 5.88, "probability": 0.22},
    ]
    res = condition_word_timings(raw, segment_start=5.0, segment_end=6.0)

    assert res.total_words == 2
    assert res.zero_duration_fixed >= 1
    for w in res.words:
        assert w.end > w.start
        assert w.duration >= ABSOLUTE_MIN_WORD_DURATION
    # Original timestamps are preserved
    assert res.words[0].original_start == 5.46
    assert res.words[0].original_end == 5.46
    assert res.words[0].is_estimated is True
    assert res.words[0].conditioning_reason is not None


def test_sub_threshold_word_expanded():
    """Verify that a 20ms word expands toward the 80ms target when forward slack exists."""
    raw = [
        {"word": "Quick", "start": 1.00, "end": 1.02, "probability": 0.90},
        {"word": "Fox", "start": 1.50, "end": 1.80, "probability": 0.95},
    ]
    res = condition_word_timings(raw, segment_start=1.0, segment_end=2.0)

    assert res.total_words == 2
    w0 = res.words[0]
    assert w0.duration >= DEFAULT_MIN_WORD_DURATION
    assert w0.end <= 1.50  # Does not overlap next word


def test_valid_word_timestamps_preserved():
    """Verify that words with duration already >= 80ms preserve their exact timestamps."""
    raw = [
        {"word": "Hello", "start": 1.00, "end": 1.50, "probability": 0.98},
        {"word": "World", "start": 1.60, "end": 2.20, "probability": 0.99},
    ]
    res = condition_word_timings(raw, segment_start=1.0, segment_end=2.5)

    assert res.total_words == 2
    assert res.zero_duration_fixed == 0
    assert res.words[0].start == 1.00
    assert res.words[0].end == 1.50
    assert res.words[0].is_estimated is False
    assert res.words[1].start == 1.60
    assert res.words[1].end == 2.20
    assert res.words[1].is_estimated is False


def test_rapid_speech_dense_cluster():
    """Verify that rapid speech with multiple zero-duration words maintains monotonic order and positive durations."""
    raw = [
        {"word": "In", "start": 10.0, "end": 10.0, "probability": 0.6},
        {"word": "one", "start": 10.0, "end": 10.0, "probability": 0.7},
        {"word": "era", "start": 10.0, "end": 10.15, "probability": 0.8},
    ]
    res = condition_word_timings(raw, segment_start=10.0, segment_end=11.0)

    assert len(res.words) == 3
    for i in range(len(res.words)):
        assert res.words[i].end > res.words[i].start
        assert res.words[i].duration >= ABSOLUTE_MIN_WORD_DURATION
        if i > 0:
            assert res.words[i].start >= res.words[i - 1].end


def test_mixed_hindi_english_dialogue():
    """Verify conditioning on actual Visionquest.mkv segment (mixed Hindi/English)."""
    raw = [
        {"word": "Vijan", "start": 1.18, "end": 1.86, "probability": 0.185},
        {"word": "Quest", "start": 1.86, "end": 2.24, "probability": 0.274},
        {"word": "program", "start": 2.24, "end": 2.78, "probability": 0.649},
        {"word": "ke", "start": 2.78, "end": 3.0, "probability": 0.092},
        {"word": "pichli", "start": 3.0, "end": 3.32, "probability": 0.15},
        {"word": "kuch", "start": 3.32, "end": 3.65, "probability": 0.40},
        {"word": "exist", "start": 3.65, "end": 4.10, "probability": 0.80},
        {"word": "files", "start": 4.10, "end": 4.55, "probability": 0.85},
        {"word": "maim.", "start": 4.55, "end": 5.26, "probability": 0.30},
    ]
    res = condition_word_timings(raw, segment_start=1.18, segment_end=5.26)

    assert len(res.words) == 9
    for w in res.words:
        assert w.duration >= DEFAULT_MIN_WORD_DURATION
        assert w.end > w.start
    assert res.words[-1].word == "maim."


def test_empty_or_malformed_input():
    """Verify graceful handling of empty or missing word lists."""
    assert condition_word_timings([]).words == []
    assert condition_word_timings([{"word": "", "start": 0, "end": 0}]).words == []
