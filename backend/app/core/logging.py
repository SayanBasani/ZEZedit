"""Structured application logging configuration with OpenCV headless log suppression."""

import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Dict

# Suppress noisy OpenCV backend/C++ messages in headless environments
os.environ.setdefault("OPENCV_LOG_LEVEL", "WARNING")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")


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


def configure_opencv_logging() -> None:
    """Configure OpenCV C++ native logging to suppress informational / backend noise.

    Preserves warnings, genuine errors, and Python application logging intact.
    """
    try:
        import cv2
        if hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_WARNING)
    except Exception:
        pass


def configure_logging(log_level: str = "INFO", log_dir: Path | None = None) -> None:
    """Configure root console, optional rotating file logging, and third-party loggers."""
    configure_opencv_logging()
    level = getattr(logging, log_level.upper(), logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root_logger.addHandler(stream_handler)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            filename=log_dir / "zezedit.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    # Suppress noisy per-probe HTTP client logs & repetitive 200 OK polling access logs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    uvicorn_access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, PollingAccessFilter) for f in uvicorn_access.filters):
        uvicorn_access.addFilter(PollingAccessFilter())
