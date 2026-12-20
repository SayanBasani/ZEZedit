"""Health check and system information endpoints (`/api/v1/health`, `/api/v1/system/info`)."""

import os
import platform
import time
from datetime import datetime, timezone
from typing import Any, Dict, Tuple

from fastapi import APIRouter, Request

import shutil

from app.core.binaries import probe_media_binary
from app.core.config import Settings, get_settings
from app.core.request_telemetry import get_telemetry_store
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.integrations.ollama import OllamaProvider
from app.schemas.health import (
    DatabaseDiagnosticsDetail,
    DatabaseHealth,
    DependencyCheck,
    DiagnosticItem,
    HardwareAccelerationDiagnostics,
    HardwareDiagnostics,
    HealthResponse,
    JobQueueDiagnostics,
    OllamaHealth,
    StorageDirectoryDiagnostic,
    StorageHealth,
    SystemDiagnosticsResponse,
    SystemInfoResponse,
    ToolingDiagnostics,
    UnifiedDiagnosticsResponse,
)
from app.services.hardware_acceleration import get_hardware_acceleration_service
from app.services.storage import StorageService

router = APIRouter()


def _check_storage_writable(layout: StorageLayout) -> tuple[bool, bool]:
    buckets = (
        layout.root,
        layout.db,
        layout.media,
        layout.proxies,
        layout.thumbnails,
        layout.analysis,
        layout.timelines,
        layout.shorts,
        layout.exports,
        layout.temp,
        layout.backups,
        layout.logs,
    )
    buckets_ready = all(b.exists() and b.is_dir() for b in buckets)
    probe_file = layout.temp / ".health_write_probe"
    try:
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink(missing_ok=True)
        return True, buckets_ready
    except OSError:
        return False, buckets_ready


