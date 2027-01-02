"""Practical, CPU-first multi-subject detection and temporal tracking for portrait reframing."""

import logging
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.models.reframing import DetectedSubject, SubjectTrack
from app.services.neural_person_detector import detect_faces_neural

logger = logging.getLogger("zezedit.reframing.tracker")

# Optional OpenCV import with graceful degradation
try:
    import cv2
    import numpy as np
    _OPENCV_AVAILABLE = True
    if hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_WARNING)
except ImportError:
    cv2 = None
    np = None
    _OPENCV_AVAILABLE = False


def _compute_iou(boxA: Tuple[float, float, float, float], boxB: Tuple[float, float, float, float]) -> float:
    """Compute Intersection over Union (IoU) of two boxes [x, y, w, h]."""
    xA = max(boxA[0], boxB[0])
    yA = max(boxA[1], boxB[1])
    xB = min(boxA[0] + boxA[2], boxB[0] + boxB[2])
    yB = min(boxA[1] + boxA[3], boxB[1] + boxB[3])

    interW = max(0.0, xB - xA)
    interH = max(0.0, yB - yA)
    interArea = interW * interH

    areaA = boxA[2] * boxA[3]
    areaB = boxB[2] * boxB[3]
    unionArea = areaA + areaB - interArea

    return interArea / unionArea if unionArea > 0 else 0.0


class _BoxKalmanFilter:
    """8-state constant-velocity Kalman filter [cx, cy, aspect, height, vx, vy, va, vh] for ByteTrack."""

    def __init__(self, bbox: Tuple[float, float, float, float]) -> None:
        x, y, w, h = bbox
        cx = x + w * 0.5
        cy = y + h * 0.5
        hh = max(2.0, float(h))
        aa = max(0.1, float(w) / hh)
        self.x = np.array([cx, cy, aa, hh, 0.0, 0.0, 0.0, 0.0], dtype=np.float64)
        self.P = np.diag([10.0, 10.0, 0.05, 10.0, 50.0, 50.0, 0.2, 50.0])
        self.F = np.eye(8, dtype=np.float64)
        for i in range(4):
            self.F[i, i + 4] = 1.0
        self.H = np.zeros((4, 8), dtype=np.float64)
        for i in range(4):
            self.H[i, i] = 1.0
        self.Q = np.diag([1.0, 1.0, 0.01, 1.0, 4.0, 4.0, 0.04, 4.0])
        self.R = np.diag([4.0, 4.0, 0.04, 4.0])

    def predict(self, dt_scale: float = 1.0, shift_xy: Tuple[float, float] = (0.0, 0.0)) -> Tuple[float, float, float, float]:
        dt = max(0.1, min(3.0, float(dt_scale)))
        F = np.eye(8, dtype=np.float64)
        for i in range(4):
            F[i, i + 4] = dt
        self.x = F @ self.x
        # Compensate global camera pan/tilt shift before association
        self.x[0] += float(shift_xy[0])
        self.x[1] += float(shift_xy[1])
        self.x[2] = max(0.15, min(6.0, float(self.x[2])))
        self.x[3] = max(4.0, float(self.x[3]))
        self.P = F @ self.P @ F.T + (self.Q * dt)
        return self.predicted_box()

    def update(self, bbox: Tuple[float, float, float, float]) -> None:
        bx, by, bw, bh = bbox
        hh = max(2.0, float(bh))
        aa = max(0.15, min(6.0, float(bw) / hh))
        z = np.array([bx + bw * 0.5, by + bh * 0.5, aa, hh], dtype=np.float64)
        y = z - (self.H @ self.x)
        S = self.H @ self.P @ self.H.T + self.R
        K = self.P @ self.H.T @ np.linalg.inv(S)
        self.x = self.x + (K @ y)
        self.x[2] = max(0.15, min(6.0, float(self.x[2])))
        self.x[3] = max(4.0, float(self.x[3]))
        eye = np.eye(8, dtype=np.float64)
        self.P = (eye - K @ self.H) @ self.P

    def predicted_box(self) -> Tuple[float, float, float, float]:
        cx, cy, aa, hh = float(self.x[0]), float(self.x[1]), float(self.x[2]), float(self.x[3])
        ww = max(2.0, aa * hh)
        return (cx - ww * 0.5, cy - hh * 0.5, ww, max(2.0, hh))


