"""Tests for ZE-21.1: Isolated Modular 3D Avatar Engine (visemes, gestures, FFmpeg MP4 & removability)."""

from __future__ import annotations

import math
import struct
import sys
import wave
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.voice_studio.avatar_3d import (
    Avatar3DRenderRequest,
    compute_viseme_and_gesture_timeline,
    get_avatar_3d_capability,
    list_3d_presets,
    render_3d_avatar_video,
)
from app.voice_studio.avatar_generator import AvatarGeneratorService


def _write_speech_like_wav(path: Path, duration_sec: float = 2.0, sr: int = 16000) -> Path:
    n = int(duration_sec * sr)
    samples = []
    for i in range(n):
        t = i / float(sr)
        # Modulated bursts so visemes/RMS/gestures vary clearly over time
        env = max(0.0, math.sin(t * math.pi * 2.2))
        val = env * 0.65 * (0.6 * math.sin(2.0 * math.pi * 220.0 * t) + 0.4 * math.sin(2.0 * math.pi * 680.0 * t))
        samples.append(int(max(-32767, min(32767, val * 32767))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return path


def test_viseme_gesture_timeline_speaking_vs_silent_observer(tmp_path: Path):
    wav = _write_speech_like_wav(tmp_path / "speech.wav", duration_sec=2.0)

    speak_states, dur = compute_viseme_and_gesture_timeline(wav, fps=24.0, mood="excited", silent_observer=False)
    assert dur >= 1.9 and len(speak_states) >= 40
    assert any(s.is_speaking and s.jaw_open > 0.25 for s in speak_states)
    assert any(s.right_hand_raise > 0.25 for s in speak_states)
    assert any(s.viseme in ("aa", "ee", "oh", "fv") for s in speak_states)

    obs_states, _ = compute_viseme_and_gesture_timeline(wav, fps=24.0, mood="smile", silent_observer=True)
    # Silent observer must never open jaw as if speaking, yet still smiles/nods/reacts
    assert all(s.is_speaking is False and s.jaw_open == 0.0 and s.viseme == "rest" for s in obs_states)
    assert any(s.smile > 0.65 for s in obs_states)
    assert any(abs(s.head_pitch) > 0.02 for s in obs_states)


def test_render_3d_avatar_mp4_real_ffmpeg(tmp_path: Path):
    wav = _write_speech_like_wav(tmp_path / "aria_line.wav", duration_sec=1.5)
    out_mp4 = tmp_path / "aria_3d_test.mp4"
    res = render_3d_avatar_video(
        Avatar3DRenderRequest(
            project_id="proj_3d",
            audio_path=str(wav),
            preset_id="aria_3d",
            mood="excited",
            silent_observer=False,
            width=240,
            height=240,
            fps=20.0,
            output_path=str(out_mp4),
        )
    )
    assert out_mp4.is_file() and out_mp4.stat().st_size > 2000
    assert res.width == 240 and res.height == 240 and res.frame_count >= 25

    cap = cv2.VideoCapture(str(out_mp4))
    ok1, f1 = cap.read()
    cap.set(cv2.CAP_PROP_POS_FRAMES, 12)
    ok2, f2 = cap.read()
    cap.release()
    assert ok1 and ok2
    diff = float(np.mean(np.abs(f1.astype(np.float32) - f2.astype(np.float32))))
    assert diff > 0.4, f"Expected real 3D animation motion across frames, got diff={diff}"


def test_avatar_3d_api_and_clean_removability(tmp_path: Path):
    st = tmp_path / "st_3d"
    st.mkdir()
    settings = Settings(storage_root=str(st))
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        r_status = client.get("/api/v1/voice-studio/avatar-3d/status")
        assert r_status.status_code == 200
        body = r_status.json()
        assert body["enabled"] is True and body["removable_module"] is True

        r_presets = client.get("/api/v1/voice-studio/avatar-3d/presets")
        assert r_presets.status_code == 200
        ids = [p["preset_id"] for p in r_presets.json()]
        assert ids == ["neo_3d", "aria_3d", "zen_3d"]

        r_provs = client.get("/api/v1/voice-studio/presenter/providers")
        assert r_provs.status_code == 200
        assert any(p["provider_id"] == "cpu_3d_rig" for p in r_provs.json())

        # Verify clean fallback if the optional avatar_3d module is absent/removed
        svc = AvatarGeneratorService(settings=settings)
        with patch.dict(sys.modules, {"app.voice_studio.avatar_3d": None}):
            fallback_provs = [p.provider_id for p in svc.list_providers()]
        assert "synthetic_2d" in fallback_provs and "cpu_photo_rig" in fallback_provs
        assert "cpu_3d_rig" not in fallback_provs
        assert get_avatar_3d_capability().presets_count == len(list_3d_presets())
