"""Tests for ZE-18.1: Offline Kokoro-82M ONNX runtime, weights manifest, voice catalog & CPU synthesis."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from app.core.config import Settings
from app.voice_studio.tts_service import (
    KOKORO_VOICE_CATALOG,
    KokoroOnnxSlotProvider,
    _split_kokoro_pause_chunks,
    verify_kokoro_weights,
)


def _wav_stats(path: Path) -> tuple[float, int, float]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
    return n / float(max(1, sr)), sr, rms


def test_split_kokoro_pause_chunks():
    chunks = _split_kokoro_pause_chunks("Wait for it. [pause 350ms] Now watch this flash! [pause 0.5s] Incredible.")
    assert len(chunks) == 3
    assert chunks[0] == ("Wait for it.", 0.35)
    assert chunks[1] == ("Now watch this flash!", 0.5)
    assert chunks[2] == ("Incredible.", 0.0)


def test_kokoro_weights_and_voice_catalog_real():
    real_settings = Settings(storage_root=r"D:\ZezEdit\storage")
    weights_dir = Path(real_settings.storage_root) / "models" / "tts" / "kokoro"
    status = verify_kokoro_weights(weights_dir)
    assert status["ready"] is True, f"Kokoro weights missing: {status}"
    assert status["manifest"] is not None
    assert "kokoro-v1.0.onnx" in status["manifest"]["files"]
    assert "voices-v1.0.bin" in status["manifest"]["files"]

    prov = KokoroOnnxSlotProvider(real_settings)
    cap = prov.detect()
    assert cap.availability_status == "available_verified"
    assert cap.requires_network is False
    assert cap.quality_tier == "neural"
    assert len(cap.voices) == len(KOKORO_VOICE_CATALOG)
    genders = {v.gender for v in cap.voices}
    assert "male" in genders and "female" in genders


def test_kokoro_offline_synthesis_male_and_female(tmp_path: Path):
    real_settings = Settings(storage_root=r"D:\ZezEdit\storage")
    prov = KokoroOnnxSlotProvider(real_settings)

    male_wav = tmp_path / "male_michael.wav"
    v_m, sr_m = prov.synthesize(
        text="Watch closely. [pause 300ms] That strike changed the entire fight.",
        output_wav=male_wav,
        voice_id="am_michael",
        speaking_rate=1.0,
        delivery_style="dramatic",
        pronunciation_map={},
    )
    dur_m, f_sr_m, rms_m = _wav_stats(male_wav)
    assert v_m == "am_michael" and sr_m == 24000 and f_sr_m == 24000
    assert dur_m > 2.2 and rms_m > 0.02

    female_wav = tmp_path / "female_heart.wav"
    v_f, sr_f = prov.synthesize(
        text="You will not believe what happens next in this scene!",
        output_wav=female_wav,
        voice_id="af_heart",
        speaking_rate=1.0,
        delivery_style="excited",
        pronunciation_map={},
    )
    dur_f, f_sr_f, rms_f = _wav_stats(female_wav)
    assert v_f == "af_heart" and sr_f == 24000 and f_sr_f == 24000
    assert dur_f > 1.8 and rms_f > 0.02