def _hungarian_assignment(cost_matrix: "np.ndarray") -> List[Tuple[int, int]]:
    """Pure-NumPy Jonker/Kuhn-Munkres Hungarian optimal linear assignment (no scipy dependency)."""
    rows, cols = cost_matrix.shape
    if rows == 0 or cols == 0:
        return []
    n = max(rows, cols)
    pad_val = float(np.max(cost_matrix)) + 1.0 if cost_matrix.size else 1.0
    C = np.full((n + 1, n + 1), pad_val, dtype=np.float64)
    C[1 : rows + 1, 1 : cols + 1] = cost_matrix.astype(np.float64)

    u = np.zeros(n + 1, dtype=np.float64)
    v = np.zeros(n + 1, dtype=np.float64)
    p = np.zeros(n + 1, dtype=np.int64)
    way = np.zeros(n + 1, dtype=np.int64)

    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = np.full(n + 1, np.inf, dtype=np.float64)
        used = np.zeros(n + 1, dtype=bool)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = np.inf
            j1 = 0
            for j in range(1, n + 1):
                if not used[j]:
                    cur = C[i0, j] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    pairs: List[Tuple[int, int]] = []
    for j in range(1, cols + 1):
        i = int(p[j])
        if 1 <= i <= rows:
            pairs.append((i - 1, j - 1))
    return pairs


