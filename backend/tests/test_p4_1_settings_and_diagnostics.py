"""Comprehensive test suite for P4.1 Phase 3: Existing Settings & Diagnostics Integration.

Validates:
1. Default acceleration mode invariance (CPU/libx264 default).
2. Settings persistence preserving unrelated preferences.
3. Strict validation: rejection of unknown and unverified hardware acceleration modes.
4. Health diagnostics & probe endpoints.
5. Unified diagnostics integration.
"""

import asyncio
import json
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.main import create_app
from app.schemas.core import AppSettingsUpdateRequest
from app.schemas.health import EncoderProbeResult, GPUInfo, HardwareAccelerationDiagnostics
from app.services.hardware_acceleration import HardwareAccelerationService
from app.services.settings_service import SettingsService


@pytest.fixture
def test_env(tmp_path: Path):
    """Setup isolated test environment with SQLite schema and storage directories."""
    layout = StorageLayout.from_root(tmp_path)
    layout.ensure_directories()
    db_file = layout.db_file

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
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            checksum_sha256 TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );
        """
    )
    conn.execute("INSERT INTO schema_migrations VALUES ('0032', 'p4_1', 'abc', '2026-11-22T00:00:00Z');")
    conn.commit()
    conn.close()

    settings = Settings(
        environment="test",
        storage_root=str(tmp_path),
        database_path=str(db_file),
    )
    return {
        "db_file": db_file,
        "settings": settings,
        "layout": layout,
        "tmp_path": tmp_path,
    }


def test_default_export_preferences_includes_cpu_mode(test_env):
    """Verify default export preferences specify CPU acceleration mode."""
    svc = SettingsService(settings=test_env["settings"], db_path=test_env["db_file"])
    app_settings = svc.get_settings()

    assert "default_export_preferences" in app_settings.model_dump()
    prefs = app_settings.default_export_preferences
    assert prefs.get("acceleration_mode") == "cpu"
    assert prefs.get("codec") == "libx264"
    assert prefs.get("resolution") == "1080x1920"


def test_update_settings_persists_acceleration_mode_and_preserves_other_keys(test_env):
    """Updating acceleration mode preserves existing export preferences."""
    svc = SettingsService(settings=test_env["settings"], db_path=test_env["db_file"])

    # Update with custom resolution and CPU mode
    svc.update_settings(
        AppSettingsUpdateRequest(
            default_export_preferences={
                "resolution": "1920x1080",
                "codec": "libx264",
                "acceleration_mode": "auto",
                "custom_preset": "high_quality",
            }
        ).model_dump(exclude_unset=True)
    )

    updated = svc.get_settings()
    assert updated.default_export_preferences["acceleration_mode"] == "auto"
    assert updated.default_export_preferences["resolution"] == "1920x1080"
    assert updated.default_export_preferences["custom_preset"] == "high_quality"

    # Now update only acceleration_mode back to cpu
    svc.update_settings(
        AppSettingsUpdateRequest(
            default_export_preferences={
                "acceleration_mode": "cpu",
            }
        ).model_dump(exclude_unset=True)
    )

    re_updated = svc.get_settings()
    assert re_updated.default_export_preferences["acceleration_mode"] == "cpu"
    assert re_updated.default_export_preferences["resolution"] == "1920x1080"


def test_validation_rejects_invalid_acceleration_mode():
    """AppSettingsUpdateRequest validates acceleration_mode against allowed values."""
    with pytest.raises(ValueError, match="acceleration_mode must be one of"):
        AppSettingsUpdateRequest(
            default_export_preferences={
                "acceleration_mode": "cuda_experimental",
            }
        )


def test_validation_rejects_unsupported_hardware_mode():
    """Validation rejects explicit hardware acceleration when hardware is not operational."""
    mock_diag = HardwareAccelerationDiagnostics(
        gpu_detected=True,
        gpus=[GPUInfo(name="Intel UHD Graphics", vendor="Intel")],
        active_hardware_family="qsv",
        probes=[
            EncoderProbeResult(
                encoder_name="h264_qsv",
                codec="h264",
                family="qsv",
                status="verified",
            ),
            EncoderProbeResult(
                encoder_name="h264_amf",
                codec="h264",
                family="amf",
                status="unsupported",
                diagnostic_reason="No AMD GPU detected",
            ),
        ],
    )

    mock_svc = MagicMock()
    mock_svc.get_diagnostics.return_value = mock_diag

    with patch("app.services.hardware_acceleration.get_hardware_acceleration_service", return_value=mock_svc):
        # Selecting QSV should succeed
        req_qsv = AppSettingsUpdateRequest(
            default_export_preferences={"acceleration_mode": "qsv"}
        )
        assert req_qsv.default_export_preferences["acceleration_mode"] == "qsv"

        # Selecting AMF should fail
        with pytest.raises(ValueError, match="Hardware acceleration mode 'amf' cannot be selected"):
            AppSettingsUpdateRequest(
                default_export_preferences={"acceleration_mode": "amf"}
            )


def test_health_hardware_acceleration_api_endpoints(test_env):
    """FastAPI endpoints for hardware acceleration diagnostics and probing."""
    app = create_app(test_env["settings"])
    app.state.storage = test_env["layout"]
    app.state.settings = test_env["settings"]
    client = TestClient(app)

    mock_diag = HardwareAccelerationDiagnostics(
        gpu_detected=True,
        gpus=[
            GPUInfo(
                name="Intel(R) UHD Graphics",
                vendor="Intel",
                driver_version="32.0.101.7088",
            )
        ],
        active_hardware_family="qsv",
        probes=[
            EncoderProbeResult(
                encoder_name="h264_qsv",
                codec="h264",
                family="qsv",
                status="verified",
                probe_duration_seconds=0.15,
            )
        ],
        last_probe_timestamp="2026-11-22T12:00:00Z",
        telemetry_summary={"total_hardware_renders": 5},
    )

    with patch.object(HardwareAccelerationService, "get_diagnostics", return_value=mock_diag):
        # 1. GET /api/v1/health/hardware-acceleration
        res_get = client.get("/api/v1/health/hardware-acceleration")
        assert res_get.status_code == 200
        data_get = res_get.json()
        assert data_get["gpu_detected"] is True
        assert len(data_get["gpus"]) == 1
        assert data_get["gpus"][0]["name"] == "Intel(R) UHD Graphics"
        assert data_get["probes"][0]["encoder_name"] == "h264_qsv"
        assert data_get["probes"][0]["status"] == "verified"

        # 2. POST /api/v1/health/hardware-acceleration/probe
        res_probe = client.post("/api/v1/health/hardware-acceleration/probe")
        assert res_probe.status_code == 200
        data_probe = res_probe.json()
        assert data_probe["active_hardware_family"] == "qsv"


def test_settings_api_update_and_readback(test_env):
    """API PUT /api/v1/settings updates default export preferences."""
    app = create_app(test_env["settings"])
    app.state.storage = test_env["layout"]
    app.state.settings = test_env["settings"]
    client = TestClient(app)

    # 1. Read baseline
    res_init = client.get("/api/v1/settings")
    assert res_init.status_code == 200
    assert res_init.json()["default_export_preferences"]["acceleration_mode"] == "cpu"

    # 2. Update to auto mode
    payload = {
        "default_export_preferences": {
            "resolution": "1080x1920",
            "codec": "libx264",
            "acceleration_mode": "auto",
        }
    }
    res_update = client.patch("/api/v1/settings", json=payload)
    assert res_update.status_code == 200
    assert res_update.json()["default_export_preferences"]["acceleration_mode"] == "auto"

    # 3. Read back
    res_after = client.get("/api/v1/settings")
    assert res_after.status_code == 200
    assert res_after.json()["default_export_preferences"]["acceleration_mode"] == "auto"
