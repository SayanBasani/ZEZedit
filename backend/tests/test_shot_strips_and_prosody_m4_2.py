"""Tests for Task 4.2: shot-aware contact strips, motion scoring, audio prosody & migration 0050."""

import math
import sqlite3
import struct
import wave
from pathlib import Path

import cv2
import numpy as np

from app.core.config import Settings
from app.db.migrator import run_migrations
from app.services.audio_extractor import analyze_audio_prosody
from app.services.frame_sampler import (
    build_scene_contact_strip,
    compute_frame_motion_score,
    sample_shot_aware_strips,
)
from app.services.scene_detector import DetectedScene
from app.services.visual_understanding import OllamaVisionAnalyzer


def _write_test_frame(path: Path, shift_x: int) -> None:
    img = np.zeros((180, 320, 3), dtype=np.uint8)
    cv2.rectangle(img, (20 + shift_x, 40), (100 + shift_x, 140), (40, 200, 240), -1)
    cv2.imwrite(str(path), img)


def test_motion_score_and_contact_strip_generation(tmp_path: Path) -> None:
    f1 = tmp_path / "f1.jpg"
    f2 = tmp_path / "f2.jpg"
    f3 = tmp_path / "f3.jpg"
    _write_test_frame(f1, 0)
    _write_test_frame(f2, 0)
    assert compute_frame_motion_score([str(f1), str(f2)]) == 0.0

    _write_test_frame(f2, 85)
    _write_test_frame(f3, 175)
    motion = compute_frame_motion_score([str(f1), str(f2), str(f3)])
    assert motion > 0.25

    strip_out = tmp_path / "strip.jpg"
    built = build_scene_contact_strip([str(f1), str(f2), str(f3)], [1.0, 2.5, 4.0], strip_out, tile_width=240)
    assert built is not None and built.exists()
    strip_img = cv2.imread(str(built))
    assert strip_img is not None
    # Side-by-side 3 tiles (~720+ px wide)
    assert strip_img.shape[1] >= 720


def test_audio_prosody_differentiates_quiet_and_explosive(tmp_path: Path) -> None:
    wav_path = tmp_path / "test_prosody.wav"
    sr = 16000
    frames: list[int] = []
    # Window 0 [0..2s]: quiet low-frequency hum
    for i in range(sr * 2):
        frames.append(int(260 * math.sin(2 * math.pi * 140 * i / sr)))
    # Window 1 [2..4s]: loud bright shouted / impact burst
    for i in range(sr * 2):
        frames.append(int(22000 * math.sin(2 * math.pi * 1850 * i / sr)))

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(frames)}h", *frames))

    prosody = analyze_audio_prosody(
        wav_path,
        windows=[(0.0, 2.0), (2.0, 4.0)],
        transcript_segments=[
            {"start_time": 0.2, "end_time": 1.8, "text": "slow sad quiet line"},
            {"start_time": 2.1, "end_time": 3.9, "text": "stop right now get back move out fast"},
        ],
    )
    assert len(prosody) == 2
    assert prosody[0]["energy_level"] == "quiet"
    assert prosody[0]["prosody_emotions"].get("sadness", 0.0) > 0.0
    assert prosody[1]["energy_level"] in ("intense", "explosive")
    assert prosody[1]["prosody_emotions"].get("anger", 0.0) > 0.0
    assert prosody[1]["rms_db"] > prosody[0]["rms_db"] + 20.0


def test_sample_shot_aware_strips_on_generated_video(tmp_path: Path) -> None:
    video_path = tmp_path / "sample.mp4"
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    try:
        for i in range(40):  # 4 seconds
            img = np.zeros((180, 320, 3), dtype=np.uint8)
            x = (i * 5) % 200
            cv2.circle(img, (40 + x, 90), 28, (60, 180, 255), -1)
            writer.write(img)
    finally:
        writer.release()

    scenes = [
        DetectedScene(0, 0.0, 2.0, 1.0, None, 0.1),
        DetectedScene(1, 2.0, 4.0, 3.0, None, 0.6),
    ]
    out_dir = tmp_path / "frames"
    frames, strips = sample_shot_aware_strips(video_path, out_dir, scenes, duration_seconds=4.0, max_strips=10)
    assert len(strips) == 2
    assert len(frames) >= 4
    assert all(st.strip_path and Path(st.strip_path).exists() for st in strips)
    assert any(st.motion_score > 0.0 for st in strips)


def test_strip_json_parser_and_migration_0050(tmp_path: Path) -> None:
    analyzer = OllamaVisionAnalyzer()
    obs = analyzer._parse_strip_json_response(
        """
        {
          "setting": "rainy rooftop",
          "camera_shot": "closeup",
          "character_count": 2,
          "characters_summary": "Hero confronts rival",
          "emotions": ["anger", "confidence_attitude"],
          "actions": ["confrontation_argument"],
          "genres": ["dramatic"],
          "movement_progression": "Rival steps forward angrily while hero holds ground",
          "narrative_role_hint": "climax",
          "on_screen_text": ""
        }
        """,
        timestamp=15.0,
        frame_id=None,
        motion_score=0.42,
        transcript_snippet="You crossed the line!",
    )
    assert len(obs) >= 3
    sig = obs[0].taxonomy_signals
    assert sig["character_count"] == 2
    assert sig["interaction_mode"] == "duo"
    assert sig["emotions"]["anger"] >= 0.85
    assert sig["camera_shot"] == "closeup"
    assert sig["narrative_role_hint"] == "climax"

    db_path = tmp_path / "test_mig.db"
    res = run_migrations(db_path=db_path, migrations_dir=Settings().migrations_dir)
    assert "0050" in res.applied_versions
    with sqlite3.connect(db_path) as conn:
        tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert {"scene_narrative_metadata", "narrative_characters", "narrative_scene_edges"}.issubset(tbls)
