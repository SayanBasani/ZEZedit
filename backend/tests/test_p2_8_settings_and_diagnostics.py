"""Comprehensive test suite for P2.8: Settings, System Diagnostics, Model Management & Production Readiness (Module J)."""

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.integrations.ollama import OllamaProvider
from app.main import create_app
from app.schemas.core import AppSettingsUpdateRequest, ModelPullRequest
from app.services.backup_service import BackupService
from app.services.model_pull_service import ModelPullService
from app.services.settings_service import SettingsService
from app.services.storage import StorageService


@pytest.fixture
def test_env(tmp_path: Path):
    """Setup isolated test environment with SQLite schema and storage directories."""
    db_dir = tmp_path / "db"
    db_dir.mkdir(parents=True)
    db_file = db_dir / "zezedit.db"

    # Setup base schema including migration 0027
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            project_id TEXT,
            media_asset_id TEXT,
            parent_job_id TEXT,
            job_type TEXT NOT NULL,
            status TEXT NOT NULL,
            priority INTEGER DEFAULT 100,
            progress_pct REAL DEFAULT 0.0,
            current_stage TEXT,
            worker_id TEXT,
            worker_pid INTEGER,
            input_config_json TEXT,
            result_metadata_json TEXT,
            error_message TEXT,
            retry_count INTEGER DEFAULT 0,
            max_attempts INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT,
            cancellation_requested_at TEXT,
            cancelled_at TEXT,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            checksum_sha256 TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );
        """
    )
    conn.execute("INSERT INTO schema_migrations VALUES ('0027', 'p2_8', 'abc', '2026-11-21T00:00:00Z');")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ollama_model_inventory (
            id TEXT PRIMARY KEY,
            model_name TEXT NOT NULL,
            tag TEXT NOT NULL DEFAULT 'latest',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            digest TEXT,
            family TEXT,
            parameter_size TEXT,
            quantization_level TEXT,
            modified_at TEXT,
            synced_at TEXT NOT NULL,
            details_json TEXT
        );
        """
    )
    conn.commit()
    conn.close()

    # Create managed directories
    layout = StorageLayout.from_root(tmp_path)
    layout.ensure_directories()

    settings = Settings(
        storage_root=tmp_path,
        environment="test",
        app_version="2.0.0-test",
        ollama_base_url="http://127.0.0.1:11434",
    )

    return {"settings": settings, "layout": layout, "db_path": db_file, "root": tmp_path}


@pytest.fixture
def client(test_env):
    """FastAPI test client with injected dependencies."""
    settings = test_env["settings"]
    app = create_app(settings)
    app.state.storage = test_env["layout"]
    app.state.settings = settings
    return TestClient(app)


# ==================== PHASE 1: OLLAMA INVENTORY TESTS ====================

def test_ollama_inventory_live_sync_and_persistence(test_env):
    """Verify live synchronization from /api/tags, model detail extraction, and DB persistence."""
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        timeout_seconds=2.0,
        db_path=test_env["db_path"],
    )

    mock_tags_payload = {
        "models": [
            {
                "name": "qwen3-vl:4b-instruct",
                "size": 4200000000,
                "digest": "sha256:1234567890abcdef",
                "modified_at": "2026-11-20T10:00:00Z",
                "details": {
                    "family": "qwen2",
                    "parameter_size": "4B",
                    "quantization_level": "Q4_K_M",
                },
            },
            {
                "name": "llava:7b",
                "size": 4700000000,
                "digest": "sha256:fedcba0987654321",
                "modified_at": "2026-11-21T08:00:00Z",
                "details": {
                    "family": "llama",
                    "parameter_size": "7B",
                    "quantization_level": "Q4_0",
                },
            },
        ]
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_tags_payload

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_resp
        inv = asyncio.run(provider.sync_inventory())

    assert inv.status == "connected"
    assert inv.reachable is True
    assert inv.source == "live"
    assert inv.is_stale is False
    assert len(inv.models) == 2
    assert "qwen3-vl:4b-instruct" in inv.model_names
    assert "llava:7b" in inv.model_names
    assert inv.models[0].parameter_size == "4B"

    # Verify persistent cache in SQLite
    cached = provider.get_cached_inventory()
    assert cached.source == "cached"
    assert cached.is_stale is True
    assert len(cached.models) == 2
    assert "qwen3-vl:4b-instruct" in cached.model_names


def test_ollama_inventory_timeout_and_offline_cache_fallback(test_env):
    """Verify timeout and offline daemon distinguishability and non-blocking cached fallback."""
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        timeout_seconds=2.0,
        db_path=test_env["db_path"],
    )

    # 1. Pre-seed cache
    with sqlite3.connect(str(test_env["db_path"])) as conn:
        conn.execute(
            """
            INSERT INTO ollama_model_inventory (id, model_name, tag, size_bytes, synced_at)
            VALUES ('mdl_1', 'cached-vision:7b', '7b', 4000000000, '2026-11-20T12:00:00Z')
            """
        )

    # 2. Simulate timeout
    with patch("httpx.AsyncClient.get", side_effect=httpx.TimeoutException("Read timed out")):
        inv_timeout = asyncio.run(provider.sync_inventory())

    assert inv_timeout.status == "timeout"
    assert inv_timeout.reachable is False
    assert inv_timeout.source == "cached"
    assert inv_timeout.is_stale is True
    assert "cached-vision:7b" in inv_timeout.model_names
    assert "timed out" in inv_timeout.details.lower()

    # 3. Simulate connection refused
    with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("Connection refused")):
        inv_offline = asyncio.run(provider.sync_inventory())

    assert inv_offline.status == "daemon_unavailable"
    assert inv_offline.reachable is False
    assert inv_offline.source == "cached"
    assert inv_offline.is_stale is True
    assert "cached-vision:7b" in inv_offline.model_names
    assert "unreachable" in inv_offline.details.lower()


