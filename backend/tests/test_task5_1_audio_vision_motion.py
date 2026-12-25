"""Task 5.1 tests: multi-track audio selection, qwen3-vl warm-up tolerance, and true scene motion scoring."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.services.audio_extractor import normalize_language_code, select_best_audio_stream
from app.services.scene_detector import DetectedScene, score_scene_motion
from app.services.visual_understanding import OllamaVisionAnalyzer


def test_select_best_audio_stream_prefers_english_over_default_hindi():
    streams = [
        {"index": 1, "codec_name": "aac", "channels": 2, "disposition": {"default": 1}, "tags": {"language": "hin"}},
        {"index": 2, "codec_name": "aac", "channels": 2, "disposition": {"default": 0}, "tags": {"language": "eng"}},
        {"index": 3, "codec_name": "aac", "channels": 2, "disposition": {"default": 0}, "tags": {"language": "jpn"}},
    ]
    ordinal, chosen, lang = select_best_audio_stream(streams)
    assert ordinal == 1
    assert chosen["index"] == 2
    assert lang == "en"


def test_select_best_audio_stream_skips_commentary_and_normalizes_codes():
    assert normalize_language_code("eng") == "en"
    assert normalize_language_code("hin") == "hi"
    assert normalize_language_code("und") is None

    streams = [
        {"index": 1, "channels": 2, "disposition": {"default": 1}, "tags": {"language": "eng", "title": "Director Commentary"}},
        {"index": 2, "channels": 6, "disposition": {"default": 0}, "tags": {"language": "eng", "title": "Main English"}},
    ]
    ordinal, _, lang = select_best_audio_stream(streams)
    assert ordinal == 1
    assert lang == "en"


def test_vision_analyzer_survives_single_cold_start_timeout_and_resets_counter(tmp_path: Path):
    strip = tmp_path / "strip.jpg"
    strip.write_bytes(b"\xff\xd8\xff\xe0dummy")

    analyzer = OllamaVisionAnalyzer(timeout_seconds=12.0, max_consecutive_failures=3)

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.json.return_value = {
        "response": '{"setting": "alley", "camera_shot": "wide", "character_count": 2, "characters_summary": "two fighters", "emotions": ["anger"], "actions": ["fighting_combat"], "genres": ["action"], "movement_progression": "sword clash", "narrative_role_hint": "climax", "on_screen_text": ""}'
    }

    call_count = {"n": 0}

    async def fake_post(url, json=None):
        call_count["n"] += 1
        assert json.get("keep_alive") == "10m"
        if call_count["n"] == 1:
            raise httpx.TimeoutException("cold start")
        return ok_resp

    mock_client = AsyncMock()
    mock_client.post.side_effect = fake_post
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    with patch("app.services.visual_understanding.httpx.AsyncClient", return_value=mock_client):
        obs = asyncio.run(analyzer.analyze_scene_strip(strip, 10.0, 14.0, motion_score=0.8))

    assert call_count["n"] == 2
    assert analyzer._disabled is False
    assert analyzer._consecutive_failures == 0
    assert any(o.provider_model == "qwen3-vl:4b-instruct" for o in obs)


def test_score_scene_motion_differentiates_static_vs_moving_scenes(tmp_path: Path):
    import cv2
    import numpy as np

    vid = tmp_path / "motion_test.mp4"
    writer = cv2.VideoWriter(str(vid), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 90))
    assert writer.isOpened()
    # First 2s (20 frames): static frame
    static_frame = np.zeros((90, 160, 3), dtype=np.uint8)
    for _ in range(20):
        writer.write(static_frame)
    # Next 2s (20 frames): high-motion alternating flashes/blocks
    for i in range(20):
        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        x = (i * 15) % 120
        frame[10:80, x : x + 40] = 255
        writer.write(frame)
    writer.release()

    scenes = [
        DetectedScene(scene_index=0, start_time=0.0, end_time=1.9, representative_timestamp=0.95, change_score=0.35),
        DetectedScene(scene_index=1, start_time=2.1, end_time=3.9, representative_timestamp=3.0, change_score=0.35),
    ]
    score_scene_motion(vid, scenes)

    assert scenes[0].change_score < 0.15
    assert scenes[1].change_score > scenes[0].change_score + 0.15
