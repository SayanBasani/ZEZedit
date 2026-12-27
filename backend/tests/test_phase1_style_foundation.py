"""Phase 1 tests: ZE-1.1 Style Registry, ZE-1.2 EditingPlan->TimelineRecord Compiler, ZE-1.3 Plan Cache & Real FFmpeg Render."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.services.editing_plan_compiler import (
    CompilePlanRequest,
    EditingPlanCompiler,
    EditingPlanSegment,
    EditingPlanTextOverlay,
)
from app.services.output_validator import OutputValidator
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.services.timeline_renderer import TimelineRenderer


def _make_disposable_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    settings = Settings(storage_root=storage_root)
    migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
    run_migrations(db_path, migrations_dir)
    return settings, db_path, storage_root


def _seed_project_and_media(db_path: Path, video_path: Path, *, duration: float = 12.0):
    now = "2026-12-25T18:00:00Z"
    with sqlite_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO projects (
                id, name, status, storage_subdir, project_config_json, created_at, updated_at
            ) VALUES (?, ?, 'active', ?, '{}', ?, ?)
            """,
            ("proj_p1", "Phase 1 Test Project", "proj_p1", now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (
                "med_p1",
                "proj_p1",
                video_path.name,
                str(video_path),
                video_path.stat().st_size,
                duration,
                1280,
                720,
                30.0,
                "h264",
                "aac",
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, project_id, media_asset_id, status, profile, config_json,
                progress_pct, created_at, updated_at
            ) VALUES (?, ?, ?, 'completed', 'balanced', '{}', 100.0, ?, ?)
            """,
            ("run_cached_001", "proj_p1", "med_p1", now, now),
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id,
                start_time, end_time, duration, suggested_start_time, suggested_end_time,
                is_user_modified, title, suggested_title, description, category,
                secondary_categories_json, quality_score, score_breakdown_json,
                gate_results_json, warnings_json, missing_evidence_json, review_status,
                transcript_references_json, scene_references_json, visual_evidence_json,
                audio_evidence_json, ai_explanation_json, scoring_version, queued_for_render,
                evidence_coverage, signal_scores_json, creative_direction,
                created_at, updated_at
            ) VALUES (
                ?, ?, ?, ?,
                0.0, 6.0, 4.0, 0.0, 6.0,
                0, 'Test Montage', 'Test Montage', 'desc', 'action_motion',
                '[]', 0.92, '{}',
                '{}', '[]', '[]', 'approved',
                '[]', '[]', '[]',
                '[]', ?, '2.0.0', 0,
                1.0, '{}', 'action_motion',
                ?, ?
            )
            """,
            (
                "cand_montage_001",
                "proj_p1",
                "med_p1",
                "run_cached_001",
                json.dumps(
                    {
                        "edit_mode": "montage",
                        "montage_segments": [
                            {"start_time": 0.0, "end_time": 2.0, "role": "hook"},
                            {"start_time": 3.0, "end_time": 5.0, "role": "climax"},
                        ],
                    }
                ),
                now,
                now,
            ),
        )
        conn.commit()


def test_ze_1_1_style_catalog_complete_and_subtitles_off_by_default():
    registry = StyleRegistry()
    styles = registry.list_styles()
    assert len(styles) == 33
    numbers = sorted(s.number for s in styles)
    assert numbers == list(range(1, 34))
    for spec in styles:
        assert spec.defaults.subtitles_enabled is False, f"{spec.id} must default subtitles OFF"

    # Filtering works
    action_styles = registry.list_styles(category="action")
    assert {s.id for s in action_styles} == {
        "action_music_sync",
        "anime_cartoon_action",
        "action_compilation",
        "sfx_amv_flash",
    }
    modifiers = registry.list_styles(modifiers_only=True)
    assert "beat_sync" in {m.id for m in modifiers}
    assert "velocity_edit" in {m.id for m in modifiers}


def test_ze_1_1_style_resolution_stacking_and_conflict_rejection():
    registry = StyleRegistry()

    resolved = registry.resolve(
        StyleResolutionRequest(
            primary_style_id="action_music_sync",
            modifier_ids=["velocity_edit", "cinematic_mood"],
            overrides={"max_duration_sec": 45.0},
        )
    )
    assert resolved.primary_style_id == "action_music_sync"
    assert resolved.modifier_ids == ["velocity_edit", "cinematic_mood"]
    assert resolved.artistic_preset_id == "cinematic_teal"
    assert resolved.subtitles_enabled is False
    assert resolved.requires_music is True
    assert resolved.max_duration_sec == 45.0

    # Non-modifier stacked as modifier -> ValidationError
    with pytest.raises(ValidationError):
        registry.resolve(
            StyleResolutionRequest(
                primary_style_id="action_music_sync",
                modifier_ids=["moment_highlight"],
            )
        )

    # Incompatible modifier -> ValidationError
    with pytest.raises(ValidationError):
        registry.resolve(
            StyleResolutionRequest(
                primary_style_id="transcript_based",
                modifier_ids=["beat_sync"],
            )
        )

    # Unknown style -> NotFoundError
    with pytest.raises(NotFoundError):
        registry.get_style("does_not_exist")


