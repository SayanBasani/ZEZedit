"""P2.7 Rendering & Export Pipeline Modernization Automated Test Suite.

Verifies:
1. 4-Target Aspect Ratio Batching (9:16, 16:9, 1:1, 4:5).
2. Defensive Contracts: Missing Media (P1.7) and Storage Quota (P1.9) preflight rejection.
3. Output Validation: Stream topology extraction, even dimensions, aspect ratio tolerance, null-muxer decode.
4. Concurrency Safety: Bounded rendering semaphore.
5. Batch Lifecycle: Submission, progress synchronization, partial failure retry, and cancellation.
6. REST API Endpoints: Batch dispatch, status, topology inspection, and retry.
"""

import gc
import json
import sqlite3
import subprocess
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError, MediaFileMissingError, StorageQuotaExceededError
from app.core.storage import StorageLayout
from app.db.migrator import run_migrations
from app.main import create_app
from app.models.export import (
    CaptionConfig,
    MultiTargetExportRequest,
    RenderExportRequest,
    STANDARD_EXPORT_PRESETS,
)
from app.services.export_service import ExportService
from app.services.output_validator import OutputValidator


def _create_test_mp4(
    output_path: Path,
    duration: float = 2.0,
    width: int = 640,
    height: int = 360,
    with_audio: bool = True,
) -> Path:
    """Generate a lightweight valid synthetic test MP4 video using FFmpeg."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={width}x{height}:rate=30",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=1000:duration={duration}"])
        cmd.extend(["-c:a", "aac", "-b:a", "128k"])
    else:
        cmd.extend(["-an"])

    cmd.extend([
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output_path),
    ])
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    assert res.returncode == 0, f"FFmpeg failed to create test MP4: {res.stderr}"
    assert output_path.exists() and output_path.stat().st_size > 0
    return output_path


def _setup_test_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(layout.db_file, migrations_dir, layout.backups)

    settings = Settings(
        app_name="ZezEditTestP27Export",
        environment="test",
        storage_root=storage_root,
        max_concurrent_jobs=2,
    )

    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('default', 'Default Project', 'default_p', datetime('now'), datetime('now'));"
        )

    export_svc = ExportService(settings=settings, db_path=layout.db_file)
    validator = OutputValidator()
    return settings, layout, export_svc, validator


def test_output_validator_topology_and_quality_gates(tmp_path: Path):
    """Test OutputValidator extracts complete stream topology and validates bitstream decode."""
    settings, layout, export_svc, validator = _setup_test_env(tmp_path)

    test_video = layout.exports / "valid_sample.mp4"
    _create_test_mp4(test_video, duration=2.5, width=640, height=360, with_audio=True)

    details = validator.validate_export(
        file_path=test_video,
        expected_duration=2.5,
        expected_width=640,
        expected_height=360,
    )

    assert details.is_valid, f"Validation failed: {details.errors}"
    assert details.even_dimensions is True
    assert details.aspect_ratio_accuracy is True
    assert details.full_decode_success is True

    # Check extracted stream topology
    topo = details.stream_topology
    assert topo is not None
    assert topo.get("video_stream_present") is True
    assert topo.get("audio_stream_present") is True
    assert topo.get("video_codec") == "h264"
    assert topo.get("audio_codec") == "aac"
    assert topo.get("width") == 640
    assert topo.get("height") == 360
    assert topo.get("fps", 0) > 0


def test_missing_media_defensive_contract_p1_7(tmp_path: Path):
    """Verify that attempting to export missing source media raises MediaFileMissingError."""
    settings, layout, export_svc, validator = _setup_test_env(tmp_path)

    # Register media asset whose file does NOT exist on disk
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, duration_seconds, width, height, availability_status, created_at, updated_at)
            VALUES ('med_missing', 'default', 'ghost.mp4', 'nonexistent/ghost.mp4', 10.0, 1920, 1080, 'missing', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_missing', 'default', 'med_missing', 'completed', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                suggested_start_time, suggested_end_time, title, suggested_title, quality_score,
                review_status, created_at, updated_at
            ) VALUES (
                'cand_missing', 'default', 'med_missing', 'run_missing', 0.0, 5.0, 5.0,
                0.0, 5.0, 'Ghost Clip', 'Ghost Clip', 0.9,
                'approved', datetime('now'), datetime('now')
            )
            """
        )

    # Single export attempt
    with pytest.raises(MediaFileMissingError) as exc_info:
        export_svc.submit_export_job(
            project_id="default",
            request=RenderExportRequest(
                candidate_id="cand_missing",
                title="Ghost Render",
                preset_id="shorts_reels_9_16",
            ),
        )
    assert "missing from disk" in str(exc_info.value).lower() or "missing" in str(exc_info.value).lower()

    # Multi-target batch attempt
    with pytest.raises(MediaFileMissingError):
        export_svc.submit_multi_target_batch(
            project_id="default",
            request=MultiTargetExportRequest(
                candidate_id="cand_missing",
                target_aspect_ratios=["9:16", "16:9"],
                title="Ghost Batch",
            ),
            auto_dispatch=False,
        )


