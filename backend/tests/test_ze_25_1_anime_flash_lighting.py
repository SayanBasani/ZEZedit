"""Focused tests for ZE-25.1: Anime impact-frame, flash, lighting-burst analyzer & false-cut filter."""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from app.core.config import get_settings
from app.services.anime_action_analyzer import (
    analyze_anime_visual_events,
    filter_flash_false_cuts,
)
from app.services.scene_detector import detect_scenes_ffmpeg


def _build_synthetic_anime_action_clip(output_path: Path, fps: int = 10, w: int = 320, h: int = 180) -> Path:
    """Create a real H.264 MP4 containing structured anime-style events:
      0.0-1.0s: Calm dark slate shot with geometric character silhouette
      1.0-1.2s: Bright white impact flash (2 frames)
      1.2-2.0s: Same calm dark slate shot (flash must NOT split scene!)
      2.0-2.2s: Inverted high-contrast frame (true anime impact frame!)
      2.2-3.0s: Dark slate shot again
      3.0-4.0s: Real scene cut -> bright saturated glowing energy beam burst
      4.0-4.4s: Sudden black impact drop
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{w}x{h}",
        "-r", str(fps),
        "-i", "-",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", "ultrafast",
        str(output_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    def _base_dark() -> np.ndarray:
        img = np.full((h, w, 3), (38, 42, 48), dtype=np.uint8)
        cv2.rectangle(img, (110, 45), (210, 155), (90, 96, 110), -1)
        cv2.circle(img, (160, 62), 20, (120, 128, 145), -1)
        return img

    def _white_flash() -> np.ndarray:
        return np.full((h, w, 3), (248, 248, 250), dtype=np.uint8)

    def _inverted() -> np.ndarray:
        return 255 - _base_dark()

    def _energy_beam() -> np.ndarray:
        img = np.full((h, w, 3), (15, 22, 40), dtype=np.uint8)
        cv2.rectangle(img, (0, 52), (w, 128), (255, 220, 20), -1)
        cv2.rectangle(img, (0, 74), (w, 106), (255, 255, 255), -1)
        for y in range(10, h, 18):
            cv2.line(img, (0, y), (w, y + 6), (255, 160, 40), 2)
        return img

    def _black_drop() -> np.ndarray:
        return np.full((h, w, 3), (4, 4, 6), dtype=np.uint8)

    total_frames = 44
    for idx in range(total_frames):
        if 10 <= idx <= 11:
            frame = _white_flash()
        elif 20 <= idx <= 21:
            frame = _inverted()
        elif 30 <= idx <= 39:
            frame = _energy_beam()
        elif 40 <= idx <= 43:
            frame = _black_drop()
        else:
            frame = _base_dark()
        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
    proc.wait(timeout=30.0)
    assert proc.returncode == 0, f"FFmpeg synth failed: {stderr}"
    return output_path


def test_detects_flash_inversion_lighting_burst_and_black_drop(tmp_path: Path) -> None:
    clip = _build_synthetic_anime_action_clip(tmp_path / "anime_events.mp4")
    telemetry = analyze_anime_visual_events(clip, sample_fps=10.0, width=128, height=72)

    assert telemetry.frames_scanned >= 40
    assert len(telemetry.visual_energy_curve) == telemetry.frames_scanned

    kinds = {m.kind for m in telemetry.impact_markers}
    assert "white_flash" in kinds, f"Expected white_flash in {kinds}"
    assert "impact_inversion" in kinds, f"Expected impact_inversion in {kinds}"
    assert "black_drop" in kinds, f"Expected black_drop in {kinds}"
    assert len(telemetry.lighting_bursts) >= 1
    assert len(telemetry.flash_timestamps) >= 2

    # Ensure JSON-safe dictionary serialization
    payload = telemetry.to_dict()
    assert payload["sample_fps"] == 10.0
    assert isinstance(payload["impact_markers"], list)
    assert isinstance(payload["lighting_bursts"], list)


def test_filter_flash_false_cuts_keeps_real_scene_cut() -> None:
    raw_cuts = [1.0, 2.0, 3.05, 4.02]
    flashes = [1.05, 2.02, 4.00]
    filtered = filter_flash_false_cuts(raw_cuts, flashes, tolerance_sec=0.25)
    assert filtered == [3.05]


def test_scene_detector_filters_flash_timestamps_cleanly(tmp_path: Path) -> None:
    clip = _build_synthetic_anime_action_clip(tmp_path / "anime_scene_filter.mp4")
    telemetry = analyze_anime_visual_events(clip, sample_fps=10.0, width=128, height=72)

    scenes_raw = detect_scenes_ffmpeg(
        clip,
        duration_seconds=4.4,
        threshold=0.35,
        min_scene_duration=0.6,
    )
    scenes_filtered = detect_scenes_ffmpeg(
        clip,
        duration_seconds=4.4,
        threshold=0.35,
        min_scene_duration=0.6,
        flash_timestamps=telemetry.flash_timestamps,
        flash_tolerance_sec=0.28,
    )
    # Filtering out the flash/inversion/black-drop markers yields fewer shattered scenes
    assert len(scenes_filtered) <= len(scenes_raw)
    assert len(scenes_filtered) >= 1
