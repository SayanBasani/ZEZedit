"""Phase 1 ZEZ Setup & Dependency Manager security, isolation, and preservation tests."""

import hashlib
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import AppError, ValidationError
from app.main import create_app
from app.schemas.health import EncoderProbeResult, GPUInfo, HardwareAccelerationDiagnostics
from app.services.setup_service import (
    EnvironmentManager,
    SetupService,
    is_version_compatible,
    redact_secrets,
)


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_secret_redaction_masks_keys_and_tokens() -> None:
    raw = "Error AIzaSyFakeKey1234567890 token=ya29.AbCdEf1234567890 client_secret=GOCSPX-SecretValue12345 encryption_key=MySecretKey=="
    redacted = redact_secrets(raw)
    assert "AIzaSyFakeKey1234567890" not in redacted
    assert "ya29.AbCdEf1234567890" not in redacted
    assert "GOCSPX-SecretValue12345" not in redacted
    assert "MySecretKey==" not in redacted
    assert "[REDACTED]" in redacted


def test_version_compatibility_and_mismatch_detection() -> None:
    assert is_version_compatible("3.14.6", ">=3.11,<3.15") is True
    assert is_version_compatible("3.10.11", ">=3.11,<3.15") is False
    assert is_version_compatible("3.14.6", ">=3.10,<3.13") is False
    assert is_version_compatible("3.11.9", ">=3.10,<3.13") is True


def test_environment_manager_rejects_unsafe_paths_and_unsupported_python(tmp_path: Path) -> None:
    mgr = EnvironmentManager(tmp_path)
    outside = tmp_path / "outside.exe"
    outside.write_text("x")
    with pytest.raises(ValidationError):
        mgr.validate_executable_path(outside)

    with pytest.raises(ValidationError):
        mgr.validate_executable_path(tmp_path / "envs" / ".." / "outside.exe")

    with pytest.raises(ValidationError):
        mgr.create_isolated_environment("bad env name!")

    # Current Python 3.14.6 must be rejected for >=3.10,<3.13 AI environment
    if not is_version_compatible(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}", ">=3.10,<3.13"):
        with pytest.raises(ValidationError, match="incompatible"):
            mgr.create_isolated_environment("stylizer-wan", expected_python_spec=">=3.10,<3.13")


def test_environment_manager_subprocess_timeout_and_sanitized_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mgr = EnvironmentManager(tmp_path)
    venv_dir = tmp_path / "envs" / "stylizer-wan"
    subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True, timeout=60.0)
    py_exe = venv_dir / "Scripts" / "python.exe"

    monkeypatch.setenv("ZEZEDIT_SOCIAL_ENCRYPTION_KEY", "SUPER_SECRET_KEY_VALUE")
    res = mgr.run_safe_subprocess(
        py_exe,
        ["-c", "import os; print(os.environ.get('ZEZEDIT_SOCIAL_ENCRYPTION_KEY', 'STRIPPED'))"],
        timeout_seconds=10.0,
    )
    assert res.returncode == 0
    assert "STRIPPED" in res.stdout
    assert "SUPER_SECRET_KEY_VALUE" not in res.stdout

    with pytest.raises(AppError) as exc_info:
        mgr.run_safe_subprocess(py_exe, ["-c", "import time; time.sleep(2)"], timeout_seconds=0.1)
    assert exc_info.value.code == "SETUP_SUBPROCESS_TIMEOUT"


def test_intel_uhd_not_classified_as_nvidia_cuda(tmp_path: Path) -> None:
    svc = SetupService(project_root=PROJECT_ROOT)
    fake_hw = HardwareAccelerationDiagnostics(
        gpu_detected=True,
        gpus=[GPUInfo(name="Intel(R) UHD Graphics", vendor="Intel Corporation", driver_version="31.0.101.5000")],
        probes=[EncoderProbeResult(encoder_name="h264_qsv", codec="h264", family="qsv", status="verified")],
    )
    with patch("app.services.setup_service.get_hardware_acceleration_service") as mock_hw:
        mock_hw.return_value.get_diagnostics.return_value = fake_hw
        gpu = svc.detect_gpu_capabilities()
        assert gpu.intel_qsv_available is True
        assert gpu.nvidia_gpu_detected is False
        assert gpu.cuda_runtime_available is False
        assert gpu.heavy_local_diffusion_compatible is False


def test_setup_api_read_only_and_rejects_invalid_profile() -> None:
    app = create_app(Settings(environment="test"))
    with TestClient(app) as client:
        r_diag = client.get("/api/v1/setup/diagnostics")
        assert r_diag.status_code == 200
        diag = r_diag.json()
        assert diag["model_weights_auto_download"] is False
        assert diag["remote_gpu_requires_explicit_consent"] is True

        r_prof = client.get("/api/v1/setup/profiles")
        assert r_prof.status_code == 200
        assert any(p["id"] == "Core" for p in r_prof.json())

        r_envs = client.get("/api/v1/setup/environments")
        assert r_envs.status_code == 200
        assert len(r_envs.json()) >= 1
        assert any(e["name"] == "voice-studio" for e in r_envs.json())

        r_bad = client.get("/api/v1/setup/dependencies?profile=ArbitraryShell")
        assert r_bad.status_code == 400

        # Ensure no arbitrary execution endpoint exists
        r_post = client.post("/api/v1/setup/execute", json={"cmd": "whoami"})
        assert r_post.status_code in (404, 405)


def test_setup_ps1_preserves_env_db_and_media_in_isolated_copy(tmp_path: Path) -> None:
    # Stage an isolated copy of setup.ps1, manifests/, .env, storage/db/zezedit.db, and media
    (tmp_path / "manifests").mkdir()
    shutil.copy2(PROJECT_ROOT / "setup.ps1", tmp_path / "setup.ps1")
    shutil.copy2(PROJECT_ROOT / "manifests" / "setup_profiles.json", tmp_path / "manifests" / "setup_profiles.json")

    env_file = tmp_path / ".env"
    env_file.write_text("ZEZEDIT_SOCIAL_ENCRYPTION_KEY=TEST_PRESERVED_VALUE\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("ZEZEDIT_SOCIAL_ENCRYPTION_KEY=\n", encoding="utf-8")

    db_dir = tmp_path / "storage" / "db"
    db_dir.mkdir(parents=True)
    db_file = db_dir / "zezedit.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO projects VALUES ('p1', 'Preserved Project')")
    conn.commit()
    conn.close()

    media_file = tmp_path / "storage" / "media" / "clip.mp4"
    media_file.parent.mkdir(parents=True)
    media_file.write_bytes(b"PRESERVED_MEDIA_BYTES")

    env_hash = _sha256(env_file)
    db_hash = _sha256(db_file)
    media_hash = _sha256(media_file)

    # Run -Help, -Check, and -Diagnostics repeatedly
    for args in (["-Help"], ["-Check"], ["-Diagnostics"], ["-Check"]):
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "setup.ps1"), *args],
            capture_output=True,
            text=True,
            timeout=30.0,
        )
        assert proc.returncode in (0, 1)  # -Check may return 1 in isolated dir without backend/.venv, never mutates data
        assert _sha256(env_file) == env_hash
        assert _sha256(db_file) == db_hash
        assert _sha256(media_file) == media_hash

    # Invalid profile must return nonzero
    bad_proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "setup.ps1"), "-Profile", "InvalidProfile"],
        capture_output=True,
        text=True,
        timeout=30.0,
    )
    assert bad_proc.returncode != 0
