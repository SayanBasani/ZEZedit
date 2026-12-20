"""Pydantic schemas for ZEZ Setup & Dependency Manager (Phase 1)."""

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class PythonInterpreterInfo(BaseModel):
    path: str
    version: str
    source: str
    is_active_backend: bool = False
    compatible_with_core: bool = False
    compatible_with_ai_envs: bool = False


class GpuCapabilitySummary(BaseModel):
    detected_gpus: List[Dict[str, str]] = Field(default_factory=list)
    intel_qsv_available: bool = False
    nvidia_gpu_detected: bool = False
    nvidia_driver_available: bool = False
    nvidia_driver_version: Optional[str] = None
    cuda_runtime_available: bool = False
    cuda_version: Optional[str] = None
    pytorch_cuda_installed: bool = False
    vram_total_mb: Optional[int] = None
    heavy_local_diffusion_compatible: bool = False
    compatibility_note: str


class DependencyCheckItem(BaseModel):
    name: str
    required_version: str
    installed_version: Optional[str] = None
    status: Literal["ok", "missing", "mismatch", "optional_missing", "unverified"]
    required: bool
    profile: str
    target_environment: str
    supported_python: str
    license: str
    source: str
    requires_model_download: bool = False
    gpu_acceleration_supported: bool = False
    verification_method: str
    repair_hint: Optional[str] = None


class ManagedEnvironmentStatus(BaseModel):
    name: str
    path: str
    exists: bool
    python_version: Optional[str] = None
    expected_python_spec: str
    python_compatible: Optional[bool] = None
    installed_packages_count: int = 0
    health_status: Literal["healthy", "not_installed", "incompatible", "degraded"]
    repair_available: bool = False
    notes: Optional[str] = None


class SetupProfileSummary(BaseModel):
    id: str
    name: str
    description: str
    required: bool
    target_environment: str
    requires_model_download: bool
    gpu_acceleration_supported: bool
    hardware_notes: str
    dependencies: List[DependencyCheckItem] = Field(default_factory=list)


class SetupDiagnosticsResponse(BaseModel):
    generated_at: str
    project_root: str
    os_edition: str
    os_version: str
    architecture: str
    cpu_model: str
    logical_processors: int
    ram_total_bytes: int
    ram_available_bytes: int
    disk_total_bytes: int
    disk_free_bytes: int
    python_interpreters: List[PythonInterpreterInfo] = Field(default_factory=list)
    node_version: Optional[str] = None
    npm_version: Optional[str] = None
    ffmpeg_version: Optional[str] = None
    ffprobe_version: Optional[str] = None
    git_version: Optional[str] = None
    gpu_capabilities: GpuCapabilitySummary
    database_integrity_ok: bool
    env_file_present: bool
    model_weights_auto_download: bool = False
    remote_gpu_requires_explicit_consent: bool = True
    recent_setup_logs: List[str] = Field(default_factory=list)
    safety_notices: List[str] = Field(default_factory=list)