def test_model_selection_safety_and_availability(test_env, client):
    """Verify model selection safety (Phase 1.3): reject uninstalled model when Ollama is connected."""
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        timeout_seconds=2.0,
        db_path=test_env["db_path"],
    )

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"models": [{"name": "qwen3-vl:4b-instruct"}]}

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_resp
        avail_ok = asyncio.run(provider.check_model_availability("qwen3-vl:4b-instruct"))
        assert avail_ok["available"] is True

        avail_missing = asyncio.run(provider.check_model_availability("nonexistent-model:99b"))
        assert avail_missing["available"] is False

    # Test PATCH /api/v1/ai-providers/ollama rejects nonexistent model
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_resp
        res = client.patch(
            "/api/v1/ai-providers/ollama",
            json={"active_model": "uninstalled-fake-model:100b"},
        )
        assert res.status_code == 400
        assert "not installed" in res.json()["detail"].lower()


# ==================== PHASE 2: MODEL PULL TESTS ====================

def test_asynchronous_model_pull_lifecycle_and_cancellation(test_env):
    """Verify asynchronous 202 Accepted, progress tracking, duplicate guard, and cancellation."""
    pull_svc = ModelPullService(settings=test_env["settings"], db_path=test_env["db_path"])

    # 1. Start pull (202 Accepted)
    pull = pull_svc.submit_pull(model_name="qwen2.5:0.5b")
    assert pull.job_id.startswith("job_pull_")
    assert pull.model_name == "qwen2.5:0.5b"
    assert pull.status in ("queued", "downloading")

    # 2. Duplicate pull guard: submitting same model returns existing active job
    dup = pull_svc.submit_pull(model_name="qwen2.5:0.5b")
    assert dup.job_id == pull.job_id

    # 3. Read progress
    prog = pull_svc.get_pull_progress(pull.job_id)
    assert prog is not None
    assert prog.model_name == "qwen2.5:0.5b"

    # 4. Cancel pull
    cancel_res = pull_svc.cancel_pull(pull.job_id)
    assert cancel_res["cancelled"] is True
    assert cancel_res["status"] == "cancelled"

    post_cancel = pull_svc.get_pull_progress(pull.job_id)
    assert post_cancel.status == "cancelled"


