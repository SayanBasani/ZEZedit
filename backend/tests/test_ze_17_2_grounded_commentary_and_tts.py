"""Tests for ZE-17.2: Transcript-Grounded Commentary & Expressive Sentence-Level TTS."""

from __future__ import annotations

import sqlite3
import wave
from pathlib import Path

from app.core.config import Settings
from app.main import create_app
from app.voice_studio.tts_service import (
    ScriptGenerateRequest,
    TtsSynthesizeRequest,
    TtsVoiceService,
    _build_expressive_ssml_body,
    _sanitize_script_output,
    sanitize_scene_summary,
)
from fastapi.testclient import TestClient


def test_telemetry_sanitizer_and_llm_output_cleanup():
    assert sanitize_scene_summary("Multi-frame strip (35.5 KB, motion=0.83, emotion=anger)") == ""
    assert sanitize_scene_summary("Scene 4") == ""
    assert sanitize_scene_summary("action=combat score=0.92") == ""
    assert (
        sanitize_scene_summary("Two fighters clash beneath the bridge (35.5 KB, motion=0.83)")
        == "Two fighters clash beneath the bridge"
    )
    cleaned = _sanitize_script_output(
        "<think>internal plan</think>\nHere is your script: **Wait for it!** [zoom in] "
        "Multi-frame strip 35.5 KB. [pause 300ms] He never backed down."
    )
    assert "think" not in cleaned.lower()
    assert "here is your script" not in cleaned.lower()
    assert "multi-frame" not in cleaned.lower()
    assert "zoom in" not in cleaned.lower()
    assert "[pause 300ms]" in cleaned
    assert "Wait for it!" in cleaned


def test_expressive_ssml_varies_rate_pitch_and_pauses():
    ssml = _build_expressive_ssml_body(
        "Wait, did you catch that? [pause 300ms] He stepped right into the trap! Everything changed after that.",
        base_rate_pct=0,
        base_pitch_pct=0,
    )
    assert ssml.count("<prosody ") == 3
    # Hook sentence lifted slightly, question boosted, closer settled slightly slower
    assert 'rate="+4%" pitch="+7%"' in ssml  # first sentence AND question
    assert 'rate="+3%" pitch="+3%"' in ssml  # exclamation
    assert 'rate="-4%" pitch="-2%"' in ssml  # closing sentence
    assert '<break time="300ms"/>' in ssml


def test_transcript_grounded_script_ignores_debug_telemetry_and_synthesizes_wav(tmp_path: Path):
    storage_root = tmp_path / "st_172"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = storage_root / "db" / "zezedit.db"
        now = "2026-12-27T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id,name,description,created_at,updated_at,storage_subdir) VALUES ('p1','P1','',?,?,'p1')",
                (now, now),
            )
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES ('vid_1', 'p1', 'episode_2.mkv', 'ep.mkv', 0, 'video', 1000, 120.0, 1280, 720, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (now, now),
            )
            conn.execute(
                "INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, created_at, updated_at) VALUES ('run_1', 'vid_1', 'p1', 'completed', 'balanced', ?, ?)",
                (now, now),
            )
            # Raw Whisper transcript lines (some filler to be stripped, some real dialogue in active window)
            lines = [
                (0.0, 2.0, "[Music]"),
                (10.0, 13.0, "You cannot stop the flame inside this blade."),
                (13.2, 16.0, "Then show me what you are really hiding."),
                (60.0, 63.0, "This unrelated line happens much later."),
            ]
            for i, (s, e, txt) in enumerate(lines):
                conn.execute(
                    "INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, created_at) VALUES (?, 'run_1', 'vid_1', ?, ?, ?, ?)",
                    (f"tr_{i}", s, e, txt, now),
                )
            conn.commit()

        # Verify deterministic fallback (no Ollama) grounds directly in overlapping transcript windows
        offline_settings = settings.model_copy(update={"ollama_base_url": ""})
        svc_offline = TtsVoiceService(settings=offline_settings, db_path=db_path)
        res_fb = svc_offline.generate_script(
            ScriptGenerateRequest(
                project_id="p1",
                media_asset_id="vid_1",
                topic="Black Torch",
                scene_summaries=[
                    "Multi-frame strip (35.5 KB, motion=0.83, emotion=anger)",
                    "Scene 2",
                ],
                segment_windows=[(9.5, 16.5)],
                delivery_style="dramatic",
                target_duration_sec=20.0,
            )
        )
        fb_low = res_fb.script.lower()
        assert res_fb.used_ollama is False
        assert res_fb.grounded_in_transcript is True
        assert "multi-frame" not in fb_low
        assert "35.5" not in fb_low
        assert "motion=" not in fb_low
        assert "[music]" not in fb_low
        assert "flame inside this blade" in fb_low
        assert "really hiding" in fb_low
        assert res_fb.word_count <= 52

        # Synthesize real expressive SSML WAV via Windows SAPI / best local provider
        tts_res = svc_offline.synthesize(
            TtsSynthesizeRequest(
                project_id="p1",
                text=res_fb.script,
                delivery_style="dramatic",
                title="Grounded Test Narration",
            )
        )
        wav_path = Path(tts_res.file_path)
        assert wav_path.is_file() and wav_path.stat().st_size > 4000
        assert tts_res.duration_seconds > 1.5
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnframes() > 0
