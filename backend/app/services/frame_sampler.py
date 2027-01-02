"""Controlled, downscaled visual frame extraction and multi-frame scene contact strips for analysis."""

import concurrent.futures
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None
    np = None

from app.core.config import get_settings
from app.core.errors import ProcessingError
from app.services.scene_detector import DetectedScene

logger = logging.getLogger("zezedit.frame_sampler")


@dataclass
class SampledFrame:
    timestamp: float
    frame_path: str
    scene_index: Optional[int]
    width: int
    height: int


@dataclass
class SampledSceneStrip:
    """Chronological multi-frame sequence sampled across a single detected scene/shot."""

    scene_index: Optional[int]
    start_time: float
    end_time: float
    timestamps: List[float] = field(default_factory=list)
    frame_paths: List[str] = field(default_factory=list)
    strip_path: Optional[str] = None
    motion_score: float = 0.0
    sampled_frames: List[SampledFrame] = field(default_factory=list)


def _extract_single_frame(
    video_path: Path,
    output_dir: Path,
    timestamp: float,
    scene_index: Optional[int],
    max_dimension: int,
    ffmpeg_bin: str,
) -> Optional[SampledFrame]:
    """Extract and cache a single downscaled JPEG frame via FFmpeg."""
    ts_ms = int(round(timestamp * 1000))
    frame_filename = f"frame_{ts_ms:08d}.jpg"
    target_path = output_dir / frame_filename

    if target_path.exists() and target_path.stat().st_size > 0:
        return SampledFrame(
            timestamp=timestamp,
            frame_path=str(target_path),
            scene_index=scene_index,
            width=max_dimension,
            height=int(max_dimension * 9 / 16),
        )

    scale_filter = f"scale='if(gt(iw,ih),{max_dimension},-2)':'if(gt(iw,ih),-2,{max_dimension})'"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel", "error",
        "-ss", f"{timestamp:.3f}",
        "-i", str(video_path),
        "-frames:v", "1",
        "-vf", scale_filter,
        "-q:v", "3",
        str(target_path),
    ]

    try:
        subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=20.0)
        if target_path.exists() and target_path.stat().st_size > 0:
            return SampledFrame(
                timestamp=timestamp,
                frame_path=str(target_path),
                scene_index=scene_index,
                width=max_dimension,
                height=int(max_dimension * 9 / 16),
            )
    except subprocess.TimeoutExpired:
        logger.warning("Frame extraction timed out after 20s at %.2fs", timestamp)
    except Exception as exc:
        logger.warning("Failed to sample frame at %.2fs: %s", timestamp, exc)
    return None


def compute_frame_motion_score(frame_paths: List[str]) -> float:
    """Compute normalized inter-frame visual motion intensity (0.0-1.0) across consecutive scene frames."""
    if cv2 is None or np is None or len(frame_paths) < 2:
        return 0.0

    grays: List[Any] = []
    for raw_path in frame_paths:
        img = cv2.imread(str(raw_path), cv2.IMREAD_GRAYSCALE)
        if img is None or img.size == 0:
            continue
        small = cv2.resize(img, (96, 54), interpolation=cv2.INTER_AREA)
        grays.append(small)

    if len(grays) < 2:
        return 0.0

    deltas: List[float] = []
    for idx in range(1, len(grays)):
        diff = cv2.absdiff(grays[idx], grays[idx - 1])
        # Scale mean 8-bit pixel delta (~50 out of 255 = intense full-frame action)
        deltas.append(float(np.mean(diff)) / 48.0)

    if not deltas:
        return 0.0
    peak = max(deltas)
    mean_d = sum(deltas) / len(deltas)
    return round(min(1.0, max(0.0, peak * 0.6 + mean_d * 0.4)), 4)


def build_scene_contact_strip(
    frame_paths: List[str],
    timestamps: List[float],
    output_path: Path,
    tile_width: int = 360,
) -> Optional[Path]:
    """Assemble chronological frames side-by-side into one labeled contact-strip image for Vision LLM input."""
    if cv2 is None or np is None or not frame_paths:
        return None

    tiles: List[Any] = []
    target_h = int(round(tile_width * 9 / 16))
    banner_h = 26

    for idx, raw_path in enumerate(frame_paths[:4]):
        img = cv2.imread(str(raw_path))
        if img is None or img.size == 0:
            continue
        # Preserve source aspect ratio with letterbox padding so 9:16/1:1/2.39:1 frames never distort
        ih, iw = img.shape[:2]
        scale = min(tile_width / max(1, iw), target_h / max(1, ih))
        new_w = max(1, min(tile_width, int(round(iw * scale))))
        new_h = max(1, min(target_h, int(round(ih * scale))))
        resized = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
        canvas = np.full((target_h, tile_width, 3), (18, 20, 24), dtype=np.uint8)
        off_y = (target_h - new_h) // 2
        off_x = (tile_width - new_w) // 2
        canvas[off_y : off_y + new_h, off_x : off_x + new_w] = resized
        # Add dark header bar with frame order and timestamp
        panel = cv2.copyMakeBorder(canvas, banner_h, 0, 2, 2, cv2.BORDER_CONSTANT, value=(18, 20, 24))
        ts_val = timestamps[idx] if idx < len(timestamps) else 0.0
        label = f"F{idx + 1} {ts_val:.1f}s"
        cv2.putText(
            panel,
            label,
            (8, 18),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (235, 240, 248),
            1,
            cv2.LINE_AA,
        )
        tiles.append(panel)

    if not tiles:
        return None

    strip = tiles[0] if len(tiles) == 1 else cv2.hconcat(tiles)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if cv2.imwrite(str(output_path), strip, [int(cv2.IMWRITE_JPEG_QUALITY), 85]):
        return output_path
    return None


