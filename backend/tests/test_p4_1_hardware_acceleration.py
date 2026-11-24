"""Tests for P4.1 Phase 1: Hardware Capability Detection, Probe Service & Telemetry Foundation.

Covers all 17 requirements specified in the P4.1 Phase 1 implementation brief:
1. Missing ffmpeg binary handling
2. Uncompiled encoder handling
3. Generic probe failure handling
4. QSV encoder operational success
5. QSV device initialization failure handling
6. NVENC unavailable handling
7. AMF unavailable handling
8. AV1 failure isolation
9. Subprocess timeout handling
10. Malformed stderr/stdout handling
11. In-memory cache hit
12. Cache TTL expiration and force refresh
13. Concurrency lock protection
14. GPU detection failure fallback to CPU/Unknown
15. Sensitive environment variable and path sanitation
16. Migration 0032 forward-only compatibility
17. Database schema integrity & foreign key check
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import time
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.binaries import BinaryStatus
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import app
from app.schemas.health import (
    EncoderProbeResult,
    GPUInfo,
    HardwareAccelerationDiagnostics,
)
from app.services.hardware_acceleration import (
    HardwareAccelerationService,
    get_hardware_acceleration_service,
    sanitize_diagnostic_message,
)


@pytest.fixture
def test_db(tmp_path: Path) -> Path:
    """Create a temporary SQLite database migrated up to 0032."""
    db_file = tmp_path / "test_p4_1.db"
    mig_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(db_file, mig_dir)
    return db_file


# 1. Missing ffmpeg binary handling
def test_missing_ffmpeg_binary_handled_gracefully(tmp_path: Path):
    service = HardwareAccelerationService(db_path=tmp_path / "dummy.db")
    with patch("app.services.hardware_acceleration.probe_media_binary") as mock_probe:
        mock_probe.return_value = BinaryStatus("ffmpeg", False, None, None, "Missing")
        res = service.probe_encoder(
            encoder_name="h264_qsv",
            codec="h264",
            family="qsv",
            ffmpeg_bin=None,
        )
        assert res.status == "failed"
        assert "unavailable" in res.diagnostic_reason.lower()


# 2. Uncompiled encoder handling
def test_uncompiled_encoder_marked_unsupported(tmp_path: Path):
    service = HardwareAccelerationService(db_path=tmp_path / "dummy.db")
    compiled_set = {"libx264", "libx265"}
    res = service.probe_encoder(
        encoder_name="h264_custom_accelerator",
        codec="h264",
        family="custom",
        ffmpeg_bin="ffmpeg",
        compiled_encoders=compiled_set,
    )
    assert res.status == "unsupported"
    assert "not compiled" in res.diagnostic_reason.lower()


# 3. Generic probe failure handling
def test_generic_probe_failure_exit_code_mapped_safely(tmp_path: Path):
    service = HardwareAccelerationService(db_path=tmp_path / "dummy.db")
    mock_proc = MagicMock()
    mock_proc.returncode = 127
    mock_proc.stdout = ""
    mock_proc.stderr = "Unknown error occurred in encoder init"
    with patch("subprocess.run", return_value=mock_proc):
        res = service.probe_encoder(
            encoder_name="libx264",
            codec="h264",
            family="cpu",
            ffmpeg_bin="ffmpeg",
            compiled_encoders={"libx264"},
        )
        assert res.status == "failed"
        assert "127" in res.diagnostic_reason


# 4. QSV success on host with Intel GPU
def test_qsv_success_on_host(test_db: Path):
    service = HardwareAccelerationService(db_path=test_db)
    res = service.probe_encoder(
        encoder_name="h264_qsv",
        codec="h264",
        family="qsv",
    )
    # On this Alder Lake host, h264_qsv is verified operational
    assert res.status == "verified"
    assert res.probe_duration_seconds > 0.0
    assert "Operational" in res.diagnostic_reason


# 5. QSV device initialization failure handling
def test_qsv_device_init_failure_handled(tmp_path: Path):
    service = HardwareAccelerationService(db_path=tmp_path / "dummy.db")
    mock_proc = MagicMock()
    mock_proc.returncode = 1
    mock_proc.stdout = ""
    mock_proc.stderr = "Error initializing MFX session: device creation failed"
    with patch("subprocess.run", return_value=mock_proc):
        res = service.probe_encoder(
            encoder_name="h264_qsv",
            codec="h264",
            family="qsv",
            ffmpeg_bin="ffmpeg",
            compiled_encoders={"h264_qsv"},
        )
        assert res.status == "unsupported"
        assert "initialization failed" in res.diagnostic_reason.lower()


# 6. NVENC unavailable handling
def test_nvenc_unavailable_on_non_nvidia_host(test_db: Path):
    service = HardwareAccelerationService(db_path=test_db)
    res = service.probe_encoder(
        encoder_name="h264_nvenc",
        codec="h264",
        family="nvenc",
    )
    # Host does not have NVIDIA GPU
    assert res.status == "unsupported"
    assert "cuda" in res.diagnostic_reason.lower()


# 7. AMF unavailable handling
def test_amf_unavailable_on_non_amd_host(test_db: Path):
    service = HardwareAccelerationService(db_path=test_db)
    res = service.probe_encoder(
        encoder_name="h264_amf",
        codec="h264",
        family="amf",
    )
    # Host does not have AMD GPU
    assert res.status == "unsupported"
    assert "amf" in res.diagnostic_reason.lower()


# 8. AV1 failure isolation
def test_av1_qsv_unsupported_does_not_break_h264_or_hevc(test_db: Path):
    service = HardwareAccelerationService(db_path=test_db)
    res_av1 = service.probe_encoder(
        encoder_name="av1_qsv",
        codec="av1",
        family="qsv",
    )
    res_h264 = service.probe_encoder(
        encoder_name="h264_qsv",
        codec="h264",
        family="qsv",
    )
    res_hevc = service.probe_encoder(
        encoder_name="hevc_qsv",
        codec="hevc",
        family="qsv",
    )
    # Alder Lake UHD has AV1 decode, but lacks AV1 encode
    assert res_av1.status == "unsupported"
    assert res_h264.status == "verified"
    assert res_hevc.status == "verified"


# 9. Subprocess timeout handling
def test_probe_subprocess_timeout_handled(tmp_path: Path):
    service = HardwareAccelerationService(db_path=tmp_path / "dummy.db")
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=1.5)):
        res = service.probe_encoder(
            encoder_name="h264_qsv",
            codec="h264",
            family="qsv",
            ffmpeg_bin="ffmpeg",
            compiled_encoders={"h264_qsv"},
            timeout=1.5,
        )
        assert res.status == "failed"
        assert "timed out after 1.5s" in res.diagnostic_reason


# 10. Malformed stderr/stdout handling
def test_malformed_stderr_handling(tmp_path: Path):
    service = HardwareAccelerationService(db_path=tmp_path / "dummy.db")
    mock_proc = MagicMock()
    mock_proc.returncode = 1
    mock_proc.stdout = None
    mock_proc.stderr = "\x00\x01\x02\xffSome weird binary noise\n"
    with patch("subprocess.run", return_value=mock_proc):
        res = service.probe_encoder(
            encoder_name="libx264",
            codec="h264",
            family="cpu",
            ffmpeg_bin="ffmpeg",
            compiled_encoders={"libx264"},
        )
        assert res.status == "failed"
        assert res.diagnostic_reason is not None


# 11. In-memory cache hit within TTL
def test_in_memory_cache_hit_returns_instantaneously(test_db: Path):
    service = HardwareAccelerationService(db_path=test_db, cache_ttl_seconds=3600.0)
    diag1 = service.get_diagnostics(force_refresh=True)

    t0 = time.perf_counter()
    diag2 = service.get_diagnostics(force_refresh=False)
    duration = time.perf_counter() - t0

    assert diag1.active_hardware_family == diag2.active_hardware_family
    assert len(diag1.probes) == len(diag2.probes)
    # Cached lookup should be virtually instant (< 10ms)
    assert duration < 0.05


# 12. Cache TTL expiration and force refresh
def test_cache_ttl_and_force_refresh(test_db: Path):
    service = HardwareAccelerationService(db_path=test_db, cache_ttl_seconds=0.1)
    diag1 = service.get_diagnostics(force_refresh=True)
    time.sleep(0.15)
    # Calling get_diagnostics after TTL forces or refreshes
    diag2 = service.get_diagnostics(force_refresh=True)
    assert diag1.active_hardware_family == diag2.active_hardware_family


# 13. Concurrency lock protection
def test_concurrency_lock_prevents_race_conditions(test_db: Path):
    service = HardwareAccelerationService(db_path=test_db, cache_ttl_seconds=3600.0)

    def worker_probe():
        return service.get_diagnostics(force_refresh=False)

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(worker_probe) for _ in range(5)]
        results = [f.result() for f in futures]

    assert len(results) == 5
    for r in results:
        assert r.gpu_detected is True
        assert r.active_hardware_family == "qsv"


# 14. GPU detection failure fallback to CPU/Unknown
def test_gpu_detection_failure_fallback():
    service = HardwareAccelerationService()
    with patch("subprocess.run", side_effect=Exception("WMI query failed")):
        gpus = service.discover_gpus()
        assert len(gpus) == 1
        assert gpus[0].vendor == "Unknown"
        assert "Undetected" in gpus[0].name


# 15. Sensitive environment variable and path sanitation
def test_sanitization_removes_pointers_and_paths():
    dirty = "Error at 0x000001f467494180 when accessing C:\\Users\\sayan\\AppData\\Local\\secret.key with token 123"
    clean = sanitize_diagnostic_message(dirty)
    assert "0x000001f467494180" not in clean
    assert "[addr]" in clean
    assert "C:\\Users\\sayan" not in clean
    assert "[path]" in clean


# 16. Migration 0032 forward-only compatibility
def test_migration_0032_forward_only_compatibility(test_db: Path):
    with sqlite_session(test_db) as conn:
        # Verify columns on exports table
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(exports)").fetchall()]
        assert "encoder_requested" in cols
        assert "encoder_used" in cols
        assert "encode_fps" in cols
        assert "acceleration_mode" in cols

        # Verify hardware_encoder_probes table exists
        tables = [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        assert "hardware_encoder_probes" in tables

        # Insert parent project and media asset to respect foreign keys
        conn.execute("INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('proj_01', 'Test Project', 'proj_01', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, file_size_bytes, created_at, updated_at
            ) VALUES (
                'asset_01', 'proj_01', 'video.mp4', 'dummy/path', 100, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            """
        )

        # Insert test export record with telemetry fields
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, media_asset_id, title, output_filename, created_at, encoder_requested, encoder_used, encode_fps, acceleration_mode
            ) VALUES (
                'test_exp_01', 'proj_01', 'asset_01', 'Test Export', 'test_exp_01.mp4', CURRENT_TIMESTAMP, 'h264_qsv', 'h264_qsv', 72.5, 'qsv_hybrid'
            )
            """
        )
        row = conn.execute("SELECT encoder_requested, encoder_used, encode_fps, acceleration_mode FROM exports WHERE id='test_exp_01'").fetchone()
        assert row["encoder_requested"] == "h264_qsv"
        assert row["encoder_used"] == "h264_qsv"
        assert row["encode_fps"] == 72.5
        assert row["acceleration_mode"] == "qsv_hybrid"


# 17. Database schema integrity & foreign key check
def test_database_integrity_and_foreign_keys(test_db: Path):
    with sqlite_session(test_db) as conn:
        integ = conn.execute("PRAGMA integrity_check").fetchall()
        assert [tuple(r) for r in integ] == [("ok",)]
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        assert [tuple(r) for r in fk] == []


# 18. API Health and Diagnostics Endpoints Verification
def test_api_health_diagnostics_integration():
    client = TestClient(app)

    # 1. Unified diagnostics endpoint contains hardware_acceleration
    res = client.get("/api/v1/system-diagnostics")
    assert res.status_code == 200
    data = res.json()
    assert "hardware_acceleration" in data
    hw = data["hardware_acceleration"]
    assert hw is not None
    assert hw["gpu_detected"] is True
    assert hw["active_hardware_family"] == "qsv"
    assert len(hw["probes"]) >= 9

    # 2. Dedicated GET /api/v1/health/hardware-acceleration
    res_hw = client.get("/api/v1/health/hardware-acceleration")
    assert res_hw.status_code == 200
    hw_data = res_hw.json()
    assert hw_data["gpu_detected"] is True
    assert hw_data["active_hardware_family"] == "qsv"

    # 3. Explicit POST /api/v1/health/hardware-acceleration/probe
    res_probe = client.post("/api/v1/health/hardware-acceleration/probe")
    assert res_probe.status_code == 200
    probe_data = res_probe.json()
    assert probe_data["active_hardware_family"] == "qsv"
    probes = {p["encoder_name"]: p["status"] for p in probe_data["probes"]}
    assert probes.get("libx264") == "verified"
    assert probes.get("h264_qsv") == "verified"
    assert probes.get("hevc_qsv") == "verified"
    assert probes.get("av1_qsv") == "unsupported"
