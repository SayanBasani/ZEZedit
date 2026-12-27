"""Tests for ZE-16.2: Multi-Mood Classifier, Bar-Quality Dip-Skipping Hook Detector & Persisted DSP Columns."""

from __future__ import annotations

import sqlite3
import subprocess
import wave
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.music_analyzer import analyze_pcm_signal, detect_bar_quality_hooks


def _write_wav(path: Path, samples: np.ndarray, sr: int = 22050) -> None:
    pcm = (np.clip(samples, -0.98, 0.98) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def test_bar_quality_hooks_skip_dead_middle_dips():
    """Strong bars 0-8s, dead dip 8-16s, strong bars 16-24s -> top hooks must skip the 8-16s dip."""
    sr = 22050
    dur = 24.0
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / sr
    sig = np.zeros(n, dtype=np.float32)

    # Strong 120 BPM kicks in [0..8s] and [16..24s], near-silent weak pad in [8..16s]
    beat_sec = 0.5
    t_b = np.arange(int(0.18 * sr), dtype=np.float32) / sr
    kick = 0.9 * np.exp(-t_b * 14.0) * np.sin(2.0 * np.pi * (55.0 + 80.0 * np.exp(-t_b * 30.0)) * t_b)
    for k in range(int(dur / beat_sec)):
        bt = k * beat_sec
        if 8.0 <= bt < 16.0:
            continue
        i0 = int(bt * sr)
        i1 = min(n, i0 + kick.size)
        sig[i0:i1] += kick[: i1 - i0]
    sig += 0.03 * np.sin(2.0 * np.pi * 220.0 * t)

    res = analyze_pcm_signal(np.clip(sig, -1.0, 1.0), sample_rate=sr)
    hooks = res["hooks"]
    assert len(hooks) >= 2
    top = hooks[0]
    assert top["dip_ratio"] < 0.25, f"Top hook should avoid dips: {top}"
    # Top hook must be mostly inside [0..8.5] or [15.5..24.0], NOT centered inside [9..15]
    mid_top = (top["start_time"] + top["end_time"]) * 0.5
    assert mid_top <= 8.5 or mid_top >= 15.5, f"Top hook wrongly centered in dip: {top}"
    # Mood scores contain all 8 moods in [0..1]
    moods = res["mood_scores"]
    assert set(moods.keys()) == {"action", "sad", "romantic", "suspense", "dramatic", "comedy", "nostalgic", "ambient"}
    assert all(0.0 <= v <= 1.0 for v in moods.values())


def test_multimood_distinguishes_action_vs_calm_sad():
    sr = 22050
    dur = 12.0
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / sr

    # Action: heavy 140 BPM bass kicks + drop
    act = np.zeros(n, dtype=np.float32)
    t_b = np.arange(int(0.16 * sr), dtype=np.float32) / sr
    kick = 0.92 * np.exp(-t_b * 12.0) * np.sin(2.0 * np.pi * (52.0 + 95.0 * np.exp(-t_b * 28.0)) * t_b)
    for k in range(int(dur / (60.0 / 140.0))):
        i0 = int(k * (60.0 / 140.0) * sr)
        i1 = min(n, i0 + kick.size)
        gain = 0.35 if i0 < 4 * sr else 1.0
        act[i0:i1] += kick[: i1 - i0] * gain

    # Calm / Sad minor triad bed (A minor: 220, 261.63, 329.63 Hz), soft dynamics
    sad = 0.14 * (
        np.sin(2.0 * np.pi * 220.0 * t)
        + 0.8 * np.sin(2.0 * np.pi * 261.63 * t)
        + 0.7 * np.sin(2.0 * np.pi * 329.63 * t)
    )

    r_act = analyze_pcm_signal(np.clip(act, -1.0, 1.0), sample_rate=sr)
    r_sad = analyze_pcm_signal(np.clip(sad, -1.0, 1.0), sample_rate=sr)
    assert r_act["mood_scores"]["action"] > r_sad["mood_scores"]["action"]
    assert r_sad["mood_scores"]["sad"] > r_act["mood_scores"]["sad"]
    assert r_act["audio_profile"]["bass_energy_ratio"] > r_sad["audio_profile"]["bass_energy_ratio"]


def test_persisted_dsp_cache_and_manual_hook_preservation(tmp_path: Path):
    storage_root = tmp_path / "st_162"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    wav_p = tmp_path / "phonk_bars.wav"
    sr = 22050
    dur = 16.0
    n = int(sr * dur)
    sig = np.zeros(n, dtype=np.float32)
    t_b = np.arange(int(0.2 * sr), dtype=np.float32) / sr
    kick = 0.88 * np.exp(-t_b * 12.0) * np.sin(2.0 * np.pi * (55.0 + 90.0 * np.exp(-t_b * 28.0)) * t_b)
    for k in range(int(dur / (60.0 / 112.0))):
        i0 = int(k * (60.0 / 112.0) * sr)
        i1 = min(n, i0 + kick.size)
        sig[i0:i1] += kick[: i1 - i0]
    _write_wav(wav_p, sig, sr=sr)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        now = "2026-12-26T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p1', 'P1', '', ?, ?, 'p1')",
                (now, now),
            )
            conn.commit()

        with open(wav_p, "rb") as fh:
            r_up = client.post(
                "/api/v1/projects/p1/music/upload",
                files={"file": ("phonk_bars.wav", fh, "audio/wav")},
                data={"title": "Phonk Drop 112"},
            )
        assert r_up.status_code == 201, r_up.text
        tid = r_up.json()["id"]

        # Fresh analysis
        a1 = client.post(f"/api/v1/music/{tid}/analyze?window_duration=8.0").json()
        assert a1["is_cached"] is False
        assert a1["audio_profile"]["bass_energy_ratio"] > 0.50
        assert len(a1["hooks"]) >= 1
        assert len(a1["mood_scores"]) == 8

        # Cached analysis MUST return IDENTICAL bass_energy_ratio, mood_scores, and hooks (fixes ZE-15.7 cache drift!)
        a2 = client.post(f"/api/v1/music/{tid}/analyze?window_duration=8.0").json()
        assert a2["is_cached"] is True
        assert a2["audio_profile"]["bass_energy_ratio"] == a1["audio_profile"]["bass_energy_ratio"]
        assert a2["mood_scores"] == a1["mood_scores"]
        assert a2["hooks"] == a1["hooks"]

        # Insert a manual pinned hook, then force_refresh AI analysis -> manual hook MUST survive!
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO music_hooks (id, music_track_id, source, label, start_time, end_time, mood_tag, prompt_note, is_pinned, created_at, updated_at)
                VALUES ('hk_manual_1', ?, 'manual', 'User Favorite Drop', 4.0, 9.5, 'action', 'Use for climax', 1, ?, ?)
                """,
                (tid, now, now),
            )
            conn.commit()

        a3 = client.post(f"/api/v1/music/{tid}/analyze?window_duration=8.0&force_refresh=true").json()
        assert a3["is_cached"] is False
        with sqlite3.connect(db_path) as conn:
            manual_rows = conn.execute("SELECT id, label FROM music_hooks WHERE music_track_id = ? AND source = 'manual'", (tid,)).fetchall()
            ai_rows = conn.execute("SELECT id FROM music_hooks WHERE music_track_id = ? AND source = 'ai'", (tid,)).fetchall()
        assert manual_rows == [("hk_manual_1", "User Favorite Drop")]
        assert len(ai_rows) >= 1
