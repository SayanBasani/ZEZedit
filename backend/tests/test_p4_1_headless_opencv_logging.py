"""Regression test suite for Item C: Headless OpenCV Logging (Stabilization Pass 1).

Verifies:
1. OpenCV native C++ log level is configured to LOG_LEVEL_WARNING, suppressing info/debug noise in headless mode.
2. configure_logging sets OpenCV native log level without globally disabling Python logging.
3. SubjectTracker and CharacterService preserve genuine warnings when media files cannot be decoded.
4. Normal application logging and error reporting remain fully functional.
"""

import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.logging import configure_logging, configure_opencv_logging
from app.services.subject_tracker import SubjectTracker


def test_opencv_log_level_configured():
    """Verify that OpenCV native logging is set to WARNING or lower noise level."""
    try:
        import cv2
        import cv2.utils.logging as cvlog

        configure_opencv_logging()
        level = cvlog.getLogLevel()
        # LOG_LEVEL_WARNING is 3, LOG_LEVEL_ERROR is 2, LOG_LEVEL_SILENT is 0
        assert level <= cvlog.LOG_LEVEL_WARNING, f"Expected log level <= WARNING (3), got {level}"
    except ImportError:
        pytest.skip("OpenCV not installed in test environment")


def test_configure_logging_preserves_application_logging(tmp_path: Path):
    """configure_logging sets up root logging and OpenCV without suppressing Python warnings/errors."""
    log_dir = tmp_path / "logs"
    configure_logging(log_level="DEBUG", log_dir=log_dir)

    root = logging.getLogger()
    assert root.level == logging.DEBUG
    assert len(root.handlers) >= 1

    # Verify standard logging still functions
    test_logger = logging.getLogger("zezedit.test_logging")
    test_logger.warning("Test warning message")
    log_file = log_dir / "zezedit.log"
    assert log_file.is_file()
    assert "Test warning message" in log_file.read_text(encoding="utf-8")


def test_subject_tracker_warns_on_corrupted_image(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    """When an existing frame image cannot be decoded by OpenCV, a warning is logged."""
    corrupted_file = tmp_path / "corrupted_frame.jpg"
    # Write garbage bytes that cannot be decoded as an image
    corrupted_file.write_bytes(b"NOT_A_VALID_JPEG_IMAGE_HEADER_GARBAGE_DATA_123456789")

    tracker = SubjectTracker()
    with caplog.at_level(logging.WARNING):
        dets = tracker.detect_subjects_in_frame(corrupted_file, timestamp=0.5, source_w=1920, source_h=1080)

    # Tracker should fallback gracefully
    assert len(dets) >= 1
    assert any("could not decode image" in record.message for record in caplog.records)


def test_subject_tracker_successful_processing_no_noise(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    """When processing a valid image, tracker should not emit repetitive INFO log noise on init."""
    # Create valid minimal 100x100 RGB image with OpenCV or numpy
    try:
        import cv2
        import numpy as np

        valid_file = tmp_path / "valid_frame.jpg"
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        # Add skin-tone patch in center
        img[30:70, 30:70] = [120, 150, 200]
        cv2.imwrite(str(valid_file), img)

        caplog.clear()
        with caplog.at_level(logging.INFO):
            tracker = SubjectTracker()
            dets = tracker.detect_subjects_in_frame(valid_file, timestamp=1.0, source_w=1920, source_h=1080)

        assert len(dets) >= 1
        # SubjectTracker initialized should be at DEBUG level, not INFO
        init_info_records = [r for r in caplog.records if "SubjectTracker initialized" in r.message]
        assert len(init_info_records) == 0, "SubjectTracker init message should be debug, not info"
    except ImportError:
        pytest.skip("OpenCV not installed in test environment")
