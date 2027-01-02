"""CPU-first neural face/person detection & multi-cue Re-ID embeddings (ZE-26.3).

Replaces pure YCrCb skin-color blobs across Character Re-ID, Subject Tracking, and
Character Studio with:
  1. OpenCV YuNet (`face_detection_yunet_2023mar.onnx`) for real human faces + 5 landmarks
  2. OpenCV SFace (`face_recognition_sface_2021dec.onnx`) for 128-D lighting-invariant human ID
  3. ONNX Runtime Anime Face Detector (`anime_face_detect_v1.4_n.onnx`) for stylized anime faces
  4. Hair/head spatial Lab+HSV+edge identity embedding so characters sharing identical uniforms
     stay distinct, while retaining strict geometric head fallback only for bare synthetic fixtures.
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None
    np = None

try:
    import onnxruntime as ort  # type: ignore
except Exception:  # pragma: no cover
    ort = None

from app.core.config import PROJECT_ROOT, get_settings

logger = logging.getLogger("zezedit.neural_person_detector")

YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
SFACE_FILENAME = "face_recognition_sface_2021dec.onnx"
ANIME_ONNX_FILENAME = "anime_face_detect_v1.4_n.onnx"

_MODEL_LOCK = threading.Lock()
_YUNET_DET_CACHE: Dict[Tuple[str, float, float], Any] = {}
_SFACE_REC_CACHE: Dict[str, Any] = {}
_ANIME_ORT_CACHE: Dict[str, Any] = {}


@dataclass
class NeuralFaceDetection:
    """Single neural (or guarded synthetic) face detection with optional alignment landmarks."""

    bbox: Tuple[int, int, int, int]  # (x, y, w, h) in source image coordinates
    confidence: float
    detector_kind: str  # "yunet_human" | "onnx_anime" | "structural_synthetic"
    landmarks: Optional[List[Tuple[float, float]]] = None
    raw_yunet_row: Optional[Any] = field(default=None, repr=False)


def _resolve_vision_model_path(filename: str, storage_root: Optional[Path] = None) -> Optional[Path]:
    """Locate downloaded vision ONNX file across configured storage_root or repo default."""
    candidates: List[Path] = []
    if storage_root is not None:
        candidates.append(Path(storage_root) / "models" / "vision" / filename)
    try:
        cfg_root = Path(get_settings().storage_root)
        candidates.append(cfg_root / "models" / "vision" / filename)
    except Exception:
        pass
    candidates.append(PROJECT_ROOT / "storage" / "models" / "vision" / filename)

    seen = set()
    for p in candidates:
        sp = str(p)
        if sp in seen:
            continue
        seen.add(sp)
        if p.is_file() and p.stat().st_size > 1000:
            return p
    return None


def _get_sface_recognizer(storage_root: Optional[Path] = None) -> Any:
    if cv2 is None or not hasattr(cv2, "FaceRecognizerSF_create"):
        return None
    p = _resolve_vision_model_path(SFACE_FILENAME, storage_root=storage_root)
    if p is None:
        return None
    key = str(p)
    with _MODEL_LOCK:
        rec = _SFACE_REC_CACHE.get(key)
        if rec is None:
            try:
                rec = cv2.FaceRecognizerSF_create(key, "")
                _SFACE_REC_CACHE[key] = rec
            except Exception as exc:
                logger.debug("SFace init skipped: %s", exc)
                return None
        return rec


def _select_ort_providers() -> List[str]:
    """Select fastest available ONNX Runtime execution provider (DirectML/CUDA -> CPU)."""
    if ort is None:
        return ["CPUExecutionProvider"]
    try:
        avail = set(ort.get_available_providers() or [])
    except Exception:
        return ["CPUExecutionProvider"]
    preferred = [ep for ep in ("DmlExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider") if ep in avail]
    return preferred or ["CPUExecutionProvider"]


def _get_yunet_detector(
    model_path: Path,
    input_size: Tuple[int, int],
    score_threshold: float,
    nms_threshold: float,
) -> Any:
    """Return cached cv2.FaceDetectorYN instance keyed by model+thresholds (avoids per-frame reload)."""
    key = (str(model_path), round(float(score_threshold), 2), round(float(nms_threshold), 2))
    det = _YUNET_DET_CACHE.get(key)
    if det is None:
        det = cv2.FaceDetectorYN_create(
            str(model_path),
            "",
            input_size,
            float(score_threshold),
            float(nms_threshold),
            80,
        )
        _YUNET_DET_CACHE[key] = det
    else:
        det.setInputSize(input_size)
    return det


def _get_anime_ort_session(storage_root: Optional[Path] = None) -> Any:
    if ort is None:
        return None
    p = _resolve_vision_model_path(ANIME_ONNX_FILENAME, storage_root=storage_root)
    if p is None:
        return None
    key = str(p)
    with _MODEL_LOCK:
        sess = _ANIME_ORT_CACHE.get(key)
        if sess is None:
            try:
                providers = _select_ort_providers()
                sess = ort.InferenceSession(key, providers=providers)
                _ANIME_ORT_CACHE[key] = sess
            except Exception as exc:
                logger.debug("Anime ONNX session init skipped: %s", exc)
                try:
                    sess = ort.InferenceSession(key, providers=["CPUExecutionProvider"])
                    _ANIME_ORT_CACHE[key] = sess
                except Exception:
                    return None
        return sess


def _bbox_iou(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1 = max(ax, bx)
    y1 = max(ay, by)
    x2 = min(ax + aw, bx + bw)
    y2 = min(ay + ah, by + bh)
    iw = max(0, x2 - x1)
    ih = max(0, y2 - y1)
    inter = float(iw * ih)
    union = float(aw * ah + bw * bh - inter)
    return inter / union if union > 0 else 0.0


def _detect_yunet_faces(
    frame_bgr: Any,
    *,
    score_threshold: float = 0.55,
    nms_threshold: float = 0.35,
    min_box_px: int = 16,
    storage_root: Optional[Path] = None,
) -> List[NeuralFaceDetection]:
    if cv2 is None or np is None or not hasattr(cv2, "FaceDetectorYN_create"):
        return []
    model_path = _resolve_vision_model_path(YUNET_FILENAME, storage_root=storage_root)
    if model_path is None:
        return []

    h, w = frame_bgr.shape[:2]
    max_side = 960
    scale = 1.0
    if max(h, w) > max_side:
        scale = max_side / float(max(h, w))
        inp = cv2.resize(frame_bgr, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)
    else:
        inp = frame_bgr
    ih, iw = inp.shape[:2]

    try:
        with _MODEL_LOCK:
            detector = _get_yunet_detector(model_path, (iw, ih), score_threshold, nms_threshold)
            _, faces = detector.detect(inp)
    except Exception as exc:
        logger.debug("YuNet detect failed: %s", exc)
        return []

    if faces is None or len(faces) == 0:
        return []

    inv = 1.0 / scale
    out: List[NeuralFaceDetection] = []
    for row in faces:
        fx, fy, fw, fh = row[:4]
        conf = float(row[-1])
        x = max(0, int(round(float(fx) * inv)))
        y = max(0, int(round(float(fy) * inv)))
        bw = max(1, min(w - x, int(round(float(fw) * inv))))
        bh = max(1, min(h - y, int(round(float(fh) * inv))))
        if bw < min_box_px or bh < min_box_px:
            continue
        lms: List[Tuple[float, float]] = []
        for idx in range(5):
            lx = float(row[4 + idx * 2]) * inv
            ly = float(row[4 + idx * 2 + 1]) * inv
            lms.append((lx, ly))
        scaled_row = row.astype(np.float32).copy()
        scaled_row[:14] *= float(inv)
        out.append(
            NeuralFaceDetection(
                bbox=(x, y, bw, bh),
                confidence=round(min(0.99, conf), 4),
                detector_kind="yunet_human",
                landmarks=lms,
                raw_yunet_row=scaled_row,
            )
        )
    return out


def _detect_anime_onnx_faces(
    frame_bgr: Any,
    *,
    score_threshold: float = 0.42,
    nms_threshold: float = 0.40,
    min_box_px: int = 16,
    storage_root: Optional[Path] = None,
) -> List[NeuralFaceDetection]:
    if cv2 is None or np is None:
        return []
    sess = _get_anime_ort_session(storage_root=storage_root)
    if sess is None:
        return []

    h, w = frame_bgr.shape[:2]
    inp_size = 640
    scale = min(inp_size / float(max(1, w)), inp_size / float(max(1, h)))
    nw, nh = int(round(w * scale)), int(round(h * scale))
    resized = cv2.resize(frame_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    canvas = np.full((inp_size, inp_size, 3), 114, dtype=np.uint8)
    dw = (inp_size - nw) // 2
    dh = (inp_size - nh) // 2
    canvas[dh:dh + nh, dw:dw + nw] = resized

    blob = canvas[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
    in_name = sess.get_inputs()[0].name
    try:
        raw_out = sess.run(None, {in_name: blob[None, ...]})[0]
    except Exception as exc:
        logger.debug("Anime ONNX inference failed: %s", exc)
        return []

    preds = raw_out[0].T if raw_out.shape[1] < raw_out.shape[2] else raw_out[0]
    if preds.shape[1] < 5:
        return []

    scores = preds[:, 4] if preds.shape[1] == 5 else (preds[:, 4] * np.max(preds[:, 5:], axis=1))
    keep = np.where(scores >= score_threshold)[0]
    if len(keep) == 0:
        return []

    cand_boxes: List[List[int]] = []
    cand_scores: List[float] = []
    inv = 1.0 / max(scale, 1e-6)
    for row, sc in zip(preds[keep], scores[keep]):
        cx, cy, bw_in, bh_in = float(row[0]), float(row[1]), float(row[2]), float(row[3])
        x1 = max(0, int(round((cx - bw_in * 0.5 - dw) * inv)))
        y1 = max(0, int(round((cy - bh_in * 0.5 - dh) * inv)))
        bw = max(1, min(w - x1, int(round(bw_in * inv))))
        bh = max(1, min(h - y1, int(round(bh_in * inv))))
        if bw < min_box_px or bh < min_box_px:
            continue
        cand_boxes.append([x1, y1, bw, bh])
        cand_scores.append(float(sc))

    if not cand_boxes:
        return []

    indices = cv2.dnn.NMSBoxes(cand_boxes, cand_scores, float(score_threshold), float(nms_threshold))
    out: List[NeuralFaceDetection] = []
    if len(indices) > 0:
        flat_idx = indices.flatten() if hasattr(indices, "flatten") else [int(i) for i in indices]
        for idx in flat_idx:
            x, y, bw, bh = cand_boxes[int(idx)]
            out.append(
                NeuralFaceDetection(
                    bbox=(x, y, bw, bh),
                    confidence=round(min(0.99, cand_scores[int(idx)]), 4),
                    detector_kind="onnx_anime",
                )
            )
    return out


def _detect_guarded_structural_ovals(
    frame_bgr: Any,
    *,
    min_box_px: int = 18,
) -> List[NeuralFaceDetection]:
    """Strict structural oval+feature fallback ONLY for simple test/abstract shapes when neural returns empty.

    Requires BOTH enclosed elliptical silhouette (solidity >= 0.72, circularity >= 0.52)
    AND genuine internal high-contrast eye/mouth structure (upper-half darker pixels + overall std >= 6),
    rejecting irregular fire, sunsets, bricks, and flat walls.
    """
    if cv2 is None or np is None or frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []

    h, w = frame_bgr.shape[:2]
    frame_area = float(max(1, h * w))
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    ycrcb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2YCrCb)
    mask = cv2.inRange(ycrcb, (20, 133, 77), (250, 173, 127))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out: List[NeuralFaceDetection] = []
    for cnt in contours:
        area = float(cv2.contourArea(cnt))
        if area < frame_area * 0.0035 or area > frame_area * 0.45:
            continue
        hull = cv2.convexHull(cnt)
        hull_area = float(cv2.contourArea(hull))
        if hull_area <= 1.0 or (area / hull_area) < 0.72:
            continue
        perim = float(cv2.arcLength(cnt, True))
        circularity = (4.0 * math.pi * area) / max(perim * perim, 1e-4)
        if circularity < 0.50:
            continue

        bx, by, bw, bh = cv2.boundingRect(cnt)
        if bw < min_box_px or bh < min_box_px:
            continue
        aspect = bh / float(max(1, bw))
        if not (0.55 <= aspect <= 2.2):
            continue

        roi_gray = gray[by:by + bh, bx:bx + bw]
        if roi_gray.size == 0 or float(np.std(roi_gray)) < 6.0:
            continue

        # Ensure internal dark contrast features (eyes/mouth) rather than uniform brick/flame
        roi_med = float(np.median(roi_gray))
        dark_frac = float(np.mean(roi_gray < (roi_med - 22.0)))
        if dark_frac < 0.012 or dark_frac > 0.45:
            continue

        conf = round(min(0.88, 0.62 + min(0.20, (area / frame_area) * 4.0)), 3)
        out.append(
            NeuralFaceDetection(
                bbox=(bx, by, bw, bh),
                confidence=conf,
                detector_kind="structural_synthetic",
            )
        )
    return out


def detect_faces_neural(
    frame_bgr: Any,
    *,
    yunet_score: float = 0.55,
    anime_score: float = 0.42,
    min_box_px: int = 16,
    allow_structural_fallback: bool = True,
    storage_root: Optional[Path] = None,
) -> List[NeuralFaceDetection]:
    """Detect real human and anime faces via YuNet + Anime YOLOv8n ONNX with cross-NMS."""
    if cv2 is None or np is None or frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []

    yunet_dets = _detect_yunet_faces(
        frame_bgr,
        score_threshold=yunet_score,
        min_box_px=min_box_px,
        storage_root=storage_root,
    )
    anime_dets = _detect_anime_onnx_faces(
        frame_bgr,
        score_threshold=anime_score,
        min_box_px=min_box_px,
        storage_root=storage_root,
    )

    # Deduplicate overlapping YuNet & Anime ONNX boxes, preferring YuNet when confidence is close (has landmarks)
    combined: List[NeuralFaceDetection] = list(yunet_dets)
    for adet in anime_dets:
        overlaps_existing = False
        for existing in combined:
            if _bbox_iou(adet.bbox, existing.bbox) >= 0.40:
                overlaps_existing = True
                break
        if not overlaps_existing:
            combined.append(adet)

    if not combined and allow_structural_fallback:
        combined = _detect_guarded_structural_ovals(frame_bgr, min_box_px=max(18, min_box_px))

    combined.sort(key=lambda d: d.bbox[0])
    return combined


def _compute_frame_gray_world_gains(frame_bgr: Any) -> Tuple[float, float, float]:
    """Compute scene-level illuminant white-balance gains from the full frame (never from a single colored shirt)."""
    small = cv2.resize(frame_bgr, (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32)
    b_mean = float(np.mean(small[:, :, 0]))
    g_mean = float(np.mean(small[:, :, 1]))
    r_mean = float(np.mean(small[:, :, 2]))
    gray_avg = (b_mean + g_mean + r_mean) / 3.0
    if gray_avg < 12.0 or min(b_mean, g_mean, r_mean) < 8.0:
        return (1.0, 1.0, 1.0)
    return (
        max(0.78, min(1.28, gray_avg / max(b_mean, 1.0))),
        max(0.78, min(1.28, gray_avg / max(g_mean, 1.0))),
        max(0.78, min(1.28, gray_avg / max(r_mean, 1.0))),
    )


def _normalize_crop_lighting(crop_bgr: Any, wb_gains: Tuple[float, float, float] = (1.0, 1.0, 1.0)) -> Any:
    if wb_gains != (1.0, 1.0, 1.0):
        arr = crop_bgr.astype(np.float32)
        arr[:, :, 0] = np.clip(arr[:, :, 0] * wb_gains[0], 0.0, 255.0)
        arr[:, :, 1] = np.clip(arr[:, :, 1] * wb_gains[1], 0.0, 255.0)
        arr[:, :, 2] = np.clip(arr[:, :, 2] * wb_gains[2], 0.0, 255.0)
        crop_bgr = arr.astype(np.uint8)
    lab = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2Lab)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    l_eq = clahe.apply(l_ch)
    return cv2.cvtColor(cv2.merge((l_eq, a_ch, b_ch)), cv2.COLOR_Lab2BGR)


def _normalize_vec(vals: Sequence[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vals))
    if norm <= 1e-9:
        return [0.0 for _ in vals]
    return [round(float(v) / norm, 6) for v in vals]


def extract_neural_person_descriptor(
    frame_bgr: Any,
    bbox: Tuple[int, int, int, int],
    *,
    face_det: Optional[NeuralFaceDetection] = None,
    storage_root: Optional[Path] = None,
) -> List[float]:
    """Build fixed-length 192-D multi-cue identity descriptor:
      [0:128]   SFace 128-D neural face embedding (when YuNet human landmarks exist)
      [128:164] Head + Hair crown spatial Lab/HSV identity (36-D)
      [164:192] Upper-torso outfit HSV cue (28-D)

    For neural human/anime detections, face + hair silhouette outweighs uniform/robe colors;
    for bbox-only/synthetic detections, head + outfit keeps distinct costumes separated.
    """
    if cv2 is None or np is None or frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []

    h_img, w_img = frame_bgr.shape[:2]
    bx, by, bw, bh = bbox
    x1 = max(0, bx)
    y1 = max(0, by)
    x2 = min(w_img, bx + max(1, bw))
    y2 = min(h_img, by + max(1, bh))
    face_crop = frame_bgr[y1:y2, x1:x2]
    if face_crop.size == 0:
        return []

    # 1. Optional SFace 128-D human biometric identity vector (skip on flat cel-shaded/synthetic fills)
    gray_fc = cv2.cvtColor(face_crop, cv2.COLOR_BGR2GRAY)
    flat_ratio = float(np.mean(np.abs(gray_fc.astype(np.int16) - int(np.median(gray_fc))) <= 6))
    is_flat_cel = flat_ratio > 0.72

    sface_vec = np.zeros(128, dtype=np.float32)
    is_neural = face_det is not None and face_det.detector_kind in ("yunet_human", "onnx_anime") and not is_flat_cel
    if face_det is not None and face_det.raw_yunet_row is not None and not is_flat_cel:
        rec = _get_sface_recognizer(storage_root=storage_root)
        if rec is not None:
            try:
                aligned = rec.alignCrop(frame_bgr, face_det.raw_yunet_row)
                feat = rec.feature(aligned).flatten().astype(np.float32)
                fnorm = float(np.linalg.norm(feat))
                if fnorm > 1e-6 and feat.size == 128:
                    sface_vec = feat / fnorm
            except Exception as exc:
                logger.debug("SFace alignment/extract skipped: %s", exc)

    # Compute scene-level illuminant white-balance gains once from the full frame
    wb_gains = _compute_frame_gray_world_gains(frame_bgr)

    # 2. Expanded Head + Hair-Crown identity (frame-level WB + hair HSV/Value + spatial 3x2) vs tight Head Lab (flat/synthetic)
    is_anime_hair_mode = (face_det is not None and face_det.detector_kind == "onnx_anime") or is_neural
    if is_anime_hair_mode:
        hx1 = max(0, int(bx - bw * 0.22))
        hx2 = min(w_img, int(bx + bw * 1.22))
        hy1 = max(0, int(by - bh * 0.42))
        hy2 = y2
        head_hair_crop = frame_bgr[hy1:hy2, hx1:hx2]
        if head_hair_crop.size == 0:
            head_hair_crop = face_crop
        crown_small = _normalize_crop_lighting(
            cv2.resize(head_hair_crop, (48, 48), interpolation=cv2.INTER_AREA)[:22, :, :],
            wb_gains=wb_gains,
        )
        crown_hsv = cv2.cvtColor(crown_small, cv2.COLOR_BGR2HSV)
        hair_h = cv2.calcHist([crown_hsv], [0], None, [12], [0, 180]).flatten() * 1.8
        hair_v = cv2.calcHist([crown_hsv], [2], None, [6], [0, 256]).flatten() * 1.6
        # Spatial 3x2 top-hair HSV cue separates dark hair vs blonde/silver hair under identical robes
        grid_hsv = cv2.resize(crown_small, (3, 2), interpolation=cv2.INTER_AREA).astype(np.float32).ravel() / 255.0  # 18-D
        head_raw = np.concatenate([hair_h, hair_v, grid_hsv * 2.5]).astype(np.float32)  # 36-D
        if head_raw.sum() > 0:
            head_raw /= head_raw.sum()
    else:
        head_norm = _normalize_crop_lighting(cv2.resize(face_crop, (48, 48), interpolation=cv2.INTER_AREA), wb_gains=wb_gains)
        head_lab = cv2.cvtColor(head_norm, cv2.COLOR_BGR2Lab)
        hl = cv2.calcHist([head_lab], [0], None, [12], [0, 256]).flatten() * 0.30
        ha = cv2.calcHist([head_lab], [1], None, [12], [0, 256]).flatten() * 1.25
        hb = cv2.calcHist([head_lab], [2], None, [12], [0, 256]).flatten() * 1.25
        head_raw = np.concatenate([hl, ha, hb]).astype(np.float32)  # 36-D
        if head_raw.sum() > 0:
            head_raw /= head_raw.sum()

    # 3. Upper-torso outfit cue below chin (frame-level WB + Hue/Sat/Value)
    tx1 = max(0, int(bx - bw * 0.35))
    tx2 = min(w_img, int(bx + bw * 1.35))
    ty1 = min(h_img - 1, y2)
    ty2 = min(h_img, int(y2 + max(bh * 1.4, h_img * 0.25)))
    torso_crop = frame_bgr[ty1:ty2, tx1:tx2] if (ty2 - ty1 >= 8 and tx2 - tx1 >= 8) else face_crop
    torso_norm = _normalize_crop_lighting(cv2.resize(torso_crop, (48, 48), interpolation=cv2.INTER_AREA), wb_gains=wb_gains)
    torso_hsv = cv2.cvtColor(torso_norm, cv2.COLOR_BGR2HSV)
    th = cv2.calcHist([torso_hsv], [0], None, [12], [0, 180]).flatten() * 1.35
    ts = cv2.calcHist([torso_hsv], [1], None, [8], [0, 256]).flatten() * 1.05
    tv = cv2.calcHist([torso_hsv], [2], None, [8], [0, 256]).flatten() * 0.30
    torso_raw = np.concatenate([th, ts, tv]).astype(np.float32)  # 28-D
    if torso_raw.sum() > 0:
        torso_raw /= torso_raw.sum()

    if is_anime_hair_mode:
        hn = float(np.linalg.norm(head_raw))
        tn = float(np.linalg.norm(torso_raw))
        if hn > 1e-6:
            head_raw /= hn
        if tn > 1e-6:
            torso_raw /= tn
        combined = np.concatenate([
            sface_vec * 2.10,
            head_raw * 1.85,
            torso_raw * 0.45,
        ])
    else:
        combined = np.concatenate([
            sface_vec * 0.0,
            head_raw * 0.85,
            torso_raw * 1.45,
        ])
    return _normalize_vec(combined.tolist())