def _estimate_global_camera_shift(prev_img: Any, cur_img: Any) -> Tuple[float, float, Optional[Any]]:
    """Estimate affine global camera pan/tilt (tx, ty) and optional warped previous gray image."""
    if not _OPENCV_AVAILABLE or prev_img is None or cur_img is None:
        return 0.0, 0.0, None
    try:
        g0 = cv2.cvtColor(prev_img, cv2.COLOR_BGR2GRAY) if prev_img.ndim == 3 else prev_img
        g1 = cv2.cvtColor(cur_img, cv2.COLOR_BGR2GRAY) if cur_img.ndim == 3 else cur_img
        if g0.shape[:2] != g1.shape[:2]:
            return 0.0, 0.0, None
        pts0 = cv2.goodFeaturesToTrack(g0, maxCorners=48, qualityLevel=0.02, minDistance=8, blockSize=5)
        if pts0 is None or len(pts0) < 6:
            return 0.0, 0.0, g0
        pts1, st, _ = cv2.calcOpticalFlowPyrLK(g0, g1, pts0, None, winSize=(15, 15), maxLevel=2)
        if pts1 is None or st is None:
            return 0.0, 0.0, g0
        ok = st.ravel() == 1
        if int(np.sum(ok)) < 6:
            return 0.0, 0.0, g0
        mat, inliers = cv2.estimateAffinePartial2D(pts0[ok], pts1[ok], method=cv2.RANSAC, ransacReprojThreshold=2.5)
        if mat is None or inliers is None or float(np.mean(inliers)) < 0.60:
            return 0.0, 0.0, g0
        tx = float(mat[0, 2])
        ty = float(mat[1, 2])
        h, w = g0.shape[:2]
        warped = cv2.warpAffine(g0, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return tx, ty, warped
    except Exception:
        return 0.0, 0.0, None


class SubjectTracker:
    """CPU-friendly multi-subject detector and temporal tracker supporting faces,

    persons, vehicles, animals, and foreground objects using pure OpenCV algorithms.
    """

    def __init__(
        self,
        ffmpeg_path: str = "ffmpeg",
        sample_fps: float = 2.0,
        gap_tolerance_seconds: float = 1.2,
    ) -> None:
        self.ffmpeg_path = shutil.which(ffmpeg_path) or "ffmpeg"
        self.sample_fps = max(1.0, min(10.0, sample_fps))
        self.gap_tolerance = gap_tolerance_seconds
        self._has_tracker_mil = _OPENCV_AVAILABLE and hasattr(cv2, "TrackerMIL_create")
        logger.debug(
            "SubjectTracker initialized (OpenCV available=%s, TrackerMIL=%s, sample_fps=%.1f)",
            _OPENCV_AVAILABLE,
            self._has_tracker_mil,
            self.sample_fps,
        )

    def extract_frame_samples(
        self,
        media_path: Path,
        start_time: float,
        end_time: float,
        temp_dir: Path,
    ) -> List[Tuple[float, Path]]:
        """Extract frame samples at sample_fps using a single fast batched FFmpeg pass."""
        temp_dir.mkdir(parents=True, exist_ok=True)
        samples: List[Tuple[float, Path]] = []
        duration = max(0.5, end_time - start_time)
        step = 1.0 / self.sample_fps

        out_pattern = temp_dir / "frame_%05d.jpg"
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-ss", f"{start_time:.3f}",
            "-to", f"{end_time:.3f}",
            "-i", str(media_path),
            "-vf", f"fps={self.sample_fps},scale='min(640,iw)':-2",
            "-q:v", "4",
            str(out_pattern),
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            files = sorted(temp_dir.glob("frame_*.jpg"))
            for i, f_path in enumerate(files):
                if f_path.stat().st_size > 0:
                    t = round(start_time + i * step, 3)
                    samples.append((t, f_path))
        except Exception as e:
            logger.warning("Batched frame extraction failed: %s, falling back to sequential extraction", e)
            t = start_time
            idx = 0
            while t <= end_time + 0.05:
                out_img = temp_dir / f"fallback_{idx:05d}.jpg"
                fallback_cmd = [
                    self.ffmpeg_path,
                    "-y",
                    "-ss", f"{t:.3f}",
                    "-i", str(media_path),
                    "-vframes", "1",
                    "-q:v", "4",
                    str(out_img),
                ]
                try:
                    subprocess.run(fallback_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                    if out_img.exists() and out_img.stat().st_size > 0:
                        samples.append((round(t, 3), out_img))
                except Exception:
                    pass
                t += step
                idx += 1

        return samples

    def detect_subjects_in_frame(
        self,
        img_or_path: Any,
        timestamp: float,
        source_w: int,
        source_h: int,
        prev_img: Optional[Any] = None,
    ) -> List[DetectedSubject]:
        """Detect faces, persons, moving subjects, and salient objects using CPU vision techniques."""
        detections: List[DetectedSubject] = []

        if not _OPENCV_AVAILABLE:
            return self._fallback_detection(timestamp, source_w, source_h)

        try:
            if isinstance(img_or_path, (str, Path)):
                img = cv2.imread(str(img_or_path))
            else:
                img = img_or_path

            if img is None:
                if isinstance(img_or_path, (str, Path)) and Path(img_or_path).is_file():
                    logger.warning("OpenCV could not decode image from '%s'; engaging fallback detection", img_or_path)
                return self._fallback_detection(timestamp, source_w, source_h)

            h, w = img.shape[:2]
            scale_x = source_w / w
            scale_y = source_h / h
            frame_area = w * h

            # -------------------------------------------------------------
            # Stage 1: Neural Human & Anime Face Detection (YuNet + Anime ONNX)
            # -------------------------------------------------------------
            occupied_boxes: List[Tuple[float, float, float, float]] = []
            for fdet in detect_faces_neural(img, allow_structural_fallback=True):
                bx, by, bw, bh = fdet.bbox
                sx = round(bx * scale_x, 1)
                sy = round(by * scale_y, 1)
                sw = round(bw * scale_x, 1)
                sh = round(bh * scale_y, 1)
                detections.append(
                    DetectedSubject(
                        timestamp=timestamp,
                        box_x=sx,
                        box_y=sy,
                        box_w=sw,
                        box_h=sh,
                        confidence=fdet.confidence,
                        category="face",
                    )
                )
                occupied_boxes.append((sx, sy, sw, sh))

            # -------------------------------------------------------------
            # Stage 2: Foreground Object / Vehicle / Animal Saliency
            # -------------------------------------------------------------
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            grad_x = cv2.Sobel(gray, cv2.CV_16S, 1, 0, ksize=3)
            grad_y = cv2.Sobel(gray, cv2.CV_16S, 0, 1, ksize=3)
            grad = cv2.addWeighted(cv2.convertScaleAbs(grad_x), 0.5, cv2.convertScaleAbs(grad_y), 0.5, 0)

            _, obj_mask = cv2.threshold(grad, 35, 255, cv2.THRESH_BINARY)
            close_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
            obj_mask = cv2.morphologyEx(obj_mask, cv2.MORPH_CLOSE, close_kernel)

            obj_contours, _ = cv2.findContours(obj_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            for cnt in obj_contours:
                area = cv2.contourArea(cnt)
                # Foreground objects must be substantial (> 0.5% of frame area)
                if area < (frame_area * 0.005) or area > (frame_area * 0.75):
                    continue

                bx, by, bw, bh = cv2.boundingRect(cnt)
                sx = round(bx * scale_x, 1)
                sy = round(by * scale_y, 1)
                sw = round(bw * scale_x, 1)
                sh = round(bh * scale_y, 1)

                candidate_box = (sx, sy, sw, sh)

                # Check overlap with existing person/face detections to avoid duplicate boxes
                overlaps = any(_compute_iou(candidate_box, occ) > 0.3 for occ in occupied_boxes)
                if overlaps:
                    continue

                aspect_w_over_h = sw / max(1.0, sh)
                if aspect_w_over_h >= 1.4:
                    cat = "vehicle"
                    conf = 0.80
                elif 0.8 <= aspect_w_over_h < 1.4:
                    cat = "object"
                    conf = 0.78
                else:
                    cat = "object"
                    conf = 0.72

                detections.append(
                    DetectedSubject(
                        timestamp=timestamp,
                        box_x=sx,
                        box_y=sy,
                        box_w=sw,
                        box_h=sh,
                        confidence=conf,
                        category=cat,
                    )
                )
                occupied_boxes.append(candidate_box)

            # -------------------------------------------------------------
            # Stage 3: Global-Motion-Compensated Temporal Differencing
            # -------------------------------------------------------------
            if prev_img is not None and _OPENCV_AVAILABLE:
                try:
                    prev_gray = cv2.cvtColor(prev_img, cv2.COLOR_BGR2GRAY) if len(prev_img.shape) == 3 else prev_img
                    if prev_gray.shape[:2] == gray.shape[:2]:
                        # Subtract affine global camera pan so panning backgrounds don't trigger fake moving boxes
                        _, _, warped_prev = _estimate_global_camera_shift(prev_gray, gray)
                        ref_gray = warped_prev if warped_prev is not None else prev_gray
                        diff = cv2.absdiff(ref_gray, gray)
                        _, motion_thresh = cv2.threshold(diff, 22, 255, cv2.THRESH_BINARY)
                        motion_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
                        open_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
                        motion_mask = cv2.morphologyEx(motion_thresh, cv2.MORPH_OPEN, open_kernel)
                        motion_mask = cv2.morphologyEx(motion_mask, cv2.MORPH_CLOSE, motion_kernel)
                        motion_contours, _ = cv2.findContours(motion_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                        for cnt in motion_contours:
                            area = cv2.contourArea(cnt)
                            if area < (frame_area * 0.002) or area > (frame_area * 0.80):
                                continue
                            bx, by, bw, bh = cv2.boundingRect(cnt)
                            sx = round(bx * scale_x, 1)
                            sy = round(by * scale_y, 1)
                            sw = round(bw * scale_x, 1)
                            sh = round(bh * scale_y, 1)
                            motion_box = (sx, sy, sw, sh)

                            # If matches existing detection, boost confidence and mark moving
                            matched_existing = False
                            for det in detections:
                                det_box = (det.box_x, det.box_y, det.box_w, det.box_h)
                                if _compute_iou(motion_box, det_box) > 0.25:
                                    det.confidence = min(0.98, det.confidence + 0.15)
                                    det.is_moving = True
                                    matched_existing = True
                                    break

                            if not matched_existing and not any(_compute_iou(motion_box, occ) > 0.35 for occ in occupied_boxes):
                                aspect = bh / max(1.0, bw)
                                cat = "person" if aspect >= 1.2 else "object"
                                detections.append(
                                    DetectedSubject(
                                        timestamp=timestamp,
                                        box_x=sx,
                                        box_y=sy,
                                        box_w=sw,
                                        box_h=sh,
                                        confidence=0.85,
                                        category=cat,
                                        is_moving=True,
                                    )
                                )
                                occupied_boxes.append(motion_box)
                except Exception as m_exc:
                    logger.debug("Motion differencing skipped: %s", m_exc)

        except Exception as e:
            logger.debug("Subject detection error at t=%.2f: %s", timestamp, e)

        # Fallback if no detections found
        if not detections:
            return self._fallback_detection(timestamp, source_w, source_h)

        if len(detections) > 4:
            detections.sort(key=lambda d: (d.box_w * d.box_h * d.confidence), reverse=True)
            detections = detections[:4]

        return detections

    def _fallback_detection(self, timestamp: float, source_w: int, source_h: int) -> List[DetectedSubject]:
        """Plausible central saliency fallback when no foreground subjects are isolated."""
        bw = round(source_w * 0.35, 1)
        bh = round(source_h * 0.45, 1)
        bx = round((source_w - bw) / 2.0, 1)
        by = round(source_h * 0.2, 1)
        return [
            DetectedSubject(
                timestamp=timestamp,
                box_x=bx,
                box_y=by,
                box_w=bw,
                box_h=bh,
                confidence=0.50,
                category="saliency",
            )
        ]

    def _create_tracker(self, frame_bgr: Any, box: Tuple[int, int, int, int]) -> Optional[Any]:
        """Instantiate and initialize a TrackerMIL instance if supported."""
        if not self._has_tracker_mil:
            return None
        try:
            tracker = cv2.TrackerMIL_create()
            x, y, w, h = box
            # Ensure positive dimensions within frame bounds
            fh, fw = frame_bgr.shape[:2]
            clamped_x = max(0, min(fw - 2, int(x)))
            clamped_y = max(0, min(fh - 2, int(y)))
            clamped_w = max(2, min(fw - clamped_x, int(w)))
            clamped_h = max(2, min(fh - clamped_y, int(h)))
            tracker.init(frame_bgr, (clamped_x, clamped_y, clamped_w, clamped_h))
            return tracker
        except Exception as exc:
            logger.debug("Failed to initialize TrackerMIL: %s", exc)
            return None

    def track_subjects_across_samples(
        self,
        samples: List[Tuple[float, Path]],
        source_w: int,
        source_h: int,
        scene_cut_timestamps: Optional[List[float]] = None,
    ) -> List[SubjectTrack]:
        """ByteTrack two-stage temporal association (Kalman + Hungarian + camera-motion compensation).

        Stage 1 matches active tracks against high-confidence detections (>=0.50).
        Stage 2 rescues remaining unmatched tracks against low-confidence detections (0.20-0.50) via IoU
        so motion blur / partial occlusions never shatter track IDs or spawn ghost tracks.
        """
        scene_cuts = sorted(scene_cut_timestamps or [])
        tracks: List[SubjectTrack] = []
        active_tracks: List[SubjectTrack] = []
        kalman_filters: Dict[str, _BoxKalmanFilter] = {}
        active_trackers: Dict[str, Any] = {}
        next_track_id = 1
        prev_img = None
        prev_ts: Optional[float] = None
        base_step = 1.0 / max(1.0, self.sample_fps)

        for timestamp, img_path in samples:
            # 1. Scene boundary cut check
            cut_occurred = False
            while scene_cuts and scene_cuts[0] <= timestamp:
                scene_cuts.pop(0)
                cut_occurred = True

            if cut_occurred:
                for trk in active_tracks:
                    trk.is_active = False
                active_tracks = []
                kalman_filters.clear()
                active_trackers.clear()
                prev_img = None
                prev_ts = None

            # 2. Read image frame & estimate global camera shift
            img = cv2.imread(str(img_path)) if _OPENCV_AVAILABLE else None
            h, w = (img.shape[:2]) if img is not None else (source_h, source_w)
            scale_x = source_w / max(1, w)
            scale_y = source_h / max(1, h)
            shift_src = (0.0, 0.0)
            if img is not None and prev_img is not None:
                tx, ty, _ = _estimate_global_camera_shift(prev_img, img)
                shift_src = (tx * scale_x, ty * scale_y)

            dt_scale = ((timestamp - prev_ts) / base_step) if (prev_ts is not None and timestamp > prev_ts) else 1.0
            prev_ts = timestamp

            # 3. Predict active track boxes via Kalman filter (camera-shift compensated)
            predicted_boxes: Dict[str, Tuple[float, float, float, float]] = {}
            for trk in active_tracks:
                tid = trk.track_id
                kf = kalman_filters.get(tid)
                if kf is not None and _OPENCV_AVAILABLE:
                    predicted_boxes[tid] = kf.predict(dt_scale=dt_scale, shift_xy=shift_src)
                else:
                    ld = trk.detections[-1]
                    predicted_boxes[tid] = (ld.box_x + shift_src[0], ld.box_y + shift_src[1], ld.box_w, ld.box_h)

            # 4. Detect subjects in current frame (with camera-compensated motion differencing)
            frame_input = img if img is not None else img_path
            detections = self.detect_subjects_in_frame(frame_input, timestamp, source_w, source_h, prev_img=prev_img)
            if img is not None:
                prev_img = img.copy()

            # Split detections for ByteTrack two-stage matching
            high_indices = [i for i, d in enumerate(detections) if d.confidence >= 0.50]
            low_indices = [i for i, d in enumerate(detections) if 0.20 <= d.confidence < 0.50]
            matched_det_indices: set[int] = set()
            matched_track_ids: set[str] = set()

            def _bind_match(trk: SubjectTrack, det: DetectedSubject, det_idx: int) -> None:
                tid = trk.track_id
                det.subject_id = tid
                trk.detections.append(det)
                trk.last_seen = timestamp
                matched_det_indices.add(det_idx)
                matched_track_ids.add(tid)
                if _OPENCV_AVAILABLE:
                    kf_inst = kalman_filters.get(tid)
                    cur_box = (det.box_x, det.box_y, det.box_w, det.box_h)
                    if kf_inst is None:
                        kalman_filters[tid] = _BoxKalmanFilter(cur_box)
                    else:
                        kf_inst.update(cur_box)

            # Stage 1: Hungarian optimal matching against high-confidence detections
            if active_tracks and high_indices and _OPENCV_AVAILABLE:
                cost = np.ones((len(active_tracks), len(high_indices)), dtype=np.float64)
                for r, trk in enumerate(active_tracks):
                    ref_box = predicted_boxes[trk.track_id]
                    ref_cx = ref_box[0] + ref_box[2] * 0.5
                    ref_cy = ref_box[1] + ref_box[3] * 0.5
                    for c, di in enumerate(high_indices):
                        det = detections[di]
                        cur_box = (det.box_x, det.box_y, det.box_w, det.box_h)
                        iou = _compute_iou(ref_box, cur_box)
                        cx_d = abs(det.center_x - ref_cx) / max(1.0, float(source_w))
                        cy_d = abs(det.center_y - ref_cy) / max(1.0, float(source_h))
                        dist_score = max(0.0, 1.0 - math.hypot(cx_d, cy_d))
                        cat_bonus = 0.15 if det.category == trk.category else 0.0
                        comb = min(1.0, (iou * 0.55) + (dist_score * 0.30) + cat_bonus)
                        cost[r, c] = 1.0 - comb
                for r, c in _hungarian_assignment(cost):
                    if (1.0 - cost[r, c]) >= 0.28:
                        _bind_match(active_tracks[r], detections[high_indices[c]], high_indices[c])
            elif active_tracks and high_indices:
                # Non-numpy fallback greedy matching
                for trk in active_tracks:
                    ref_box = predicted_boxes[trk.track_id]
                    ref_cx = ref_box[0] + ref_box[2] * 0.5
                    ref_cy = ref_box[1] + ref_box[3] * 0.5
                    best_idx, best_s = None, -1.0
                    for di in high_indices:
                        if di in matched_det_indices:
                            continue
                        det = detections[di]
                        iou = _compute_iou(ref_box, (det.box_x, det.box_y, det.box_w, det.box_h))
                        dist_s = max(0.0, 1.0 - math.hypot(abs(det.center_x - ref_cx) / max(1.0, source_w), abs(det.center_y - ref_cy) / max(1.0, source_h)))
                        comb = (iou * 0.55) + (dist_s * 0.30) + (0.15 if det.category == trk.category else 0.0)
                        if comb >= 0.28 and comb > best_s:
                            best_s, best_idx = comb, di
                    if best_idx is not None:
                        _bind_match(trk, detections[best_idx], best_idx)

            # Stage 2: ByteTrack rescue — match remaining tracks to low-confidence detections via pure IoU
            rem_tracks = [t for t in active_tracks if t.track_id not in matched_track_ids]
            if rem_tracks and low_indices and _OPENCV_AVAILABLE:
                cost2 = np.ones((len(rem_tracks), len(low_indices)), dtype=np.float64)
                for r, trk in enumerate(rem_tracks):
                    ref_box = predicted_boxes[trk.track_id]
                    for c, di in enumerate(low_indices):
                        det = detections[di]
                        iou = _compute_iou(ref_box, (det.box_x, det.box_y, det.box_w, det.box_h))
                        cost2[r, c] = 1.0 - iou
                for r, c in _hungarian_assignment(cost2):
                    if (1.0 - cost2[r, c]) >= 0.25:
                        _bind_match(rem_tracks[r], detections[low_indices[c]], low_indices[c])

            # 5. Handle still-unmatched tracks via Kalman prediction (gap bridging) or expiration
            for trk in active_tracks:
                if trk.track_id in matched_track_ids:
                    continue
                tid = trk.track_id
                time_since_seen = timestamp - trk.last_seen
                if time_since_seen <= self.gap_tolerance:
                    px, py, pw, ph = predicted_boxes.get(
                        tid,
                        (trk.detections[-1].box_x, trk.detections[-1].box_y, trk.detections[-1].box_w, trk.detections[-1].box_h),
                    )
                    px = max(0.0, min(float(source_w - 2), px))
                    py = max(0.0, min(float(source_h - 2), py))
                    pw = max(2.0, min(float(source_w) - px, pw))
                    ph = max(2.0, min(float(source_h) - py, ph))
                    trk.detections.append(
                        DetectedSubject(
                            timestamp=timestamp,
                            box_x=round(px, 1),
                            box_y=round(py, 1),
                            box_w=round(pw, 1),
                            box_h=round(ph, 1),
                            confidence=round(trk.detections[-1].confidence * 0.82, 2),
                            category=trk.category,
                            subject_id=tid,
                        )
                    )
                else:
                    trk.is_active = False
                    kalman_filters.pop(tid, None)
                    active_trackers.pop(tid, None)

            active_tracks = [t for t in active_tracks if t.is_active]

            # 6. Spawn new tracks strictly from unmatched HIGH-confidence detections (prevents ghost tracks)
            for idx in high_indices:
                if idx in matched_det_indices:
                    continue
                det = detections[idx]
                tid = f"subject_{next_track_id}"
                next_track_id += 1
                det.subject_id = tid
                new_track = SubjectTrack(
                    track_id=tid,
                    category=det.category,
                    detections=[det],
                    first_seen=timestamp,
                    last_seen=timestamp,
                    confidence_avg=det.confidence,
                    is_active=True,
                )
                tracks.append(new_track)
                active_tracks.append(new_track)
                if _OPENCV_AVAILABLE:
                    kalman_filters[tid] = _BoxKalmanFilter((det.box_x, det.box_y, det.box_w, det.box_h))

        # 7. Compute final summary statistics for each track
        for trk in tracks:
            if trk.detections:
                trk.first_seen = trk.detections[0].timestamp
                trk.last_seen = trk.detections[-1].timestamp
                trk.confidence_avg = round(
                    sum(d.confidence for d in trk.detections) / len(trk.detections), 2
                )
                dx = abs(trk.detections[-1].center_x - trk.detections[0].center_x)
                trk.total_displacement_x = round(dx, 1)
                trk.is_moving = bool(dx >= (source_w * 0.05) or any(d.is_moving for d in trk.detections))

        return tracks

    def track_clip(
        self,
        media_path: Path,
        start_time: float,
        end_time: float,
        source_w: int,
        source_h: int,
        scene_cut_timestamps: Optional[List[float]] = None,
    ) -> List[SubjectTrack]:
        """High-level track extraction workflow for a candidate clip interval."""
        with tempfile.TemporaryDirectory(prefix="zezedit_track_") as tmp_dir:
            samples = self.extract_frame_samples(
                media_path=media_path,
                start_time=start_time,
                end_time=end_time,
                temp_dir=Path(tmp_dir),
            )
            if not samples:
                # Synthetic fallback sample
                return [
                    SubjectTrack(
                        track_id="subject_1",
                        category="saliency",
                        detections=[
                            DetectedSubject(
                                timestamp=round(start_time, 3),
                                box_x=round(source_w * 0.35, 1),
                                box_y=round(source_h * 0.2, 1),
                                box_w=round(source_w * 0.3, 1),
                                box_h=round(source_h * 0.4, 1),
                                confidence=0.5,
                                category="saliency",
                                subject_id="subject_1",
                            )
                        ],
                        first_seen=start_time,
                        last_seen=end_time,
                        confidence_avg=0.5,
                    )
                ]

            return self.track_across_samples(
                samples=samples,
                source_w=source_w,
                source_h=source_h,
                scene_cut_timestamps=scene_cut_timestamps,
            )

    def track_across_samples(
        self,
        samples: List[Tuple[float, Path]],
        source_w: int,
        source_h: int,
        scene_cut_timestamps: Optional[List[float]] = None,
    ) -> List[SubjectTrack]:
        return self.track_subjects_across_samples(
            samples=samples,
            source_w=source_w,
            source_h=source_h,
            scene_cut_timestamps=scene_cut_timestamps,
        )

