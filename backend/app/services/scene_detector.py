"""Scene cut and boundary detection using FFmpeg scene filter and thumbnail generation."""

import concurrent.futures
import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from app.core.config import get_settings
from app.core.errors import ProcessingError
from app.services.anime_action_analyzer import filter_flash_false_cuts

logger = logging.getLogger("zezedit.scene_detector")


@dataclass
class DetectedScene:
    scene_index: int
    start_time: float
    end_time: float
    representative_timestamp: float
    change_score: float = 0.0
    thumbnail_path: Optional[str] = None


_PTS_TIME_REGEX = re.compile(r"pts_time:\s*([0-9.]+)")


def detect_scenes_ffmpeg(
    video_path: Path,
    duration_seconds: float,
    threshold: float = 0.35,
    min_scene_duration: float = 1.0,
    max_duration_seconds: Optional[float] = None,
    thumbnails_dir: Optional[Path] = None,
    flash_timestamps: Optional[List[float]] = None,
    flash_tolerance_sec: float = 0.28,
) -> List[DetectedScene]:
    """Detect visual scene cuts using FFmpeg's scene change detection filter.
    
    threshold: sensitivity between 0.0 and 1.0 (default 0.35).
    min_scene_duration: minimum seconds between cuts to avoid micro-fragmentation.
    thumbnails_dir: optional directory to save representative JPEG thumbnails for each scene.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"

    if not video_path.exists():
        raise ProcessingError(f"Video file does not exist: {video_path}")

    effective_duration = duration_seconds
    if max_duration_seconds is not None and 0 < max_duration_seconds < duration_seconds:
        effective_duration = max_duration_seconds

    # FFmpeg select filter with scene score threshold and showinfo
    filter_expr = f"select='gt(scene,{threshold})',showinfo"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-nostats",
        "-i", str(video_path),
    ]

    if max_duration_seconds is not None and max_duration_seconds > 0:
        cmd.extend(["-t", str(max_duration_seconds)])

    cmd.extend([
        "-vf", filter_expr,
        "-f", "null",
        "-",
    ])

    logger.info("Detecting scenes with threshold %.2f on %s", threshold, video_path.name)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except Exception as exc:
        logger.error("FFmpeg scene detection execution failed: %s", exc)
        raise ProcessingError(f"Scene detection failed: {exc}") from exc

    # Parse stderr for showinfo pts_time
    cut_timestamps: List[float] = []
    for line in proc.stderr.splitlines():
        if "Parsed_showinfo" in line:
            match = _PTS_TIME_REGEX.search(line)
            if match:
                try:
                    ts = float(match.group(1))
                    cut_timestamps.append(ts)
                except ValueError:
                    continue

    # Ignore transient anime flash/impact frames so they stay hit-markers rather than shattering scenes
    if flash_timestamps:
        before_cnt = len(cut_timestamps)
        cut_timestamps = filter_flash_false_cuts(
            cut_timestamps,
            flash_timestamps,
            tolerance_sec=flash_tolerance_sec,
        )
        dropped = before_cnt - len(cut_timestamps)
        if dropped > 0:
            logger.info("Filtered %d flash false-cut(s) using anime impact markers on %s", dropped, video_path.name)

    # Filter out cuts too close to each other
    filtered_cuts: List[float] = []
    last_cut = 0.0
    for ts in cut_timestamps:
        if ts > last_cut + min_scene_duration and ts < (effective_duration - 0.5):
            filtered_cuts.append(round(ts, 3))
            last_cut = ts

    # Build scene segments from boundaries: [0.0, cut1, cut2, ..., effective_duration]
    boundaries = [0.0] + filtered_cuts
    if not boundaries or boundaries[-1] < effective_duration:
        boundaries.append(round(effective_duration, 3))

    scenes: List[DetectedScene] = []
    for idx in range(len(boundaries) - 1):
        start = boundaries[idx]
        end = boundaries[idx + 1]
        if end <= start:
            continue
        midpoint = round((start + end) / 2.0, 3)
        scenes.append(
            DetectedScene(
                scene_index=idx,
                start_time=start,
                end_time=end,
                representative_timestamp=midpoint,
                change_score=threshold,
            )
        )

    # Fallback if no scenes detected: one single full-length scene
    if not scenes:
        scenes.append(
            DetectedScene(
                scene_index=0,
                start_time=0.0,
                end_time=round(effective_duration, 3),
                representative_timestamp=round(effective_duration / 2.0, 3),
                change_score=0.0,
            )
        )

    logger.info("Detected %d scene(s) across %.2fs video", len(scenes), effective_duration)

    # Compute genuine per-scene motion energy instead of leaving flat cut thresholds
    score_scene_motion(video_path, scenes)

    # Generate scene thumbnails if directory specified
    if thumbnails_dir is not None:
        generate_scene_thumbnails(video_path, scenes, thumbnails_dir)

    return scenes


def score_scene_motion(video_path: Path, scenes: List[DetectedScene]) -> None:
    """Populate per-scene change_score [0.0, 1.0] from intra-scene pixel motion and cut cadence."""
    if not scenes or not video_path.exists():
        return
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
    except Exception:
        return

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        return

    try:
        for sc in scenes:
            dur = max(0.0, sc.end_time - sc.start_time)
            if dur < 0.08:
                continue
            pad = min(0.15, dur * 0.15)
            t1 = sc.start_time + pad
            t2 = (sc.start_time + sc.end_time) * 0.5
            t3 = max(t1, sc.end_time - pad)
            sample_times = [t1, t2, t3] if dur >= 0.4 else [t1, t3]

            frames_gray = []
            for ts in sample_times:
                cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                frames_gray.append(gray)

            if len(frames_gray) >= 2:
                diffs = [
                    float(np.mean(cv2.absdiff(frames_gray[i], frames_gray[i + 1]))) / 255.0
                    for i in range(len(frames_gray) - 1)
                ]
                mean_diff = sum(diffs) / len(diffs)
                motion_norm = min(0.88, mean_diff * 4.5)
                cadence_bonus = 0.12 if dur <= 2.2 else (0.06 if dur <= 3.5 else 0.0)
                sc.change_score = round(min(1.0, max(0.02, motion_norm + cadence_bonus)), 4)
            elif dur <= 2.2:
                sc.change_score = round(min(1.0, float(sc.change_score or 0.35) + 0.10), 4)
    except Exception as exc:
        logger.debug("Scene motion scoring fallback (%s): %s", video_path.name, exc)
    finally:
        cap.release()


def generate_scene_thumbnails(
    video_path: Path,
    scenes: List[DetectedScene],
    thumbnails_dir: Path,
    max_dimension: int = 480,
    max_workers: int = 6,
) -> None:
    """Extract fast JPEG thumbnails for detected scenes at their representative timestamps using concurrent workers."""
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    thumbnails_dir.mkdir(parents=True, exist_ok=True)

    scale_filter = f"scale='min({max_dimension},iw)':-2"

    def _extract_one(sc: DetectedScene) -> None:
        thumb_path = thumbnails_dir / f"scene_{sc.scene_index:03d}.jpg"
        ts = sc.representative_timestamp
        cmd = [
            ffmpeg_bin,
            "-y",
            "-loglevel", "error",
            "-ss", f"{ts:.3f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", scale_filter,
            "-q:v", "4",
            str(thumb_path),
        ]
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=15.0)
            if thumb_path.exists() and thumb_path.stat().st_size > 0:
                sc.thumbnail_path = str(thumb_path)
        except Exception as exc:
            logger.warning("Failed to generate thumbnail for scene %d at %.2fs: %s", sc.scene_index, ts, exc)

    if not scenes:
        return

    workers = min(max_workers, len(scenes), 8)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        list(executor.map(_extract_one, scenes))