def test_ze_1_1_and_1_3_api_routes_and_migration_lf(tmp_path: Path):
    mig_path = Path(__file__).resolve().parents[1] / "migrations" / "0052_creative_editing_plans.sql"
    assert b"\r\n" not in mig_path.read_bytes(), "Migration 0052 must use LF line endings"

    settings, db_path, _ = _make_disposable_env(tmp_path)
    dummy_video = tmp_path / "dummy.mp4"
    dummy_video.write_bytes(b"0" * 64)
    _seed_project_and_media(db_path, dummy_video)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        r = client.get("/api/v1/styles")
        assert r.status_code == 200
        assert len(r.json()) == 33

        r_one = client.get("/api/v1/styles/character_edit")
        assert r_one.status_code == 200
        assert r_one.json()["number"] == 5

        r_res = client.post(
            "/api/v1/styles/resolve",
            json={
                "primary_style_id": "multi_clip_storytelling",
                "modifier_ids": ["cinematic_mood", "sound_design"],
            },
        )
        assert r_res.status_code == 200
        assert r_res.json()["subtitles_enabled"] is False

        r_bad = client.post(
            "/api/v1/styles/resolve",
            json={
                "primary_style_id": "moment_highlight",
                "modifier_ids": ["velocity_edit"],
            },
        )
        assert r_bad.status_code == 400

        # Compile two different styles against the SAME media asset -> reuse same analysis_run_id
        r_p1 = client.post(
            "/api/v1/styles/plans/compile",
            json={
                "project_id": "proj_p1",
                "media_asset_id": "med_p1",
                "primary_style_id": "multi_clip_storytelling",
                "candidate_id": "cand_montage_001",
                "title": "Story Cut",
            },
        )
        assert r_p1.status_code == 200, r_p1.text
        plan1 = r_p1.json()["plan"]
        tl1 = r_p1.json()["timeline"]
        assert plan1["analysis_run_id"] == "run_cached_001"
        assert plan1["timeline_id"] == tl1["id"]
        assert plan1["style"]["subtitles_enabled"] is False
        # Verify no auto-caption/overlay clips were created
        overlay_clips = [c for tr in tl1["tracks"] if tr["track_type"] == "overlay" for c in tr["clips"]]
        assert overlay_clips == []

        r_p2 = client.post(
            "/api/v1/styles/plans/compile",
            json={
                "project_id": "proj_p1",
                "media_asset_id": "med_p1",
                "primary_style_id": "cinematic_mood",
                "segments": [
                    {"source_media_id": "med_p1", "source_in": 1.0, "source_out": 3.0, "label": "S1"},
                    {"source_media_id": "med_p1", "source_in": 4.0, "source_out": 6.0, "label": "S2"},
                ],
                "title": "Mood Cut",
            },
        )
        assert r_p2.status_code == 200, r_p2.text
        plan2 = r_p2.json()["plan"]
        assert plan2["analysis_run_id"] == "run_cached_001"
        assert plan2["id"] != plan1["id"]

        r_list = client.get("/api/v1/projects/proj_p1/creative-plans")
        assert r_list.status_code == 200
        assert len(r_list.json()) == 2


def test_ze_1_2_real_ffmpeg_render_via_timeline_renderer(tmp_path: Path):
    """Verify compiled CreativeEditingPlan renders a valid MP4 via existing TimelineRenderer."""
    fixture = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    if not fixture.exists():
        pytest.skip(f"Fixture missing: {fixture}")

    settings, db_path, _ = _make_disposable_env(tmp_path)
    _seed_project_and_media(db_path, fixture, duration=3.0)

    compiler = EditingPlanCompiler(settings=settings, db_path=db_path)
    plan, timeline = compiler.compile_request(
        CompilePlanRequest(
            project_id="proj_p1",
            media_asset_id="med_p1",
            primary_style_id="multi_clip_storytelling",
            modifier_ids=["cinematic_mood"],
            segments=[
                EditingPlanSegment(source_media_id="med_p1", source_in=0.0, source_out=1.4, label="Hook"),
                EditingPlanSegment(
                    source_media_id="med_p1",
                    source_in=1.4,
                    source_out=2.8,
                    label="Build",
                    transition_in="fade",
                    transition_duration_sec=0.25,
                ),
            ],
            text_overlays=[],
            canvas_width=720,
            canvas_height=1280,
            fps=30,
        )
    )
    assert plan.timeline_id == timeline.id

    renderer = TimelineRenderer(settings=settings, db_path=db_path)
    out_mp4 = tmp_path / "phase1_rendered_short.mp4"
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 720, "target_height": 1280, "fps": 30.0}
    )
    cmd, _expected_dur = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths={"med_p1": fixture},
        media_info={"med_p1": {"has_audio": True, "width": 640, "height": 360, "duration": 3.0}},
        preset=preset,
        output_path=out_mp4,
        job_temp_dir=tmp_path / "render_tmp",
        include_audio=True,
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"FFmpeg failed:\n{proc.stderr}"
    assert out_mp4.exists() and out_mp4.stat().st_size > 10_000

    validator = OutputValidator(ffprobe_path=settings.ffprobe_path, ffmpeg_path=settings.ffmpeg_path)
    details = validator.validate_export(
        out_mp4,
        expected_duration=_expected_dur,
        expected_width=720,
        expected_height=1280,
    )
    assert details.is_valid is True, f"Validation errors: {details.errors}"
    assert details.playable is True
    assert details.width == 720 and details.height == 1280
    assert details.duration > 2.0
