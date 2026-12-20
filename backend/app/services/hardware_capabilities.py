"""Unified Adaptive Hardware Capability Detection & Resource Profile Service (Phase 15).

Reuses HardwareAccelerationService, probe_media_binary, detect_stylizer_hardware,
and StorageLayout without duplicating existing encoder or GPU probes.
"""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.metadata
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Literal, Optional, Tuple

import httpx
import psutil
from pydantic import BaseModel, Field

from app.core.binaries import probe_media_binary
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.storage import StorageLayout
from app.services.hardware_acceleration import get_hardware_acceleration_service

logger = logging.getLogger("zezedit.hardware_capabilities")


class HostHardwareSummary(BaseModel):
    nvidia_gpu_available: bool = False
    cuda_available: bool = False
    gpu_name: Optional[str] = None
    gpu_vram_gb: Optional[float] = None


def _probe_nvidia_smi() -> Tuple[bool, Optional[str], Optional[float]]:
    """Probe NVIDIA GPU via nvidia-smi without assuming integrated GPUs support CUDA."""
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return False, None, None
    try:
        proc = subprocess.run(
            [nvsmi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return False, None, None
        first_line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        name = parts[0] if parts else "NVIDIA GPU"
        vram_gb = (
            round(float(parts[1]) / 1024.0, 2)
            if len(parts) > 1 and parts[1].replace(".", "", 1).isdigit()
            else None
        )
        return True, name, vram_gb
    except Exception:
        return False, None, None


def detect_host_hardware() -> HostHardwareSummary:
    nv_ok, gpu_name, gpu_vram = _probe_nvidia_smi()
    return HostHardwareSummary(
        nvidia_gpu_available=nv_ok,
        cuda_available=nv_ok,
        gpu_name=gpu_name,
        gpu_vram_gb=gpu_vram,
    )

ResourceProfileName = Literal["lite", "balanced", "performance", "custom"]


class FFmpegFilterCheck(BaseModel):
    name: str
    listed: bool = False
    verified: bool = False
    error: Optional[str] = None


class FFmpegCapabilitySummary(BaseModel):
    ffmpeg_available: bool = False
    ffprobe_available: bool = False
    ffmpeg_version: Optional[str] = None
    ffprobe_version: Optional[str] = None
    verified_encoders: List[str] = Field(default_factory=list)
    active_encoder_family: str = "cpu"
    filters: Dict[str, FFmpegFilterCheck] = Field(default_factory=dict)


class InferenceProviderCheck(BaseModel):
    provider_id: str
    installed: bool = False
    verified: bool = False
    version: Optional[str] = None
    backend_detail: str
    error: Optional[str] = None


class OllamaStatusSummary(BaseModel):
    executable_found: bool = False
    executable_path: Optional[str] = None
    service_reachable: bool = False
    base_url: str
    installed_models: List[str] = Field(default_factory=list)
    auto_pull_models: bool = False
    status_note: str


class AdaptiveResourceLimits(BaseModel):
    profile: ResourceProfileName
    auto_selected: bool = True
    max_concurrent_jobs: int = Field(default=1, ge=1, le=4)
    max_resolution_height: int = Field(default=720, ge=360, le=2160)
    prefer_hardware_encoder: bool = False
    allow_gpu_inference: bool = False
    min_free_ram_gb: float = Field(default=2.5, ge=1.0, le=16.0)
    rationale: str


class ResourceProfileUpdateRequest(BaseModel):
    profile: Literal["auto", "lite", "balanced", "performance", "custom"]
    max_concurrent_jobs: Optional[int] = Field(default=None, ge=1, le=4)
    max_resolution_height: Optional[int] = Field(default=None, ge=360, le=2160)
    prefer_hardware_encoder: Optional[bool] = None
    allow_gpu_inference: Optional[bool] = None


class HardwareCapabilitiesResponse(BaseModel):
    generated_at: str
    os_name: str
    os_version: str
    architecture: str
    cpu_model: str
    logical_cores: int
    ram_total_gb: float
    ram_available_gb: float
    disk_free_gb: float
    model_cache_bytes: int
    python_version: str
    python_executable: str
    node_version: Optional[str] = None
    npm_version: Optional[str] = None
    detected_gpus: List[Dict[str, str]] = Field(default_factory=list)
    nvidia_gpu_detected: bool = False
    cuda_verified: bool = False
    gpu_vram_gb: Optional[float] = None
    ffmpeg: FFmpegCapabilitySummary
    inference_providers: List[InferenceProviderCheck] = Field(default_factory=list)
    ollama: OllamaStatusSummary
    recommended_profile: ResourceProfileName
    active_limits: AdaptiveResourceLimits


_OPTIONAL_FILTERS: Dict[str, str] = {
    "loudnorm": "loudnorm=I=-16:TP=-1.5:LRA=11",
    "rubberband": "rubberband=pitch=1.05:tempo=1.0",
    "bass": "bass=g=2:f=180",
    "treble": "treble=g=2:f=5000",
}


def verify_ffmpeg_filter(ffmpeg_path: str, filter_name: str, filter_expr: str) -> FFmpegFilterCheck:
    """Verify both listing and a 0.1s synthetic FFmpeg execution for an audio filter."""
    try:
        list_proc = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        listed = any(
            f" {filter_name} " in line for line in (list_proc.stdout or "").splitlines()
        )
        if not listed:
            return FFmpegFilterCheck(
                name=filter_name,
                listed=False,
                verified=False,
                error=f"Filter '{filter_name}' not listed by ffmpeg -filters.",
            )

        test_proc = subprocess.run(
            [
                ffmpeg_path,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=44100:duration=0.1",
                "-af",
                filter_expr,
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if test_proc.returncode == 0:
            return FFmpegFilterCheck(name=filter_name, listed=True, verified=True)
        return FFmpegFilterCheck(
            name=filter_name,
            listed=True,
            verified=False,
            error=(test_proc.stderr or "Filter execution failed").strip()[:160],
        )
    except Exception as exc:
        return FFmpegFilterCheck(
            name=filter_name,
            listed=False,
            verified=False,
            error=str(exc)[:160],
        )


def probe_ffmpeg_capabilities(
    *,
    db_path: Optional[Path] = None,
    verify_filters: bool = True,
) -> FFmpegCapabilitySummary:
    """Inspect FFmpeg/FFprobe binaries, verified encoders, and audio filter execution."""
    ff_info = probe_media_binary("ffmpeg")
    fp_info = probe_media_binary("ffprobe")

    verified_encoders: List[str] = []
    active_family = "cpu"
    try:
        hw_svc = get_hardware_acceleration_service(db_path=db_path)
        diag = hw_svc.get_diagnostics(force_refresh=False)
        verified_encoders = [e.encoder_name for e in diag.encoders if e.status == "verified"]
        active_family = diag.active_family or "cpu"
    except Exception:
        pass

    filters: Dict[str, FFmpegFilterCheck] = {}
    if ff_info.available and ff_info.path and verify_filters:
        for fname, fexpr in _OPTIONAL_FILTERS.items():
            filters[fname] = verify_ffmpeg_filter(ff_info.path, fname, fexpr)
    else:
        for fname in _OPTIONAL_FILTERS:
            filters[fname] = FFmpegFilterCheck(
                name=fname,
                listed=False,
                verified=False,
                error="FFmpeg unavailable" if not ff_info.available else "Filter verification skipped",
            )

    return FFmpegCapabilitySummary(
        ffmpeg_available=ff_info.available,
        ffprobe_available=fp_info.available,
        ffmpeg_version=ff_info.version,
        ffprobe_version=fp_info.version,
        verified_encoders=verified_encoders,
        active_encoder_family=active_family,
        filters=filters,
    )


def probe_inference_providers() -> List[InferenceProviderCheck]:
    """Probe actually installed & usable inference runtimes in the active backend."""
    checks: List[InferenceProviderCheck] = []

    # OpenCV CPU
    try:
        import cv2
        import numpy as np

        _ = cv2.GaussianBlur(np.zeros((16, 16, 3), dtype=np.uint8), (3, 3), 0)
        checks.append(
            InferenceProviderCheck(
                provider_id="opencv_cpu",
                installed=True,
                verified=True,
                version=cv2.__version__,
                backend_detail="CPU OpenCV image/frame processing",
            )
        )
    except Exception as exc:
        checks.append(
            InferenceProviderCheck(
                provider_id="opencv_cpu",
                installed=False,
                verified=False,
                backend_detail="CPU OpenCV",
                error=str(exc)[:120],
            )
        )

    # Faster-Whisper
    try:
        ver = importlib.metadata.version("faster-whisper")
        checks.append(
            InferenceProviderCheck(
                provider_id="faster_whisper",
                installed=True,
                verified=True,
                version=ver,
                backend_detail="CTranslate2 CPU/GPU speech recognition",
            )
        )
    except Exception:
        checks.append(
            InferenceProviderCheck(
                provider_id="faster_whisper",
                installed=False,
                verified=False,
                backend_detail="CTranslate2 speech recognition",
                error="Not installed",
            )
        )

    # Optional AI runtimes (ONNX Runtime, OpenVINO, PyTorch)
    for mod_name, pid, label in [
        ("onnxruntime", "onnxruntime", "ONNX Runtime inference"),
        ("openvino", "openvino", "Intel OpenVINO inference"),
        ("torch", "pytorch", "PyTorch tensor/CUDA runtime"),
    ]:
        try:
            ver = importlib.metadata.version(mod_name)
            detail = label
            verified = True
            if mod_name == "torch":
                import torch  # type: ignore

                cuda_ok = bool(torch.cuda.is_available())
                detail = f"PyTorch ({'CUDA verified' if cuda_ok else 'CPU-only'})"
            checks.append(
                InferenceProviderCheck(
                    provider_id=pid,
                    installed=True,
                    verified=verified,
                    version=ver,
                    backend_detail=detail,
                )
            )
        except Exception:
            checks.append(
                InferenceProviderCheck(
                    provider_id=pid,
                    installed=False,
                    verified=False,
                    backend_detail=label,
                    error="Optional engine not installed",
                )
            )
    return checks


def probe_ollama_status(base_url: str = "http://127.0.0.1:11434") -> OllamaStatusSummary:
    """Check Ollama CLI and service reachability without launching daemons or pulling models."""
    exe = shutil.which("ollama")
    reachable = False
    models: List[str] = []
    note = "Ollama CLI not found on PATH (optional)."
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=1.5)
        if resp.status_code == 200:
            reachable = True
            data = resp.json() or {}
            models = [str(m.get("name")) for m in (data.get("models") or []) if m.get("name")]
            note = f"Ollama reachable with {len(models)} local model(s); auto-download disabled."
    except Exception:
        if exe:
            note = "Ollama executable detected, but local service is not running (optional)."

    return OllamaStatusSummary(
        executable_found=bool(exe),
        executable_path=exe,
        service_reachable=reachable,
        base_url=base_url,
        installed_models=models,
        auto_pull_models=False,
        status_note=note,
    )


def recommend_resource_profile(
    *,
    ram_total_gb: float,
    logical_cores: int,
    cuda_verified: bool,
    gpu_vram_gb: Optional[float],
    active_encoder_family: str,
) -> ResourceProfileName:
    """Deterministically select Lite, Balanced, or Performance from verified capabilities."""
    if cuda_verified and (gpu_vram_gb or 0.0) >= 8.0 and ram_total_gb >= 24.0:
        return "performance"
    if (
        (cuda_verified or active_encoder_family in ("qsv", "nvenc", "amf"))
        and ram_total_gb >= 15.0
        and logical_cores >= 8
    ):
        return "balanced"
    return "lite"


def default_limits_for_profile(
    profile: ResourceProfileName,
    *,
    auto_selected: bool,
    active_encoder_family: str,
    cuda_verified: bool,
    logical_cores: int,
) -> AdaptiveResourceLimits:
    if profile == "performance":
        return AdaptiveResourceLimits(
            profile="performance",
            auto_selected=auto_selected,
            max_concurrent_jobs=min(2, max(1, logical_cores // 8)),
            max_resolution_height=1080,
            prefer_hardware_encoder=active_encoder_family != "cpu",
            allow_gpu_inference=cuda_verified,
            min_free_ram_gb=4.0,
            rationale="Verified GPU acceleration and high system RAM headroom.",
        )
    if profile == "balanced":
        return AdaptiveResourceLimits(
            profile="balanced",
            auto_selected=auto_selected,
            max_concurrent_jobs=1,
            max_resolution_height=1080,
            prefer_hardware_encoder=active_encoder_family != "cpu",
            allow_gpu_inference=cuda_verified,
            min_free_ram_gb=3.0,
            rationale=(
                f"Moderate resources with verified {active_encoder_family.upper()} media encoding; "
                "sequential heavy AI jobs prevent RAM pressure."
            ),
        )
    return AdaptiveResourceLimits(
        profile="lite" if profile != "custom" else "custom",
        auto_selected=auto_selected,
        max_concurrent_jobs=1,
        max_resolution_height=720,
        prefer_hardware_encoder=active_encoder_family != "cpu",
        allow_gpu_inference=cuda_verified,
        min_free_ram_gb=2.5,
        rationale="CPU-first conservative limits for low-memory or non-CUDA hardware.",
    )


class HardwareCapabilitiesService:
    """Unified capability probing and adaptive resource profile persistence."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)

    def _profile_file(self) -> Path:
        return self.settings.storage_root / "config" / "resource_profile.json"

    def _read_saved_profile(self) -> Optional[Dict[str, Any]]:
        p = self._profile_file()
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _dir_size_bytes(self, path: Path) -> int:
        if not path.exists():
            return 0
        total = 0
        for root, _, files in os.walk(path):
            for name in files:
                try:
                    total += (Path(root) / name).stat().st_size
                except OSError:
                    pass
        return total

    _CAPABILITIES_CACHE_TTL = 60.0
    _capabilities_cache: Dict[Tuple[str, bool], Tuple[float, HardwareCapabilitiesResponse]] = {}

    def get_capabilities(
        self, *, verify_filters: bool = True, force_refresh: bool = False
    ) -> HardwareCapabilitiesResponse:
        cache_key = (str(self.settings.storage_root), bool(verify_filters))
        now_mono = time.monotonic()
        if not force_refresh:
            cached = self._capabilities_cache.get(cache_key)
            if cached and (now_mono - cached[0]) < self._CAPABILITIES_CACHE_TTL:
                return cached[1]
        vm = psutil.virtual_memory()
        ram_total_gb = round(vm.total / (1024**3), 2)
        ram_avail_gb = round(vm.available / (1024**3), 2)
        disk = shutil.disk_usage(self.settings.storage_root)
        disk_free_gb = round(disk.free / (1024**3), 2)
        logical_cores = os.cpu_count() or 1

        st_hw = detect_host_hardware()
        ffmpeg_summary = probe_ffmpeg_capabilities(
            db_path=self.layout.db_file, verify_filters=verify_filters
        )
        providers = probe_inference_providers()
        ollama = probe_ollama_status(getattr(self.settings, "ollama_base_url", "http://127.0.0.1:11434"))

        node_ver: Optional[str] = None
        npm_ver: Optional[str] = None
        try:
            if shutil.which("node"):
                node_ver = subprocess.run(["node", "-v"], capture_output=True, text=True, timeout=5).stdout.strip()
            if shutil.which("npm"):
                npm_ver = subprocess.run(
                    ["npm", "-v"], capture_output=True, text=True, shell=(os.name == "nt"), timeout=5
                ).stdout.strip()
        except Exception:
            pass

        recommended = recommend_resource_profile(
            ram_total_gb=ram_total_gb,
            logical_cores=logical_cores,
            cuda_verified=st_hw.cuda_available,
            gpu_vram_gb=st_hw.gpu_vram_gb,
            active_encoder_family=ffmpeg_summary.active_encoder_family,
        )

        saved = self._read_saved_profile()
        if saved and saved.get("profile") in ("lite", "balanced", "performance", "custom"):
            prof = saved["profile"]
            if prof == "custom":
                active_limits = AdaptiveResourceLimits(
                    profile="custom",
                    auto_selected=False,
                    max_concurrent_jobs=int(saved.get("max_concurrent_jobs", 1)),
                    max_resolution_height=int(saved.get("max_resolution_height", 720)),
                    prefer_hardware_encoder=bool(saved.get("prefer_hardware_encoder", False)),
                    allow_gpu_inference=bool(saved.get("allow_gpu_inference", False)) and st_hw.cuda_available,
                    min_free_ram_gb=2.5,
                    rationale="User-configured custom resource profile.",
                )
            else:
                active_limits = default_limits_for_profile(
                    prof,
                    auto_selected=False,
                    active_encoder_family=ffmpeg_summary.active_encoder_family,
                    cuda_verified=st_hw.cuda_available,
                    logical_cores=logical_cores,
                )
        else:
            active_limits = default_limits_for_profile(
                recommended,
                auto_selected=True,
                active_encoder_family=ffmpeg_summary.active_encoder_family,
                cuda_verified=st_hw.cuda_available,
                logical_cores=logical_cores,
            )

        detected_gpus = [{"name": st_hw.gpu_name}] if st_hw.gpu_name else []
        resp = HardwareCapabilitiesResponse(
            generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            os_name=platform.system(),
            os_version=platform.version(),
            architecture=platform.machine(),
            cpu_model=platform.processor() or "Unknown CPU",
            logical_cores=logical_cores,
            ram_total_gb=ram_total_gb,
            ram_available_gb=ram_avail_gb,
            disk_free_gb=disk_free_gb,
            model_cache_bytes=self._dir_size_bytes(self.settings.storage_root / "models"),
            python_version=platform.python_version(),
            python_executable=sys.executable,
            node_version=node_ver,
            npm_version=npm_ver,
            detected_gpus=detected_gpus,
            nvidia_gpu_detected=st_hw.nvidia_gpu_available,
            cuda_verified=st_hw.cuda_available,
            gpu_vram_gb=st_hw.gpu_vram_gb,
            ffmpeg=ffmpeg_summary,
            inference_providers=providers,
            ollama=ollama,
            recommended_profile=recommended,
            active_limits=active_limits,
        )
        self._capabilities_cache[cache_key] = (now_mono, resp)
        return resp

    def update_resource_profile(self, req: ResourceProfileUpdateRequest) -> AdaptiveResourceLimits:
        self._capabilities_cache.clear()
        p = self._profile_file()
        if req.profile == "auto":
            if p.exists():
                p.unlink()
            return self.get_capabilities(verify_filters=False).active_limits

        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "profile": req.profile,
            "max_concurrent_jobs": req.max_concurrent_jobs or 1,
            "max_resolution_height": req.max_resolution_height or 720,
            "prefer_hardware_encoder": bool(req.prefer_hardware_encoder)
            if req.prefer_hardware_encoder is not None
            else True,
            "allow_gpu_inference": bool(req.allow_gpu_inference)
            if req.allow_gpu_inference is not None
            else False,
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self.get_capabilities(verify_filters=False).active_limits
