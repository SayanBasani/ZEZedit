"""Tests for ZE-13.4 Reference Voice Upload, Acoustic Analysis & Authorized Clone Slot."""

from __future__ import annotations

import io
import math
import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _make_pitched_wav_bytes(freq_hz: float, duration_sec: float = 2.5, sr: int = 16000) -> bytes:
    """Create a realistic voiced speech-modulated tone WAV with harmonics at freq_hz."""
    n = int(sr * duration_sec)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            t = i / sr
            # Modulate amplitude ~3 Hz like syllables
            env = 0.25 + 0.7 * max(0.0, math.sin(2.0 * math.pi * 2.4 * t))
            sig = (
                0.65 * math.sin(2.0 * math.pi * freq_hz * t)
                + 0.25 * math.sin(2.0 * math.pi * (freq_hz * 2.0) * t)
                + 0.10 * math.sin(2.0 * math.pi * (freq_hz * 3.0) * t)
            )
            sample = int(max(-32767, min(32767, 15000 * env * sig)))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


@pytest.fixture()
def isolated_client(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(
        environment="test",
        storage_root=storage_root,
        auto_initialize=True,
        voice_clone_api_url="",
        voice_clone_api_key="",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, storage_root


def test_byo_voice_clone_honestly_gated(isolated_client):
    client, _ = isolated_client
    res = client.get("/api/v1/voice-studio/tts/providers")
    assert res.status_code == 200
    provs = {p["provider_id"]: p for p in res.json()}
    assert "byo_voice_clone" in provs
    assert provs["byo_voice_clone"]["availability_status"] == "not_configured"

    proj = client.post("/api/v1/projects", json={"name": "Clone Gate Project"}).json()["id"]
    blocked = client.post(
        "/api/v1/voice-studio/tts/synthesize",
        json={"project_id": proj, "text": "Testing unauthorized clone.", "provider_id": "byo_voice_clone"},
    )
    assert blocked.status_code in {400, 422}


def test_reference_voice_analysis_consent_and_auto_match(isolated_client):
    client, storage_root = isolated_client
    proj_id = client.post("/api/v1/projects", json={"name": "Voice Analysis Project"}).json()["id"]

    low_wav = _make_pitched_wav_bytes(freq_hz=120.0, duration_sec=2.5)
    high_wav = _make_pitched_wav_bytes(freq_hz=240.0, duration_sec=2.5)

    # 1. Unsupported extension rejected
    bad_ext = client.post(
        "/api/v1/voice-studio/profiles/analyze-reference",
        data={"project_id": proj_id},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad_ext.status_code == 400

    # 2. Save without explicit authorization rejected
    no_auth = client.post(
        "/api/v1/voice-studio/profiles/analyze-reference",
        data={
            "project_id": proj_id,
            "save_profile": "true",
            "name": "Unauthorized Voice",
            "owner_authorized": "false",
            "authorization_note": "",
        },
        files={"file": ("voice.wav", low_wav, "audio/wav")},
    )
    assert no_auth.status_code == 400
    assert "authorization" in no_auth.json()["detail"].lower()

    # 3. High-pitch analysis-only works cleanly without persisting
    high_res = client.post(
        "/api/v1/voice-studio/profiles/analyze-reference",
        data={"project_id": proj_id, "save_profile": "false"},
        files={"file": ("high.wav", high_wav, "audio/wav")},
    )
    assert high_res.status_code == 200
    high_body = high_res.json()
    assert high_body["voice_profile_id"] is None
    assert high_body["estimated_pitch_hz"] is not None
    assert 220.0 <= high_body["estimated_pitch_hz"] <= 260.0
    assert high_body["pitch_band"] == "high"
    assert high_body["recommended_gender_hint"] == "female"

    # 4. Low-pitch authorized save persists voice_profiles + analysis.json + media_assets
    low_res = client.post(
        "/api/v1/voice-studio/profiles/analyze-reference",
        data={
            "project_id": proj_id,
            "save_profile": "true",
            "name": "Owner Narrator",
            "owner_authorized": "true",
            "authorization_note": "I own this voice sample.",
        },
        files={"file": ("low.wav", low_wav, "audio/wav")},
    )
    assert low_res.status_code == 200
    low_body = low_res.json()
    vp_id = low_body["voice_profile_id"]
    assert vp_id is not None
    assert low_body["media_asset_id"] is not None
    assert 105.0 <= low_body["estimated_pitch_hz"] <= 135.0
    assert low_body["pitch_band"] == "low"
    assert low_body["recommended_gender_hint"] == "male"
    assert (storage_root / "voice_references" / vp_id / "analysis.json").is_file()

    # 5. Stored acoustic analysis endpoint returns exact data
    fetched = client.get(f"/api/v1/voice-studio/profiles/{vp_id}/analysis")
    assert fetched.status_code == 200
    assert fetched.json()["reference_sha256"] == low_body["reference_sha256"]

    # 6. Link voice profile to a presenter profile and auto-match TTS voice
    prs = client.post(
        "/api/v1/voice-studio/presenters",
        json={
            "project_id": proj_id,
            "name": "Host Linked",
            "source_type": "synthetic_2d",
            "linked_voice_profile_id": vp_id,
        },
    )
    assert prs.status_code == 201
    prs_id = prs.json()["id"]

    matched = client.post(
        "/api/v1/voice-studio/tts/auto-match",
        json={"project_id": proj_id, "presenter_profile_id": prs_id},
    )
    assert matched.status_code == 200
    mbody = matched.json()
    assert mbody["used_reference_voice"] is True
    assert mbody["acoustic_profile"]["voice_profile_id"] == vp_id
    assert mbody["provider_id"] in {"windows_sapi", "ffmpeg_flite"}
    assert mbody["speaking_rate"] > 0.5
