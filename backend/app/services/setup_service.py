"""ZEZ Setup & Dependency Manager service (Phase 1).

Reuses existing HardwareAccelerationService, probe_media_binary, and StorageLayout
while keeping optional AI environments isolated from backend/.venv.
"""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import psutil

from app.core.binaries import probe_media_binary
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.errors import AppError, ValidationError
from app.core.storage import StorageLayout
from app.schemas.setup import (
    DependencyCheckItem,
    GpuCapabilitySummary,
    ManagedEnvironmentStatus,
    PythonInterpreterInfo,
    SetupDiagnosticsResponse,
    SetupProfileSummary,
)
from app.services.hardware_acceleration import get_hardware_acceleration_service

_SETUP_CACHE_TTL_SECONDS = 60.0
_SETUP_CACHE_LOCK = threading.Lock()
_SETUP_CACHE: Dict[Tuple[Any, ...], Tuple[float, Any]] = {}


def clear_setup_cache() -> None:
    with _SETUP_CACHE_LOCK:
        _SETUP_CACHE.clear()

_SECRET_PATTERNS = [
    re.compile(r"(AIzaSy[A-Za-z0-9_\-]{10,})"),
    re.compile(r"(GOCSPX-[A-Za-z0-9_\-]{10,})"),
    re.compile(r"(ya29\.[A-Za-z0-9_\-\.]{10,})"),
    re.compile(r"\b(sk-[A-Za-z0-9_\-]{12,})\b"),
    re.compile(r"\b(ghp_[A-Za-z0-9]{16,})\b"),
    re.compile(r"(?i)(encryption_key|client_secret|access_token|refresh_token|api_key|token|password|bearer)\s*[:=]\s*([^\s,;\"']+)"),
]

_DEFAULT_MANAGED_ENVS: Dict[str, str] = {
    "voice-studio": ">=3.10,<3.13",
}


def redact_secrets(text: str) -> str:
    """Redact potential API keys, OAuth tokens, and secret assignments from diagnostic logs."""
    if not text:
        return ""
    masked = text
    for pat in _SECRET_PATTERNS:
        if pat.groups == 2:
            masked = pat.sub(r"\1=[REDACTED]", masked)
        else:
            masked = pat.sub("[REDACTED]", masked)
    return masked


def parse_version_tuple(version_str: str) -> Optional[Tuple[int, ...]]:
    """Extract numeric major.minor.patch tuple from a version string."""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", version_str or "")
    if not m:
        return None
    parts = [int(m.group(1)), int(m.group(2))]
    if m.group(3) is not None:
        parts.append(int(m.group(3)))
    return tuple(parts)


def is_version_compatible(version_str: str, spec: str) -> bool:
    """Evaluate simple comma-separated >=, <, <=, == version bounds."""
    parsed = parse_version_tuple(version_str)
    if parsed is None:
        return False
    spec_clean = (spec or "").strip()
    if not spec_clean or spec_clean.upper().startswith("UNVERIFIED") or spec_clean.lower() == "optional":
        return True
    for clause in [c.strip() for c in spec_clean.split(",") if c.strip()]:
        m = re.match(r"^(>=|<=|==|>|<)\s*(\d+(?:\.\d+)*)$", clause)
        if not m:
            continue
        op, rhs_str = m.group(1), m.group(2)
        rhs = tuple(int(x) for x in rhs_str.split("."))
        lhs_padded = parsed + (0,) * max(0, len(rhs) - len(parsed))
        rhs_padded = rhs + (0,) * max(0, len(parsed) - len(rhs))
        if op == ">=" and not (lhs_padded >= rhs_padded):
            return False
        if op == "<=" and not (lhs_padded <= rhs_padded):
            return False
        if op == "==" and not (lhs_padded == rhs_padded):
            return False
        if op == ">" and not (lhs_padded > rhs_padded):
            return False
        if op == "<" and not (lhs_padded < rhs_padded):
            return False
    return True


