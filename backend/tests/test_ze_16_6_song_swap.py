"""Tests for ZE-16.6: Instant Post-Generation Song Swapper (-c:v copy bit-exact video copy)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import wave
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TimelineRenderRequest
from app.services.timeline_renderer import TimelineRenderer


def _write_tone_mp3(path: Path, ffmpeg_path: str, samples: np.ndarray, sr: int = 22050) -> None:
    wav_path = path.with_suffix(".wav")
    pcm = np.clip(samples * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    subprocess.run(
        [ffmpeg_path, "-y", "-i", str(wav_path), "-c:a", "libmp3lame", "-b:a", "128k", str(path), "-loglevel", "error"],
        check=True,
    )
    wav_path.unlink(missing_ok=True)


def _video_stream_md5(mp4_path: Path, ffmpeg_path: str) -> str:
    proc = subprocess.run(
        [ffmpeg_path, "-i", str(mp4_path), "-map", "0:v:0", "-c", "copy", "-f", "md5", "-", "-loglevel", "error"],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _dominant_freq_hz(media_path: Path, ffmpeg_path: str, sr: int = 16000) -> float:
    proc = subprocess.run(
        [ffmpeg_path, "-i", str(media_path), "-vn", "-f", "f32le", "-ac", "1", "-ar", str(sr), "-loglevel", "error", "pipe:1"],
        capture_output=True,
        check=True,
    )
    arr = np.frombuffer(proc.stdout, dtype=np.float32)
    chunk = arr[: min(arr.size, sr * 4)]
    spec = np.abs(np.fft.rfft(chunk))
    freqs = np.fft.rfftfreq(len(chunk), d=1.0 / sr)
    return float(freqs[int(np.argmax(spec))])


def test_instant_song_swap_copies_video_bitexact_and_cleans_stem_on_delete(tmp_path: Path):
    storage_root = tmp_path / "st_166"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    sr = 22050
    dur = 10.0
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)

    # Track A: punchy 112 BPM bass pulse (action)
    sig_a = np.zeros_like(t)
    bp = 60.0 / 112.0
    for k in range(int(dur / bp)):
        s = int(k * bp * sr)
        n = min(int(0.2 * sr), len(t) - s)
        if n <= 0:
            break
        lt = np.arange(n) / sr
        sig_a[s : s + n] += 0.85 * np.exp(-lt * 10.0) * np.sin(2 * np.pi * (55.0 + 60.0 * np.exp(-lt * 16.0)) * lt)

    # Track B: pure calm 440 Hz tone (distinct from 880 Hz source tone & 55 Hz bass)
    sig_b = 0.65 * np.sin(2 * np.pi * 440.0 * t)

    mp3_a = tmp_path / "track_a_phonk.mp3"
    mp3_b = tmp_path / "track_b_440.mp3"
    vid_path = tmp_path / "src_880.mp4"
    _write_tone_mp3(mp3_a, settings.ffmpeg_path, sig_a, sr)
    _write_tone_mp3(mp3_b, settings.ffmpeg_path, sig_b, sr)

    subprocess.run(
        [
            settings.ffmpeg_path, "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=6",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k",
            str(vid_path), "-loglevel", "error",
        ],
        check=True,
    )

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        now = "2026-12-26T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p_vid', 'Swap Proj', '', ?, ?, 'p_vid')",
                (now, now),
            )
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES ('vid_1', 'p_vid', 'src_880.mp4', ?, 0, 'video', ?, 6.0, 320, 240, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (str(vid_path), vid_path.stat().st_size, now, now),
            )
            conn.execute(
                "INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, created_at, updated_at) VALUES ('run_1', 'vid_1', 'p_vid', 'completed', 'balanced', ?, ?)",
                (now, now),
            )
            conn.execute(
                "INSERT INTO video_scenes (id, media_asset_id, analysis_run_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES ('sc_0', 'vid_1', 'run_1', 0, 0.0, 5.0, 2.5, 0.85, ?)",
                (now,),
            )
            conn.commit()

        with open(mp3_a, "rb") as fh:
            id_a = client.post(
                "/api/v1/projects/p_vid/music/upload",
                files={"file": ("track_a_phonk.mp3", fh, "audio/mpeg")},
                data={"title": "Phonk Action", "mood_tags": "action", "is_global": "true"},
            ).json()["id"]
        with open(mp3_b, "rb") as fh:
            id_b = client.post(
                "/api/v1/projects/p_vid/music/upload",
                files={"file": ("track_b_440.mp3", fh, "audio/mpeg")},
                data={"title": "Calm 440 Tone", "mood_tags": "sad,ambient", "is_global": "true"},
            ).json()["id"]

        client.post(
            f"/api/v1/music/{id_b}/hooks",
            json={"label": "Pure Hook", "start_time": 2.0, "end_time": 7.0, "mood_tag": "sad", "is_pinned": True},
        )

        gen = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "p_vid",
                "media_asset_ids": ["vid_1"],
                "primary_style_id": "multi_clip_storytelling",
                "music_mode": "specific",
                "music_track_id": id_a,
                "target_duration_sec": 4.5,
                "canvas_width": 320,
                "canvas_height": 240,
                "overrides": {"preserve_original_audio": True},
                "avoid_prior_segments": False,
            },
        )
        assert gen.status_code == 200, gen.text
        tl_id = gen.json()["plan"]["timeline_id"]

        renderer = TimelineRenderer(settings=settings, db_path=db_path)
        preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(update={"target_width": 320, "target_height": 240, "fps": 24})
        job = renderer.jobs.create_job(
            job_type="timeline_render",
            project_id="p_vid",
            media_asset_id="vid_1",
            input_config={"timeline_id": tl_id, "preset_id": preset.preset_id, "title": "Swap Target"},
        )
        renderer._execute_timeline_render(
            job.id, "p_vid", tl_id, preset, TimelineRenderRequest(preset_id=preset.preset_id, include_audio=True)
        )
        j_done = renderer.jobs.get_job(job.id)
        assert j_done.status == "completed", j_done.error_message
        exp_id = j_done.result_metadata["export_id"]
        exp_path = Path(j_done.result_metadata["output_path"])
        orig_md5 = _video_stream_md5(exp_path, settings.ffmpeg_path)

        # 1. Suggestions endpoint returns ranked tracks + hooks + stem readiness
        r_sug = client.get(f"/api/v1/projects/p_vid/exports/{exp_id}/swap-song/suggestions")
        assert r_sug.status_code == 200, r_sug.text
        sug_data = r_sug.json()
        assert sug_data["has_base_no_music_stem"] is True
        assert {s["track_id"] for s in sug_data["suggestions"]} == {id_a, id_b}
        assert len(sug_data["hooks_by_track"][id_b]) >= 1
        stem_path = Path(sug_data["current_audio"]["base_no_music_stem_path"])
        assert stem_path.is_file()

        # 2. Swap to Track B with base_audio_volume=0.0 -> audio MUST be ~440 Hz and video MD5 bit-exact!
        r_sw1 = client.post(
            f"/api/v1/projects/p_vid/exports/{exp_id}/swap-song",
            json={
                "music_track_id": id_b,
                "music_volume": 0.9,
                "base_audio_volume": 0.0,
                "ducking_enabled": False,
            },
        )
        assert r_sw1.status_code == 200, r_sw1.text
        d_sw1 = r_sw1.json()
        assert d_sw1["video_copied"] is True
        assert d_sw1["audio_config"]["music_mode"] == "swapped"
        assert d_sw1["audio_config"]["music_track_id"] == id_b
        assert d_sw1["audio_config"]["swap_count"] == 1
        assert _video_stream_md5(exp_path, settings.ffmpeg_path) == orig_md5
        hz_b = _dominant_freq_hz(exp_path, settings.ffmpeg_path)
        assert 420.0 <= hz_b <= 460.0, f"Expected ~440 Hz after swap, got {hz_b:.1f} Hz"

        # 3. Swap again WITH base audio + sidechain ducking -> video MD5 still bit-exact!
        r_sw2 = client.post(
            f"/api/v1/projects/p_vid/exports/{exp_id}/swap-song",
            json={
                "music_track_id": id_b,
                "music_volume": 0.35,
                "base_audio_volume": 1.0,
                "ducking_enabled": True,
            },
        )
        assert r_sw2.status_code == 200, r_sw2.text
        assert r_sw2.json()["audio_config"]["swap_count"] == 2
        assert _video_stream_md5(exp_path, settings.ffmpeg_path) == orig_md5

        # 4. Remove music -> restores pure 880 Hz immutable base_no_music stem, video MD5 still bit-exact!
        r_rm = client.post(
            f"/api/v1/projects/p_vid/exports/{exp_id}/swap-song",
            json={"remove_music": True},
        )
        assert r_rm.status_code == 200, r_rm.text
        assert r_rm.json()["audio_config"]["music_mode"] == "none"
        assert _video_stream_md5(exp_path, settings.ffmpeg_path) == orig_md5
        hz_base = _dominant_freq_hz(exp_path, settings.ffmpeg_path)
        assert 820.0 <= hz_base <= 940.0, f"Expected ~880 Hz after removing music, got {hz_base:.1f} Hz"

        # 5. Delete export -> cleans up immutable _stems/{exp_id}_base_no_music.m4a too
        r_del = client.delete(f"/api/v1/projects/p_vid/exports/{exp_id}")
        assert r_del.status_code == 200
        assert not exp_path.exists()
        assert not stem_path.exists()