def test_api_model_pull_endpoints(client):
    """Test API endpoints for starting, polling, and cancelling model pull."""
    # 1. Start pull
    res = client.post("/api/v1/ai-providers/ollama/pull", json={"model_name": "qwen2.5:0.5b"})
    assert res.status_code == 202
    job_id = res.json()["job_id"]
    assert job_id.startswith("job_pull_")

    # 2. Poll progress
    poll_res = client.get(f"/api/v1/ai-providers/ollama/pull/{job_id}")
    assert poll_res.status_code == 200
    assert poll_res.json()["model_name"] == "qwen2.5:0.5b"

    # 3. Cancel
    cancel_res = client.post(f"/api/v1/ai-providers/ollama/pull/{job_id}/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["cancelled"] is True

    # 4. List pulls
    list_res = client.get("/api/v1/ai-providers/ollama/pulls")
    assert list_res.status_code == 200
    assert len(list_res.json()) >= 1


# ==================== PHASE 3 & 4: HARDWARE, STORAGE & DB DIAGNOSTICS ====================

def test_unified_system_diagnostics_coverage(test_env, client):
    """Verify unified diagnostics inspects hardware, media tooling, 11 storage directories, and DB PRAGMAs."""
    res = client.get("/api/v1/health/system-diagnostics")
    assert res.status_code == 200
    data = res.json()

    assert data["overall_status"] in ("healthy", "degraded", "action_required")
    assert "timestamp" in data

    # 1. Hardware
    hw = data["hardware"]
    assert hw["cpu_logical_cores"] >= 1
    assert hw["ram_total_bytes"] >= 0
    assert hw["os_platform"] != ""
    assert "python_version" in hw
    assert "app_version" in hw

    # 2. Tooling
    tool = data["tooling"]
    assert "ffmpeg_available" in tool
    assert "ffprobe_available" in tool
    assert "libx264" in tool["ffmpeg_acceleration_flags"]

    # 3. Storage - All 11 Managed Directories
    dirs = data["storage_directories"]
    cat_names = {d["category"] for d in dirs}
    expected_categories = {"db", "media", "proxies", "thumbnails", "analysis", "characters", "timelines", "shorts", "exports", "temp", "backups", "logs"}
    assert expected_categories.issubset(cat_names)

    for d in dirs:
        assert d["exists"] is True
        assert d["is_writable"] is True
        assert d["scan_error"] is None

    # 4. Database PRAGMAs
    db_diag = data["database"]
    assert db_diag["connected"] is True
    assert db_diag["integrity_check"] == "ok"
    assert db_diag["foreign_key_check"] == "ok"
    assert "app_settings" in db_diag["tables"]
    assert "jobs" in db_diag["tables"]

    # 5. Job Queue
    jq = data["job_queue"]
    assert jq["total_jobs"] >= 0


# ==================== PHASE 5: SETTINGS VALIDATION & BOUNDS ====================

def test_settings_defensive_bounds_validation(client):
    """Verify backend boundary validation strictly rejects invalid settings values."""
    # 1. Invalid aspect ratio
    res_ar = client.patch(
        "/api/v1/settings",
        json={"default_export_preferences": {"aspect_ratio": "99:99"}},
    )
    assert res_ar.status_code == 422

    # 2. Invalid codec
    res_codec = client.patch(
        "/api/v1/settings",
        json={"default_export_preferences": {"codec": "invalid_codec_xyz"}},
    )
    assert res_codec.status_code == 422

    # 3. Invalid CPU threads (>64 or <1)
    res_cpu = client.patch(
        "/api/v1/settings",
        json={"cpu_processing_limits": {"max_threads": 128}},
    )
    assert res_cpu.status_code == 422

    # 4. Invalid memory limits (<512 MB)
    res_mem = client.patch(
        "/api/v1/settings",
        json={"memory_limits_mb": 100},
    )
    assert res_mem.status_code == 422

    # 5. Invalid Ollama URL with shell metacharacters
    res_url = client.patch(
        "/api/v1/settings",
        json={"ai_provider_config": {"ollama_base_url": "http://127.0.0.1:11434; rm -rf /"}},
    )
    assert res_url.status_code == 422

    # 6. Valid settings update succeeds and persists
    res_valid = client.patch(
        "/api/v1/settings",
        json={
            "proxy_resolution": "720p",
            "memory_limits_mb": 16384,
            "cpu_processing_limits": {"max_threads": 8, "max_concurrent_jobs": 2},
            "default_export_preferences": {"aspect_ratio": "9:16", "codec": "libx264", "crf": 20},
        },
    )
    assert res_valid.status_code == 200
    saved = res_valid.json()
    assert saved["proxy_resolution"] == "720p"
    assert saved["memory_limits_mb"] == 16384
    assert saved["cpu_processing_limits"]["max_threads"] == 8


# ==================== PHASE 6: DATABASE BACKUP & SAFE RESTORE ====================

def test_database_backup_and_safe_restore_with_rollback(test_env):
    """Verify online backup, safety checkpoint creation, and corruption rollback."""
    backup_svc = BackupService(
        db_path=test_env["db_path"],
        backups_dir=test_env["layout"].backups,
    )

    # 1. Create verified backup
    bk = backup_svc.create_backup(label="test_snapshot")
    assert bk["integrity_verified"] is True
    backup_file = bk["backup_filename"]
    assert (test_env["layout"].backups / backup_file).exists()

    # 2. Restore backup
    restore_res = backup_svc.restore_backup(backup_file)
    assert restore_res["status"] == "success"
    assert "safety_snapshot" in restore_res
    assert restore_res["restored_from"] == backup_file

    # 3. Attempt restore of corrupted backup file -> must reject without altering active DB
    corrupt_file = test_env["layout"].backups / "corrupted_backup.db"
    corrupt_file.write_text("NOT A VALID SQLITE DATABASE", encoding="utf-8")

    with pytest.raises(Exception) as exc_info:
        backup_svc.restore_backup("corrupted_backup.db")
    assert any(w in str(exc_info.value).lower() for w in ("database", "integrity", "corrupt"))
