"""Tests for ZE-13.3 Capability-Gated Avatar Generator Adapter."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.media_probe import probe_media_file
from app.voice_studio.avatar_generator import AvatarGeneratorService


def _make_png_bytes(width: int = 320, height: int = 320) -> bytes:
    img = np.full((height, width, 3), (40, 50, 75), dtype=np.uint8)
    cv2.circle(img, (width // 2, height // 2), 70, (205, 185, 165), -1)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def _make_test_wav(path: Path, duration_sec: float = 1.2, sr: int = 16000) -> Path:
    n_samples = int(sr * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            env = 0.2 + 0.7 * abs(math.sin(2 * math.pi * 2.5 * i / sr))
            sample = int(max(-32767, min(32767, 16000 * env * math.sin(2 * math.pi * 220 * i / sr))))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return path


@pytest.fixture()
def isolated_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(
        environment="test",
        storage_root=storage_root,
        auto_initialize=True,
        avatar_api_url="",
        avatar_api_key="",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, settings, storage_root, tmp_path


def test_avatar_providers_and_cpu_photo_rig_pack_and_render(isolated_env):
    client, settings, storage_root, tmp_path = isolated_env

    # 1. Honest provider registry
    prov_res = client.get("/api/v1/voice-studio/presenter/providers")
    assert prov_res.status_code == 200
    provs = {p["provider_id"]: p for p in prov_res.json()}
    assert provs["synthetic_2d"]["availability_status"] == "available_verified"
    assert provs["cpu_photo_rig"]["availability_status"] == "available_verified"
    assert provs["cpu_photo_rig"]["preserves_real_face"] is True
    assert provs["byo_api"]["availability_status"] == "not_configured"
    assert provs["local_gpu_portrait"]["availability_status"] in {
        "unsupported_hardware",
        "missing_dependencies",
    }

    # 2. Create synthetic profile & generate 4-mood pack
    syn = client.post(
        "/api/v1/voice-studio/presenters",
        json={"name": "Synth Host", "source_type": "synthetic_2d", "preset_id": "nova_cyber"},
    )
    assert syn.status_code == 201
    syn_id = syn.json()["id"]

    syn_pack = client.post(f"/api/v1/voice-studio/presenters/{syn_id}/generate-pack", json={})
    assert syn_pack.status_code == 200
    assert set(syn_pack.json()["expression_urls"].keys()) == {"neutral", "smile", "serious", "excited"}
    assert syn_pack.json()["preserves_exact_pixels"] is False

    # 3. Unready BYO API / GPU provider is rejected cleanly (never silently fakes)
    byo_blocked = client.post(
        f"/api/v1/voice-studio/presenters/{syn_id}/generate-pack",
        json={"provider_id": "byo_api"},
    )
    assert byo_blocked.status_code == 400

    # 4. Create real-photo profile + upload photo + generate exact-pixel pack
    real = client.post(
        "/api/v1/voice-studio/presenters",
        json={
            "name": "Exact Photo Host",
            "source_type": "reference_photo",
            "consent_confirmed": True,
        },
    )
    assert real.status_code == 201
    real_id = real.json()["id"]

    png_bytes = _make_png_bytes(320, 320)
    up = client.post(
        f"/api/v1/voice-studio/presenters/{real_id}/reference-image",
        files={"file": ("me.png", png_bytes, "image/png")},
        data={"consent_confirmed": "true"},
    )
    assert up.status_code == 200
    sha = up.json()["profile"]["reference_image_sha256"]

    pack = client.post(
        f"/api/v1/voice-studio/presenters/{real_id}/generate-pack",
        json={"width": 320, "height": 420},
    )
    assert pack.status_code == 200
    pbody = pack.json()
    assert pbody["provider_id"] == "cpu_photo_rig"
    assert pbody["preserves_exact_pixels"] is True
    assert pbody["identity_sha256"] == sha

    served = client.get(f"/api/v1/voice-studio/presenters/{real_id}/pack/neutral")
    assert served.status_code == 200
    assert served.content[:8] == b"\x89PNG\r\n\x1a\n"

    # 5. Real FFmpeg render using cpu_photo_rig produces valid H.264/AAC MP4
    wav_path = _make_test_wav(tmp_path / "narr.wav", duration_sec=1.0)
    out_mp4 = tmp_path / "photo_rig_out.mp4"
    gen = AvatarGeneratorService(settings=settings, db_path=storage_root / "db" / "zezedit.db")
    dur = gen.render_profile_presenter(
        profile_id=real_id,
        wav_path=wav_path,
        output_mp4=out_mp4,
        mood="neutral",
        width=320,
        height=420,
        fps=24.0,
    )
    assert dur >= 0.9
    assert out_mp4.is_file()
    probe = probe_media_file(out_mp4, ffprobe_path=settings.ffprobe_path)
    assert probe.video_codec == "h264"
    assert probe.audio_codec == "aac"
    assert probe.width == 320
    assert probe.height == 420

    # 6. Tampered master photo is rejected by SHA-256 identity lock
    tampered_path = Path(pbody["expression_pack"]["neutral"]).parents[1]
    master_file = next(tampered_path.glob("master_*.png"))
    master_file.write_bytes(_make_png_bytes(320, 320) + b"tamper")
    tamper_res = client.post(
        f"/api/v1/voice-studio/presenters/{real_id}/generate-pack",
        json={},
    )
    assert tamper_res.status_code == 400
    assert "sha-256" in tamper_res.json()["detail"].lower()