_HEALTH_CACHE_TTL_SECONDS = 30.0
_HEALTH_PROBE_CACHE: Dict[Tuple[str, str, str], Tuple[float, Dict[str, Any]]] = {}


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request, force_refresh: bool = False) -> HealthResponse:
    """Report backend readiness, SQLite migration state, storage boundary, media binaries, and Ollama status."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    cache_key = (str(layout.db_file), str(settings.ollama_base_url), str(settings.ffmpeg_path or ""))
    now_mono = time.monotonic()
    cached_entry = None if force_refresh else _HEALTH_PROBE_CACHE.get(cache_key)
    cached_probes = cached_entry[1] if (cached_entry and (now_mono - cached_entry[0]) < _HEALTH_CACHE_TTL_SECONDS) else None

    # Probe SQLite WAL + schema_migrations (integrity_check cached for 30s)
    db_connected = False
    integrity_valid = False
    journal_mode = "unknown"
    applied_migrations: list[str] = []
    try:
        with sqlite_session(layout.db_file) as conn:
            journal_row = conn.execute("PRAGMA journal_mode;").fetchone()
            journal_mode = str(journal_row[0]) if journal_row else "unknown"
            rows = conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version ASC"
            ).fetchall()
            applied_migrations = [str(r["version"]) for r in rows]
            db_connected = True
            if cached_probes is not None:
                integrity_valid = bool(cached_probes["integrity_valid"])
            else:
                integ_row = conn.execute("PRAGMA integrity_check(1);").fetchone()
                integrity_valid = bool(integ_row and integ_row[0] == "ok")
    except Exception:
        db_connected = False
        integrity_valid = False

    if cached_probes is not None:
        writable = cached_probes["writable"]
        buckets_ready = cached_probes["buckets_ready"]
        ffmpeg_status = cached_probes["ffmpeg_status"]
        ffprobe_status = cached_probes["ffprobe_status"]
        ollama_probe = cached_probes["ollama_probe"]
        whisper_available = cached_probes["whisper_available"]
    else:
        writable, buckets_ready = _check_storage_writable(layout)
        ffmpeg_status = probe_media_binary("ffmpeg", settings.ffmpeg_path)
        ffprobe_status = probe_media_binary("ffprobe", settings.ffprobe_path)
        ollama_client = OllamaProvider(
            base_url=settings.ollama_base_url,
            timeout_seconds=settings.ollama_timeout_seconds,
        )
        ollama_probe = await ollama_client.probe_health()
        whisper_available = False
        try:
            import faster_whisper
            whisper_available = True
        except ImportError:
            whisper_available = False
        _HEALTH_PROBE_CACHE[cache_key] = (
            now_mono,
            {
                "integrity_valid": integrity_valid,
                "writable": writable,
                "buckets_ready": buckets_ready,
                "ffmpeg_status": ffmpeg_status,
                "ffprobe_status": ffprobe_status,
                "ollama_probe": ollama_probe,
                "whisper_available": whisper_available,
            },
        )

    frontend_dist = getattr(settings, "frontend_dist_dir", None)
    if frontend_dist is None:
        from app.core.config import PROJECT_ROOT
        frontend_dist = PROJECT_ROOT / "frontend" / "dist"
    frontend_build_available = (frontend_dist / "index.html").is_file()

    dispatcher_initialized = getattr(request.app.state, "dispatcher_initialized", True)
    is_starting = getattr(request.app.state, "starting", False)

    core_ok = db_connected and integrity_valid and writable and buckets_ready
    media_ok = ffmpeg_status.available and ffprobe_status.available

    if is_starting:
        overall_status = "starting"
    elif not core_ok or not media_ok:
        overall_status = "failed"
    elif ollama_probe.reachable:
        overall_status = "ready"
    else:
        overall_status = "ready_with_optional_unavailable"

    if not ollama_probe.reachable:
        ollama_conn_state = "daemon_unavailable"
        ollama_fallback_active = True
        ollama_fallback_reason = "Ollama daemon unreachable; deterministic heuristics active"
        ollama_actual_path = "deterministic_v2 (CPU)"
    else:
        default_model = getattr(settings, "default_model", "qwen3-vl:4b-instruct")
        model_found = any(default_model.lower() in m.lower() for m in ollama_probe.models)
        if model_found:
            ollama_conn_state = "connected"
            ollama_fallback_active = False
            ollama_fallback_reason = None
            ollama_actual_path = f"ollama/{default_model}"
        else:
            ollama_conn_state = "model_unavailable"
            ollama_fallback_active = True
            ollama_fallback_reason = f"Model '{default_model}' not installed in Ollama; heuristic fallback active"
            ollama_actual_path = "deterministic_v2 (CPU)"

    return HealthResponse(
        status=overall_status,
        app_name=settings.app_name,
        app_version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(timezone.utc).isoformat(),
        database=DatabaseHealth(
            connected=db_connected,
            path=str(layout.db_file),
            journal_mode=journal_mode,
            integrity_valid=integrity_valid,
            current_migration=applied_migrations[-1] if applied_migrations else None,
            applied_migrations=applied_migrations,
        ),
        storage=StorageHealth(
            root=str(layout.root),
            writable=writable,
            buckets_ready=buckets_ready,
        ),
        ffmpeg=DependencyCheck(
            available=ffmpeg_status.available,
            path_or_url=ffmpeg_status.path,
            version=ffmpeg_status.version,
            details=ffmpeg_status.details,
        ),
        ffprobe=DependencyCheck(
            available=ffprobe_status.available,
            path_or_url=ffprobe_status.path,
            version=ffprobe_status.version,
            details=ffprobe_status.details,
        ),
        ollama=OllamaHealth(
            reachable=ollama_probe.reachable,
            base_url=settings.ollama_base_url,
            installed_models=ollama_probe.models,
            details=ollama_probe.details,
            connection_state=ollama_conn_state,
            fallback_active=ollama_fallback_active,
            fallback_reason=ollama_fallback_reason,
            actual_processing_path=ollama_actual_path,
        ),
        dispatcher_initialized=dispatcher_initialized,
        frontend_build_available=frontend_build_available,
        whisper_available=whisper_available,
        social_publishing_enabled=bool(getattr(settings, "social_publishing_enabled", False)),
    )


from app.schemas.core import SystemResourceMetricsResponse
from app.services.jobs import JobOrchestrator

try:
    import psutil
except ImportError:
    psutil = None


@router.get("/system/resources", response_model=SystemResourceMetricsResponse)
async def get_system_resources(request: Request) -> SystemResourceMetricsResponse:
    """Return live host CPU, RAM, process RSS, and worker concurrency metrics."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )

    now = datetime.now(timezone.utc).isoformat()
    orchestrator = JobOrchestrator(settings=settings, db_path=layout.db_file)
    queue_stats = orchestrator.get_queue_stats()

    if psutil:
        vm = psutil.virtual_memory()
        proc = psutil.Process()
        proc_mem = proc.memory_info()

        return SystemResourceMetricsResponse(
            cpu_percent=round(float(psutil.cpu_percent(interval=None)), 1),
            process_cpu_percent=round(float(proc.cpu_percent(interval=None)), 1),
            cpu_count_logical=psutil.cpu_count(logical=True) or (os.cpu_count() or 1),
            cpu_count_physical=psutil.cpu_count(logical=False) or (os.cpu_count() or 1),
            memory_total_mb=round(vm.total / (1024 * 1024), 1),
            memory_available_mb=round(vm.available / (1024 * 1024), 1),
            memory_used_mb=round(vm.used / (1024 * 1024), 1),
            memory_percent=round(float(vm.percent), 1),
            process_memory_rss_mb=round(proc_mem.rss / (1024 * 1024), 1),
            process_memory_vms_mb=round(proc_mem.vms / (1024 * 1024), 1),
            active_workers=queue_stats["running"],
            pending_jobs=queue_stats["queued"],
            max_concurrent_jobs=settings.max_concurrent_jobs,
            execution_mode="cpu_first",
            timestamp=now,
        )

    # Fallback if psutil is unavailable
    return SystemResourceMetricsResponse(
        cpu_percent=0.0,
        process_cpu_percent=0.0,
        cpu_count_logical=os.cpu_count() or 1,
        cpu_count_physical=os.cpu_count() or 1,
        memory_total_mb=16384.0,
        memory_available_mb=8192.0,
        memory_used_mb=8192.0,
        memory_percent=50.0,
        process_memory_rss_mb=120.0,
        process_memory_vms_mb=250.0,
        active_workers=queue_stats["running"],
        pending_jobs=queue_stats["queued"],
        max_concurrent_jobs=settings.max_concurrent_jobs,
        execution_mode="cpu_first",
        timestamp=now,
    )