def sample_analysis_frames(
    video_path: Path,
    output_dir: Path,
    scenes: List[DetectedScene],
    duration_seconds: float,
    max_dimension: int = 640,
    interval_seconds: float = 10.0,
    max_frames: int = 60,
    focus_timestamps: Optional[List[float]] = None,
) -> List[SampledFrame]:
    """Sample key visual frames across video scenes, downscaled for fast inference.

    Supports coarse-to-fine sampling: scene midpoints, interior intervals, and fine context frames around focus moments.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"

    if not video_path.exists():
        raise ProcessingError(f"Video file does not exist: {video_path}")

    output_dir.mkdir(parents=True, exist_ok=True)

    # Determine target sample timestamps
    timestamps_with_scene: List[tuple[float, Optional[int]]] = []

    # 1. Coarse layer: Scene representative midpoints & extended intervals
    for scene in scenes:
        timestamps_with_scene.append((scene.representative_timestamp, scene.scene_index))
        scene_len = scene.end_time - scene.start_time
        if scene_len > interval_seconds * 1.5:
            step = interval_seconds
            t = scene.start_time + step
            while t < (scene.end_time - 1.0):
                timestamps_with_scene.append((round(t, 2), scene.scene_index))
                t += step

    # 2. Fine layer: Context frames around promising / focus timestamps
    if focus_timestamps:
        for ft in focus_timestamps:
            if 0.0 <= ft <= duration_seconds:
                sc_idx = None
                for sc in scenes:
                    if sc.start_time <= ft <= sc.end_time:
                        sc_idx = sc.scene_index
                        break
                timestamps_with_scene.append((round(ft, 2), sc_idx))
                if ft - 1.2 >= 0.0:
                    timestamps_with_scene.append((round(ft - 1.2, 2), sc_idx))
                if ft + 1.2 <= duration_seconds:
                    timestamps_with_scene.append((round(ft + 1.2, 2), sc_idx))

    # Sort and deduplicate timestamps that are closer than 1.5s
    timestamps_with_scene.sort(key=lambda x: x[0])
    deduped: List[tuple[float, Optional[int]]] = []
    last_t = -999.0
    for t, sc in timestamps_with_scene:
        if t - last_t >= 1.5 and 0.0 <= t <= duration_seconds:
            deduped.append((t, sc))
            last_t = t

    # Cap to max_frames to protect memory and runtime
    if len(deduped) > max_frames:
        stride = len(deduped) / max_frames
        deduped = [deduped[int(i * stride)] for i in range(max_frames)]

    if not deduped:
        return []

    workers = min(6, len(deduped), 8)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        results = list(
            executor.map(
                lambda item: _extract_single_frame(
                    video_path, output_dir, item[0], item[1], max_dimension, ffmpeg_bin
                ),
                deduped,
            )
        )

    sampled_results: List[SampledFrame] = [r for r in results if r is not None]
    sampled_results.sort(key=lambda f: f.timestamp)
    logger.info("Sampled %d frames from %s", len(sampled_results), video_path.name)
    return sampled_results


def _scene_strip_timestamps(scene: DetectedScene, duration_seconds: float) -> List[float]:
    """Select chronological keyframes (up to 4 for >=4.0s scenes) within one scene."""
    s0 = max(0.0, float(scene.start_time))
    s1 = min(max(duration_seconds, s0), float(scene.end_time))
    span = max(0.0, s1 - s0)
    if span >= 4.0:
        pts = [s0 + span * 0.12, s0 + span * 0.37, s0 + span * 0.63, s1 - span * 0.12]
    elif span >= 2.0:
        pts = [s0 + span * 0.15, s0 + span * 0.5, s1 - span * 0.15]
    elif span >= 0.8:
        pts = [s0 + span * 0.25, s0 + span * 0.75]
    else:
        pts = [float(scene.representative_timestamp or (s0 + span * 0.5))]
    cleaned: List[float] = []
    for t in pts:
        rt = round(min(max(0.0, t), max(0.0, duration_seconds - 0.05)), 2)
        if not cleaned or abs(rt - cleaned[-1]) >= 0.35:
            cleaned.append(rt)
    return cleaned


def sample_shot_aware_strips(
    video_path: Path,
    output_dir: Path,
    scenes: List[DetectedScene],
    duration_seconds: float,
    max_strips: int = 60,
    max_dimension: int = 512,
    focus_timestamps: Optional[List[float]] = None,
    action_weights: Optional[Dict[int, float]] = None,
) -> Tuple[List[SampledFrame], List[SampledSceneStrip]]:
    """Sample multi-frame chronological strips per scene so long videos retain motion and scene coverage."""
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"

    if not video_path.exists():
        raise ProcessingError(f"Video file does not exist: {video_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    if not scenes:
        if duration_seconds <= 0.1:
            return [], []
        scenes = [
            DetectedScene(
                scene_index=0,
                start_time=0.0,
                end_time=duration_seconds,
                representative_timestamp=round(duration_seconds * 0.5, 2),
                thumbnail_path=None,
                change_score=0.0,
            )
        ]

    # Select up to max_strips scenes: route ~75% to top action/lighting/audio peaks when action_weights present
    focus_list = focus_timestamps or []
    weights_map = action_weights or {}
    scored_indices: List[Tuple[int, float]] = []
    for idx, sc in enumerate(scenes):
        span = max(0.1, float(sc.end_time) - float(sc.start_time))
        focus_hits = sum(1 for ft in focus_list if sc.start_time <= ft <= sc.end_time)
        action_w = float(weights_map.get(int(sc.scene_index), 0.0))
        if weights_map:
            priority = (action_w * 40.0) + (focus_hits * 8.0) + float(sc.change_score or 0.0) * 6.0 + min(span, 10.0) * 0.25
        else:
            priority = span + (focus_hits * 15.0) + float(sc.change_score or 0.0) * 10.0
        scored_indices.append((idx, priority))

    if len(scenes) <= max_strips:
        selected_scene_positions = list(range(len(scenes)))
    else:
        # With anime action weights, keep 25% uniform scaffold for narrative context & route 75% to peak action
        scaffold_count = max(2, max_strips // 4) if weights_map else max(2, max_strips // 2)
        base_positions = {int(round(i * (len(scenes) - 1) / max(1, scaffold_count - 1))) for i in range(scaffold_count)}
        remaining_budget = max(0, max_strips - len(base_positions))
        by_prio = [idx for idx, _ in sorted(scored_indices, key=lambda x: x[1], reverse=True) if idx not in base_positions]
        selected_scene_positions = sorted(base_positions.union(by_prio[:remaining_budget]))

    extraction_jobs: List[Tuple[int, float, Optional[int]]] = []
    for pos in selected_scene_positions:
        sc = scenes[pos]
        for ts in _scene_strip_timestamps(sc, duration_seconds):
            extraction_jobs.append((pos, ts, sc.scene_index))

    workers = min(6, max(1, len(extraction_jobs)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        extracted = list(
            executor.map(
                lambda job: (
                    job[0],
                    _extract_single_frame(video_path, output_dir, job[1], job[2], max_dimension, ffmpeg_bin),
                ),
                extraction_jobs,
            )
        )

    frames_by_pos: Dict[int, List[SampledFrame]] = {}
    all_frames: List[SampledFrame] = []
    for pos, fr in extracted:
        if fr is not None:
            frames_by_pos.setdefault(pos, []).append(fr)
            all_frames.append(fr)

    all_frames.sort(key=lambda f: f.timestamp)
    strips: List[SampledSceneStrip] = []
    for pos in selected_scene_positions:
        sc = scenes[pos]
        sc_frames = sorted(frames_by_pos.get(pos, []), key=lambda f: f.timestamp)
        if not sc_frames:
            continue
        f_paths = [f.frame_path for f in sc_frames]
        f_times = [f.timestamp for f in sc_frames]
        motion = compute_frame_motion_score(f_paths)
        strip_out = output_dir / f"strip_scene_{sc.scene_index:04d}.jpg"
        built_strip = build_scene_contact_strip(f_paths, f_times, strip_out)
        strips.append(
            SampledSceneStrip(
                scene_index=sc.scene_index,
                start_time=float(sc.start_time),
                end_time=float(sc.end_time),
                timestamps=f_times,
                frame_paths=f_paths,
                strip_path=str(built_strip) if built_strip else f_paths[0],
                motion_score=motion,
                sampled_frames=sc_frames,
            )
        )

    logger.info(
        "Sampled %d shot-aware scene strips (%d total frames) from %s",
        len(strips),
        len(all_frames),
        video_path.name,
    )
    return all_frames, strips