class EnvironmentManager:
    """Manages isolated optional AI Python environments under `<project_root>/envs`."""

    def __init__(self, project_root: Path, envs_root: Optional[Path] = None) -> None:
        self.project_root = project_root.resolve()
        self.envs_root = (envs_root or (self.project_root / "envs")).resolve()

    def validate_executable_path(self, executable: Path) -> Path:
        """Ensure executable resides inside `envs_root` or `project_root/backend/.venv` and exists."""
        resolved = executable.resolve()
        allowed_roots = [self.envs_root, (self.project_root / "backend" / ".venv").resolve()]
        if not any(resolved == root or root in resolved.parents for root in allowed_roots):
            raise ValidationError(f"Unsafe executable path outside managed environments: '{executable}'")
        if not resolved.exists() or not resolved.is_file():
            raise ValidationError(f"Managed executable not found: '{resolved}'")
        return resolved

    def run_safe_subprocess(
        self,
        executable: Path,
        args: Sequence[str],
        *,
        timeout_seconds: float = 30.0,
    ) -> subprocess.CompletedProcess[str]:
        """Run a managed environment executable using structured argv (no shell) and sanitized env."""
        safe_exe = self.validate_executable_path(executable)
        safe_env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith("ZEZEDIT_SOCIAL_")
            and "SECRET" not in k.upper()
            and "TOKEN" not in k.upper()
            and "PASSWORD" not in k.upper()
            and "KEY" not in k.upper()
        }
        safe_env["PYTHONIOENCODING"] = "utf-8"
        try:
            proc = subprocess.run(
                [str(safe_exe), *[str(a) for a in args]],
                capture_output=True,
                text=True,
                shell=False,
                timeout=timeout_seconds,
                env=safe_env,
                cwd=str(self.project_root),
            )
            proc.stdout = redact_secrets(proc.stdout or "")
            proc.stderr = redact_secrets(proc.stderr or "")
            return proc
        except subprocess.TimeoutExpired as exc:
            raise AppError(
                code="SETUP_SUBPROCESS_TIMEOUT",
                message=f"Managed environment command timed out after {timeout_seconds}s.",
                status_code=504,
            ) from exc

    def create_isolated_environment(
        self,
        env_name: str,
        *,
        python_executable: Optional[Path] = None,
        expected_python_spec: str = ">=3.10,<3.13",
    ) -> ManagedEnvironmentStatus:
        """Create an isolated venv under `envs/<env_name>` idempotently after validating Python compatibility."""
        if not re.match(r"^[A-Za-z0-9_\-]+$", env_name):
            raise ValidationError(f"Invalid environment name '{env_name}'.")
        target_dir = (self.envs_root / env_name).resolve()
        if self.envs_root not in target_dir.parents:
            raise ValidationError("Invalid environment target directory.")

        if target_dir.exists() and (target_dir / "Scripts" / "python.exe").exists():
            return self.inspect_environment(env_name, expected_python_spec)

        py_exe = python_executable or Path(sys.executable)
        ver_proc = subprocess.run(
            [str(py_exe), "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"],
            capture_output=True,
            text=True,
            shell=False,
            timeout=10.0,
        )
        if ver_proc.returncode != 0:
            raise ValidationError(f"Failed to probe Python interpreter '{py_exe}'.")
        py_ver = ver_proc.stdout.strip()
        if not is_version_compatible(py_ver, expected_python_spec):
            raise ValidationError(
                f"Python {py_ver} is incompatible with '{env_name}' requirement ({expected_python_spec})."
            )

        self.envs_root.mkdir(parents=True, exist_ok=True)
        create_proc = subprocess.run(
            [str(py_exe), "-m", "venv", str(target_dir)],
            capture_output=True,
            text=True,
            shell=False,
            timeout=120.0,
        )
        if create_proc.returncode != 0:
            raise AppError(
                code="SETUP_ENV_CREATION_FAILED",
                message=f"Failed to create isolated environment '{env_name}': {redact_secrets(create_proc.stderr)}",
                status_code=500,
            )
        return self.inspect_environment(env_name, expected_python_spec)

    def inspect_environment(self, env_name: str, expected_python_spec: str) -> ManagedEnvironmentStatus:
        env_dir = (self.envs_root / env_name).resolve()
        py_exe = env_dir / "Scripts" / "python.exe"
        if not env_dir.exists() or not py_exe.exists():
            return ManagedEnvironmentStatus(
                name=env_name,
                path=str(env_dir),
                exists=False,
                expected_python_spec=expected_python_spec,
                health_status="not_installed",
                repair_available=True,
                notes="Optional isolated environment not provisioned.",
            )
        try:
            proc = self.run_safe_subprocess(
                py_exe,
                ["-c", "import sys, importlib.metadata as m; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}'); print(len(list(m.distributions())))"],
                timeout_seconds=10.0,
            )
            lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
            py_ver = lines[0] if lines else None
            pkg_cnt = int(lines[1]) if len(lines) > 1 and lines[1].isdigit() else 0
            compat = is_version_compatible(py_ver or "", expected_python_spec)
            return ManagedEnvironmentStatus(
                name=env_name,
                path=str(env_dir),
                exists=True,
                python_version=py_ver,
                expected_python_spec=expected_python_spec,
                python_compatible=compat,
                installed_packages_count=pkg_cnt,
                health_status="healthy" if compat else "incompatible",
                repair_available=not compat,
                notes=None if compat else f"Interpreter {py_ver} does not satisfy {expected_python_spec}.",
            )
        except Exception as exc:
            return ManagedEnvironmentStatus(
                name=env_name,
                path=str(env_dir),
                exists=True,
                expected_python_spec=expected_python_spec,
                python_compatible=False,
                health_status="degraded",
                repair_available=True,
                notes=redact_secrets(str(exc)),
            )

    def list_environments(self) -> List[ManagedEnvironmentStatus]:
        return [
            self.inspect_environment(name, spec)
            for name, spec in _DEFAULT_MANAGED_ENVS.items()
        ]


