"""Structured application logging configuration with OpenCV headless log suppression."""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Suppress noisy OpenCV backend/C++ messages in headless environments
os.environ.setdefault("OPENCV_LOG_LEVEL", "WARNING")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")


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
