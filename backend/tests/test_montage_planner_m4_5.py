"""Tests for Task 4.5: Senior-Videographer Montage Planner & Clean Cut Transitions."""

import json
import shutil
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import Settings, PROJECT_ROOT
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import RenderExportRequest
from app.services.export_service import ExportService
from app.services.montage_planner import (
    compute_shot_variety_score,
    plan_senior_editorial_montage,
    refine_segment_speech_boundaries,
)
from app.services.narrative_graph import build_narrative_node


def _fake_beat(bid: str, st: float, en: float, hook: float, emo: float, act: float, total: float):
    return SimpleNamespace(
        id=bid,
        start_time=st,
        end_time=en,
        duration=round(en - st, 3),
        suggested_title=f"Beat {bid}",
        transcript_excerpt="Sample dialogue beat.",
        score_breakdown=SimpleNamespace(
            hook_strength=hook,
            visual_interest=70.0,
            emotional_intensity=emo,
            action_motion=act,
            total_score=total,
        ),
    )


def test_senior_planner_arc_boundaries_shot_rhythm_and_transitions() -> None:
    b_hook = _fake_beat("b1", 5.0, 10.0, hook=92.0, emo=50.0, act=40.0, total=82.0)
    b_dup_cu = _fake_beat("b2", 18.0, 23.0, hook=55.0, emo=60.0, act=50.0, total=76.0)
    b_wide = _fake_beat("b3", 30.0, 35.0, hook=55.0, emo=62.0, act=55.0, total=77.0)
    b_climax = _fake_beat("b4", 48.0, 54.0, hook=70.0, emo=95.0, act=88.0, total=91.0)

    n_hook = build_narrative_node(
        node_id="b1", scene_index=0, start_time=5.0, end_time=10.0,
        text="Wait, why did the bridge fall?", character_ids=["char_01", "char_02"], camera_shot="closeup",
    )
    n_cu = build_narrative_node(
        node_id="b2", scene_index=1, start_time=18.0, end_time=23.0,
        text="They didn't listen.", character_ids=["char_01"], camera_shot="closeup",
    )
    n_wide = build_narrative_node(
        node_id="b3", scene_index=2, start_time=30.0, end_time=35.0,
        text="Look at the wide canyon view.", character_ids=["char_01", "char_02"], camera_shot="wide",
    )
    n_climax = build_narrative_node(
        node_id="b4", scene_index=3, start_time=48.0, end_time=54.0,
        text="Because they crossed too late!", character_ids=["char_01", "char_02"], camera_shot="medium",
        signals_dict={"emotions": {"sadness": 0.9}, "primary_emotion": "sadness"},
    )

    node_map = {"b1": n_hook, "b2": n_cu, "b3": n_wide, "b4": n_climax}
    words = [
        {"word": "Wait,", "start": 5.1, "end": 5.5},
        {"word": "fall?", "start": 9.3, "end": 9.7},
    ]

    plans, variety = plan_senior_editorial_montage(
        [b_hook, b_dup_cu, b_wide, b_climax],
        node_map,
        words=words,
        artistic_style="emotional_sad",
        media_duration=60.0,
    )
    assert len(plans) == 4
    assert plans[0].role == "hook"
    assert plans[-1].role == "climax"
    # Shot rhythm swapped consecutive buildup 'closeup' with 'wide' after a 'closeup' hook
    assert plans[1].shot_scale == "wide"
    assert variety > 0.65
    assert plans[0].start_time <= 5.0  # snapped 0.12s before 5.1
    assert plans[0].transition_type == "dissolve"
    assert plans[-1].transition_type == "end_fade"

    # Also test audio_bridge selection for shared-character natural dialogue
    plans_nat, _ = plan_senior_editorial_montage(
        [b_hook, b_wide, b_climax],
        node_map,
        artistic_style="natural",
    )
    assert plans_nat[0].transition_type == "audio_bridge"
    assert compute_shot_variety_score(["wide", "medium", "closeup"]) == 1.0

    s_ref, e_ref, rsn = refine_segment_speech_boundaries(5.0, 10.0, words, max_bound=60.0)
    assert s_ref == 4.98
    assert rsn == "sentence_closure"


def test_ffmpeg_montage_render_supports_dissolve_xfade_transitions(tmp_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("ffmpeg/ffprobe not available")

    settings = Settings(storage_root=tmp_path, environment="test")
    layout = StorageLayout.from_root(tmp_path)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)

    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    cand_id = f"cand_{uuid.uuid4().hex[:8]}"

    media_rel = "sample_dissolve_src.mp4"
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
        {"order": 1, "role": "hook", "start_time": 0.5, "end_time": 2.5, "duration": 2.0, "transition_type": "dissolve", "transition_duration": 0.25},
        {"order": 2, "role": "buildup", "start_time": 5.5, "end_time": 7.5, "duration": 2.0, "transition_type": "dissolve", "transition_duration": 0.25},
        {"order": 3, "role": "climax", "start_time": 10.5, "end_time": 12.5, "duration": 2.0, "transition_type": "end_fade", "transition_duration": 0.04},
    ]

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Dissolve Proj', 'dproj_sub', datetime('now'), datetime('now'))",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                file_size_bytes, duration_seconds, width, height, video_codec, audio_codec, created_at, updated_at
            ) VALUES (?, ?, 'sample_dissolve_src.mp4', ?, 0, ?, 14.0, 640, 360, 'h264', 'aac', datetime('now'), datetime('now'))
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
            ) VALUES (?, ?, ?, ?, 0.5, 12.5, 6.0, 0.5, 12.5, 'Dissolve Short', 'Dissolve Short', 'Test dissolve montage', 'Master Edit', 90.0, ?, 'recommended', datetime('now'), datetime('now'))
            """,
            (
                cand_id,
                proj_id,
                asset_id,
                run_id,
                json.dumps({"edit_mode": "montage", "artistic_style": "emotional_sad", "montage_segments": montage_segs}),
            ),
        )

    export_svc = ExportService(settings=settings, db_path=layout.db_file)
    sub = export_svc.submit_export_job(
        project_id=proj_id,
        request=RenderExportRequest(
            candidate_id=cand_id,
            preset_id="shorts_reels_9_16",
            creative_direction="emotional_sad",
            artistic_style="emotional_sad",
            include_captions=False,
        ),
        auto_dispatch=False,
    )
    job_res = export_svc.execute_render_job(sub["job_id"])
    assert job_res["status"] == "completed", f"Export failed: {job_res}"
    out_file = Path(job_res["output_path"])
    assert out_file.exists() and out_file.stat().st_size > 1000

    # Verify duration reflects two 0.25s dissolve overlaps (~5.5s, NOT 6.0s!)
    probe = subprocess.run(
        [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(out_file)],
        capture_output=True, text=True, check=True,
    )
    actual_dur = float(probe.stdout.strip())
    assert 5.2 <= actual_dur <= 5.8