class SetupService:
    """Provides read-only setup diagnostics, dependency status, profiles, and managed env status."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        project_root: Optional[Path] = None,
        manifest_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.project_root = (project_root or PROJECT_ROOT).resolve()
        self.manifest_path = manifest_path or (self.project_root / "manifests" / "setup_profiles.json")
        self.env_manager = EnvironmentManager(self.project_root)

    def load_manifest(self) -> Dict[str, Any]:
        if not self.manifest_path.exists():
            raise AppError(
                code="SETUP_MANIFEST_MISSING",
                message=f"Dependency manifest not found at '{self.manifest_path}'.",
                status_code=500,
            )
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    @staticmethod
    def _run_quick_cmd(cmd: Sequence[str], timeout: float = 5.0) -> Optional[str]:
        try:
            res = subprocess.run(list(cmd), capture_output=True, text=True, shell=False, timeout=timeout)
            if res.returncode == 0:
                return (res.stdout or res.stderr or "").strip()
        except Exception:
            pass
        return None

    def detect_python_interpreters(self) -> List[PythonInterpreterInfo]:
        found: List[PythonInterpreterInfo] = []
        seen: set[str] = set()
        candidates: List[Tuple[str, Path]] = [
            ("backend/.venv", self.project_root / "backend" / ".venv" / "Scripts" / "python.exe"),
            ("active_process", Path(sys.executable)),
        ]
        sys_py = shutil.which("python")
        if sys_py:
            candidates.append(("PATH", Path(sys_py)))

        for source, exe in candidates:
            if not exe.exists():
                continue
            norm = str(exe.resolve()).lower()
            if norm in seen:
                continue
            seen.add(norm)
            out = self._run_quick_cmd([str(exe), "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"])
            if not out:
                continue
            found.append(
                PythonInterpreterInfo(
                    path=str(exe.resolve()),
                    version=out,
                    source=source,
                    is_active_backend=norm == str(Path(sys.executable).resolve()).lower(),
                    compatible_with_core=is_version_compatible(out, ">=3.11,<3.15"),
                    compatible_with_ai_envs=is_version_compatible(out, ">=3.10,<3.13"),
                )
            )
        return found

    def detect_gpu_capabilities(self) -> GpuCapabilitySummary:
        hw_service = get_hardware_acceleration_service()
        hw_diag = hw_service.get_diagnostics(force_refresh=False)
        gpus = [
            {
                "name": g.name,
                "vendor": g.vendor,
                "driver_version": g.driver_version or "",
            }
            for g in hw_diag.gpus
        ]
        intel_qsv = any(
            enc.status == "verified" and enc.family == "qsv"
            for enc in hw_diag.probes
        )
        nvidia_detected = any(
            "nvidia" in g.vendor.lower() or "nvidia" in g.name.lower() or "geforce" in g.name.lower() or "rtx" in g.name.lower()
            for g in hw_diag.gpus
        )

        # Explicitly probe NVIDIA driver & CUDA runtime without confusing Intel UHD as CUDA
        nvidia_driver_ver: Optional[str] = None
        vram_mb: Optional[int] = None
        cuda_ver: Optional[str] = None
        nvidia_smi = shutil.which("nvidia-smi")
        if nvidia_detected and nvidia_smi:
            smi_out = self._run_quick_cmd([nvidia_smi, "--query-gpu=driver_version,memory.total", "--format=csv,noheader,nounits"])
            if smi_out:
                parts = [p.strip() for p in smi_out.splitlines()[0].split(",")]
                if parts:
                    nvidia_driver_ver = parts[0] or None
                if len(parts) > 1 and parts[1].isdigit():
                    vram_mb = int(parts[1])

        nvcc = shutil.which("nvcc")
        if nvidia_detected and nvcc:
            nvcc_out = self._run_quick_cmd([nvcc, "--version"])
            if nvcc_out:
                m = re.search(r"release\s+(\d+\.\d+)", nvcc_out)
                if m:
                    cuda_ver = m.group(1)

        pytorch_cuda = False
        for env in self.env_manager.list_environments():
            if env.exists and env.health_status == "healthy":
                py_exe = Path(env.path) / "Scripts" / "python.exe"
                try:
                    p = self.env_manager.run_safe_subprocess(
                        py_exe,
                        ["-c", "import torch; print(torch.cuda.is_available())"],
                        timeout_seconds=5.0,
                    )
                    if p.returncode == 0 and "True" in p.stdout:
                        pytorch_cuda = True
                except Exception:
                    pass

        heavy_ok = bool(nvidia_detected and nvidia_driver_ver and (vram_mb or 0) >= 6000)
        if not nvidia_detected:
            note = "No NVIDIA CUDA GPU detected (Intel UHD/integrated graphics cannot execute CUDA diffusion). Core CPU/QSV editing works; heavy V2V stylization requires an NVIDIA GPU or opt-in Remote GPU."
        elif not heavy_ok:
            note = "NVIDIA GPU detected, but driver/CUDA/VRAM (>= 6 GB) requirements are not yet confirmed."
        else:
            note = f"NVIDIA GPU ready ({vram_mb} MB VRAM, driver {nvidia_driver_ver})."

        return GpuCapabilitySummary(
            detected_gpus=gpus,
            intel_qsv_available=intel_qsv,
            nvidia_gpu_detected=nvidia_detected,
            nvidia_driver_available=bool(nvidia_driver_ver),
            nvidia_driver_version=nvidia_driver_ver,
            cuda_runtime_available=bool(cuda_ver),
            cuda_version=cuda_ver,
            pytorch_cuda_installed=pytorch_cuda,
            vram_total_mb=vram_mb,
            heavy_local_diffusion_compatible=heavy_ok,
            compatibility_note=note,
        )

    def _check_dependency(self, profile_id: str, dep: Dict[str, Any]) -> DependencyCheckItem:
        name = str(dep["name"])
        req_ver = str(dep["version"])
        required = bool(dep.get("required", False))
        target_env = str(dep.get("target_environment", "backend/.venv"))
        installed_ver: Optional[str] = None
        status: str = "missing"
        hint: Optional[str] = None

        if req_ver.upper().startswith("UNVERIFIED"):
            return DependencyCheckItem(
                name=name,
                required_version=req_ver,
                installed_version=None,
                status="unverified",
                required=required,
                profile=profile_id,
                target_environment=target_env,
                supported_python=str(dep.get("supported_python", "N/A")),
                license=str(dep.get("license", "UNKNOWN")),
                source=str(dep.get("source", "")),
                requires_model_download=bool(dep.get("requires_model_download", False)),
                gpu_acceleration_supported=bool(dep.get("gpu_acceleration_supported", False)),
                verification_method=str(dep.get("verification_method", "")),
                repair_hint=f"Optional AI dependency isolated to {target_env}; requires explicit user confirmation.",
            )

        if target_env == "backend/.venv":
            try:
                installed_ver = importlib.metadata.version(name)
                status = "ok" if is_version_compatible(installed_ver, req_ver) else "mismatch"
            except importlib.metadata.PackageNotFoundError:
                status = "missing" if required else "optional_missing"
        elif target_env == "system":
            if name == "python":
                py_out = self._run_quick_cmd([sys.executable, "--version"])
                if py_out:
                    installed_ver = py_out.replace("Python", "").strip()
                    status = "ok" if is_version_compatible(installed_ver, req_ver) else "mismatch"
            elif name == "nodejs":
                node_out = self._run_quick_cmd(["node", "-v"])
                if node_out:
                    installed_ver = node_out.lstrip("v").strip()
                    status = "ok" if is_version_compatible(installed_ver, req_ver) else "mismatch"
            elif name in ("ffmpeg", "ffprobe"):
                probe = probe_media_binary(name, self.settings.ffmpeg_path if name == "ffmpeg" else self.settings.ffprobe_path)
                if probe.available:
                    installed_ver = probe.version or "detected"
                    status = "ok"
            elif name == "ollama":
                installed_ver = None
                status = "optional_missing"
                hint = "Optional: install Ollama for local vision/LLM SEO generation; deterministic CPU fallback active."

        if status in ("missing", "mismatch") and not hint:
            hint = f"Run '.\\setup.ps1 -Profile {profile_id} -Repair' to verify or repair."

        return DependencyCheckItem(
            name=name,
            required_version=req_ver,
            installed_version=installed_ver,
            status=status,  # type: ignore[arg-type]
            required=required,
            profile=profile_id,
            target_environment=target_env,
            supported_python=str(dep.get("supported_python", "N/A")),
            license=str(dep.get("license", "UNKNOWN")),
            source=str(dep.get("source", "")),
            requires_model_download=bool(dep.get("requires_model_download", False)),
            gpu_acceleration_supported=bool(dep.get("gpu_acceleration_supported", False)),
            verification_method=str(dep.get("verification_method", "")),
            repair_hint=hint,
        )

    def get_profiles(self, *, force_refresh: bool = False) -> List[SetupProfileSummary]:
        cache_key = ("profiles", str(self.project_root))
        now = time.monotonic()
        if not force_refresh:
            with _SETUP_CACHE_LOCK:
                hit = _SETUP_CACHE.get(cache_key)
                if hit and (now - hit[0]) < _SETUP_CACHE_TTL_SECONDS:
                    return list(hit[1])

        manifest = self.load_manifest()
        profiles_raw = manifest.get("profiles", {})
        out: List[SetupProfileSummary] = []
        for pid, pdata in profiles_raw.items():
            deps = [self._check_dependency(pid, d) for d in pdata.get("dependencies", [])]
            out.append(
                SetupProfileSummary(
                    id=pid,
                    name=str(pdata.get("name", pid)),
                    description=str(pdata.get("description", "")),
                    required=bool(pdata.get("required", False)),
                    target_environment=str(pdata.get("target_environment", "")),
                    requires_model_download=bool(pdata.get("requires_model_download", False)),
                    gpu_acceleration_supported=bool(pdata.get("gpu_acceleration_supported", False)),
                    hardware_notes=str(pdata.get("hardware_notes", "")),
                    dependencies=deps,
                )
            )
        with _SETUP_CACHE_LOCK:
            _SETUP_CACHE[cache_key] = (now, list(out))
        return out

    def get_dependencies(
        self, profile: Optional[str] = None, *, force_refresh: bool = False
    ) -> List[DependencyCheckItem]:
        profiles = self.get_profiles(force_refresh=force_refresh)
        if profile:
            valid = {p.id for p in profiles}
            if profile not in valid:
                raise ValidationError(f"Unsupported setup profile '{profile}'. Valid: {sorted(valid)}")
            profiles = [p for p in profiles if p.id == profile]
        items: List[DependencyCheckItem] = []
        for p in profiles:
            items.extend(p.dependencies)
        return items

    def get_environments(self, *, force_refresh: bool = False) -> List[ManagedEnvironmentStatus]:
        cache_key = ("environments", str(self.project_root), str(self.env_manager.envs_root))
        now = time.monotonic()
        if not force_refresh:
            with _SETUP_CACHE_LOCK:
                hit = _SETUP_CACHE.get(cache_key)
                if hit and (now - hit[0]) < _SETUP_CACHE_TTL_SECONDS:
                    return list(hit[1])
        envs = self.env_manager.list_environments()
        with _SETUP_CACHE_LOCK:
            _SETUP_CACHE[cache_key] = (now, list(envs))
        return envs

    def get_diagnostics(self, *, force_refresh: bool = False) -> SetupDiagnosticsResponse:
        cache_key = ("diagnostics", str(self.project_root), str(self.settings.storage_root))
        now = time.monotonic()
        if not force_refresh:
            with _SETUP_CACHE_LOCK:
                hit = _SETUP_CACHE.get(cache_key)
                if hit and (now - hit[0]) < _SETUP_CACHE_TTL_SECONDS:
                    return hit[1]
        layout = StorageLayout.from_root(self.settings.storage_root)
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage(str(self.project_root))

        db_ok = False
        if layout.db_file.exists():
            try:
                conn = sqlite3.connect(f"file:{layout.db_file}?mode=ro", uri=True)
                row = conn.execute("PRAGMA integrity_check").fetchone()
                conn.close()
                db_ok = bool(row and row[0] == "ok")
            except Exception:
                db_ok = False

        ffmpeg_probe = probe_media_binary("ffmpeg", self.settings.ffmpeg_path)
        ffprobe_probe = probe_media_binary("ffprobe", self.settings.ffprobe_path)
        node_ver = self._run_quick_cmd(["node", "-v"])
        npm_ver = self._run_quick_cmd(["npm", "-v"])
        git_ver = self._run_quick_cmd(["git", "--version"])

        setup_log_dir = layout.logs / "setup"
        recent_logs: List[str] = []
        if setup_log_dir.exists():
            recent_logs = [p.name for p in sorted(setup_log_dir.glob("setup_*.log"), reverse=True)[:10]]

        res = SetupDiagnosticsResponse(
            generated_at=datetime.now(timezone.utc).isoformat(),
            project_root=str(self.project_root),
            os_edition=platform.system(),
            os_version=platform.platform(),
            architecture=platform.machine(),
            cpu_model=platform.processor() or "Unknown CPU",
            logical_processors=os.cpu_count() or 1,
            ram_total_bytes=int(vm.total),
            ram_available_bytes=int(vm.available),
            disk_total_bytes=int(disk.total),
            disk_free_bytes=int(disk.free),
            python_interpreters=self.detect_python_interpreters(),
            node_version=node_ver,
            npm_version=npm_ver,
            ffmpeg_version=ffmpeg_probe.version,
            ffprobe_version=ffprobe_probe.version,
            git_version=git_ver,
            gpu_capabilities=self.detect_gpu_capabilities(),
            database_integrity_ok=db_ok,
            env_file_present=(self.project_root / ".env").exists(),
            model_weights_auto_download=False,
            remote_gpu_requires_explicit_consent=True,
            recent_setup_logs=recent_logs,
            safety_notices=[
                "Optional AI model weights are never downloaded automatically.",
                "Remote GPU execution is optional and requires explicit per-job user consent.",
                "Diagnostics export never includes .env secrets or OAuth tokens.",
            ],
        )
        with _SETUP_CACHE_LOCK:
            _SETUP_CACHE[cache_key] = (now, res)
        return res
