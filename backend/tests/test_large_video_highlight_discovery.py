"""Regression and performance tests for large/long video highlight discovery and chunked transcription."""

import time
import wave
from pathlib import Path
from unittest.mock import MagicMock

from app.core.config import get_settings
from app.services.highlight_discovery import HighlightDiscoveryEngine
from app.services.transcription import WhisperTranscriber


def test_temporal_index_matches_linear_scoring(tmp_path):
    """Ensure O(log N) temporal_index produces identical boundary snapping & scores to linear scan."""
    engine = HighlightDiscoveryEngine(settings=get_settings(), db_path=tmp_path / "test.db")

    segments = [
        {"id": "seg_1", "start_time": 10.0, "end_time": 18.0, "text": "Why do people love this game so much?"},
        {"id": "seg_2", "start_time": 18.5, "end_time": 26.0, "text": "Because the open world is incredible!"},
        {"id": "seg_3", "start_time": 40.0, "end_time": 55.0, "text": "Wait until you see what happens next."},
    ]
    turns = [
        {"id": "t_1", "start_time": 10.0, "end_time": 26.0, "text": "Why do people love this game so much? Because the open world is incredible!", "speaker_label": "Speaker 1", "turn_type": "question"},
        {"id": "t_2", "start_time": 40.0, "end_time": 55.0, "text": "Wait until you see what happens next.", "speaker_label": "Speaker 1", "turn_type": "statement"},
    ]
    scenes = [
        {"id": "sc_1", "start_time": 9.8, "end_time": 26.2},
        {"id": "sc_2", "start_time": 39.5, "end_time": 56.0},
    ]
    observations = [
        {"timestamp": 12.0, "description": "Character smiling", "confidence": 0.9},
        {"timestamp": 22.0, "description": "Fast car chase", "confidence": 0.85},
    ]
    words = [
        {"word": "Why", "start": 10.1, "end": 10.4},
        {"word": "incredible!", "start": 25.2, "end": 25.9},
    ]
    cand = {"start_time": 10.0, "end_time": 26.0, "source": "single_turn", "turn_ids": ["t_1"], "text": turns[0]["text"], "primary_speaker": "Speaker 1"}

    idx = engine._build_temporal_index(words=words, segments=segments, turns=turns, scenes=scenes, observations=observations)

    res_linear = engine._score_candidate(
        cand=cand, segments=segments, turns=turns, scenes=scenes, observations=observations,
        audio_data=None, words=words, media_duration=120.0, min_duration=12.0, max_duration=60.0,
        creative_direction="best_overall", generation_run_id="run_test",
    )
    res_indexed = engine._score_candidate(
        cand=cand, segments=segments, turns=turns, scenes=scenes, observations=observations,
        audio_data=None, words=words, media_duration=120.0, min_duration=12.0, max_duration=60.0,
        creative_direction="best_overall", generation_run_id="run_test", temporal_index=idx,
    )

    assert res_linear.start_time == res_indexed.start_time
    assert res_linear.end_time == res_indexed.end_time
    assert res_linear.score_breakdown.total_score == res_indexed.score_breakdown.total_score
    assert res_linear.signal_scores == res_indexed.signal_scores
    assert res_linear.scene_refs == res_indexed.scene_refs


def test_large_10h_video_highlight_discovery_completes_quickly(tmp_path):
    """Simulate a 10-hour video (10,000 segments, 5,000 turns, 50,000 words) and verify <5s runtime."""
    engine = HighlightDiscoveryEngine(settings=get_settings(), db_path=tmp_path / "test_10h.db")

    segments = []
    turns = []
    words = []
    scenes = []
    for i in range(10000):
        st = i * 3.5
        et = st + 3.2
        segments.append({"id": f"s_{i}", "start_time": st, "end_time": et, "text": f"Segment {i} amazing story!"})
        words.append({"word": "Segment", "start": st, "end": st + 0.4})
        words.append({"word": "story!", "start": et - 0.5, "end": et})
        if i % 2 == 0:
            turns.append({"id": f"t_{i}", "start_time": st, "end_time": st + 6.5, "text": f"Turn {i} amazing!", "speaker_label": "S1", "turn_type": "exclamation"})
        if i % 20 == 0:
            scenes.append({"id": f"sc_{i}", "start_time": st, "end_time": st + 70.0})

    t0 = time.monotonic()
    cands = engine._generate_candidate_intervals(
        segments=segments, turns=turns, scenes=scenes, observations=[], words=words,
        media_duration=36000.0, min_duration=15.0, max_duration=60.0, creative_direction="best_overall",
    )
    idx = engine._build_temporal_index(words=words, segments=segments, turns=turns, scenes=scenes, observations=[])
    scored = [
        engine._score_candidate(
            cand=c, segments=segments, turns=turns, scenes=scenes, observations=[],
            audio_data=None, words=words, media_duration=36000.0, min_duration=15.0, max_duration=60.0,
            creative_direction="best_overall", generation_run_id="run_10h", temporal_index=idx,
        )
        for c in cands
    ]
    deduped = engine._deduplicate_and_group([s for s in scored if s.gate_result.passed])
    elapsed = time.monotonic() - t0

    assert len(deduped) > 0
    assert elapsed < 5.0, f"10-hour highlight discovery took {elapsed:.2f}s (expected < 5.0s)"


def test_chunked_wav_transcription_offsets_timestamps(tmp_path):
    """Verify _transcribe_wav_chunked slices WAV into chunks and offsets segment/word timestamps."""
    wav_path = tmp_path / "long_test.wav"
    framerate = 1000
    duration_sec = 4
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(framerate)
        wf.writeframes(b"\x00\x00" * (framerate * duration_sec))

    mock_word = MagicMock(word="hello", start=0.2, end=0.5, probability=0.95)
    mock_seg = MagicMock(text="hello", start=0.2, end=0.8, avg_logprob=-0.1, words=[mock_word])
    mock_info = MagicMock(language="en", language_probability=0.99)

    mock_model = MagicMock()
    mock_model.transcribe.return_value = ([mock_seg], mock_info)

    transcriber = WhisperTranscriber()
    result = transcriber._transcribe_wav_chunked(
        model=mock_model,
        audio_path=wav_path,
        total_duration=4.0,
        chunk_seconds=2.0,
        language="en",
        word_timestamps=True,
        beam_size=1,
        vad_filter=False,
        progress_callback=None,
    )

    assert len(result.segments) == 2
    assert result.segments[0].start_time == 0.2
    assert result.segments[1].start_time == 2.2
    assert result.segments[1].words[0]["start"] == 2.2
