"""Health and runtime information Pydantic schemas."""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class DependencyCheck(BaseModel):
    """Availability status of an external CLI or local service."""

    available: bool
    path_or_url: Optional[str] = None
    version: Optional[str] = None
    details: Optional[str] = None


class DatabaseHealth(BaseModel):
    """SQLite database health and migration state."""

    connected: bool
    path: str
    journal_mode: str
    integrity_valid: bool = True
    current_migration: Optional[str] = None
    applied_migrations: List[str]


class StorageHealth(BaseModel):
    """Storage root boundary verification status."""

    root: str
    writable: bool
    buckets_ready: bool


class OllamaHealth(BaseModel):
    """Local Ollama daemon and model inventory status."""

    reachable: bool
    base_url: str
    installed_models: List[str]
    details: Optional[str] = None
    connection_state: str = "connected"  # connected, daemon_unavailable, model_unavailable, request_failed, heuristic_fallback
    fallback_active: bool = False
    fallback_reason: Optional[str] = None
    actual_processing_path: Optional[str] = None


class HealthResponse(BaseModel):
    """Authoritative response from `GET /api/v1/health` and `GET /health`."""

    status: str  # "ready" | "ready_with_optional_unavailable" | "starting" | "failed" | "degraded"
    app_name: str
    app_version: str
    environment: str
    timestamp: str
    database: DatabaseHealth
    storage: StorageHealth
    ffmpeg: DependencyCheck
    ffprobe: DependencyCheck
    ollama: OllamaHealth
    dispatcher_initialized: bool = True
    frontend_build_available: bool = False
    whisper_available: bool = True
    social_publishing_enabled: bool = False


class SystemInfoResponse(BaseModel):
    """Host and hardware execution constraints summary."""

    app_version: str
    os_platform: str
    python_version: str
    cpu_count: int
    execution_mode: str
    max_concurrent_jobs: int
    ffmpeg_threads: int
    storage_root: str


class DiagnosticItem(BaseModel):
    """Individual diagnostic check result."""

    name: str
    category: str
    status: str  # "ok" | "warning" | "error"
    message: str
    details: Optional[dict] = None


class SystemDiagnosticsResponse(BaseModel):
    """Comprehensive diagnostic evaluation of all subsystem dependencies."""

    overall_status: str  # "healthy" | "degraded" | "action_required"
    timestamp: str
    checks: List[DiagnosticItem]
    system_summary: dict


# ==================== P2.8 UNIFIED DIAGNOSTICS ====================

class StorageDirectoryDiagnostic(BaseModel):
    category: str
    logical_name: str
    path: str
    exists: bool
    file_count: int = 0
    size_bytes: int = 0
    available_bytes: Optional[int] = None
    is_writable: bool = True
    scan_error: Optional[str] = None


class HardwareDiagnostics(BaseModel):
    cpu_model: str
    cpu_logical_cores: int
    cpu_physical_cores: Optional[int] = None
    cpu_usage_pct: Optional[float] = None
    ram_total_bytes: int
    ram_available_bytes: int
    ram_used_pct: float
    os_platform: str
    os_version: str
    python_version: str
    app_version: str


class ToolingDiagnostics(BaseModel):
    ffmpeg_available: bool
    ffmpeg_path: Optional[str] = None
    ffmpeg_version: Optional[str] = None
    ffmpeg_acceleration_flags: List[str] = Field(default_factory=list)
    ffprobe_available: bool
    ffprobe_path: Optional[str] = None
    ffprobe_version: Optional[str] = None


class DatabaseDiagnosticsDetail(BaseModel):
    connected: bool
    path: str
    journal_mode: str
    integrity_check: str
    foreign_key_check: str
    foreign_keys_enabled: bool = True
    db_size_bytes: int = 0
    wal_size_bytes: int = 0
    tables: Dict[str, int] = Field(default_factory=dict)
    issues: List[str] = Field(default_factory=list)


class JobQueueDiagnostics(BaseModel):
    total_jobs: int = 0
    active_jobs: int = 0
    queued_jobs: int = 0
    failed_jobs: int = 0
    model_pull_jobs: int = 0


class EncoderProbeResult(BaseModel):
    encoder_name: str
    codec: str  # "h264", "hevc", "av1"
    family: str  # "cpu", "qsv", "nvenc", "amf"
    status: str  # "verified", "failed", "unsupported", "not_tested"
    probe_duration_seconds: Optional[float] = None
    diagnostic_reason: Optional[str] = None
    last_checked_at: Optional[str] = None


class GPUInfo(BaseModel):
    name: str
    vendor: str  # "Intel", "NVIDIA", "AMD", "Unknown"
    driver_version: Optional[str] = None
    pnp_device_id: Optional[str] = None


class HardwareAccelerationDiagnostics(BaseModel):
    gpu_detected: bool = False
    gpus: List[GPUInfo] = Field(default_factory=list)
    active_hardware_family: Optional[str] = None
    probes: List[EncoderProbeResult] = Field(default_factory=list)
    last_probe_timestamp: Optional[str] = None
    telemetry_summary: Dict[str, Any] = Field(default_factory=dict)


class UnifiedDiagnosticsResponse(BaseModel):
    overall_status: str  # "healthy" | "degraded" | "action_required"
    timestamp: str
    hardware: HardwareDiagnostics
    tooling: ToolingDiagnostics
    storage_directories: List[StorageDirectoryDiagnostic] = Field(default_factory=list)
    total_managed_storage_bytes: int = 0
    free_disk_space_bytes: int = 0
    database: DatabaseDiagnosticsDetail
    job_queue: JobQueueDiagnostics
    hardware_acceleration: Optional[HardwareAccelerationDiagnostics] = None