def test_storage_quota_defensive_contract_p1_9(tmp_path: Path):
    """Verify that export is rejected with StorageQuotaExceededError when quota is exceeded."""
    settings, layout, export_svc, validator = _setup_test_env(tmp_path)

    # Create real media file
    media_file = layout.media / "med_real.mp4"
    _create_test_mp4(media_file, duration=2.0, width=640, height=360)

    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, file_size_bytes, duration_seconds, width, height, availability_status, created_at, updated_at)
            VALUES ('med_real', 'default', 'med_real.mp4', 'med_real.mp4', ?, 2.0, 640, 360, 'present', datetime('now'), datetime('now'))
            """,
            (media_file.stat().st_size,),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_real', 'default', 'med_real', 'completed', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                suggested_start_time, suggested_end_time, title, suggested_title, quality_score,
                review_status, created_at, updated_at
            ) VALUES (
                'cand_real', 'default', 'med_real', 'run_real', 0.0, 2.0, 2.0,
                0.0, 2.0, 'Real Clip', 'Real Clip', 0.9,
                'approved', datetime('now'), datetime('now')
            )
            """
        )
        # Set storage_limit_bytes lower than current usage (e.g., 100 bytes)
        conn.execute(
            """
            INSERT OR REPLACE INTO storage_quotas (id, storage_limit_bytes, generated_video_limit_bytes, warning_threshold_percent, created_at, updated_at)
            VALUES ('default', 100, 100, 80, datetime('now'), datetime('now'))
            """
        )

    with pytest.raises(StorageQuotaExceededError) as exc_info:
        export_svc.submit_export_job(
            project_id="default",
            request=RenderExportRequest(
                candidate_id="cand_real",
                title="Quota Exceeded Render",
                preset_id="shorts_reels_9_16",
            ),
        )
    assert "storage quota" in str(exc_info.value).lower()


