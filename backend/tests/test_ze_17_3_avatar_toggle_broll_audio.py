"""Tests for ZE-17.3: Avatar ON/OFF toggle, upgraded studio presenter visuals, clean B-roll filter, and balanced audio."""

from __future__ import annotations

import math
import sqlite3
import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TrackSubtype
from app.services.creative_style_planner import (
    CoreStylePlannerService,
    CreativeGenerateRequest,
    filter_clean_broll_moments,
    score_broll_frame_cleanliness,
)
from app.services.style_registry import StyleRegistry
from app.services.timeline_renderer import TimelineRenderer
from app.services.universal_moment_index import MomentIndexEntry
from app.voice_studio.avatar_presenter import render_synthetic_presenter_video


def _make_speech_like_wav(path: Path, duration: float = 2.4, sr: int = 16000) -> None:
    n = int(duration * sr)
    samples = []
    for i in range(n):
        t = i / sr
        # Pulsing envelope simulating speech syllables
        env = 0.0 if (0.8 < t < 1.05) else (0.55 + 0.45 * abs(math.sin(t * 7.5)))
        val = env * 0.45 * math.sin(2.0 * math.pi * 220.0 * t)
        samples.append(int(max(-32767, min(32767, val * 32767))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(np.array(samples, dtype=np.int16).tobytes())


def _make_mixed_brightness_mp4(path: Path, ffmpeg_path: str) -> None:
    """Create a 9s video: 0-3s pure black/dark corridor, 3-9s bright colorful test pattern + 330Hz tone."""
    cmd = [
        ffmpeg_path, "-y",
        "-f", "lavfi", "-i", "color=c=0x08080a:s=640x360:d=3.0:r=24",
        "-f", "lavfi", "-i", "testsrc2=duration=6.0:size=640x360:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=330:duration=9.0",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
        "-map", "[v]", "-map", "2:a",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(path), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)


def _seed_project(db_path: Path, media_path: Path, duration: float = 9.0) -> tuple[str, str]:
    pid = "proj_ze173"
    mid = "med_ze173"
    run_id = "run_ze173"
    now = "2026-12-27T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, "ZE-17.3 Test", "", now, now, pid),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', ?, ?, 640, 360, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (mid, pid, media_path.name, str(media_path), media_path.stat().st_size, duration, now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', ?, ?)",
            (run_id, pid, mid, now, now),
        )
        for idx, (st, et) in enumerate([(0.0, 2.8), (3.0, 5.9), (6.0, 8.9)]):
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"sc_{idx}", run_id, mid, idx, st, et, (st + et) * 0.5, 0.9 - idx * 0.05, now),
            )
        conn.commit()
    return pid, mid


def test_style_registry_commentary_audio_defaults():
    reg = StyleRegistry()
    for style_id in ("ai_voice_commentary", "ai_avatar_presenter", "split_commentary_presenter"):
        spec = reg.get_style(style_id)
        assert spec.defaults.preserve_original_audio is True, f"{style_id} must preserve original B-roll audio"
        assert spec.defaults.music_ducking_enabled is True
        assert spec.defaults.subtitles_enabled is False
    assert "avatar_enabled" in reg.get_style("split_commentary_presenter").user_options
    assert "avatar_enabled" in reg.get_style("ai_avatar_presenter").user_options


def test_upgraded_studio_presenter_visuals(tmp_path: Path):
    wav = tmp_path / "vo.wav"
    out = tmp_path / "presenter.mp4"
    _make_speech_like_wav(wav, duration=1.8)
    dur = render_synthetic_presenter_video(
        wav_path=wav,
        output_mp4=out,
        presenter_id="maya_creator",
        mood="smile",
        width=360,
        height=320,
        fps=24.0,
    )
    assert out.is_file() and out.stat().st_size > 10000
    assert dur >= 1.5

    cap = cv2.VideoCapture(str(out))
    ok1, f1 = cap.read()
    cap.set(cv2.CAP_PROP_POS_FRAMES, 10)
    ok2, f2 = cap.read()
    cap.release()
    assert ok1 and ok2 and f1 is not None and f2 is not None
    # Upgraded gradient backdrop should have smooth luminance depth (not a flat uniform color)
    top_corner = float(np.mean(f1[:20, :20]))
    bot_corner = float(np.mean(f1[-20:, -20:]))
    assert abs(top_corner - bot_corner) > 2.0
    # Lip-sync / head sway should produce measurable motion across speaking frames
    assert float(np.mean(np.abs(f1.astype(np.float32) - f2.astype(np.float32)))) > 0.35


