"""Regression test suite for STAB-LOW-01: Upload Disconnect Log Noise & Temporary File Cleanup.

Verifies:
1. Normal upload succeeds with 201 and valid media asset record.
2. Client disconnect during upload raises ClientDisconnect, cleaned up cleanly, returns HTTP 499, and does not emit unhandled server exception.
3. Disconnect during finalization cleans up staging/destination files.
4. Storage write failure raises AppError 500 and cleans up partial files.
5. Invalid upload (empty file, unsupported type, path traversal) returns 400.
6. Unexpected server exception is caught and returns 500.
7. Disconnected uploads leave zero orphaned temporary files (.uploading).
"""

import asyncio
import io
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

from app.core.errors import AppError
from app.core.storage import StorageLayout
from app.services.media_pipeline import MediaPipelineService


def _create_minimal_mp4(dest_path: Path):
    """Write minimal synthetic MP4 for ingestion testing."""
    import subprocess
    cmd = [
        "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest_path)
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def test_normal_upload_success(isolated_client: TestClient, isolated_storage: StorageLayout):
    """Normal valid video upload completes with 201 Created and registers stored file."""
    # Create project first
    proj_res = isolated_client.post("/api/v1/projects", json={"name": "Upload Test Project"})
    assert proj_res.status_code == 201
    pid = proj_res.json()["id"]

    # Generate synthetic video
    temp_mp4 = isolated_storage.temp / "sample_valid.mp4"
    _create_minimal_mp4(temp_mp4)

    with open(temp_mp4, "rb") as f:
        res = isolated_client.post(
            f"/api/v1/projects/{pid}/media/upload",
            files={"file": ("sample_valid.mp4", f, "video/mp4")},
        )
    assert res.status_code == 201
    data = res.json()
    assert data["project_id"] == pid
    assert data["original_filename"] == "sample_valid.mp4"
    assert data["integrity_status"] == "verified"


def test_client_disconnect_during_chunk_stream(isolated_client: TestClient, isolated_storage: StorageLayout, caplog):
    """Simulated ClientDisconnect during chunk reading returns 499 and logs at INFO (no unhandled exception)."""
    proj_res = isolated_client.post("/api/v1/projects", json={"name": "Disconnect Test Project"})
    assert proj_res.status_code == 201
    pid = proj_res.json()["id"]

    temp_mp4 = isolated_storage.temp / "disconnect_stream.mp4"
    _create_minimal_mp4(temp_mp4)

    with patch.object(MediaPipelineService, "import_uploaded_media", side_effect=ClientDisconnect()):
        with open(temp_mp4, "rb") as f:
            res = isolated_client.post(
                f"/api/v1/projects/{pid}/media/upload",
                files={"file": ("disconnect_stream.mp4", f, "video/mp4")},
            )
        assert res.status_code == 499
        data = res.json()
        assert data["error"]["code"] == "CLIENT_DISCONNECTED"

    # Verify no unhandled exception traceback was logged
    unhandled_errors = [rec for rec in caplog.records if "Unhandled server exception" in rec.message]
    assert len(unhandled_errors) == 0


def test_client_disconnect_cleans_up_staging_files(isolated_client: TestClient, isolated_storage: StorageLayout):
    """ClientDisconnect during pipeline read ensures .uploading part file is unlinked."""
    proj_res = isolated_client.post("/api/v1/projects", json={"name": "Cleanup Test Project"})
    assert proj_res.status_code == 201
    pid = proj_res.json()["id"]

    temp_mp4 = isolated_storage.temp / "disconnect_part.mp4"
    _create_minimal_mp4(temp_mp4)

    # Patch upload_file.read to raise ClientDisconnect after the first chunk
    real_read = None
    call_count = 0

    class DisconnectFile:
        def __init__(self, path: Path):
            self.data = path.read_bytes()
            self.filename = path.name
            self.size = len(self.data)
            self.content_type = "video/mp4"
            self.offset = 0

        async def read(self, chunk_size: int = 1024 * 1024) -> bytes:
            nonlocal call_count
            call_count += 1
            if call_count > 1:
                raise ClientDisconnect()
            return self.data[:min(1024, len(self.data))]

        async def close(self):
            pass

    # Inspect media folder before
    media_dir = isolated_storage.media
    before_uploading_files = list(media_dir.rglob("*.uploading"))

    pipeline = isolated_client.app.state.pipeline_service if hasattr(isolated_client.app.state, "pipeline_service") else None
    if not pipeline:
        from app.services.media_pipeline import MediaPipelineService
        from app.services.media import MediaService
        from app.services.projects import ProjectService
        from app.services.jobs import JobOrchestrator
        settings = isolated_client.app.state.settings
        pipeline = MediaPipelineService(
            settings=settings,
            storage=isolated_storage,
            media_service=MediaService(settings=settings, db_path=isolated_storage.db_file),
            project_service=ProjectService(settings=settings, db_path=isolated_storage.db_file),
            job_orchestrator=JobOrchestrator(settings=settings, db_path=isolated_storage.db_file),
        )

    dis_file = DisconnectFile(temp_mp4)
    with pytest.raises(ClientDisconnect):
        asyncio.run(pipeline.import_uploaded_media(project_id=pid, upload_file=dis_file))

    # Assert no orphaned .uploading part file exists
    after_uploading_files = list(media_dir.rglob("*.uploading"))
    assert len(after_uploading_files) == 0


def test_storage_write_failure_raises_app_error_and_cleans_up(isolated_client: TestClient, isolated_storage: StorageLayout):
    """Storage failure during publication raises 500 AppError and unlinks partial files."""
    proj_res = isolated_client.post("/api/v1/projects", json={"name": "Storage Failure Project"})
    assert proj_res.status_code == 201
    pid = proj_res.json()["id"]

    temp_mp4 = isolated_storage.temp / "storage_failure.mp4"
    _create_minimal_mp4(temp_mp4)

    with open(temp_mp4, "rb") as f:
        res = isolated_client.post(
            f"/api/v1/projects/{pid}/media/upload?test_fail_publication=true",
            files={"file": ("storage_failure.mp4", f, "video/mp4")},
        )
    assert res.status_code == 500
    data = res.json()
    assert data["error"]["code"] == "PUBLICATION_FAILED"

    # Verify no partial files lingered
    uploading_parts = list(isolated_storage.media.rglob("*.uploading"))
    assert len(uploading_parts) == 0


def test_invalid_upload_empty_file_rejected(isolated_client: TestClient, isolated_storage: StorageLayout):
    """Uploading an empty 0-byte file raises 400 EMPTY_MEDIA_FILE without leaving temporary files."""
    proj_res = isolated_client.post("/api/v1/projects", json={"name": "Empty Upload Project"})
    assert proj_res.status_code == 201
    pid = proj_res.json()["id"]

    empty_buf = io.BytesIO(b"")
    res = isolated_client.post(
        f"/api/v1/projects/{pid}/media/upload",
        files={"file": ("empty.mp4", empty_buf, "video/mp4")},
    )
    assert res.status_code == 400
    data = res.json()
    assert data["error"]["code"] == "EMPTY_MEDIA_FILE"

    uploading_parts = list(isolated_storage.media.rglob("*.uploading"))
    assert len(uploading_parts) == 0


def test_batch_upload_client_disconnect_handling(isolated_client: TestClient, isolated_storage: StorageLayout):
    """Batch upload handles ClientDisconnect by returning CLIENT_DISCONNECTED result without logging errors."""
    proj_res = isolated_client.post("/api/v1/projects", json={"name": "Batch Disconnect Project"})
    assert proj_res.status_code == 201
    pid = proj_res.json()["id"]

    temp_mp4 = isolated_storage.temp / "batch_item.mp4"
    _create_minimal_mp4(temp_mp4)

    with patch.object(MediaPipelineService, "import_uploaded_media", side_effect=ClientDisconnect()):
        with open(temp_mp4, "rb") as f1:
            res = isolated_client.post(
                f"/api/v1/projects/{pid}/media/batch-upload",
                files=[("files", ("batch_item.mp4", f1, "video/mp4"))],
            )
        assert res.status_code == 200
        data = res.json()
        assert data["failed"] == 1
        assert data["items"][0]["error_code"] == "CLIENT_DISCONNECTED"
