"""Focused tests for ZE-25.2: Dense sakuga motion curve & targeted Farneback optical flow."""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from app.core.config import get_settings
from app.services.anime_action_analyzer import analyze_sakuga_motion


def _build_synthetic_sakuga_clip(output_path: Path, fps: int = 12, w: int = 256, h: int = 144) -> Path:
    """Build a real H.264 clip containing:
      0.0-2.0s: Calm static dialogue frame (zero motion)
      2.0-4.0s: Fast sweeping anime slash/dash animated 'on 2s' (held pairs!)
      4.0-5.0s: Static recovery shot
      5.0-7.0s: Rapid shaking clash alternating left/right with speed lines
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

    for idx in range(fps * 7):
        t = idx / float(fps)
        img = np.full((h, w, 3), (28, 32, 38), dtype=np.uint8)
        if t < 2.0 or (4.0 <= t < 5.0):
            # Calm static frame
            cv2.rectangle(img, (100, 40), (156, 115), (90, 96, 108), -1)
        elif 2.0 <= t < 4.0:
            # Animated "on 2s" fast directional dash across screen
            step = (idx // 2) % 12
            x = int(12 + step * 19)
            cv2.rectangle(img, (x, 22), (x + 48, 122), (240, 220, 190), -1)
            for ly in range(18, h, 24):
                cv2.line(img, (max(0, x - 35), ly), (min(w - 1, x + 70), ly), (180, 195, 220), 2)
        else:
            # Rapid camera shake + reversing motion
            offset = -24 if (idx % 2 == 0) else 24
            cx = (w // 2) + offset
            cv2.rectangle(img, (cx - 42, 20), (cx + 42, 124), (245, 245, 245), -1)
            for ly in range(10, h, 16):
                cv2.line(img, (0, ly), (w - 1, ly + (6 if offset > 0 else -6)), (170, 180, 195), 2)
        proc.stdin.write(img.tobytes())

    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
    proc.wait(timeout=30.0)
    assert proc.returncode == 0, f"FFmpeg synth failed: {stderr}"
    return output_path


def test_sakuga_detects_action_windows_and_refines_optical_flow(tmp_path: Path) -> None:
    clip = _build_synthetic_sakuga_clip(tmp_path / "sakuga_test.mp4")
    telemetry = analyze_sakuga_motion(
        clip,
        sample_fps=6.0,
        width=128,
        height=72,
        action_threshold=0.25,
        min_window_seconds=0.5,
        max_optical_flow_windows=4,
        run_optical_flow=True,
    )

    assert telemetry.frames_scanned >= 38
    assert len(telemetry.motion_curve) == telemetry.frames_scanned
    assert len(telemetry.action_windows) >= 1
    assert telemetry.optical_flow_windows_refined >= 1

    # Calm start (0.5-1.5s) must score strictly lower than active fight segments
    calm_scores = [p["sakuga_score"] for p in telemetry.motion_curve if 0.5 <= p["t"] <= 1.5]
    fight_scores = [p["sakuga_score"] for p in telemetry.motion_curve if 2.3 <= p["t"] <= 3.8 or 5.3 <= p["t"] <= 6.8]
    assert calm_scores and fight_scores
    assert max(fight_scores) > max(calm_scores) + 0.15

    # Optical flow refinement populates real non-zero speed
    refined = [w for w in telemetry.action_windows if w.flow_refined]
    assert any(w.optical_flow_speed > 0.05 for w in refined)

    payload = telemetry.to_dict()
    assert isinstance(payload["action_windows"], list)
    assert payload["optical_flow_windows_refined"] == telemetry.optical_flow_windows_refined
