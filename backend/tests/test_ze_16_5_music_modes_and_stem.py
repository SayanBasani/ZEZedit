"""Tests for ZE-16.5: Generation-Time Music Modes & Persisted base_no_music Stem."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TimelineRenderRequest
from app.services.timeline_renderer import TimelineRenderer
from app.services.viral_assets_service import infer_target_mood


def _write_wav_to_mp3(mp3_path: Path, ffmpeg_path: str, samples: np.ndarray, sr: int = 22050) -> None:
    import wave

    wav_path = mp3_path.with_suffix(".wav")
    pcm16 = np.clip(samples * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())
    subprocess.run(
        [
            ffmpeg_path, "-y", "-i", str(wav_path),
            "-c:a", "libmp3lame", "-b:a", "128k",
            str(mp3_path), "-loglevel", "error",
        ],
        check=True,
    )
    wav_path.unlink(missing_ok=True)


def _make_action_phonk(mp3_path: Path, ffmpeg_path: str, duration: float = 12.0, sr: int = 22050) -> None:
    t = np.linspace(0, duration, int(sr * duration), endpoint=False)
    sig = np.zeros_like(t)
    beat_period = 60.0 / 112.0
    for k in range(int(duration / beat_period)):
        start = int(k * beat_period * sr)
        length = min(int(0.22 * sr), len(t) - start)
        if length <= 0:
            break
        lt = np.arange(length) / sr
        freq = 55.0 + 75.0 * np.exp(-lt * 18.0)
        sig[start : start + length] += 0.85 * np.exp(-lt * 10.0) * np.sin(2 * np.pi * freq * lt)
    _write_wav_to_mp3(mp3_path, ffmpeg_path, sig, sr=sr)


def _make_sad_ambient(mp3_path: Path, ffmpeg_path: str, duration: float = 12.0, sr: int = 22050) -> None:
    t = np.linspace(0, duration, int(sr * duration), endpoint=False)
    # Soft calm A-minor triad pad (220, 261.63, 329.63 Hz)
    sig = (
        0.18 * np.sin(2 * np.pi * 220.0 * t)
        + 0.14 * np.sin(2 * np.pi * 261.63 * t)
        + 0.12 * np.sin(2 * np.pi * 329.63 * t)
    ) * (0.75 + 0.25 * np.sin(2 * np.pi * 0.25 * t))
    _write_wav_to_mp3(mp3_path, ffmpeg_path, sig, sr=sr)


def _make_test_video(path: Path, ffmpeg_path: str, duration: float = 8.0, audio_freq: float = 880.0) -> None:
    subprocess.run(
        [
            ffmpeg_path, "-y",
            "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=24:duration={duration}",
            "-f", "lavfi", "-i", f"sine=frequency={audio_freq}:duration={duration}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k",
            str(path), "-loglevel", "error",
        ],
        check=True,
    )


def _dominant_freq_hz(audio_path: Path, ffmpeg_path: str, sr: int = 16000) -> float:
    proc = subprocess.run(
        [
            ffmpeg_path, "-i", str(audio_path),
            "-f", "f32le", "-ac", "1", "-ar", str(sr),
            "-loglevel", "error", "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    arr = np.frombuffer(proc.stdout, dtype=np.float32)
    if arr.size < 1024:
        return 0.0
    spec = np.abs(np.fft.rfft(arr[: min(arr.size, sr * 4)]))
    freqs = np.fft.rfftfreq(min(arr.size, sr * 4), d=1.0 / sr)
    return float(freqs[int(np.argmax(spec))])


def test_infer_target_mood_separates_styles_themes_and_signals():
    assert infer_target_mood(style_id="aura_sigma_freeze") == "action"
    assert infer_target_mood(style_id="twixtor_scenic_aesthetic") == "ambient"
    assert infer_target_mood(style_id="meme_card_comedy") == "comedy"
    assert infer_target_mood(style_id="multi_clip_storytelling", theme="sacrifice") == "sad"
    assert infer_target_mood(style_id="multi_clip_storytelling", context_text="romantic love couple reveal") == "romantic"
    assert (
        infer_target_mood(
            style_id="multi_clip_storytelling",
            moment_signals={"sadness": 0.9, "loneliness": 0.7},
        )
        == "sad"
    )
    assert infer_target_mood(style_id="multi_clip_storytelling", preferred_mood="suspense") == "suspense"


def test_music_modes_global_matching_pinned_hooks_and_base_stem_render(tmp_path: Path):
    storage_root = tmp_path / "st_165"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))

    action_mp3 = tmp_path / "action_phonk.mp3"
    sad_mp3 = tmp_path / "sad_ambient.mp3"
    vid_path = tmp_path / "source_clip.mp4"
    _make_action_phonk(action_mp3, settings.ffmpeg_path, duration=12.0)
    _make_sad_ambient(sad_mp3, settings.ffmpeg_path, duration=12.0)
    _make_test_video(vid_path, settings.ffmpeg_path, duration=8.0, audio_freq=880.0)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        now = "2026-12-26T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p_lib', 'Global Music Lib', '', ?, ?, 'p_lib')",
                (now, now),
            )
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p_vid', 'Video Proj', '', ?, ?, 'p_vid')",
                (now, now),
            )
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES ('vid_1', 'p_vid', 'source_clip.mp4', ?, 0, 'video', ?, 8.0, 320, 240, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (str(vid_path), vid_path.stat().st_size, now, now),
            )
            conn.execute(
                """
                INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, created_at, updated_at)
                VALUES ('run_1', 'vid_1', 'p_vid', 'completed', 'balanced', ?, ?)
                """,
                (now, now),
            )
            # 3 analyzed scenes so novelty/story planners have clean footage
            for idx, (st, et, score) in enumerate([(0.0, 2.5, 0.85), (2.5, 5.2, 0.6), (5.2, 7.8, 0.92)]):
                conn.execute(
                    """
                    INSERT INTO video_scenes (id, media_asset_id, analysis_run_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                    VALUES (?, 'vid_1', 'run_1', ?, ?, ?, ?, ?, ?)
                    """,
                    (f"sc_{idx}", idx, st, et, round((st + et) / 2.0, 3), score, now),
                )
            conn.commit()

        # Upload both tracks into p_lib (is_global=true) so p_vid tests cross-project global matching!
        with open(action_mp3, "rb") as fh:
            r_act = client.post(
                "/api/v1/projects/p_lib/music/upload",
                files={"file": ("action_phonk.mp3", fh, "audio/mpeg")},
                data={
                    "title": "Shadow Phonk Boss Drop",
                    "mood_tags": "action",
                    "tags": "phonk,fight,anime",
                    "is_global": "true",
                },
            )
        assert r_act.status_code == 201, r_act.text
        action_id = r_act.json()["id"]

        with open(sad_mp3, "rb") as fh:
            r_sad = client.post(
                "/api/v1/projects/p_lib/music/upload",
                files={"file": ("sad_ambient.mp3", fh, "audio/mpeg")},
                data={
                    "title": "Rainy Goodbye Piano",
                    "mood_tags": "sad,ambient",
                    "tags": "sad,emotional,piano",
                    "is_global": "true",
                },
            )
        assert r_sad.status_code == 201, r_sad.text
        sad_id = r_sad.json()["id"]

        # Pin a manual hook on Action track at 4.0s-9.0s
        r_hk = client.post(
            f"/api/v1/music/{action_id}/hooks",
            json={
                "label": "Boss Climax Drop",
                "start_time": 4.0,
                "end_time": 9.0,
                "mood_tag": "action",
                "prompt_note": "anime boss fight climax",
                "is_pinned": True,
            },
        )
        assert r_hk.status_code == 201, r_hk.text
        pinned_hk_id = r_hk.json()["id"]

        # 1. Cross-project global style matcher ranks Action vs Sad accurately & picks pinned hook
        m_act = client.post(
            "/api/v1/projects/p_vid/music/match-style",
            json={
                "style_id": "aura_sigma_freeze",
                "target_duration_sec": 5.0,
                "preferred_mood": "action",
                "context_text": "anime boss fight",
                "include_global": True,
            },
        ).json()
        assert m_act[0]["track_id"] == action_id
        assert m_act[0]["hook_id"] == pinned_hk_id
        assert m_act[0]["hook_is_pinned"] is True
        assert abs(m_act[0]["recommended_start_time"] - 4.0) < 0.05

        m_sad = client.post(
            "/api/v1/projects/p_vid/music/match-style",
            json={
                "style_id": "emotional_montage",
                "target_duration_sec": 5.0,
                "preferred_mood": "sad",
                "include_global": True,
            },
        ).json()
        assert m_sad[0]["track_id"] == sad_id

        # 2. music_mode='none' strips music even if caller sent music_track_id
        r_none = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "p_vid",
                "media_asset_ids": ["vid_1"],
                "primary_style_id": "multi_clip_storytelling",
                "music_mode": "none",
                "music_track_id": action_id,
                "target_duration_sec": 5.0,
                "canvas_width": 320,
                "canvas_height": 240,
                "avoid_prior_segments": False,
            },
        )
        assert r_none.status_code == 200, r_none.text
        d_none = r_none.json()
        assert d_none["music_mode_used"] == "none"
        assert d_none["plan"]["music_media_id"] is None
        assert d_none["plan"]["music_mode"] == "none"

        # 3. music_mode='specific' without music_track_id is rejected
        r_bad = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "p_vid",
                "media_asset_ids": ["vid_1"],
                "primary_style_id": "multi_clip_storytelling",
                "music_mode": "specific",
                "target_duration_sec": 5.0,
            },
        )
        assert r_bad.status_code == 400

        # 4. music_mode='auto' independently matches action track + pinned hook
        r_auto1 = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "p_vid",
                "media_asset_ids": ["vid_1"],
                "primary_style_id": "multi_clip_storytelling",
                "theme": "revenge",
                "music_mode": "auto",
                "target_duration_sec": 5.0,
                "canvas_width": 320,
                "canvas_height": 240,
                "overrides": {"preserve_original_audio": True},
                "avoid_prior_segments": False,
            },
        )
        assert r_auto1.status_code == 200, r_auto1.text
        d_auto1 = r_auto1.json()
        assert d_auto1["music_mode_used"] == "auto"
        assert d_auto1["matched_music"]["track_id"] == action_id
        assert d_auto1["plan"]["music_hook_id"] == pinned_hk_id
        assert abs(d_auto1["plan"]["music_start_time"] - 4.0) < 0.05

        # 5. Soft batch diversity penalty nudges second auto-match call to sad track when excluded
        r_auto2 = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "p_vid",
                "media_asset_ids": ["vid_1"],
                "primary_style_id": "emotional_montage",
                "theme": "sadness",
                "music_mode": "auto",
                "exclude_music_track_ids": [action_id],
                "target_duration_sec": 5.0,
                "canvas_width": 320,
                "canvas_height": 240,
                "avoid_prior_segments": False,
            },
        )
        assert r_auto2.status_code == 200, r_auto2.text
        assert r_auto2.json()["matched_music"]["track_id"] == sad_id

        # 6. Real FFmpeg TimelineRenderer pass: BGM + source audio -> persists isolated base_no_music stem!
        renderer = TimelineRenderer(settings=settings, db_path=db_path)
        small_preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
            update={"target_width": 320, "target_height": 240, "fps": 24}
        )

        # 6a. With BGM + preserved source audio (880 Hz source tone vs 55 Hz bass pulse)
        tl_auto_id = d_auto1["plan"]["timeline_id"]
        job_auto = renderer.jobs.create_job(
            job_type="timeline_render",
            project_id="p_vid",
            media_asset_id="vid_1",
            input_config={"timeline_id": tl_auto_id, "preset_id": small_preset.preset_id, "title": "Auto BGM Test"},
        )
        renderer._execute_timeline_render(
            job_auto.id,
            "p_vid",
            tl_auto_id,
            small_preset,
            TimelineRenderRequest(preset_id=small_preset.preset_id, include_audio=True),
        )
        j_auto_done = renderer.jobs.get_job(job_auto.id)
        assert j_auto_done.status == "completed", j_auto_done.error_message
        exp_auto_id = j_auto_done.result_metadata["export_id"]

        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            exp_row = conn.execute("SELECT audio_config_json, output_path FROM exports WHERE id = ?", (exp_auto_id,)).fetchone()
        acfg = json.loads(exp_row["audio_config_json"])
        assert acfg["music_mode"] == "auto"
        assert acfg["music_track_id"] == action_id
        assert acfg["music_hook_id"] == pinned_hk_id
        assert acfg["has_base_no_music_stem"] is True
        stem_path = Path(acfg["base_no_music_stem_path"])
        assert stem_path.is_file() and stem_path.stat().st_size > 1000
        # Stem must carry the 880 Hz source audio, NOT the 55 Hz phonk bass!
        dom_hz = _dominant_freq_hz(stem_path, settings.ffmpeg_path)
        assert 820.0 <= dom_hz <= 940.0, f"Expected ~880 Hz source tone in base_no_music stem, got {dom_hz:.1f} Hz"

        # 6b. Without BGM (music_mode='none') -> post-render stream-copy stem saved cleanly
        tl_none_id = d_none["plan"]["timeline_id"]
        job_none = renderer.jobs.create_job(
            job_type="timeline_render",
            project_id="p_vid",
            media_asset_id="vid_1",
            input_config={"timeline_id": tl_none_id, "preset_id": small_preset.preset_id, "title": "No BGM Test"},
        )
        renderer._execute_timeline_render(
            job_none.id,
            "p_vid",
            tl_none_id,
            small_preset,
            TimelineRenderRequest(preset_id=small_preset.preset_id, include_audio=True),
        )
        j_none_done = renderer.jobs.get_job(job_none.id)
        assert j_none_done.status == "completed", j_none_done.error_message
        exp_none_id = j_none_done.result_metadata["export_id"]
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            exp_none_row = conn.execute("SELECT audio_config_json FROM exports WHERE id = ?", (exp_none_id,)).fetchone()
        acfg_none = json.loads(exp_none_row["audio_config_json"])
        assert acfg_none["music_mode"] == "none"
        assert acfg_none["has_base_no_music_stem"] is True
        assert Path(acfg_none["base_no_music_stem_path"]).is_file()

        # 6c. BGM-only timeline (preserve_original_audio=False -> null_stem_idx fallback branch!)
        r_silent = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "p_vid",
                "media_asset_ids": ["vid_1"],
                "primary_style_id": "multi_clip_storytelling",
                "music_mode": "specific",
                "music_track_id": sad_id,
                "target_duration_sec": 4.0,
                "canvas_width": 320,
                "canvas_height": 240,
                "overrides": {"preserve_original_audio": False},
                "avoid_prior_segments": False,
            },
        )
        assert r_silent.status_code == 200, r_silent.text
        tl_sil_id = r_silent.json()["plan"]["timeline_id"]
        job_sil = renderer.jobs.create_job(
            job_type="timeline_render",
            project_id="p_vid",
            media_asset_id="vid_1",
            input_config={"timeline_id": tl_sil_id, "preset_id": small_preset.preset_id, "title": "BGM Only Test"},
        )
        renderer._execute_timeline_render(
            job_sil.id,
            "p_vid",
            tl_sil_id,
            small_preset,
            TimelineRenderRequest(preset_id=small_preset.preset_id, include_audio=True),
        )
        j_sil_done = renderer.jobs.get_job(job_sil.id)
        assert j_sil_done.status == "completed", j_sil_done.error_message
        exp_sil_id = j_sil_done.result_metadata["export_id"]
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            exp_sil_row = conn.execute("SELECT audio_config_json FROM exports WHERE id = ?", (exp_sil_id,)).fetchone()
        acfg_sil = json.loads(exp_sil_row["audio_config_json"])
        assert acfg_sil["music_mode"] == "specific"
        assert acfg_sil["has_base_no_music_stem"] is True
        assert Path(acfg_sil["base_no_music_stem_path"]).is_file()
