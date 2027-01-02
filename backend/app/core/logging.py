"""Structured application logging (ZE-29.8) with JSONL events, redaction, gzip retention,
correlation IDs, non-crashing anomaly capture, and exception hooks.
"""

from __future__ import annotations

import contextlib
import contextvars
import gzip
import io
import json
import logging
import os
import platform
import shutil
import sqlite3
import sys
import threading
import time
import zipfile
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

# Suppress noisy OpenCV backend/C++ messages in headless environments
os.environ.setdefault("OPENCV_LOG_LEVEL", "WARNING")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")

DEFAULT_LOG_MAX_TOTAL_MB = 40
DEFAULT_LOG_MAX_AGE_DAYS = 14
EVENTS_LOG_NAME = "events.jsonl"
TEXT_LOG_NAME = "zezedit.log"
RETENTION_FILE_NAME = "log_retention.json"

_ACTIVE_LOG_DIR: Optional[Path] = None
_HOOKS_INSTALLED = False

# ContextVar-backed correlation fields automatically stamped into every JSONL event
_LOG_CONTEXT: contextvars.ContextVar[Dict[str, Any]] = contextvars.ContextVar(
    "zezedit_log_context", default={}
)


def _safe_redact(text: str) -> str:
    """Mask secrets/tokens/API keys without circular imports."""
    if not text:
        return ""
    try:
        from app.services.setup_service import redact_secrets

        return redact_secrets(text)
    except Exception:
        return text


def get_log_dir() -> Optional[Path]:
    return _ACTIVE_LOG_DIR


def get_log_context() -> Dict[str, Any]:
    return dict(_LOG_CONTEXT.get() or {})


@contextlib.contextmanager
def log_context(
    *,
    job_id: Optional[str] = None,
    plan_id: Optional[str] = None,
    media_asset_id: Optional[str] = None,
    stage: Optional[str] = None,
    **extra: Any,
) -> Iterator[None]:
    """Bind correlation IDs (job_id, plan_id, media_asset_id, stage) for the current scope."""
    prev = _LOG_CONTEXT.get() or {}
    merged = dict(prev)
    if job_id is not None:
        merged["job_id"] = job_id
    if plan_id is not None:
        merged["plan_id"] = plan_id
    if media_asset_id is not None:
        merged["media_asset_id"] = media_asset_id
    if stage is not None:
        merged["stage"] = stage
    for k, v in extra.items():
        if v is not None:
            merged[k] = v
    token = _LOG_CONTEXT.set(merged)
    try:
        yield
    finally:
        _LOG_CONTEXT.reset(token)


class PollingAccessFilter(logging.Filter):
    """Suppress repetitive 200 OK polling access logs while keeping errors and mutations."""

    _NOISY_PATHS = (
        "/api/v1/health",
        "/health",
        "/api/v1/system/resources",
        "/api/v1/jobs",
        "/api/v1/jobs/stats",
        "/api/v1/processes",
        "/api/v1/system/traffic-metrics",
        "/api/v1/logs",
    )

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            if '"GET ' in msg and ('" 200' in msg or '" 304' in msg):
                for p in self._NOISY_PATHS:
                    if f'"GET {p} ' in msg or f'"GET {p}?' in msg:
                        return False
        except Exception:
            pass
        return True


class WinError10054Filter(logging.Filter):
    """Suppress harmless Windows Proactor socket reset noise when browsers abort HTTP 206 video ranges."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            if "_ProactorBasePipeTransport._call_connection_lost" in msg:
                exc_text = ""
                if record.exc_info and record.exc_info[1] is not None:
                    exc_text = f"{type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
                combined = f"{msg}\n{exc_text}"
                if "WinError 10054" in combined or "ConnectionResetError" in combined:
                    return False
        except Exception:
            pass
        return True


class TransitionLogThrottle:
    """Log state changes immediately and suppress identical repeats within cooldown_seconds."""

    def __init__(self, cooldown_seconds: float = 300.0) -> None:
        self._cooldown = cooldown_seconds
        self._last: Dict[str, tuple[str, float]] = {}

    def should_log(self, key: str, state: str) -> bool:
        now = time.monotonic()
        prev = self._last.get(key)
        if prev is None or prev[0] != state or (now - prev[1]) >= self._cooldown:
            self._last[key] = (state, now)
            return True
        return False


class _RedactingTextFormatter(logging.Formatter):
    """Standard readable log formatter with global secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        return _safe_redact(super().format(record))


