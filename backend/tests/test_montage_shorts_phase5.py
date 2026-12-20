"""Tests for Stage 5.1: Multi-Segment Master Edit Montage discovery & FFmpeg stitching."""

import json
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from app.core.config import Settings, PROJECT_ROOT
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import RenderExportRequest
from app.services.export_service import ExportService
from app.services.highlight_discovery import HighlightDiscoveryEngine


def _init_temp_env(tmp_path: Path):
    settings = Settings(storage_root=tmp_path, environment="test")
    layout = StorageLayout.from_root(tmp_path)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)
    return settings, layout


def test_montage_discovery_builds_non_contiguous_hook_buildup_climax(tmp_path: Path) -> None:
    settings, layout = _init_temp_env(tmp_path)
    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Montage Proj', 'mproj_sub', datetime('now'), datetime('now'))",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                file_size_bytes, duration_seconds, width, height, fps, created_at, updated_at
            ) VALUES (?, ?, 'demo.mp4', 'demo.mp4', 0, 1000, 60.0, 1280, 720, 30.0, datetime('now'), datetime('now'))
            """,
            (asset_id, proj_id),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES (?, ?, ?, 'completed', datetime('now'), datetime('now'))
            """,
            (run_id, proj_id, asset_id),
        )
        turns = [
            ("t1", 1.0, 7.0, "Why did everything suddenly explode right here?!", "hook"),
            ("t2", 22.0, 28.0, "Because the bridge collapsed before anyone could cross.", "statement"),
            ("t3", 44.0, 51.0, "Wait, look at the final incredible comeback at the end!", "exclamation"),
        ]
        for tid, st, en, txt, ttype in turns:
            conn.execute(
                """
                INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, text, speaker_label, turn_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'Speaker 1', ?, datetime('now'))
                """,
                (tid, run_id, asset_id, st, en, txt, ttype),
            )
            conn.execute(
                """
                INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, words_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, '[]', datetime('now'))
                """,
                (f"seg_{tid}", run_id, asset_id, st, en, txt),
            )
        for idx, (st, en) in enumerate([(0.0, 10.0), (20.0, 30.0), (42.0, 54.0)], start=1):
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.9, datetime('now'))
                """,
                (f"sc_{idx}", run_id, asset_id, idx, st, en, (st + en) / 2.0),
            )

    engine = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)
    results = engine.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        target_clip_count=1,
        min_duration=10.0,
        max_duration=35.0,
        edit_mode="montage",
        use_ai_explanations=False,
    )

    assert len(results) == 1
    cand = results[0]
    assert cand["edit_mode"] == "montage"
    segs = cand["montage_segments"]
    assert len(segs) >= 2
    assert segs[0]["role"] == "hook"
    assert segs[-1]["role"] == "climax"
    stitched_dur = round(sum(s["duration"] for s in segs), 3)
    assert abs(cand["duration"] - stitched_dur) < 0.2
    assert cand["duration"] < (cand["end_time"] - cand["start_time"])


def test_montage_ffmpeg_render_stitches_segments_accurately(tmp_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        pytest.skip("ffmpeg not available")

    settings, layout = _init_temp_env(tmp_path)
    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    cand_id = f"cand_{uuid.uuid4().hex[:8]}"

    media_rel = "sample_montage_src.mp4"
    media_full = layout.media / media_rel
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=14:size=640x360:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=14",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(media_full),
        ],
        check=True,
        capture_output=True,
    )

    montage_segs = [
        {"order": 1, "role": "hook", "start_time": 0.5, "end_time": 2.5, "duration": 2.0},
        {"order": 2, "role": "buildup", "start_time": 5.5, "end_time": 7.5, "duration": 2.0},
        {"order": 3, "role": "climax", "start_time": 10.5, "end_time": 12.5, "duration": 2.0},
    ]

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Render Proj', 'rproj_sub', datetime('now'), datetime('now'))",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                file_size_bytes, duration_seconds, width, height, video_codec, audio_codec, created_at, updated_at
            ) VALUES (?, ?, 'sample_montage_src.mp4', ?, 0, ?, 14.0, 640, 360, 'h264', 'aac', datetime('now'), datetime('now'))
            """,
            (asset_id, proj_id, media_rel, media_full.stat().st_size),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', datetime('now'), datetime('now'))",
            (run_id, proj_id, asset_id),
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id,
                start_time, end_time, duration, suggested_start_time, suggested_end_time,
                title, suggested_title, description, category,
                quality_score, ai_explanation_json, review_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0.5, 12.5, 6.0, 0.5, 12.5, '3-Cut Montage', '3-Cut Montage', 'Test montage', 'Master Edit', 92.0, ?, 'recommended', datetime('now'), datetime('now'))
            """,
            (cand_id, proj_id, asset_id, run_id, json.dumps({"edit_mode": "montage", "montage_segments": montage_segs})),
        )

    exp_svc = ExportService(settings=settings, db_path=layout.db_file)
    sub = exp_svc.submit_export_job(
        project_id=proj_id,
        request=RenderExportRequest(candidate_id=cand_id, preset_id="shorts_reels_9_16"),
        auto_dispatch=False,
    )
    res = exp_svc.execute_render_job(sub["job_id"])
    assert res["status"] == "completed"
    out_file = Path(res["output_path"])
    assert out_file.exists() and out_file.stat().st_size > 1000
    assert abs(float(res["duration"]) - 6.0) < 0.4


def test_visual_only_action_and_attitude_scenes_without_speech(tmp_path: Path) -> None:
    """Verify Stage 5.2: rapid silent fighting/attitude scenes generate high-scoring Shorts without dialogue."""
    settings, layout = _init_temp_env(tmp_path)
    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Action Visual', 'avis_sub', datetime('now'), datetime('now'))",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                file_size_bytes, duration_seconds, width, height, fps, created_at, updated_at
            ) VALUES (?, ?, 'fight.mp4', 'fight.mp4', 0, 2000, 40.0, 1280, 720, 30.0, datetime('now'), datetime('now'))
            """,
            (asset_id, proj_id),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', datetime('now'), datetime('now'))",
            (run_id, proj_id, asset_id),
        )
        # Rapid 4-second scenes (too short individually, must cluster via Strategy D2) with high change_score and NO speech turns
        for idx, (st, en) in enumerate([(2.0, 6.0), (6.0, 10.0), (10.0, 14.0), (14.0, 18.0)], start=1):
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.72, datetime('now'))
                """,
                (f"vsc_{idx}", run_id, asset_id, idx, st, en, (st + en) / 2.0),
            )
        obs = [
            (4.0, "action_intensity", "Fast martial arts fight with spinning kick and dodge"),
            (8.0, "mood_expression", "Confident fighter glares intently before final clash"),
            (12.0, "artistic_style", "Dramatic noir rain lighting silhouette"),
        ]
        for oidx, (ts, cat, desc) in enumerate(obs, start=1):
            conn.execute(
                """
                INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'qwen3-vl:4b-instruct', 0.9, datetime('now'))
                """,
                (f"obs_{oidx}", run_id, asset_id, ts, cat, desc),
            )

    engine = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)
    results = engine.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        target_clip_count=2,
        min_duration=10.0,
        max_duration=30.0,
        creative_direction="action_motion",
        edit_mode="montage",
        use_ai_explanations=False,
    )
    assert len(results) >= 1
    top = results[0]
    assert top["signal_scores"]["visual_interest"] >= 75.0
    assert top["category"] in ("Master Edit", "Action & Fight")


def test_visual_understanding_parser_classifies_action_mood_and_artistic_style() -> None:
    from app.services.visual_understanding import OllamaVisionAnalyzer

    analyzer = OllamaVisionAnalyzer()
    parsed = analyzer._parse_response(
        "- Scene lighting has cinematic noir neon aesthetic\n"
        "- Subject shows confident attitude smirk\n"
        "- Intense sword fight and combat kick in rain",
        timestamp=12.5,
        frame_id="f_1",
    )
    cats = {o.category for o in parsed}
    assert "artistic_style" in cats or "mood_expression" in cats
    assert "action_intensity" in cats


def test_artistic_style_preset_applies_pacing_and_ffmpeg_look(tmp_path: Path) -> None:
    """Verify Stage 5.3: artistic_style propagates through discovery and FFmpeg look/fade export."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        pytest.skip("ffmpeg not available")

    settings, layout = _init_temp_env(tmp_path)
    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    cand_id = f"cand_{uuid.uuid4().hex[:8]}"

    media_rel = "style_src.mp4"
    media_full = layout.media / media_rel
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=8:size=640x360:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(media_full),
        ],
        check=True,
        capture_output=True,
    )

    montage_segs = [
        {"order": 1, "role": "hook", "start_time": 0.5, "end_time": 2.5, "duration": 2.0},
        {"order": 2, "role": "climax", "start_time": 4.5, "end_time": 6.5, "duration": 2.0},
    ]

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Style Proj', 'sproj_sub', datetime('now'), datetime('now'))",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                file_size_bytes, duration_seconds, width, height, video_codec, audio_codec, created_at, updated_at
            ) VALUES (?, ?, 'style_src.mp4', ?, 0, ?, 8.0, 640, 360, 'h264', 'aac', datetime('now'), datetime('now'))
            """,
            (asset_id, proj_id, media_rel, media_full.stat().st_size),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', datetime('now'), datetime('now'))",
            (run_id, proj_id, asset_id),
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id,
                start_time, end_time, duration, suggested_start_time, suggested_end_time,
                title, suggested_title, description, category,
                quality_score, ai_explanation_json, review_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0.5, 6.5, 4.0, 0.5, 6.5, 'Attitude Style Short', 'Attitude Style Short', 'Moody edit', 'Master Edit', 90.0, ?, 'recommended', datetime('now'), datetime('now'))
            """,
            (
                cand_id,
                proj_id,
                asset_id,
                run_id,
                json.dumps({"edit_mode": "montage", "artistic_style": "attitude_sigma", "montage_segments": montage_segs}),
            ),
        )

    exp_svc = ExportService(settings=settings, db_path=layout.db_file)
    sub = exp_svc.submit_export_job(
        project_id=proj_id,
        request=RenderExportRequest(candidate_id=cand_id, preset_id="shorts_reels_9_16"),
        auto_dispatch=False,
    )
    res = exp_svc.execute_render_job(sub["job_id"])
    assert res["status"] == "completed"
    assert Path(res["output_path"]).exists()
    assert abs(float(res["duration"]) - 4.0) < 0.4