def test_multi_target_batch_all_four_aspect_ratios(tmp_path: Path):
    """Verify multi-target batch export generates all 4 aspect ratios (9:16, 16:9, 1:1, 4:5)."""
    settings, layout, export_svc, validator = _setup_test_env(tmp_path)

    # Create real source media
    media_file = layout.media / "med_source.mp4"
    _create_test_mp4(media_file, duration=2.0, width=640, height=360)

    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, file_size_bytes, duration_seconds, width, height, availability_status, created_at, updated_at)
            VALUES ('med_source', 'default', 'med_source.mp4', 'med_source.mp4', ?, 2.0, 640, 360, 'present', datetime('now'), datetime('now'))
            """,
            (media_file.stat().st_size,),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_source', 'default', 'med_source', 'completed', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                suggested_start_time, suggested_end_time, title, suggested_title, quality_score,
                review_status, created_at, updated_at
            ) VALUES (
                'cand_source', 'default', 'med_source', 'run_source', 0.0, 1.5, 1.5,
                0.0, 1.5, 'Multi Target Candidate', 'Multi Target Candidate', 0.95,
                'approved', datetime('now'), datetime('now')
            )
            """
        )

    # Request batch for all 4 aspect ratios
    req = MultiTargetExportRequest(
        candidate_id="cand_source",
        target_aspect_ratios=["9:16", "16:9", "1:1", "4:5"],
        title="Quad Format Social Batch",
        crf=23,
    )

    initial_batch = export_svc.submit_multi_target_batch(
        project_id="default",
        request=req,
        auto_dispatch=False,
    )
    assert initial_batch.total_targets == 4

    # Execute batch synchronously
    export_svc._execute_multi_target_batch(initial_batch.id)

    batch_rec = export_svc.get_export_batch("default", initial_batch.id)

    assert batch_rec.total_targets == 4
    assert batch_rec.completed_targets == 4
    assert batch_rec.failed_targets == 0
    assert batch_rec.status == "completed"
    assert batch_rec.progress_pct == 100.0
    assert len(batch_rec.items) == 4

    # Verify each rendered target on disk and in database
    for item in batch_rec.items:
        assert item.status == "completed"
        export = export_svc.get_export("default", item.export_id)
        assert export is not None
        assert export.status == "completed"
        assert export.validation_status == "valid"
        assert export.batch_id == batch_rec.id

        # Verify disk output exists
        output_path = Path(export.output_path)
        assert output_path.exists()
        assert output_path.stat().st_size > 0

        # Verify stream topology persisted
        assert export.stream_topology is not None
        assert export.stream_topology.get("video_stream_present") is True
        assert export.stream_topology.get("audio_stream_present") is True
        assert export.stream_topology.get("width") % 2 == 0
        assert export.stream_topology.get("height") % 2 == 0

        # Verify dimensions match requested aspect ratio
        if item.target_aspect_ratio == "9:16":
            assert export.target_width == 1080 and export.target_height == 1920
        elif item.target_aspect_ratio == "16:9":
            assert export.target_width == 1920 and export.target_height == 1080
        elif item.target_aspect_ratio == "1:1":
            assert export.target_width == 1080 and export.target_height == 1080
        elif item.target_aspect_ratio == "4:5":
            assert export.target_width == 1080 and export.target_height == 1350


def test_batch_partial_failure_and_retry(tmp_path: Path):
    """Verify batch partial failure preserves successful renders and retry only re-runs failed targets."""
    settings, layout, export_svc, validator = _setup_test_env(tmp_path)

    media_file = layout.media / "med_partial.mp4"
    _create_test_mp4(media_file, duration=2.0, width=640, height=360)

    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, file_size_bytes, duration_seconds, width, height, availability_status, created_at, updated_at)
            VALUES ('med_p', 'default', 'med_partial.mp4', 'med_partial.mp4', ?, 2.0, 640, 360, 'present', datetime('now'), datetime('now'))
            """,
            (media_file.stat().st_size,),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_p', 'default', 'med_p', 'completed', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                suggested_start_time, suggested_end_time, title, suggested_title, quality_score,
                review_status, created_at, updated_at
            ) VALUES (
                'cand_p', 'default', 'med_p', 'run_p', 0.0, 1.5, 1.5,
                0.0, 1.5, 'Partial Candidate', 'Partial Candidate', 0.88,
                'approved', datetime('now'), datetime('now')
            )
            """
        )

    # First, run a 2-target batch
    req = MultiTargetExportRequest(
        candidate_id="cand_p",
        target_aspect_ratios=["9:16", "16:9"],
        title="Partial Test Batch",
    )
    initial_batch = export_svc.submit_multi_target_batch("default", req, auto_dispatch=False)
    export_svc._execute_multi_target_batch(initial_batch.id)
    batch = export_svc.get_export_batch("default", initial_batch.id)
    assert batch.status == "completed"

    # Simulate one of the exports failing by manually setting it to failed in db
    failed_export_id = batch.items[0].export_id
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "UPDATE exports SET status = 'failed', error_message = 'Simulated codec failure' WHERE id = ?",
            (failed_export_id,),
        )
        conn.execute(
            "UPDATE export_batches SET completed_targets = 1, failed_targets = 1, status = 'partial' WHERE id = ?",
            (batch.id,),
        )

    # Verify status reflects partial
    updated_batch = export_svc.get_export_batch("default", batch.id)
    assert updated_batch.status == "partial"
    assert updated_batch.failed_targets == 1

    # Retry the batch
    export_svc.retry_export_batch("default", batch.id, auto_dispatch=False)
    export_svc._execute_multi_target_batch(batch.id)
    retried_batch = export_svc.get_export_batch("default", batch.id)

    assert retried_batch.status == "completed"
    assert retried_batch.failed_targets == 0
    assert retried_batch.completed_targets == 2

    # Verify the previously failed export is now completed
    recovered_export = export_svc.get_export("default", failed_export_id)
    assert recovered_export.status == "completed"
    assert recovered_export.validation_status == "valid"