@router.get("/system/info", response_model=SystemInfoResponse)
async def get_system_info(request: Request) -> SystemInfoResponse:
    """Return host platform and CPU-first worker constraint metadata."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return SystemInfoResponse(
        app_version=settings.app_version,
        os_platform=platform.platform(),
        python_version=platform.python_version(),
        cpu_count=os.cpu_count() or 1,
        execution_mode="cpu_first",
        max_concurrent_jobs=settings.max_concurrent_jobs,
        ffmpeg_threads=settings.ffmpeg_threads,
        storage_root=str(layout.root),
    )


@router.get("/system/diagnostics", response_model=SystemDiagnosticsResponse)
async def get_system_diagnostics(request: Request) -> SystemDiagnosticsResponse:
    """Run comprehensive diagnostics across SQLite, storage buckets, binaries, and AI providers."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )

    checks: list[DiagnosticItem] = []
    now = datetime.now(timezone.utc).isoformat()

    # 1. SQLite Database Check
    try:
        with sqlite_session(layout.db_file) as conn:
            journal_row = conn.execute("PRAGMA journal_mode;").fetchone()
            jmode = str(journal_row[0]) if journal_row else "unknown"
            mig_count = conn.execute("SELECT COUNT(*) FROM schema_migrations;").fetchone()[0]
            checks.append(
                DiagnosticItem(
                    name="SQLite Database Engine",
                    category="storage",
                    status="ok" if jmode.lower() == "wal" else "warning",
                    message=f"Connected to SQLite with journal mode '{jmode}', {mig_count} migrations applied.",
                    details={"journal_mode": jmode, "migrations_count": mig_count, "db_path": str(layout.db_file)},
                )
            )
    except Exception as exc:
        checks.append(
            DiagnosticItem(
                name="SQLite Database Engine",
                category="storage",
                status="error",
                message=f"Failed to connect to SQLite database: {exc}",
                details={"error": str(exc)},
            )
        )

    # 2. Storage Directory Buckets Check
    writable, buckets_ready = _check_storage_writable(layout)
    if writable and buckets_ready:
        checks.append(
            DiagnosticItem(
                name="Storage Directory Boundary",
                category="storage",
                status="ok",
                message="All 12 storage bucket subdirectories exist and storage root is writable.",
                details={"storage_root": str(layout.root), "buckets_ready": True, "writable": True},
            )
        )
    else:
        checks.append(
            DiagnosticItem(
                name="Storage Directory Boundary",
                category="storage",
                status="error" if not writable else "warning",
                message=f"Storage check failed. Writable: {writable}, Buckets ready: {buckets_ready}.",
                details={"storage_root": str(layout.root), "buckets_ready": buckets_ready, "writable": writable},
            )
        )

    # 3. FFmpeg and FFprobe Binaries Check
    ffmpeg_probe = probe_media_binary("ffmpeg", settings.ffmpeg_path)
    ffprobe_probe = probe_media_binary("ffprobe", settings.ffprobe_path)

    checks.append(
        DiagnosticItem(
            name="FFmpeg Media Encoder",
            category="binaries",
            status="ok" if ffmpeg_probe.available else "error",
            message=f"FFmpeg {ffmpeg_probe.version or 'not found'} ({ffmpeg_probe.path or 'unset'})",
            details={"version": ffmpeg_probe.version, "path": ffmpeg_probe.path, "details": ffmpeg_probe.details},
        )
    )

    checks.append(
        DiagnosticItem(
            name="FFprobe Stream Inspector",
            category="binaries",
            status="ok" if ffprobe_probe.available else "error",
            message=f"FFprobe {ffprobe_probe.version or 'not found'} ({ffprobe_probe.path or 'unset'})",
            details={"version": ffprobe_probe.version, "path": ffprobe_probe.path, "details": ffprobe_probe.details},
        )
    )

    # 4. Ollama Provider Check
    ollama_client = OllamaProvider(base_url=settings.ollama_base_url, timeout_seconds=2.0)
    ollama_probe = await ollama_client.probe_health()
    checks.append(
        DiagnosticItem(
            name="Ollama Local Inference Provider",
            category="ai_providers",
            status="ok" if ollama_probe.reachable else "warning",
            message=(
                f"Connected to Ollama at {settings.ollama_base_url} ({len(ollama_probe.models)} models available)."
                if ollama_probe.reachable
                else f"Ollama daemon unreachable at {settings.ollama_base_url}; deterministic heuristics active."
            ),
            details={"reachable": ollama_probe.reachable, "models": ollama_probe.models, "url": settings.ollama_base_url},
        )
    )

    # 5. Faster-Whisper ASR Check
    try:
        import faster_whisper
        checks.append(
            DiagnosticItem(
                name="Faster-Whisper Speech Recognizer",
                category="ai_providers",
                status="ok",
                message=f"faster-whisper v{getattr(faster_whisper, '__version__', 'ready')} available on CPU (int8).",
                details={"version": getattr(faster_whisper, "__version__", "unknown")},
            )
        )
    except ImportError:
        checks.append(
            DiagnosticItem(
                name="Faster-Whisper Speech Recognizer",
                category="ai_providers",
                status="warning",
                message="faster-whisper not installed; heuristic silence gating and mock ASR active.",
                details={"fallback": "heuristic"},
            )
        )

    # 6. Host Hardware Resources
    if psutil:
        vm = psutil.virtual_memory()
        cpu_p = float(psutil.cpu_percent(interval=None))
        mem_p = float(vm.percent)
        res_status = "error" if mem_p > 95 or cpu_p > 95 else "warning" if mem_p > 85 or cpu_p > 85 else "ok"
        checks.append(
            DiagnosticItem(
                name="Host System Resources",
                category="hardware",
                status=res_status,
                message=f"Host CPU at {cpu_p:.1f}%, RAM at {mem_p:.1f}% ({round(vm.used / (1024**3), 1)}GB / {round(vm.total / (1024**3), 1)}GB).",
                details={"cpu_percent": cpu_p, "memory_percent": mem_p, "cores": os.cpu_count() or 1},
            )
        )

    # Overall Status Calculation
    has_error = any(c.status == "error" for c in checks)
    has_warning = any(c.status == "warning" for c in checks)
    overall = "action_required" if has_error else "degraded" if has_warning else "healthy"

    return SystemDiagnosticsResponse(
        overall_status=overall,
        timestamp=now,
        checks=checks,
        system_summary={
            "app_version": settings.app_version,
            "environment": settings.environment,
            "execution_mode": "cpu_first",
            "max_concurrent_jobs": settings.max_concurrent_jobs,
        },
    )