class _JsonlEventFormatter(logging.Formatter):
    """Compact single-line JSONL event formatter with correlation IDs & redaction."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        ctx = get_log_context()
        payload: Dict[str, Any] = {
            "ts": ts,
            "level": record.levelname,
            "module": record.name,
            "message": _safe_redact(record.getMessage()),
        }
        for field in ("job_id", "plan_id", "media_asset_id", "stage", "duration_ms", "anomaly"):
            val = getattr(record, field, None)
            if val is None:
                val = ctx.get(field)
            if val is not None and val != "":
                payload[field] = val
        if record.exc_info and record.exc_info[0] is not None:
            payload["exc_type"] = record.exc_info[0].__name__
            payload["exc_text"] = _safe_redact(self.formatException(record.exc_info))[:1200]
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def get_log_retention_config(log_dir: Optional[Path] = None) -> Dict[str, int]:
    target = log_dir or _ACTIVE_LOG_DIR
    cfg = {
        "max_total_mb": DEFAULT_LOG_MAX_TOTAL_MB,
        "max_age_days": DEFAULT_LOG_MAX_AGE_DAYS,
    }
    if target is None:
        return cfg
    p = target / RETENTION_FILE_NAME
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            cfg["max_total_mb"] = max(10, min(200, int(raw.get("max_total_mb", cfg["max_total_mb"]))))
            cfg["max_age_days"] = max(1, min(90, int(raw.get("max_age_days", cfg["max_age_days"]))))
        except Exception:
            pass
    return cfg


def set_log_retention_config(
    log_dir: Path,
    *,
    max_total_mb: Optional[int] = None,
    max_age_days: Optional[int] = None,
) -> Dict[str, Any]:
    log_dir.mkdir(parents=True, exist_ok=True)
    cur = get_log_retention_config(log_dir)
    if max_total_mb is not None:
        cur["max_total_mb"] = max(10, min(200, int(max_total_mb)))
    if max_age_days is not None:
        cur["max_age_days"] = max(1, min(90, int(max_age_days)))
    (log_dir / RETENTION_FILE_NAME).write_text(json.dumps(cur, indent=2), encoding="utf-8")
    pruned = prune_log_archives(
        log_dir,
        max_total_bytes=cur["max_total_mb"] * 1024 * 1024,
        max_age_days=cur["max_age_days"],
    )
    return {"retention": cur, "pruned_files": pruned["deleted_files"], "reclaimed_bytes": pruned["reclaimed_bytes"]}


def prune_log_archives(
    log_dir: Path,
    *,
    max_total_bytes: int = DEFAULT_LOG_MAX_TOTAL_MB * 1024 * 1024,
    max_age_days: int = DEFAULT_LOG_MAX_AGE_DAYS,
) -> Dict[str, int]:
    """Delete oldest rotated ``.gz`` archives beyond age or total size caps (keeps active files safe)."""
    if not log_dir.is_dir():
        return {"deleted_files": 0, "reclaimed_bytes": 0}
    now = time.time()
    max_age_sec = max(1, int(max_age_days)) * 86400.0
    deleted = 0
    reclaimed = 0

    archives: List[Tuple[float, int, Path]] = []
    active_bytes = 0
    for f in log_dir.iterdir():
        if not f.is_file():
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        if f.name.endswith(".gz"):
            if (now - st.st_mtime) > max_age_sec:
                try:
                    f.unlink(missing_ok=True)
                    deleted += 1
                    reclaimed += st.st_size
                except OSError:
                    archives.append((st.st_mtime, st.st_size, f))
            else:
                archives.append((st.st_mtime, st.st_size, f))
        else:
            active_bytes += st.st_size

    archives.sort(key=lambda item: item[0])  # oldest first
    total = active_bytes + sum(sz for _, sz, _ in archives)
    for _mtime, sz, f in archives:
        if total <= max_total_bytes:
            break
        try:
            f.unlink(missing_ok=True)
            deleted += 1
            reclaimed += sz
            total -= sz
        except OSError:
            continue
    return {"deleted_files": deleted, "reclaimed_bytes": reclaimed}


class GzipRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler that gzip-compresses rotated backups and enforces retention caps."""

    def __init__(self, filename: str | Path, **kwargs: Any) -> None:
        self._log_dir = Path(filename).parent
        super().__init__(filename=str(filename), **kwargs)

    def rotation_filename(self, default_name: str) -> str:
        return default_name if default_name.endswith(".gz") else f"{default_name}.gz"

    def rotate(self, source: str, dest: str) -> None:
        src_p = Path(source)
        dst_p = Path(dest)
        if not src_p.is_file():
            return
        try:
            with src_p.open("rb") as f_in, gzip.open(dst_p, "wb", compresslevel=6) as f_out:
                shutil.copyfileobj(f_in, f_out)
            src_p.unlink(missing_ok=True)
        except Exception:
            # Fallback to plain rename if gzip fails
            try:
                src_p.replace(dst_p.with_suffix("") if dst_p.suffix == ".gz" else dst_p)
            except Exception:
                pass
        try:
            cfg = get_log_retention_config(self._log_dir)
            prune_log_archives(
                self._log_dir,
                max_total_bytes=cfg["max_total_mb"] * 1024 * 1024,
                max_age_days=cfg["max_age_days"],
            )
        except Exception:
            pass

    def doRollover(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None
        if self.backupCount > 0:
            for i in range(self.backupCount - 1, 0, -1):
                sfn = self.rotation_filename(f"{self.baseFilename}.{i}")
                dfn = self.rotation_filename(f"{self.baseFilename}.{i + 1}")
                if os.path.exists(sfn):
                    if os.path.exists(dfn):
                        os.remove(dfn)
                    os.rename(sfn, dfn)
            dfn = self.rotation_filename(f"{self.baseFilename}.1")
            if os.path.exists(dfn):
                os.remove(dfn)
            self.rotate(self.baseFilename, dfn)
        if not self.delay:
            self.stream = self._open()


def record_anomaly(
    event_name: str,
    message: str,
    *,
    level: str = "WARNING",
    job_id: Optional[str] = None,
    plan_id: Optional[str] = None,
    media_asset_id: Optional[str] = None,
    stage: Optional[str] = None,
    duration_ms: Optional[float] = None,
    logger_name: str = "zezedit.anomaly",
) -> None:
    """Record a non-crashing anomaly (fallback, skipped scene, swallowed error, FFmpeg warning) to JSONL."""
    lvl = getattr(logging, level.upper(), logging.WARNING)
    extra: Dict[str, Any] = {"anomaly": event_name}
    if job_id is not None:
        extra["job_id"] = job_id
    if plan_id is not None:
        extra["plan_id"] = plan_id
    if media_asset_id is not None:
        extra["media_asset_id"] = media_asset_id
    if stage is not None:
        extra["stage"] = stage
    if duration_ms is not None:
        extra["duration_ms"] = round(float(duration_ms), 2)
    logging.getLogger(logger_name).log(lvl, _safe_redact(message), extra=extra)


def install_exception_hooks() -> None:
    """Install idempotent sys.excepthook and threading.excepthook capturing crashes into JSONL."""
    global _HOOKS_INSTALLED
    if _HOOKS_INSTALLED:
        return
    _HOOKS_INSTALLED = True
    prev_sys_hook = sys.excepthook

    def _sys_hook(exc_type, exc_val, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            prev_sys_hook(exc_type, exc_val, exc_tb)
            return
        try:
            logging.getLogger("zezedit.crash").critical(
                _safe_redact(f"Unhandled exception: {exc_type.__name__}: {exc_val}"),
                exc_info=(exc_type, exc_val, exc_tb),
                extra={"anomaly": "unhandled_exception"},
            )
        except Exception:
            pass
        prev_sys_hook(exc_type, exc_val, exc_tb)

    sys.excepthook = _sys_hook

    if hasattr(threading, "excepthook"):
        prev_thread_hook = threading.excepthook

        def _thread_hook(args):
            try:
                t_name = getattr(args.thread, "name", "unknown")
                logging.getLogger("zezedit.crash").critical(
                    _safe_redact(f"Unhandled thread exception in '{t_name}': {args.exc_type.__name__}: {args.exc_value}"),
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
                    extra={"anomaly": "unhandled_thread_exception"},
                )
            except Exception:
                pass
            prev_thread_hook(args)

        threading.excepthook = _thread_hook


def configure_opencv_logging() -> None:
    """Configure OpenCV C++ native logging to suppress informational / backend noise."""
    try:
        import cv2

        if hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_WARNING)
    except Exception:
        pass


def configure_logging(log_level: str = "INFO", log_dir: Path | None = None) -> None:
    """Configure root console, rotating gzipped text log, and structured JSONL event log."""
    global _ACTIVE_LOG_DIR
    configure_opencv_logging()
    level = getattr(logging, log_level.upper(), logging.INFO)
    text_formatter = _RedactingTextFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    for h in list(root_logger.handlers):
        try:
            h.close()
        except Exception:
            pass
    root_logger.handlers.clear()

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(text_formatter)
    root_logger.addHandler(stream_handler)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        _ACTIVE_LOG_DIR = log_dir
        text_handler = GzipRotatingFileHandler(
            filename=log_dir / TEXT_LOG_NAME,
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        text_handler.setFormatter(text_formatter)
        root_logger.addHandler(text_handler)

        jsonl_handler = GzipRotatingFileHandler(
            filename=log_dir / EVENTS_LOG_NAME,
            maxBytes=5 * 1024 * 1024,
            backupCount=6,
            encoding="utf-8",
        )
        jsonl_handler.setFormatter(_JsonlEventFormatter())
        root_logger.addHandler(jsonl_handler)

        try:
            cfg = get_log_retention_config(log_dir)
            prune_log_archives(
                log_dir,
                max_total_bytes=cfg["max_total_mb"] * 1024 * 1024,
                max_age_days=cfg["max_age_days"],
            )
        except Exception:
            pass

    # Suppress noisy per-probe HTTP client logs & repetitive 200 OK polling access logs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    uvicorn_access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, PollingAccessFilter) for f in uvicorn_access.filters):
        uvicorn_access.addFilter(PollingAccessFilter())
    asyncio_logger = logging.getLogger("asyncio")
    if not any(isinstance(f, WinError10054Filter) for f in asyncio_logger.filters):
        asyncio_logger.addFilter(WinError10054Filter())


def get_log_stats(log_dir: Path) -> Dict[str, Any]:
    """Return sizes, archive count, active files, and retention configuration."""
    files: List[Dict[str, Any]] = []
    total_bytes = 0
    archive_count = 0
    if log_dir.is_dir():
        for f in sorted(log_dir.iterdir(), key=lambda p: p.name):
            if not f.is_file() or f.name == RETENTION_FILE_NAME:
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            is_arch = f.name.endswith(".gz")
            if is_arch:
                archive_count += 1
            total_bytes += st.st_size
            files.append(
                {
                    "name": f.name,
                    "size_bytes": st.st_size,
                    "is_archive": is_arch,
                    "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
    return {
        "log_dir": str(log_dir),
        "total_bytes": total_bytes,
        "archive_count": archive_count,
        "file_count": len(files),
        "files": files,
        "retention": get_log_retention_config(log_dir),
    }


def _iter_jsonl_lines(path: Path) -> List[str]:
    try:
        if path.name.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
                return fh.readlines()
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []


def query_structured_logs(
    log_dir: Path,
    *,
    level: Optional[str] = None,
    job_id: Optional[str] = None,
    module: Optional[str] = None,
    search: Optional[str] = None,
    anomalies_only: bool = False,
    include_archives: bool = False,
    page: int = 1,
    page_size: int = 100,
) -> Dict[str, Any]:
    """Read, filter, and paginate structured JSONL events (newest-first)."""
    lvl_filter = (level or "").strip().upper()
    if lvl_filter in ("", "ALL"):
        lvl_filter = ""
    lvl_rank = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "WARN": 30, "ERROR": 40, "CRITICAL": 50}
    min_rank = lvl_rank.get(lvl_filter, 0) if lvl_filter else 0
    jid_q = (job_id or "").strip().lower()
    mod_q = (module or "").strip().lower()
    txt_q = (search or "").strip().lower()

    paths: List[Path] = []
    if log_dir.is_dir():
        active = log_dir / EVENTS_LOG_NAME
        if active.is_file():
            paths.append(active)
        if include_archives:
            arch = sorted(
                (p for p in log_dir.glob(f"{EVENTS_LOG_NAME}.*.gz") if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            paths.extend(arch)

    matched: List[Dict[str, Any]] = []
    for p in paths:
        lines = _iter_jsonl_lines(p)
        for line in reversed(lines):
            raw = line.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except Exception:
                rec = {"ts": "", "level": "INFO", "module": p.name, "message": _safe_redact(raw)}
            rec_lvl = str(rec.get("level") or "INFO").upper()
            if min_rank and lvl_rank.get(rec_lvl, 0) < min_rank:
                continue
            if anomalies_only and not rec.get("anomaly"):
                continue
            if jid_q and jid_q not in str(rec.get("job_id") or "").lower():
                continue
            if mod_q and mod_q not in str(rec.get("module") or "").lower():
                continue
            if txt_q:
                blob = " ".join(
                    [
                        str(rec.get("message") or ""),
                        str(rec.get("module") or ""),
                        str(rec.get("job_id") or ""),
                        str(rec.get("plan_id") or ""),
                        str(rec.get("media_asset_id") or ""),
                        str(rec.get("stage") or ""),
                        str(rec.get("anomaly") or ""),
                    ]
                ).lower()
                if txt_q not in blob:
                    continue
            matched.append(rec)

    page = max(1, int(page))
    page_size = max(10, min(500, int(page_size)))
    total = len(matched)
    start = (page - 1) * page_size
    end = start + page_size
    stats = get_log_stats(log_dir)
    return {
        "items": matched[start:end],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "total_bytes": stats["total_bytes"],
        "archive_count": stats["archive_count"],
        "retention": stats["retention"],
    }


def clear_logs(log_dir: Path) -> Dict[str, int]:
    """Safely truncate active logs (Windows file-lock safe) and remove rotated archives."""
    if not log_dir.is_dir():
        return {"cleared_files": 0, "reclaimed_bytes": 0}
    cleared = 0
    reclaimed = 0
    # Flush handlers first so truncation starts cleanly
    for h in list(logging.getLogger().handlers):
        try:
            h.flush()
        except Exception:
            pass
    for f in list(log_dir.iterdir()):
        if not f.is_file() or f.name == RETENTION_FILE_NAME:
            continue
        try:
            sz = f.stat().st_size
            if f.name in (EVENTS_LOG_NAME, TEXT_LOG_NAME):
                if sz > 0:
                    with f.open("r+", encoding="utf-8") as fh:
                        fh.truncate(0)
                    cleared += 1
                    reclaimed += sz
            elif f.name.endswith(".gz") or f.name.endswith(".log") or ".jsonl." in f.name or ".log." in f.name:
                f.unlink(missing_ok=True)
                cleared += 1
                reclaimed += sz
        except OSError:
            continue
    return {"cleared_files": cleared, "reclaimed_bytes": reclaimed}


def _tail_text_file(path: Path, max_bytes: int = 2 * 1024 * 1024) -> str:
    if not path.is_file():
        return ""
    try:
        sz = path.stat().st_size
        with path.open("rb") as fh:
            if sz > max_bytes:
                fh.seek(sz - max_bytes)
            data = fh.read().decode("utf-8", errors="replace")
        return _safe_redact(data)
    except Exception:
        return ""


def build_diagnostic_bundle_bytes(
    log_dir: Path,
    *,
    db_path: Optional[Path] = None,
    settings: Any = None,
) -> bytes:
    """Build a redacted diagnostic ZIP bundle containing log tails, stats, and recent failed jobs."""
    buf = io.BytesIO()
    summary: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "os": platform.platform(),
        "python": sys.version,
        "cpu_count": os.cpu_count(),
        "log_stats": get_log_stats(log_dir),
        "recent_failed_jobs": [],
    }
    if settings is not None:
        summary["app_version"] = getattr(settings, "app_version", "unknown")
        try:
            du = shutil.disk_usage(settings.storage_root)
            summary["disk_free_bytes"] = du.free
            summary["disk_total_bytes"] = du.total
        except Exception:
            pass
    if db_path is not None and db_path.is_file():
        try:
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT id, job_type, status, media_asset_id, current_stage, progress_pct, error_message, updated_at
                FROM jobs WHERE status IN ('failed', 'interrupted', 'cancelled')
                ORDER BY updated_at DESC LIMIT 25
                """
            ).fetchall()
            summary["recent_failed_jobs"] = [
                {
                    "id": r["id"],
                    "job_type": r["job_type"],
                    "status": r["status"],
                    "media_asset_id": r["media_asset_id"],
                    "current_stage": r["current_stage"],
                    "progress_pct": r["progress_pct"],
                    "error_message": _safe_redact(str(r["error_message"] or ""))[:600],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
            conn.close()
        except Exception:
            pass

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("diagnostic_summary.json", json.dumps(summary, indent=2, ensure_ascii=False))
        events_tail = _tail_text_file(log_dir / EVENTS_LOG_NAME)
        if events_tail:
            zf.writestr(EVENTS_LOG_NAME, events_tail)
        text_tail = _tail_text_file(log_dir / TEXT_LOG_NAME)
        if text_tail:
            zf.writestr(TEXT_LOG_NAME, text_tail)
        ret_p = log_dir / RETENTION_FILE_NAME
        if ret_p.is_file():
            zf.writestr(RETENTION_FILE_NAME, ret_p.read_text(encoding="utf-8", errors="replace"))
    return buf.getvalue()
