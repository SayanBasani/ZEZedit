"""Scene cut and boundary detection using FFmpeg scene filter and thumbnail generation."""

import concurrent.futures
import logging
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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
    boundary_type: str = "hard_cut"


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
    fade_cut_timestamps: Optional[List[float]] = None,
    dissolve_timestamps: Optional[List[float]] = None,
    max_scene_duration: Optional[float] = 18.0,
) -> List[DetectedScene]:
    """Detect visual scene cuts using FFmpeg scene filter + sustained fade-to-black & dissolve merges.

    threshold: sensitivity between 0.0 and 1.0 (default 0.35).
    min_scene_duration: minimum seconds between cuts to avoid micro-fragmentation.
    fade_cut_timestamps: sustained dark fade-to/from-black boundaries (never suppressed as flash).
    dissolve_timestamps: gradual cross-dissolve boundary midpoints.
    max_scene_duration: soft-split continuous takes longer than this into balanced sub-scenes.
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

    # Merge sustained fade-to-black & dissolve boundaries AFTER flash suppression so real fades survive
    tagged_cuts: List[Tuple[float, str]] = [(float(ts), "hard_cut") for ts in cut_timestamps]
    merge_tol = max(0.35, min_scene_duration * 0.6)
    for extra_ts_list, b_kind in (
        (fade_cut_timestamps or [], "fade_to_black"),
        (dissolve_timestamps or [], "dissolve"),
    ):
        for raw_ts in extra_ts_list:
            et = float(raw_ts)
            if not (0.0 < et < effective_duration - 0.5):
                continue
            matched_idx = None
            for i, (existing_ts, _) in enumerate(tagged_cuts):
                if abs(existing_ts - et) <= merge_tol:
                    matched_idx = i
                    break
            if matched_idx is not None:
                if b_kind == "fade_to_black":
                    tagged_cuts[matched_idx] = (tagged_cuts[matched_idx][0], b_kind)
            else:
                tagged_cuts.append((et, b_kind))
    tagged_cuts.sort(key=lambda item: item[0])

    # Filter out cuts too close to each other
    filtered_cuts: List[Tuple[float, str]] = []
    last_cut = 0.0
    for ts, b_kind in tagged_cuts:
        if ts > last_cut + min_scene_duration and ts < (effective_duration - 0.5):
            filtered_cuts.append((round(ts, 3), b_kind))
            last_cut = ts

    # Build raw boundaries and apply max_scene_duration soft splitting for long continuous takes
    raw_boundaries: List[Tuple[float, str]] = [(0.0, "hard_cut")] + filtered_cuts
    if raw_boundaries[-1][0] < effective_duration:
        raw_boundaries.append((round(effective_duration, 3), "end"))

    scenes: List[DetectedScene] = []
    sc_idx = 0
    for idx in range(len(raw_boundaries) - 1):
        start, b_kind = raw_boundaries[idx]
        end = raw_boundaries[idx + 1][0]
        if end <= start:
            continue
        seg_dur = end - start
        if (
            max_scene_duration is not None
            and max_scene_duration > 1.0
            and seg_dur > max_scene_duration
        ):
            chunks = max(2, int(math.ceil(seg_dur / max_scene_duration)))
            chunk_dur = seg_dur / float(chunks)
            for c_i in range(chunks):
                cs = round(start + c_i * chunk_dur, 3)
                ce = round(end if c_i == chunks - 1 else (start + (c_i + 1) * chunk_dur), 3)
                if ce <= cs:
                    continue
                scenes.append(
                    DetectedScene(
                        scene_index=sc_idx,
                        start_time=cs,
                        end_time=ce,
                        representative_timestamp=round((cs + ce) / 2.0, 3),
                        change_score=threshold,
                        boundary_type=b_kind if c_i == 0 else "max_duration_split",
                    )
                )
                sc_idx += 1
        else:
            midpoint = round((start + end) / 2.0, 3)
            scenes.append(
                DetectedScene(
                    scene_index=sc_idx,
                    start_time=start,
                    end_time=end,
                    representative_timestamp=midpoint,
                    change_score=threshold,
                    boundary_type=b_kind,
                )
            )
            sc_idx += 1

    # Fallback if no scenes detected: one single full-length scene
    if not scenes:
        scenes.append(
            DetectedScene(
                scene_index=0,
                start_time=0.0,
                end_time=round(effective_duration, 3),
                representative_timestamp=round(effective_duration / 2.0, 3),
                change_score=0.0,
                boundary_type="hard_cut",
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
    """Populate per-scene change_score [0.0, 1.0] via sequential FFmpeg pipe (no GOP seeking), with OpenCV fallback."""
    if not scenes or not video_path.exists():
        return
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
    except Exception:
        return

    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    max_end = max(float(sc.end_time) for sc in scenes)
    sample_fps = 1.0 if max_end > 1200.0 else (4.0 if max_end <= 15.0 else 2.0)
    w, h = 160, 90
    frame_bytes = w * h

    # Fast O(N) sequential decode instead of 3x random VideoCapture seeks per scene
    diffs_by_scene: Dict[int, List[float]] = {sc.scene_index: [] for sc in scenes}
    ordered_scenes = sorted(scenes, key=lambda s: s.start_time)
    sc_ptr = 0
    prev_gray = None
    decoded_frames = 0
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-i", str(video_path),
        "-t", f"{max_end + 0.5:.3f}",
        "-vf", f"fps={sample_fps:.2f},scale={w}:{h}:flags=area",
        "-f", "rawvideo",
        "-pix_fmt", "gray",
        "-",
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=frame_bytes * 4)
        try:
            assert proc.stdout is not None
            while True:
                raw = proc.stdout.read(frame_bytes)
                if len(raw) < frame_bytes:
                    break
                ts = decoded_frames / sample_fps
                decoded_frames += 1
                gray = np.frombuffer(raw, dtype=np.uint8).reshape((h, w))
                while sc_ptr < len(ordered_scenes) and ts > ordered_scenes[sc_ptr].end_time:
                    sc_ptr += 1
                    prev_gray = None
                if sc_ptr < len(ordered_scenes):
                    cur_sc = ordered_scenes[sc_ptr]
                    if cur_sc.start_time <= ts <= cur_sc.end_time:
                        if prev_gray is not None:
                            diffs_by_scene[cur_sc.scene_index].append(
                                float(np.mean(cv2.absdiff(gray, prev_gray))) / 255.0
                            )
                        prev_gray = gray
                    else:
                        prev_gray = None
        finally:
            if proc.stdout is not None:
                proc.stdout.close()
            try:
                proc.wait(timeout=15.0)
            except Exception:
                proc.kill()
    except Exception as exc:
        logger.debug("Sequential FFmpeg motion pipe fallback (%s): %s", video_path.name, exc)
        decoded_frames = 0

    if decoded_frames >= 2:
        unscored: List[DetectedScene] = []
        for sc in scenes:
            dur = max(0.0, sc.end_time - sc.start_time)
            diffs = diffs_by_scene.get(sc.scene_index, [])
            if diffs:
                mean_diff = sum(diffs) / len(diffs)
                motion_norm = min(0.88, mean_diff * 4.5)
                cadence_bonus = 0.12 if dur <= 2.2 else (0.06 if dur <= 3.5 else 0.0)
                sc.change_score = round(min(1.0, max(0.02, motion_norm + cadence_bonus)), 4)
            else:
                unscored.append(sc)
        if not unscored:
            return
        scenes_to_seek = unscored
    else:
        scenes_to_seek = scenes

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        return

    try:
        for sc in scenes_to_seek:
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
    batch_size: int = 32,
) -> None:
    """Extract fast JPEG thumbnails using bounded batched FFmpeg select passes with per-scene fallback."""
    if not scenes:
        return
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    thumbnails_dir.mkdir(parents=True, exist_ok=True)
    scale_filter = f"scale='min({max_dimension},iw)':-2"

    # Batched single-pass select per chunk avoids spawning hundreds of ffmpeg processes on long episodes
    if len(scenes) >= 6:
        ordered = sorted(scenes, key=lambda s: float(s.representative_timestamp))
        for start_i in range(0, len(ordered), max(4, int(batch_size))):
            chunk = ordered[start_i : start_i + max(4, int(batch_size))]
            targets = [round(max(0.0, float(sc.representative_timestamp)), 3) for sc in chunk]
            # Strictly increasing timestamps are required for 1:1 select output alignment
            if any(targets[k] <= targets[k - 1] for k in range(1, len(targets))):
                continue
            seek_base = max(0.0, targets[0] - 0.5)
            end_cap = targets[-1] + 1.0
            terms = [
                f"lt(if(isnan(prev_t)\\,-1\\,prev_t)\\,{ts:.3f})*gte(t\\,{ts:.3f})"
                for ts in targets
            ]
            select_expr = "+".join(terms)
            batch_dir = thumbnails_dir / f".batch_{start_i}"
            batch_dir.mkdir(parents=True, exist_ok=True)
            out_pattern = str(batch_dir / "t_%03d.jpg")
            cmd = [
                ffmpeg_bin,
                "-y",
                "-loglevel", "error",
                "-copyts",
                "-ss", f"{seek_base:.3f}",
                "-to", f"{end_cap:.3f}",
                "-i", str(video_path),
                "-vf", f"select='{select_expr}',{scale_filter}",
                "-fps_mode", "vfr",
                "-q:v", "4",
                out_pattern,
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=45.0)
                produced = sorted(batch_dir.glob("t_*.jpg"))
                if proc.returncode == 0 and len(produced) == len(chunk):
                    for sc, tmp_img in zip(chunk, produced):
                        dest = thumbnails_dir / f"scene_{sc.scene_index:03d}.jpg"
                        if tmp_img.stat().st_size > 0:
                            tmp_img.replace(dest)
                            sc.thumbnail_path = str(dest)
            except Exception as exc:
                logger.debug("Batched thumbnail extraction fallback for chunk %d: %s", start_i, exc)
            finally:
                for leftover in batch_dir.glob("t_*.jpg"):
                    try:
                        leftover.unlink()
                    except Exception:
                        pass
                try:
                    batch_dir.rmdir()
                except Exception:
                    pass

    missing = [sc for sc in scenes if not sc.thumbnail_path or not Path(sc.thumbnail_path).exists()]
    if not missing:
        return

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

    workers = min(max_workers, len(missing), 8)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        list(executor.map(_extract_one, missing))