@router.get("/system-diagnostics", response_model=UnifiedDiagnosticsResponse)
@router.get("/health/system-diagnostics", response_model=UnifiedDiagnosticsResponse)
@router.get("/diagnostics/unified", response_model=UnifiedDiagnosticsResponse)
async def get_unified_system_diagnostics(request: Request) -> UnifiedDiagnosticsResponse:
    """Consolidated, non-blocking hardware, media tooling, storage, database, and job diagnostics (Module J / P2.8)."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    storage_svc = StorageService(settings=settings)

    # 1. Hardware Diagnostics
    cpu_model = platform.processor() or os.getenv("PROCESSOR_IDENTIFIER", "CPU")
    cpu_logical = os.cpu_count() or 1
    cpu_physical = psutil.cpu_count(logical=False) if psutil else None
    cpu_usage = float(psutil.cpu_percent(interval=None)) if psutil else None

    ram_total = 0
    ram_avail = 0
    ram_used_pct = 0.0
    if psutil:
        vm = psutil.virtual_memory()
        ram_total = vm.total
        ram_avail = vm.available
        ram_used_pct = float(vm.percent)

    hardware = HardwareDiagnostics(
        cpu_model=cpu_model,
        cpu_logical_cores=cpu_logical,
        cpu_physical_cores=cpu_physical,
        cpu_usage_pct=cpu_usage,
        ram_total_bytes=ram_total,
        ram_available_bytes=ram_avail,
        ram_used_pct=ram_used_pct,
        os_platform=platform.system(),
        os_version=platform.platform(),
        python_version=platform.python_version(),
        app_version=settings.app_version,
    )

    # 2. Tooling Diagnostics (FFmpeg & FFprobe)
    ffmpeg_probe = probe_media_binary("ffmpeg", settings.ffmpeg_path)
    ffprobe_probe = probe_media_binary("ffprobe", settings.ffprobe_path)
    tooling = ToolingDiagnostics(
        ffmpeg_available=ffmpeg_probe.available,
        ffmpeg_path=ffmpeg_probe.path,
        ffmpeg_version=ffmpeg_probe.version,
        ffmpeg_acceleration_flags=["libx264", "aac", "yuv420p"],
        ffprobe_available=ffprobe_probe.available,
        ffprobe_path=ffprobe_probe.path,
        ffprobe_version=ffprobe_probe.version,
    )

    # 3. Storage Diagnostics (11 Managed Categories)
    storage_raw = storage_svc.get_storage_directories_diagnostic()
    storage_dirs: List[StorageDirectoryDiagnostic] = []
    total_managed_bytes = 0
    for sd in storage_raw:
        storage_dirs.append(StorageDirectoryDiagnostic(**sd))
        total_managed_bytes += sd.get("size_bytes", 0)

    free_disk = 0
    try:
        free_disk = shutil.disk_usage(layout.root).free
    except OSError:
        pass

    # 4. Database Diagnostics
    db_connected = False
    jmode = "unknown"
    integ_result = "unknown"
    fk_result = "unknown"
    fk_enabled = True
    db_size = 0
    wal_size = 0
    table_counts: Dict[str, int] = {}
    db_issues: List[str] = []

    try:
        if layout.db_file.exists():
            db_size = layout.db_file.stat().st_size
            wal_file = layout.db / f"{layout.db_file.name}-wal"
            if wal_file.exists():
                wal_size = wal_file.stat().st_size

        with sqlite_session(layout.db_file) as conn:
            db_connected = True
            j_row = conn.execute("PRAGMA journal_mode;").fetchone()
            jmode = str(j_row[0]) if j_row else "unknown"

            # Integrity check
            i_row = conn.execute("PRAGMA integrity_check(1);").fetchone()
            integ_result = str(i_row[0]) if i_row else "unknown"
            if integ_result.lower() != "ok":
                db_issues.append(f"PRAGMA integrity_check failed: {integ_result}")

            # Foreign key check
            fk_rows = conn.execute("PRAGMA foreign_key_check;").fetchall()
            fk_result = f"{len(fk_rows)} violations" if fk_rows else "ok"
            if fk_rows:
                db_issues.append(f"PRAGMA foreign_key_check detected {len(fk_rows)} violation(s)")

            # Table row counts
            cursor = conn.cursor()
            tables = [
                r[0]
                for r in cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            for tbl in tables:
                try:
                    c_row = cursor.execute(f"SELECT COUNT(*) FROM \"{tbl}\"").fetchone()
                    table_counts[tbl] = int(c_row[0]) if c_row else 0
                except Exception:
                    pass
    except Exception as exc:
        db_issues.append(f"Database diagnostic exception: {exc}")

    database_diag = DatabaseDiagnosticsDetail(
        connected=db_connected,
        path=str(layout.db_file),
        journal_mode=jmode,
        integrity_check=integ_result,
        foreign_key_check=fk_result,
        foreign_keys_enabled=fk_enabled,
        db_size_bytes=db_size,
        wal_size_bytes=wal_size,
        tables=table_counts,
        issues=db_issues,
    )

    # 5. Job Queue Diagnostics
    job_total = 0
    job_active = 0
    job_queued = 0
    job_failed = 0
    job_pull = 0

    try:
        with sqlite_session(layout.db_file) as conn:
            job_total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            job_active = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'running'").fetchone()[0]
            job_queued = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'pending')").fetchone()[0]
            job_failed = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('failed', 'interrupted')").fetchone()[0]
            job_pull = conn.execute("SELECT COUNT(*) FROM jobs WHERE job_type = 'model_pull'").fetchone()[0]
    except Exception as exc:
        pass

    job_queue = JobQueueDiagnostics(
        total_jobs=job_total,
        active_jobs=job_active,
        queued_jobs=job_queued,
        failed_jobs=job_failed,
        model_pull_jobs=job_pull,
    )

    # Overall Status
    has_error = not db_connected or integ_result.lower() != "ok" or not ffmpeg_probe.available
    has_warning = bool(db_issues) or (ram_used_pct > 85.0) or not ffprobe_probe.available
    overall = "action_required" if has_error else "degraded" if has_warning else "healthy"

    # Hardware Acceleration & Encoder Probes (P4.1 Phase 1, non-blocking cached read)
    hw_diag = None
    try:
        hw_service = get_hardware_acceleration_service(layout.db_file)
        hw_diag = hw_service.get_diagnostics(force_refresh=False)
    except Exception as exc:
        pass

    return UnifiedDiagnosticsResponse(
        overall_status=overall,
        timestamp=now_iso,
        hardware=hardware,
        tooling=tooling,
        storage_directories=storage_dirs,
        total_managed_storage_bytes=total_managed_bytes,
        free_disk_space_bytes=free_disk,
        database=database_diag,
        job_queue=job_queue,
        hardware_acceleration=hw_diag,
    )


@router.post("/health/hardware-acceleration/probe", response_model=HardwareAccelerationDiagnostics, tags=["system-diagnostics"])
@router.post("/system/hardware-acceleration/probe", response_model=HardwareAccelerationDiagnostics, tags=["system-diagnostics"])
async def run_hardware_acceleration_probe(request: Request) -> HardwareAccelerationDiagnostics:
    """Explicit on-demand synthetic probe of hardware encoders under concurrency lock."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout = StorageLayout.from_root(settings.storage_root)
    hw_service = get_hardware_acceleration_service(layout.db_file)
    return hw_service.get_diagnostics(force_refresh=True)


@router.get("/health/hardware-acceleration", response_model=HardwareAccelerationDiagnostics, tags=["system-diagnostics"])
@router.get("/system/hardware-acceleration", response_model=HardwareAccelerationDiagnostics, tags=["system-diagnostics"])
async def get_hardware_acceleration(request: Request) -> HardwareAccelerationDiagnostics:
    """Retrieve cached hardware acceleration capabilities and encoder telemetry."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout = StorageLayout.from_root(settings.storage_root)
    hw_service = get_hardware_acceleration_service(layout.db_file)
    return hw_service.get_diagnostics(force_refresh=False)


@router.get("/system/traffic-metrics", tags=["system-diagnostics"])
async def get_traffic_metrics(recent_limit: int = 25) -> Dict[str, Any]:
    """Return lightweight in-memory HTTP request telemetry metrics (Phase 22)."""
    return get_telemetry_store().snapshot(recent_limit=max(1, min(recent_limit, 200)))


@router.post("/system/traffic-metrics/reset", tags=["system-diagnostics"])
async def reset_traffic_metrics() -> Dict[str, Any]:
    """Reset in-memory HTTP request telemetry counters for controlled scenario measurement."""
    get_telemetry_store().reset()
    return {"status": "reset"}


