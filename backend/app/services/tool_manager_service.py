"""Dependency & External Tool Manager Service (ZE-29.2).

Provides unified inventory (Python packages, external CLIs, model weights) and
allowlisted Install / Upgrade / Reinstall / Delete orchestration backed by
JobManager with live progress, byte/MB counters, speed/ETA, cancel, and logs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple
import uuid

from pydantic import BaseModel, Field

from app.core.binaries import probe_media_binary
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.services.jobs import (
    JobOrchestrator,
    kill_job_subprocesses,
    register_active_subprocess,
    unregister_active_subprocess,
)
from app.services.setup_service import clear_setup_cache, redact_secrets

ToolCategory = Literal["python_package", "external_cli", "model_weight"]
ToolAction = Literal["install", "upgrade", "reinstall", "delete"]

_PIP_DOWNLOAD_RE = re.compile(r"\(([\d.]+)\s*(kB|KB|MB|GB)\)")
_PROGRESS_PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")


class ManagedToolItem(BaseModel):
    id: str
    name: str
    category: ToolCategory
    description: str
    installed: bool
    status: Literal["installed", "missing", "optional_missing", "protected"]
    version: Optional[str] = None
    path: Optional[str] = None
    size_bytes: int = 0
    required: bool = False
    protected_from_delete: bool = False
    allowed_actions: List[ToolAction] = Field(default_factory=list)


class ToolActionRequest(BaseModel):
    action: ToolAction


class ToolJobStatusResponse(BaseModel):
    job_id: str
    tool_id: str
    action: ToolAction
    status: str
    progress_pct: float = 0.0
    stage_label: str = ""
    downloaded_mb: float = 0.0
    total_mb: float = 0.0
    speed_mbps: float = 0.0
    eta_seconds: Optional[float] = None
    error_message: Optional[str] = None
    logs: List[str] = Field(default_factory=list)


@dataclass(frozen=True)
class _ToolSpec:
    id: str
    name: str
    category: ToolCategory
    description: str
    required: bool = False
    protected_from_delete: bool = False
    pip_package: Optional[str] = None
    winget_id: Optional[str] = None
    cli_names: Tuple[str, ...] = ()
    model_rel_dir: Optional[str] = None


_TOOL_REGISTRY: Dict[str, _ToolSpec] = {
    # Core & optional Python packages in backend/.venv
    "pkg:fastapi": _ToolSpec(
        id="pkg:fastapi",
        name="fastapi",
        category="python_package",
        description="Core REST API framework powering the ZezEdit backend.",
        required=True,
        protected_from_delete=True,
        pip_package="fastapi",
    ),
    "pkg:uvicorn": _ToolSpec(
        id="pkg:uvicorn",
        name="uvicorn",
        category="python_package",
        description="ASGI server hosting the FastAPI application.",
        required=True,
        protected_from_delete=True,
        pip_package="uvicorn",
    ),
    "pkg:pydantic": _ToolSpec(
        id="pkg:pydantic",
        name="pydantic",
        category="python_package",
        description="Schema validation and settings configuration.",
        required=True,
        protected_from_delete=True,
        pip_package="pydantic",
    ),
    "pkg:numpy": _ToolSpec(
        id="pkg:numpy",
        name="numpy",
        category="python_package",
        description="Array math for audio transients, optical flow, and stem separation.",
        required=True,
        protected_from_delete=True,
        pip_package="numpy",
    ),
    "pkg:opencv-python-headless": _ToolSpec(
        id="pkg:opencv-python-headless",
        name="opencv-python-headless",
        category="python_package",
        description="Computer vision engine for optical flow, Re-ID, and face detection.",
        required=True,
        protected_from_delete=True,
        pip_package="opencv-python-headless",
    ),
    "pkg:onnxruntime": _ToolSpec(
        id="pkg:onnxruntime",
        name="onnxruntime",
        category="python_package",
        description="Local ONNX inference runtime for Kokoro TTS and Anime face detection.",
        required=True,
        pip_package="onnxruntime",
    ),
    "pkg:faster-whisper": _ToolSpec(
        id="pkg:faster-whisper",
        name="faster-whisper",
        category="python_package",
        description="CPU-optimized Whisper ASR transcription and word-level timestamps.",
        required=True,
        pip_package="faster-whisper",
    ),
    "pkg:yt-dlp": _ToolSpec(
        id="pkg:yt-dlp",
        name="yt-dlp",
        category="python_package",
        description="Permitted URL audio/media extractor for Music Library.",
        required=True,
        pip_package="yt-dlp",
    ),
    "pkg:edge-tts": _ToolSpec(
        id="pkg:edge-tts",
        name="edge-tts",
        category="python_package",
        description="Microsoft Azure Neural TTS client for Hindi & multilingual voices.",
        required=False,
        pip_package="edge-tts",
    ),
    "pkg:kokoro-onnx": _ToolSpec(
        id="pkg:kokoro-onnx",
        name="kokoro-onnx",
        category="python_package",
        description="Offline Kokoro-82M neural voice synthesis runtime.",
        required=False,
        pip_package="kokoro-onnx",
    ),
    "pkg:demucs": _ToolSpec(
        id="pkg:demucs",
        name="demucs",
        category="python_package",
        description="Optional neural vocal/music stem separator (~250MB PyTorch deps).",
        required=False,
        pip_package="demucs",
    ),
    # External CLIs
    "cli:ffmpeg": _ToolSpec(
        id="cli:ffmpeg",
        name="ffmpeg",
        category="external_cli",
        description="Core media transcoder, filtergraph compositor, and LUFS master.",
        required=True,
        protected_from_delete=True,
        winget_id="Gyan.FFmpeg",
        cli_names=("ffmpeg",),
    ),
    "cli:ffprobe": _ToolSpec(
        id="cli:ffprobe",
        name="ffprobe",
        category="external_cli",
        description="Media stream, VFR, HDR, and loudness probe utility.",
        required=True,
        protected_from_delete=True,
        winget_id="Gyan.FFmpeg",
        cli_names=("ffprobe",),
    ),
    "cli:yt-dlp": _ToolSpec(
        id="cli:yt-dlp",
        name="yt-dlp CLI",
        category="external_cli",
        description="Standalone yt-dlp executable for media/music extraction.",
        required=False,
        winget_id="yt-dlp.yt-dlp",
        cli_names=("yt-dlp",),
    ),
    "cli:deno": _ToolSpec(
        id="cli:deno",
        name="deno",
        category="external_cli",
        description="JavaScript runtime helper for yt-dlp extraction.",
        required=False,
        winget_id="DenoLand.Deno",
        cli_names=("deno",),
    ),
    "cli:bun": _ToolSpec(
        id="cli:bun",
        name="bun",
        category="external_cli",
        description="Fast JS runtime and package helper.",
        required=False,
        winget_id="Oven-sh.Bun",
        cli_names=("bun",),
    ),
    "cli:ollama": _ToolSpec(
        id="cli:ollama",
        name="ollama",
        category="external_cli",
        description="Optional local LLM / VLM runtime for vision & script generation.",
        required=False,
        winget_id="Ollama.Ollama",
        cli_names=("ollama",),
    ),
    "cli:demucs": _ToolSpec(
        id="cli:demucs",
        name="demucs CLI",
        category="external_cli",
        description="Optional Demucs CLI entrypoint for neural stem separation.",
        required=False,
        pip_package="demucs",
        cli_names=("demucs",),
    ),
    # Model weights
    "model:kokoro-v1.0": _ToolSpec(
        id="model:kokoro-v1.0",
        name="kokoro-v1.0",
        category="model_weight",
        description="Offline Kokoro-82M ONNX weights & 13-voice style embeddings (~337 MB).",
        required=False,
        model_rel_dir="tts/kokoro",
    ),
    "model:vision-face": _ToolSpec(
        id="model:vision-face",
        name="vision-face-reid",
        category="model_weight",
        description="YuNet, SFace 128-D, and Anime Face v1.4 ONNX weights (~51 MB).",
        required=False,
        model_rel_dir="vision",
    ),
}


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for fname in files:
                try:
                    total += (Path(root) / fname).stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _package_size_and_path(dist_name: str) -> Tuple[Optional[str], Optional[str], int]:
    try:
        dist = importlib.metadata.distribution(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return None, None, 0

    version = dist.version
    loc = str(dist.locate_file("")) if hasattr(dist, "locate_file") else None
    total_size = 0
    try:
        files = dist.files or []
        for f in files:
            if getattr(f, "size", None):
                total_size += int(f.size)  # type: ignore[arg-type]
    except Exception:
        total_size = 0
    return version, loc, total_size


class ToolManagerService:
    """Inspects and manages allowlisted Python packages, CLIs, and model weights."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        project_root: Optional[Path] = None,
        job_manager: Optional[JobOrchestrator] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.project_root = (project_root or PROJECT_ROOT).resolve()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.jobs = job_manager or JobOrchestrator(self.settings, self.layout.db_file)

    def _allowed_actions_for(self, spec: _ToolSpec, installed: bool) -> List[ToolAction]:
        if spec.category == "model_weight":
            if spec.id == "model:kokoro-v1.0":
                return ["reinstall", "delete"] if installed else ["install"]
            return ["delete"] if installed else []

        if spec.category == "python_package":
            if not installed:
                return ["install"]
            actions: List[ToolAction] = ["upgrade", "reinstall"]
            if not spec.protected_from_delete:
                actions.append("delete")
            return actions

        # external_cli
        if spec.pip_package:
            if not installed:
                return ["install"]
            return ["upgrade", "reinstall", "delete"] if not spec.protected_from_delete else ["upgrade", "reinstall"]
        if spec.winget_id:
            if not installed:
                return ["install"]
            actions = ["upgrade", "reinstall"]
            if not spec.protected_from_delete:
                actions.append("delete")
            return actions
        return []

    def list_tools(self) -> List[ManagedToolItem]:
        items: List[ManagedToolItem] = []
        for spec in _TOOL_REGISTRY.values():
            installed = False
            version: Optional[str] = None
            path_str: Optional[str] = None
            size_bytes = 0

            if spec.category == "python_package" and spec.pip_package:
                version, path_str, size_bytes = _package_size_and_path(spec.pip_package)
                installed = version is not None
            elif spec.category == "external_cli":
                for cli_name in spec.cli_names:
                    if cli_name in ("ffmpeg", "ffprobe"):
                        configured = (
                            self.settings.ffmpeg_path
                            if cli_name == "ffmpeg"
                            else self.settings.ffprobe_path
                        )
                        probe = probe_media_binary(cli_name, configured)
                        if probe.available:
                            installed = True
                            version = probe.version
                            path_str = getattr(probe, "path", None) or shutil.which(cli_name)
                            if path_str:
                                size_bytes = _dir_size_bytes(Path(path_str))
                            break
                    else:
                        found = shutil.which(cli_name)
                        if found:
                            installed = True
                            path_str = found
                            size_bytes = _dir_size_bytes(Path(found))
                            try:
                                out = subprocess.run(
                                    [found, "--version"],
                                    capture_output=True,
                                    text=True,
                                    shell=False,
                                    timeout=4.0,
                                )
                                txt = (out.stdout or out.stderr or "").strip()
                                if txt:
                                    version = txt.splitlines()[0][:80]
                            except Exception:
                                version = "detected"
                            break
            elif spec.category == "model_weight" and spec.model_rel_dir:
                mdir = (self.layout.root / "models" / spec.model_rel_dir).resolve()
                size_bytes = _dir_size_bytes(mdir)
                installed = mdir.exists() and size_bytes > 0
                path_str = str(mdir)
                if installed:
                    manifest = mdir / "manifest.json"
                    if manifest.exists():
                        try:
                            meta = json.loads(manifest.read_text(encoding="utf-8"))
                            version = str(meta.get("version") or meta.get("model") or "verified")
                        except Exception:
                            version = "present"
                    else:
                        version = "present"

            status: Literal["installed", "missing", "optional_missing", "protected"]
            if installed:
                status = "protected" if spec.protected_from_delete else "installed"
            else:
                status = "missing" if spec.required else "optional_missing"

            items.append(
                ManagedToolItem(
                    id=spec.id,
                    name=spec.name,
                    category=spec.category,
                    description=spec.description,
                    installed=installed,
                    status=status,
                    version=version,
                    path=path_str,
                    size_bytes=size_bytes,
                    required=spec.required,
                    protected_from_delete=spec.protected_from_delete,
                    allowed_actions=self._allowed_actions_for(spec, installed),
                )
            )
        return items

    def _get_spec(self, tool_id: str) -> _ToolSpec:
        spec = _TOOL_REGISTRY.get(tool_id)
        if not spec:
            raise NotFoundError(f"Unknown or non-allowlisted tool '{tool_id}'.")
        return spec

    def validate_action(self, tool_id: str, action: ToolAction) -> _ToolSpec:
        spec = self._get_spec(tool_id)
        if action == "delete" and spec.protected_from_delete:
            raise ValidationError(
                f"Tool '{spec.name}' is protected from deletion because the core runtime depends on it."
            )
        current = next((t for t in self.list_tools() if t.id == tool_id), None)
        if current and action not in current.allowed_actions:
            raise ValidationError(
                f"Action '{action}' is not allowed for '{spec.name}' in state '{current.status}'."
            )
        return spec

    def _update_job_progress(
        self,
        job_id: str,
        *,
        status: str = "running",
        progress_pct: float,
        stage_label: str,
        downloaded_mb: float = 0.0,
        total_mb: float = 0.0,
        speed_mbps: float = 0.0,
        eta_seconds: Optional[float] = None,
        logs: Optional[List[str]] = None,
        error_message: Optional[str] = None,
    ) -> None:
        payload = {
            "stage_label": stage_label,
            "downloaded_mb": round(downloaded_mb, 2),
            "total_mb": round(total_mb, 2),
            "speed_mbps": round(speed_mbps, 2),
            "eta_seconds": round(eta_seconds, 1) if eta_seconds is not None else None,
            "logs": (logs or [])[-100:],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        clamped_pct = max(0.0, min(100.0, progress_pct))
        job = self.jobs.get_job(job_id)
        if job and job.status == "queued" and status == "running":
            self.jobs.transition_job_state(
                job_id,
                "running",
                progress_pct=clamped_pct,
                stage=stage_label,
            )
        if status == "running":
            self.jobs.save_checkpoint(
                job_id,
                stage=stage_label,
                completed_units=int(round(clamped_pct)),
                total_units=100,
                checkpoint_payload=payload,
                progress_pct=clamped_pct,
            )
        else:
            self.jobs.save_checkpoint(
                job_id,
                stage=stage_label,
                completed_units=int(round(clamped_pct)),
                total_units=100,
                checkpoint_payload=payload,
                progress_pct=clamped_pct,
            )
            self.jobs.transition_job_state(
                job_id,
                status,
                progress_pct=clamped_pct,
                stage=stage_label,
                result_metadata=payload,
                error_message=error_message,
            )

    def _build_argv(self, spec: _ToolSpec, action: ToolAction) -> Optional[List[str]]:
        if spec.pip_package:
            py = sys.executable
            if action == "install":
                return [py, "-m", "pip", "install", spec.pip_package]
            if action == "upgrade":
                return [py, "-m", "pip", "install", "--upgrade", spec.pip_package]
            if action == "reinstall":
                return [py, "-m", "pip", "install", "--force-reinstall", spec.pip_package]
            if action == "delete":
                return [py, "-m", "pip", "uninstall", "-y", spec.pip_package]

        if spec.winget_id:
            winget = shutil.which("winget")
            if not winget:
                raise ValidationError("winget CLI is not available on this Windows host.")
            if action == "install":
                return [
                    winget, "install", "--id", spec.winget_id, "-e",
                    "--accept-package-agreements", "--accept-source-agreements",
                ]
            if action == "upgrade":
                return [
                    winget, "upgrade", "--id", spec.winget_id, "-e",
                    "--accept-package-agreements", "--accept-source-agreements",
                ]
            if action == "reinstall":
                return [
                    winget, "install", "--id", spec.winget_id, "-e", "--force",
                    "--accept-package-agreements", "--accept-source-agreements",
                ]
            if action == "delete":
                return [winget, "uninstall", "--id", spec.winget_id, "-e"]

        return None

    def _run_model_action(
        self,
        job_id: str,
        spec: _ToolSpec,
        action: ToolAction,
        logs: List[str],
    ) -> None:
        if spec.id == "model:kokoro-v1.0":
            from app.voice_studio.tts_service import (
                delete_kokoro_weights,
                download_kokoro_weights,
            )

            weights_dir = (self.layout.root / "models" / "tts" / "kokoro").resolve()
            if action == "delete":
                self._update_job_progress(
                    job_id,
                    progress_pct=50.0,
                    stage_label=f"Removing {spec.name} weights",
                    logs=logs,
                )
                delete_kokoro_weights(weights_dir)
                logs.append(f"Deleted {spec.name} weights cleanly.")
                return

            self._update_job_progress(
                job_id,
                progress_pct=15.0,
                stage_label=f"Downloading {spec.name} (~337 MB)",
                total_mb=337.4,
                logs=logs,
            )
            res = download_kokoro_weights(weights_dir, force=(action == "reinstall"))
            logs.append(f"Kokoro download result: {json.dumps(res)}")
            return

        if spec.model_rel_dir and action == "delete":
            target = (self.layout.root / "models" / spec.model_rel_dir).resolve()
            if target.exists():
                shutil.rmtree(target)
                logs.append(f"Removed model directory {target}")
            return

        raise ValidationError(f"Unsupported model action '{action}' for '{spec.id}'.")

    def execute_action_sync(
        self,
        job_id: str,
        tool_id: str,
        action: ToolAction,
        *,
        subprocess_runner: Optional[Callable[[Sequence[str]], int]] = None,
    ) -> None:
        spec = self._get_spec(tool_id)
        logs: List[str] = [f"Starting {action} for {spec.name} ({spec.category})"]
        start_t = time.monotonic()

        try:
            self._update_job_progress(
                job_id,
                progress_pct=5.0,
                stage_label=f"Preparing {action} for {spec.name}",
                logs=logs,
            )

            if spec.category == "model_weight":
                self._run_model_action(job_id, spec, action, logs)
            else:
                argv = self._build_argv(spec, action)
                if not argv:
                    raise ValidationError(f"No command mapped for {spec.id} ({action}).")
                logs.append(f"$ {' '.join(argv)}")
                self._update_job_progress(
                    job_id,
                    progress_pct=15.0,
                    stage_label=f"Running {action}: {spec.name}",
                    logs=logs,
                )

                if subprocess_runner is not None:
                    rc = subprocess_runner(argv)
                    if rc != 0:
                        raise RuntimeError(f"Command failed with exit code {rc}")
                else:
                    proc = subprocess.Popen(
                        argv,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        shell=False,
                        cwd=str(self.project_root),
                    )
                    register_active_subprocess(job_id, proc)
                    downloaded_mb = 0.0
                    total_mb = 0.0
                    pct = 20.0
                    try:
                        assert proc.stdout is not None
                        for raw_line in proc.stdout:
                            line = redact_secrets(raw_line.rstrip())
                            if not line:
                                continue
                            logs.append(line)
                            m_size = _PIP_DOWNLOAD_RE.search(line)
                            if m_size:
                                val = float(m_size.group(1))
                                unit = m_size.group(2).upper()
                                mb = val / 1024.0 if unit == "KB" else (val * 1024.0 if unit == "GB" else val)
                                total_mb = max(total_mb, mb)
                                downloaded_mb = mb
                            m_pct = _PROGRESS_PCT_RE.search(line)
                            if m_pct:
                                pct = max(pct, min(95.0, float(m_pct.group(1))))
                            else:
                                pct = min(92.0, pct + 3.0)

                            elapsed = max(0.1, time.monotonic() - start_t)
                            speed = downloaded_mb / elapsed if downloaded_mb > 0 else 0.0
                            eta = (
                                (total_mb - downloaded_mb) / speed
                                if speed > 0.01 and total_mb > downloaded_mb
                                else None
                            )
                            job_row = self.jobs.get_job(job_id)
                            if job_row and job_row.status == "cancelled":
                                proc.terminate()
                                break
                            self._update_job_progress(
                                job_id,
                                progress_pct=pct,
                                stage_label=f"{action.capitalize()} {spec.name}",
                                downloaded_mb=downloaded_mb,
                                total_mb=total_mb,
                                speed_mbps=speed,
                                eta_seconds=eta,
                                logs=logs,
                            )
                        rc = proc.wait()
                    finally:
                        unregister_active_subprocess(job_id, proc)

                    job_row = self.jobs.get_job(job_id)
                    if job_row and job_row.status == "cancelled":
                        logs.append("Cancelled by user.")
                        return
                    if rc != 0:
                        raise RuntimeError(f"Tool command exited with code {rc}")

            clear_setup_cache()
            logs.append(f"Completed {action} for {spec.name} in {time.monotonic() - start_t:.1f}s")
            self._update_job_progress(
                job_id,
                status="completed",
                progress_pct=100.0,
                stage_label=f"{spec.name} {action} complete",
                logs=logs,
            )
        except Exception as exc:
            err_msg = redact_secrets(str(exc))
            logs.append(f"ERROR: {err_msg}")
            self._update_job_progress(
                job_id,
                status="failed",
                progress_pct=100.0,
                stage_label=f"{spec.name} {action} failed",
                logs=logs,
                error_message=err_msg,
            )

    def start_action_job(self, tool_id: str, action: ToolAction) -> ToolJobStatusResponse:
        spec = self.validate_action(tool_id, action)
        job = self.jobs.create_job(
            job_type="tool_manager",
            input_config={"tool_id": tool_id, "action": action, "tool_name": spec.name},
            auto_dispatch=False,
        )
        t = threading.Thread(
            target=self.execute_action_sync,
            args=(job.id, tool_id, action),
            daemon=True,
            name=f"tool_mgr_{job.id}",
        )
        t.start()
        return ToolJobStatusResponse(
            job_id=job.id,
            tool_id=tool_id,
            action=action,
            status="queued",
            progress_pct=0.0,
            stage_label=f"Queued {action} for {spec.name}",
            logs=[f"Queued {action} for {spec.name}"],
        )

    def get_tool_job(self, job_id: str) -> ToolJobStatusResponse:
        job = self.jobs.get_job(job_id)
        if not job or job.job_type != "tool_manager":
            raise NotFoundError(f"Tool manager job '{job_id}' not found.")
        raw_inp = getattr(job, "input_config", None)
        if not isinstance(raw_inp, dict):
            raw_json = getattr(job, "input_config_json", None) or getattr(job, "input_payload_json", None) or "{}"
            raw_inp = json.loads(raw_json)
        raw_cp = dict(getattr(job, "checkpoint_data", None) or {})
        cp = dict(raw_cp.get("checkpoint_payload") or raw_cp or {})
        if not cp.get("logs") and isinstance(getattr(job, "result_metadata", None), dict):
            cp = {**cp, **job.result_metadata}
        return ToolJobStatusResponse(
            job_id=job.id,
            tool_id=str(raw_inp.get("tool_id") or ""),
            action=raw_inp.get("action") or "install",
            status=job.status,
            progress_pct=float(job.progress_pct or 0.0),
            stage_label=str(cp.get("stage_label") or job.current_stage or job.status),
            downloaded_mb=float(cp.get("downloaded_mb") or 0.0),
            total_mb=float(cp.get("total_mb") or 0.0),
            speed_mbps=float(cp.get("speed_mbps") or 0.0),
            eta_seconds=cp.get("eta_seconds"),
            error_message=job.error_message,
            logs=list(cp.get("logs") or []),
        )

    def cancel_tool_job(self, job_id: str) -> ToolJobStatusResponse:
        current = self.get_tool_job(job_id)
        if current.status not in ("completed", "failed", "cancelled"):
            self.jobs.transition_job_state(job_id, "cancelled", stage="Cancelled by user")
        kill_job_subprocesses(job_id)
        return self.get_tool_job(job_id)
