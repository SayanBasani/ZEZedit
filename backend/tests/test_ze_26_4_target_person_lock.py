"""ZE-26.4 Verification: Target-Person Lock + smart focus:fx:fy crop + match-face API."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.main import create_app
from app.models.timeline import TimelineRenderRequest
from app.services.character_reid import extract_character_descriptor
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.neural_person_detector import detect_faces_neural
from app.services.timeline_renderer import TimelineRenderer


def test_target_person_lock_filters_non_character_styles_and_applies_focus_crop(tmp_path: Path) -> None:
    storage_root = tmp_path / "storage"
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings)
    with TestClient(app):
        pass
    db_file = storage_root / "db" / "zezedit.db"
    now = "2026-12-28T00:00:00+00:00"

    # Build a 1280x720 test frame with Alex placed on the right side (x ~ 920)
    alex_p = Path(__file__).resolve().parents[1] / "app" / "voice_studio" / "assets" / "presenters" / "alex_studio.png"
    canvas = np.full((720, 1280, 3), 24, dtype=np.uint8)
    alex = cv2.resize(cv2.imread(str(alex_p)), (360, 360))
    canvas[120:480, 760:1120] = alex
    img_path = tmp_path / "alex_right.png"
    cv2.imwrite(str(img_path), canvas)

    vid_path = tmp_path / "alex_right.mp4"
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-loop", "1", "-t", "5.0",
            "-i", str(img_path),
            "-vf", "fps=12,format=yuv420p",
            "-c:v", "libx264",
            str(vid_path),
        ],
        capture_output=True,
        check=True,
    )

    faces = detect_faces_neural(canvas, allow_structural_fallback=False, storage_root=storage_root)
    assert faces
    alex_desc = extract_character_descriptor(canvas, faces[0].bbox, face_det=faces[0])

    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO projects (id, name, description, created_at, updated_at, storage_subdir) "
            "VALUES ('p1', 'Test', '', ?, ?, 'p1')",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, availability_status,
                metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES ('med1', 'p1', 'alex_right.mp4', ?, 0, 'video', 8192, 5.0, 1280, 720, 12.0, 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (str(vid_path), now, now),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, media_asset_id, project_id, profile, status, progress_pct, current_stage,
                stage_details_json, created_at, updated_at
            ) VALUES ('run1', 'med1', 'p1', 'balanced', 'completed', 100.0, 'completed', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO video_scenes (
                id, media_asset_id, analysis_run_id, scene_index, start_time, end_time,
                representative_timestamp, change_score, created_at
            ) VALUES
              ('sc0', 'med1', 'run1', 0, 0.0, 2.5, 1.0, 0.4, ?),
              ('sc1', 'med1', 'run1', 1, 2.5, 5.0, 3.5, 0.35, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, media_asset_id, analysis_run_id, scene_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, summary_text, created_at
            ) VALUES
              ('snm0', 'med1', 'run1', 'sc0', 0, 0.0, 2.5, 0.95, 'wide', 1, 'solo', '["char_01"]', '{"actions":{"physical_action_combat":0.9}}', 'Other person fighting', ?),
              ('snm1', 'med1', 'run1', 'sc1', 1, 2.5, 5.0, 0.55, 'medium', 1, 'solo', '["char_02"]', '{"actions":{"physical_action_combat":0.4}}', 'Alex standing right side', ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO narrative_characters (
                id, analysis_run_id, media_asset_id, character_key, appearance_count,
                dominant_speaker, descriptor_json, thumbnail_path, first_seen_time, last_seen_time, created_at
            ) VALUES (
                'nc2', 'run1', 'med1', 'char_02', 3, 'Alex', ?, ?, 2.5, 5.0, ?
            )
            """,
            (json.dumps({"centroid": alex_desc, "display_name": "Alex"}), str(img_path), now),
        )
        conn.commit()

    # 1. Target-person lock on action_compilation must select char_02 scene (2.5..5.0) and apply focus:>0.55 crop
    planner = CoreStylePlannerService(settings=settings, db_path=db_file)
    res = planner.generate(
        CreativeGenerateRequest(
            project_id="p1",
            media_asset_ids=["med1"],
            primary_style_id="action_compilation",
            character_keys=["char_02"],
            focus_person_crop=True,
            target_duration_sec=5.0,
            canvas_width=540,
            canvas_height=960,
            compile_timeline=True,
        )
    )
    assert res.selected_character == "char_02"
    assert res.plan.segments[0].source_in >= 2.4
    assert res.plan.segments[0].layout_box is not None
    assert res.plan.segments[0].layout_box.startswith("focus:")
    fx = float(res.plan.segments[0].layout_box.split(":")[1])
    assert fx > 0.55  # Alex is positioned on the right side!

    # 2. Compile & run the focus-cropped timeline via FFmpeg to verify valid filtergraph & vertical MP4
    assert res.timeline is not None
    from app.models.export import STANDARD_EXPORT_PRESETS

    renderer = TimelineRenderer(settings=settings, db_path=db_file)
    out_mp4 = tmp_path / "focused_9_16.mp4"
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 540, "target_height": 960, "fps": 12.0}
    )
    cmd_res = renderer._compile_ffmpeg_command(
        timeline=res.timeline,
        media_paths={"med1": vid_path},
        media_info={"med1": {"width": 1280, "height": 720, "audio_streams": 0, "has_audio": False}},
        preset=preset,
        output_path=out_mp4,
        job_temp_dir=tmp_path / "render_tmp",
        include_audio=False,
    )
    cmd = cmd_res[0] if isinstance(cmd_res, tuple) else cmd_res
    ff_res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert ff_res.returncode == 0, ff_res.stderr[-1000:]
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000

    # 3. Verify /styles/media/med1/match-face API matches uploaded portrait of Alex -> char_02
    with TestClient(app) as client:
        with open(alex_p, "rb") as fh:
            resp = client.post(
                "/api/v1/styles/media/med1/match-face",
                files={"file": ("alex.png", fh, "image/png")},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["face_detected"] is True
        assert body["matched_character_key"] == "char_02"
        assert body["similarity"] >= 0.65
