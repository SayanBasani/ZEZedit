"""Tests for ZE-21.2: Strictly Non-Obstructive 4-Corner PiP & Modular 3D Avatar Planner Wiring."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.timeline import TrackSubtype
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest


def _seed(db: Path, dummy: Path) -> None:
    now = "2026-12-27T00:00:00+00:00"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p212','T','',?,?,'p212')",
            (now, now),
        )
        conn.execute(
            """INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES ('m212','p212','src.mp4',?,0,'video',512,9.0,1080,1920,24.0,'h264','aac','available','extracted','{}','none',?,?)""",
            (str(dummy), now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('r212','p212','m212','completed',?,?)",
            (now, now),
        )
        for i in range(3):
            conn.execute(
                "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"s212_{i}", "r212", "m212", i, i * 3.0, i * 3.0 + 2.8, i * 3.0 + 1.4, 0.85, now),
            )
        conn.commit()


def test_four_corner_pip_strictly_bounded_and_3d_avatar_wired(tmp_path: Path):
    st = tmp_path / "st_212"
    st.mkdir()
    settings = Settings(storage_root=str(st))
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db = st / "db" / "zezedit.db"
        dummy = tmp_path / "src.mp4"
        dummy.write_bytes(b"\x00" * 512)
        _seed(db, dummy)

        planner = CoreStylePlannerService(settings=settings, db_path=db)

        # Verify all 4 corners across 9:16, 1:1, and 16:9 stay <= 8.5% screen area
        cases = [
            ("pip_br", 1080, 1920, False, False),
            ("pip_bl", 1080, 1920, True, False),
            ("pip_tr", 1080, 1080, False, True),
            ("pip_tl", 1280, 720, True, True),
        ]
        for layout, cw, ch, expect_left, expect_top in cases:
            res = planner.generate(
                CreativeGenerateRequest(
                    project_id="p212",
                    media_asset_ids=["m212"],
                    primary_style_id="split_commentary_presenter",
                    presenter_layout=layout,
                    avatar_mode="3d" if layout == "pip_tr" else "2d",
                    avatar_3d_preset_id="aria_3d",
                    avatar_3d_silent_observer=(layout == "pip_tr"),
                    script_text="Clean compact corner framing test.",
                    target_duration_sec=3.0,
                    avoid_prior_segments=False,
                    canvas_width=cw,
                    canvas_height=ch,
                    fps=20,
                )
            )
            assert res.timeline is not None
            main_tr = next(t for t in res.timeline.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
            sec_tr = next(t for t in res.timeline.tracks if t.track_subtype == TrackSubtype.SECONDARY_VIDEO)
            assert all(c.transform_props.crop_reference is None for c in main_tr.clips)

            ref = sec_tr.clips[0].transform_props.crop_reference
            assert ref and ref.startswith("box:")
            _, ws, hs, xs, ys = ref.split(":")
            pw, ph, px, py = int(ws), int(hs), int(xs), int(ys)
            area_pct = (pw * ph) / float(cw * ch)
            assert area_pct <= 0.086, f"{layout} {cw}x{ch} exceeded 8.5%: {area_pct:.3f}"
            assert (px < cw * 0.2) if expect_left else (px > cw * 0.5)
            assert (py < ch * 0.2) if expect_top else (py > ch * 0.5)

            if layout == "pip_tr":
                assert res.presenter_asset_id and res.presenter_asset_id.startswith("avt_3d_")

        # Ensure generated avt_3d_* helper asset does NOT leak into Short Video Generator library
        r_lib = client.get("/api/v1/media?media_type=video")
        assert r_lib.status_code == 200
        lib_ids = [item["id"] for item in r_lib.json()["items"]]
        assert lib_ids == ["m212"], lib_ids

        # Verify clean fallback to 2D host if optional avatar_3d module is removed
        with patch.dict(sys.modules, {"app.voice_studio.avatar_3d": None}):
            fb = planner.generate(
                CreativeGenerateRequest(
                    project_id="p212",
                    media_asset_ids=["m212"],
                    primary_style_id="split_commentary_presenter",
                    presenter_layout="pip_br",
                    avatar_mode="3d",
                    script_text="Fallback safety check.",
                    target_duration_sec=3.0,
                    avoid_prior_segments=False,
                    canvas_width=1080,
                    canvas_height=1920,
                    fps=20,
                )
            )
            assert fb.presenter_asset_id and not fb.presenter_asset_id.startswith("avt_3d_")
            assert any("not installed" in w.lower() for w in fb.warnings)
