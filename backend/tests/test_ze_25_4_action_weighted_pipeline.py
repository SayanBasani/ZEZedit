"""Focused tests for ZE-25.4: Action-weighted frame sampling & Phase 25 fusion weights."""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from app.core.config import get_settings
from app.services.anime_action_analyzer import (
    AnimeVisualTelemetry,
    ImpactMarker,
    LightingBurstWindow,
    SakugaActionWindow,
    SakugaMotionTelemetry,
    compute_scene_action_weights,
)
from app.services.audio_extractor import AudioImpactMarker, AudioTransientTelemetry
from app.services.frame_sampler import sample_shot_aware_strips
from app.services.scene_detector import DetectedScene


def _build_color_bars_video(output_path: Path, duration_sec: float = 20.0, fps: int = 5) -> Path:
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    w, h = 160, 90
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
    total = int(duration_sec * fps)
    for i in range(total):
        c = (int((i * 11) % 255), int((i * 7) % 255), int((i * 5) % 255))
        img = np.full((h, w, 3), c, dtype=np.uint8)
        cv2.putText(img, str(i), (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        proc.stdin.write(img.tobytes())
    proc.stdin.close()
    proc.wait(timeout=30.0)
    assert proc.returncode == 0
    return output_path


def test_compute_scene_action_weights_ranks_fight_scene_above_calm() -> None:
    scenes = [
        DetectedScene(0, 0.0, 5.0, 2.5, change_score=0.10),  # calm dialogue
        DetectedScene(1, 5.0, 10.0, 7.5, change_score=0.60),  # peak anime fight
        DetectedScene(2, 10.0, 15.0, 12.5, change_score=0.12),  # calm recovery
    ]
    visual = AnimeVisualTelemetry(
        sample_fps=5.0,
        width=128,
        height=72,
        duration_seconds=15.0,
        frames_scanned=75,
        impact_markers=[
            ImpactMarker(6.2, "white_flash", 0.92, 235.0, 120.0, 0.8, 0.7),
            ImpactMarker(7.4, "impact_inversion", 0.95, 40.0, -130.0, 0.5, 0.85),
        ],
        lighting_bursts=[
            LightingBurstWindow(6.0, 8.2, 7.4, 0.90, 0.72, 0.78, "white_flash"),
        ],
    )
    sakuga = SakugaMotionTelemetry(
        sample_fps=6.0,
        width=128,
        height=72,
        frames_scanned=90,
        duration_seconds=15.0,
        action_windows=[
            SakugaActionWindow(5.5, 9.2, 7.3, 0.88, 0.85, 0.74, 0.82, 0.65, 0.40, True),
        ],
        optical_flow_windows_refined=1,
    )
    audio = AudioTransientTelemetry(
        window_ms=50.0,
        sample_rate=16000,
        duration_seconds=15.0,
        impact_markers=[
            AudioImpactMarker(6.2, "combined_drop", 0.94, 0.92, -3.5, 0.55),
            AudioImpactMarker(7.4, "clash_transient", 0.86, 0.88, -9.0, 0.72),
            AudioImpactMarker(8.1, "sub_bass_hit", 0.82, 0.60, -2.1, 0.18),
        ],
    )

    weights = compute_scene_action_weights(scenes, visual, sakuga, audio)
    assert set(weights.keys()) == {0, 1, 2}
    assert weights[1] > 0.70
    assert weights[1] > weights[0] + 0.55
    assert weights[1] > weights[2] + 0.55


def test_action_weighted_sampling_prioritizes_high_action_scenes_within_cap(tmp_path: Path) -> None:
    clip = _build_color_bars_video(tmp_path / "weighted_sample.mp4", duration_sec=20.0, fps=5)
    # 20 one-second scenes; mark scenes 12..17 as peak fight choreography
    scenes = [
        DetectedScene(i, float(i), float(i + 1), float(i) + 0.5, change_score=0.1)
        for i in range(20)
    ]
    weights = {i: (0.95 if 12 <= i <= 17 else 0.05) for i in range(20)}

    frames, strips = sample_shot_aware_strips(
        clip,
        tmp_path / "frames",
        scenes,
        duration_seconds=20.0,
        max_strips=8,
        max_dimension=160,
        action_weights=weights,
    )

    assert len(strips) == 8
    assert len(frames) >= 8
    picked_scenes = {s.scene_index for s in strips}
    # At least 5 of the 6 peak fight scenes (12..17) must be selected inside the 8-strip budget!
    peak_hits = len(picked_scenes.intersection(range(12, 18)))
    assert peak_hits >= 5, f"Expected >=5 peak fight scenes in {sorted(picked_scenes)}"


def test_analysis_pipeline_imports_cleanly_with_phase25_hooks() -> None:
    import app.services.analysis_pipeline as ap

    assert hasattr(ap, "analyze_anime_visual_events")
    assert hasattr(ap, "analyze_sakuga_motion")
    assert hasattr(ap, "analyze_audio_transients")
    assert hasattr(ap, "compute_scene_action_weights")
