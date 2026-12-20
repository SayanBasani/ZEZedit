"""Phase 15 tests: One-click setup launchers, FFmpeg filter verification, and adaptive hardware capabilities."""

from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from app.core.config import PROJECT_ROOT, Settings
from app.main import create_app
from app.services.hardware_capabilities import (
    HardwareCapabilitiesService,
    ResourceProfileUpdateRequest,
    recommend_resource_profile,
)


def test_phase15_resource_profile_recommendations():
    assert (
        recommend_resource_profile(
            ram_total_gb=8.0,
            logical_cores=4,
            cuda_verified=False,
            gpu_vram_gb=None,
            active_encoder_family="cpu",
        )
        == "lite"
    )
    assert (
        recommend_resource_profile(
            ram_total_gb=19.7,
            logical_cores=12,
            cuda_verified=False,
            gpu_vram_gb=None,
            active_encoder_family="qsv",
        )
        == "balanced"
    )
    assert (
        recommend_resource_profile(
            ram_total_gb=32.0,
            logical_cores=16,
            cuda_verified=True,
            gpu_vram_gb=12.0,
            active_encoder_family="nvenc",
        )
        == "performance"
    )


def test_phase15_live_capabilities_ffmpeg_filters_and_profile_persistence(tmp_path: Path):
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    settings = Settings(storage_root=storage_root)
    svc = HardwareCapabilitiesService(settings)

    caps = svc.get_capabilities(verify_filters=True)
    assert caps.logical_cores >= 1
    assert caps.ram_total_gb > 0
    assert caps.ffmpeg.ffmpeg_available is True
    assert caps.ffmpeg.ffprobe_available is True
    for fname in ("loudnorm", "rubberband", "bass", "treble"):
        assert fname in caps.ffmpeg.filters
        assert caps.ffmpeg.filters[fname].verified is True
    assert caps.ollama.auto_pull_models is False

    # Persist manual profile and reset to auto without touching .env
    updated = svc.update_resource_profile(ResourceProfileUpdateRequest(profile="lite"))
    assert updated.profile == "lite"
    assert updated.auto_selected is False

    reset_auto = svc.update_resource_profile(ResourceProfileUpdateRequest(profile="auto"))
    assert reset_auto.auto_selected is True


def test_phase15_setup_capabilities_api_contract(tmp_path: Path):
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    app = create_app(Settings(storage_root=storage_root, testing=True))
    with TestClient(app) as client:
        r = client.get("/api/v1/setup/capabilities?verify_filters=false")
        assert r.status_code == 200
        data = r.json()
        assert "active_limits" in data
        assert "ffmpeg" in data
        assert "ollama" in data
        assert data["ollama"]["auto_pull_models"] is False

        r_put = client.put("/api/v1/setup/resource-profile", json={"profile": "balanced"})
        assert r_put.status_code == 200
        assert r_put.json()["profile"] == "balanced"


def test_phase15_setup_bat_check_and_start_bat_check():
    setup_bat = PROJECT_ROOT / "setup.bat"
    start_bat = PROJECT_ROOT / "start.bat"
    assert setup_bat.exists()
    assert start_bat.exists()

    proc = subprocess.run(
        ["cmd", "/c", str(setup_bat), "Check"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0
    assert "[6/6 Ready]" in proc.stdout

    s_proc = subprocess.run(
        ["cmd", "/c", str(start_bat), "--check"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert s_proc.returncode == 0
    assert "Startup readiness checks passed" in s_proc.stdout