def test_broll_cleanliness_scoring_and_filtering(tmp_path: Path):
    black = np.full((180, 320, 3), 8, dtype=np.uint8)
    sc_black, fl_black = score_broll_frame_cleanliness(black)
    assert sc_black < 0.45 and "dark_frame" in fl_black

    # Simulate anime OP/ED credits frame: dark background with crisp white text blocks along top/bottom
    credits = np.full((180, 320, 3), 16, dtype=np.uint8)
    cv2.putText(credits, "STAFF / CAST / THEME SONG", (18, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (240, 240, 240), 2)
    cv2.putText(credits, "PRODUCER / ANIMATION DIRECTOR", (12, 162), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (240, 240, 240), 2)
    sc_cred, fl_cred = score_broll_frame_cleanliness(credits)
    assert sc_cred < 0.55 and ("dark_frame" in fl_cred or "credits_like" in fl_cred)

    # Bright colorful scene frame
    bright = np.zeros((180, 320, 3), dtype=np.uint8)
    bright[:, :160] = (40, 140, 230)
    bright[:, 160:] = (210, 90, 50)
    cv2.circle(bright, (160, 90), 48, (240, 220, 80), -1)
    sc_bright, fl_bright = score_broll_frame_cleanliness(bright)
    assert sc_bright >= 0.90 and fl_bright == []

    # Real video filtering drops dark 0-3s scene while keeping bright 3-9s scenes
    settings = Settings(storage_root=str(tmp_path / "st_filter"))
    Path(settings.storage_root).mkdir(parents=True, exist_ok=True)
    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        mp4 = tmp_path / "mixed.mp4"
        _make_mixed_brightness_mp4(mp4, settings.ffmpeg_path)
        _pid, mid = _seed_project(db_path, mp4, duration=9.0)

        pool = [
            MomentIndexEntry(
                id="m0", analysis_run_id="run_ze173", media_asset_id=mid, scene_index=0,
                start_time=0.0, end_time=2.8, duration=2.8,
                motion_score=0.2, camera_shot="wide", character_count=0, interaction_mode="solo",
                summary_text="Dark hallway corridor",
            ),
            MomentIndexEntry(
                id="m1", analysis_run_id="run_ze173", media_asset_id=mid, scene_index=1,
                start_time=3.0, end_time=5.9, duration=2.9,
                motion_score=0.8, camera_shot="medium", character_count=2, interaction_mode="duel",
                summary_text="Bright action clash",
            ),
            MomentIndexEntry(
                id="m2", analysis_run_id="run_ze173", media_asset_id=mid, scene_index=2,
                start_time=6.0, end_time=8.9, duration=2.9,
                motion_score=0.7, camera_shot="closeup", character_count=1, interaction_mode="solo",
                summary_text="Hero sword reveal",
            ),
        ]
        warns: list[str] = []
        cleaned = filter_clean_broll_moments(pool, db_path, min_keep=2, warnings=warns)
        assert [m.scene_index for m in cleaned] == [1, 2]
        assert any("Filtered 1" in w for w in warns)

        # All-dark pool must never become empty
        dark_only = [pool[0]]
        assert len(filter_clean_broll_moments(dark_only, db_path, min_keep=2)) == 1


def _assert_audible_mp4(mp4_path: Path, ffmpeg_path: str) -> None:
    assert mp4_path.is_file() and mp4_path.stat().st_size > 15000
    proc = subprocess.run(
        [ffmpeg_path, "-i", str(mp4_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"volumedetect failed:\n{proc.stderr[-600:]}"
    assert "mean_volume:" in proc.stderr
    for line in proc.stderr.splitlines():
        if "mean_volume:" in line:
            db = float(line.split("mean_volume:")[1].split("dB")[0].strip())
            assert db > -40.0, f"Expected audible mixed audio, got mean_volume={db} dB"
            break


def test_split_commentary_avatar_on_and_off_with_balanced_audio(tmp_path: Path):
    storage_root = tmp_path / "st_173"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        mp4 = tmp_path / "mixed_src.mp4"
        _make_mixed_brightness_mp4(mp4, settings.ffmpeg_path)
        pid, mid = _seed_project(db_path, mp4, duration=9.0)

        planner = CoreStylePlannerService(settings=settings, db_path=db_path)
        renderer = TimelineRenderer(settings=settings, db_path=db_path)
        preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
            update={"target_width": 360, "target_height": 640, "fps": 24.0}
        )

        def _build_media_maps() -> tuple[dict, dict]:
            mp_map: dict[str, Path] = {}
            mi_map: dict[str, dict] = {}
            with sqlite3.connect(db_path) as conn:
                conn.row_factory = sqlite3.Row
                for r in conn.execute("SELECT id, storage_path, width, height, audio_codec FROM media_assets").fetchall():
                    p = Path(str(r["storage_path"]))
                    if p.exists():
                        mp_map[str(r["id"])] = p
                        mi_map[str(r["id"])] = {
                            "width": int(r["width"] or 640),
                            "height": int(r["height"] or 360),
                            "has_audio": bool(r["audio_codec"]),
                        }
            return mp_map, mi_map

        def _render_with_audio(name: str, tl) -> Path:
            mp_map, mi_map = _build_media_maps()
            out = tmp_path / f"{name}.mp4"
            job_tmp = tmp_path / f"tmp_{name}"
            job_tmp.mkdir(parents=True, exist_ok=True)
            cmd_out = renderer._compile_ffmpeg_command(
                timeline=tl,
                media_paths=mp_map,
                media_info=mi_map,
                preset=preset,
                output_path=out,
                job_temp_dir=job_tmp,
                include_audio=True,
            )
            cmd = cmd_out[0] if isinstance(cmd_out, tuple) else cmd_out
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=str(job_tmp))
            assert res.returncode == 0, f"FFmpeg failed for {name}:\n{res.stderr[-1200:]}"
            return out

        # 1. Avatar ON with explicit split_50_50: upgraded presenter + balanced original B-roll audio (0.30)
        r_on = planner.generate(
            CreativeGenerateRequest(
                project_id=pid,
                media_asset_ids=[mid],
                primary_style_id="split_commentary_presenter",
                presenter_layout="split_50_50",
                script_text="Watch how clean the bright action clash looks right here.",
                avatar_enabled=True,
                source_audio_volume=0.30,
                target_duration_sec=5.5,
                avoid_prior_segments=False,
                canvas_width=360,
                canvas_height=640,
                fps=24,
            )
        )
        assert r_on.presenter_asset_id is not None
        assert r_on.voiceover_asset_id is not None
        assert r_on.plan.layout_template == "split_50_50"
        assert r_on.plan.style.preserve_original_audio is True
        assert r_on.timeline is not None
        src_audio_tr_on = next((t for t in r_on.timeline.tracks if t.track_subtype == TrackSubtype.SOURCE_AUDIO), None)
        vo_tr_on = next((t for t in r_on.timeline.tracks if t.track_subtype == TrackSubtype.VOICEOVER), None)
        sec_tr_on = next((t for t in r_on.timeline.tracks if t.track_subtype == TrackSubtype.SECONDARY_VIDEO), None)
        assert src_audio_tr_on is not None and len(src_audio_tr_on.clips) >= 1
        assert all(abs(c.volume - 0.30) < 0.01 for c in src_audio_tr_on.clips)
        assert vo_tr_on is not None and sec_tr_on is not None
        # Dark 0-2.8s scene should have been skipped in favor of bright scenes starting >= 3.0s
        main_tr_on = next(t for t in r_on.timeline.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
        assert all(c.source_in >= 2.9 for c in main_tr_on.clips)

        out_on = _render_with_audio("split_on", r_on.timeline)
        _assert_audible_mp4(out_on, settings.ffmpeg_path)

        # 2. Avatar OFF: full-frame B-roll, zero presenter track, voiceover + balanced original audio intact
        r_off = planner.generate(
            CreativeGenerateRequest(
                project_id=pid,
                media_asset_ids=[mid],
                primary_style_id="split_commentary_presenter",
                script_text="Pure voiceover with full-frame action footage and original sound.",
                avatar_enabled=False,
                source_audio_volume=0.35,
                target_duration_sec=5.5,
                avoid_prior_segments=False,
                canvas_width=360,
                canvas_height=640,
                fps=24,
            )
        )
        assert r_off.presenter_asset_id is None
        assert r_off.voiceover_asset_id is not None
        assert r_off.plan.layout_template is None
        assert r_off.plan.style.requires_avatar is False
        assert r_off.plan.style.preserve_original_audio is True
        assert any("Avatar disabled" in w for w in r_off.warnings)
        assert r_off.timeline is not None
        assert not any(t.track_subtype == TrackSubtype.SECONDARY_VIDEO for t in r_off.timeline.tracks)
        main_tr_off = next(t for t in r_off.timeline.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
        assert all(c.transform_props.crop_reference is None for c in main_tr_off.clips)
        src_audio_tr_off = next((t for t in r_off.timeline.tracks if t.track_subtype == TrackSubtype.SOURCE_AUDIO), None)
        assert src_audio_tr_off is not None and all(abs(c.volume - 0.35) < 0.01 for c in src_audio_tr_off.clips)

        out_off = _render_with_audio("split_off", r_off.timeline)
        _assert_audible_mp4(out_off, settings.ffmpeg_path)
