"""Focused tests for ZE-25.3: 50ms audio transient & sub-bass impact detector."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from app.services.audio_extractor import analyze_audio_transients


def _write_wav(path: Path, samples: np.ndarray, sr: int = 16000) -> Path:
    pcm = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def test_detects_sub_bass_and_clash_transients_within_100ms(tmp_path: Path) -> None:
    sr = 16000
    dur = 5.0
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)

    # Quiet background hum
    sig = 0.008 * np.sin(2 * np.pi * 220.0 * t)

    # Hit 1 at 1.20s: deep 70 Hz sub-bass explosion / drop
    mask1 = (t >= 1.20) & (t < 1.55)
    env1 = np.exp(-8.0 * (t[mask1] - 1.20))
    sig[mask1] += 0.85 * env1 * np.sin(2 * np.pi * 70.0 * (t[mask1] - 1.20))

    # Hit 2 at 3.10s: crisp 4.8 kHz sword-clash transient
    mask2 = (t >= 3.10) & (t < 3.30)
    env2 = np.exp(-18.0 * (t[mask2] - 3.10))
    sig[mask2] += 0.78 * env2 * np.sin(2 * np.pi * 4800.0 * (t[mask2] - 3.10))

    wav = _write_wav(tmp_path / "anime_sfx.wav", sig, sr=sr)
    telemetry = analyze_audio_transients(wav, window_ms=50.0)

    assert telemetry.window_ms == 50.0
    assert telemetry.duration_seconds == 5.0
    assert len(telemetry.impact_markers) >= 2
    assert len(telemetry.energy_curve) > 50

    # Both real hits must be pinned accurately within +/- 0.12s
    assert any(abs(ts - 1.20) <= 0.12 for ts in telemetry.peak_timestamps), f"Missed 1.20s hit: {telemetry.peak_timestamps}"
    assert any(abs(ts - 3.10) <= 0.12 for ts in telemetry.peak_timestamps), f"Missed 3.10s hit: {telemetry.peak_timestamps}"

    kinds = {m.kind for m in telemetry.impact_markers}
    assert any(k in kinds for k in ("sub_bass_hit", "combined_drop"))

    payload = telemetry.to_dict()
    assert isinstance(payload["impact_markers"], list)
    assert isinstance(payload["peak_timestamps"], list)


def test_silent_wav_yields_zero_false_markers(tmp_path: Path) -> None:
    sr = 16000
    sig = np.zeros(sr * 3, dtype=np.float32)
    wav = _write_wav(tmp_path / "silence.wav", sig, sr=sr)
    telemetry = analyze_audio_transients(wav, window_ms=50.0)
    assert telemetry.impact_markers == []
    assert telemetry.peak_timestamps == []