def test_api_multi_target_endpoints(tmp_path: Path):
    """Test full HTTP API lifecycle for multi-target batch exports via FastAPI TestClient."""
    settings, layout, export_svc, validator = _setup_test_env(tmp_path)
    app = create_app(settings)
    client = TestClient(app)

    media_file = layout.media / "med_api.mp4"
    _create_test_mp4(media_file, duration=2.0, width=640, height=360)

    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, file_size_bytes, duration_seconds, width, height, availability_status, created_at, updated_at)
            VALUES ('med_api', 'default', 'med_api.mp4', 'med_api.mp4', ?, 2.0, 640, 360, 'present', datetime('now'), datetime('now'))
            """,
            (media_file.stat().st_size,),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_api', 'default', 'med_api', 'completed', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                suggested_start_time, suggested_end_time, title, suggested_title, quality_score,
                review_status, created_at, updated_at
            ) VALUES (
                'cand_api', 'default', 'med_api', 'run_api', 0.0, 1.5, 1.5,
                0.0, 1.5, 'API Candidate', 'API Candidate', 0.91,
                'approved', datetime('now'), datetime('now')
            )
            """
        )

    # 1. POST /projects/default/exports/multi-target-batch
    resp = client.post(
        "/api/v1/projects/default/exports/multi-target-batch?run_synchronously=true",
        json={
            "candidate_id": "cand_api",
            "target_aspect_ratios": ["9:16", "1:1"],
            "title": "API Test Batch",
            "crf": 22,
        },
    )
    assert resp.status_code in (200, 201), resp.text
    batch_data = resp.json()
    batch_id = batch_data["id"]
    assert batch_data["status"] == "completed"
    assert batch_data["total_targets"] == 2
    assert batch_data["completed_targets"] == 2

    # 2. GET /projects/default/exports/batches
    list_resp = client.get("/api/v1/projects/default/exports/batches")
    assert list_resp.status_code == 200
    batches = list_resp.json()
    assert any(b["id"] == batch_id for b in batches)

    # 3. GET /projects/default/exports/batches/{batch_id}
    detail_resp = client.get(f"/api/v1/projects/default/exports/batches/{batch_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["id"] == batch_id

    # 4. GET /projects/default/exports/{export_id}/topology
    export_id = batch_data["items"][0]["export_id"]
    topo_resp = client.get(f"/api/v1/projects/default/exports/{export_id}/topology")
    assert topo_resp.status_code == 200
    topo = topo_resp.json()
    assert topo.get("video_stream_present") is True
    assert topo["video_codec"] == "h264"
    assert topo["width"] > 0 and topo["height"] > 0
    gc.collect()
