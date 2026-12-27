"""Tests for ZE-18.4: Photorealistic bundled studio portraits & compact corner PiP default layout."""

from __future__ import annotations

import math
import sqlite3
import wave
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.timeline import TrackSubtype
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.voice_studio.avatar_presenter import (
    _resolve_bundled_portrait,
    render_synthetic_presenter_video,
)


def _make_speech_wav(path: Path, duration: float = 1.6, sr: int = 16000) -> None:
    n = int(duration * sr)
    t = np.arange(n) / float(sr)
    env = 0.25 + 0.70 * np.abs(np.sin(t * 7.0))
    arr = (env * 0.45 * np.sin(2.0 * np.pi * 210.0 * t) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(arr.tobytes())


def test_all_three_studio_portraits_bundled_and_render(tmp_path: Path):
    wav = tmp_path / "vo.wav"
    _make_speech_wav(wav)

    for pid in ("alex_studio", "maya_creator", "nova_cyber"):
        p_path = _resolve_bundled_portrait(pid)
        assert p_path is not None and p_path.is_file(), f"Missing bundled portrait for {pid}"
        out_mp4 = tmp_path / f"{pid}_pip.mp4"
        dur = render_synthetic_presenter_video(
            wav_path=wav,
            output_mp4=out_mp4,
            presenter_id=pid,
            width=302,
            height=302,
            fps=24.0,
        )
        assert out_mp4.is_file() and out_mp4.stat().st_size > 15000
        assert dur >= 1.4
        cap = cv2.VideoCapture(str(out_mp4))
        ok1, f1 = cap.read()
        cap.set(cv2.CAP_PROP_POS_FRAMES, 10)
        ok2, f2 = cap.read()
        cap.release()
        assert ok1 and ok2 and f1.shape[:2] == (302, 302)
        # Breathing zoom, sway & equalizer must animate across frames
        assert float(np.mean(np.abs(f1.astype(np.float32) - f2.astype(np.float32)))) > 0.35


def test_default_commentary_layout_is_compact_corner_pip(tmp_path: Path):
    st = tmp_path / "st_184"
    st.mkdir()
    settings = Settings(storage_root=str(st))
    app = create_app(settings_override=settings)
    with TestClient(app):
        db = st / "db" / "zezedit.db"
        now = "2026-12-27T00:00:00+00:00"
        dummy = tmp_path / "src.mp4"
        dummy.write_bytes(b"\x00" * 512)
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p1','T','',?,?,'p1')", (now, now))
            conn.execute(
                """INSERT INTO media_assets (id, project_id, original_filename, storage_path, is_external, media_type, file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec, availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at)
                   VALUES ('m1','p1','src.mp4',?,0,'video',512,9.0,1080,1920,24.0,'h264','aac','available','extracted','{}','none',?,?)""",
                (str(dummy), now, now),
            )
            conn.execute("INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('r1','p1','m1','completed',?,?)", (now, now))
            for i in range(3):
                conn.execute(
                    "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (f"s{i}", "r1", "m1", i, i * 3.0, i * 3.0 + 2.8, i * 3.0 + 1.4, 0.85, now),
                )
            conn.commit()

        planner = CoreStylePlannerService(settings=settings, db_path=db)
        res = planner.generate(
            CreativeGenerateRequest(
                project_id="p1",
                media_asset_ids=["m1"],
                primary_style_id="split_commentary_presenter",
                presenter_id="alex_studio",
                script_text="Notice how much cleaner this full-frame shot feels now.",
                target_duration_sec=5.5,
                avoid_prior_segments=False,
                canvas_width=1080,
                canvas_height=1920,
                fps=24,
            )
        )
        assert res.timeline is not None
        assert res.plan.layout_template is None
        main_tr = next(t for t in res.timeline.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
        sec_tr = next(t for t in res.timeline.tracks if t.track_subtype == TrackSubtype.SECONDARY_VIDEO)
        # Main B-roll must stay full-frame untouched (no 50/50 crop!)
        assert all(c.transform_props.crop_reference is None for c in main_tr.clips)
        # Presenter overlay must be compact corner PiP (<= 10% of total screen area)
        ref = sec_tr.clips[0].transform_props.crop_reference
        assert ref and ref.startswith("box:")
        _, w_s, h_s, x_s, y_s = ref.split(":")
        pw, ph, px, py = int(w_s), int(h_s), int(x_s), int(y_s)
        area_pct = (pw * ph) / float(1080 * 1920)
        assert pw == ph and area_pct <= 0.10, f"Expected compact corner PiP <=10% area, got {pw}x{ph} ({area_pct:.3f})"
        # Bottom-right corner positioning
        assert px > 1080 - pw - 60 and py > 1920 - ph - 60
