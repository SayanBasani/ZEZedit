"""Lightweight CPU OpenCV Motion-Continuity & Match-Cut Analyzer (ZE-2.2).

Extracts dominant optical-flow direction vectors, HSV color histograms, luminance,
and edge density from bounded downscaled frames (160x90) so match-cut pairing runs
fast on CPU-only hardware (i3-1220P) without loading full videos into RAM.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from pydantic import BaseModel, Field

_WORK_W = 160
_WORK_H = 90
_HIST_BINS = (12, 8, 4)  # Compact HSV color signature (384 floats max, normalized)


class ContinuitySignature(BaseModel):
    """Compact visual & motion continuity descriptor for a scene boundary."""

    flow_dx: float = 0.0
    flow_dy: float = 0.0
    motion_magnitude: float = 0.0
    mean_luminance: float = 0.5
    edge_density: float = 0.0
    color_hist: List[float] = Field(default_factory=list)


class MatchCutScore(BaseModel):
    """Pairwise match-cut continuity evaluation between two scene signatures."""

    direction_continuity: float = 0.0
    color_similarity: float = 0.0
    framing_similarity: float = 0.0
    total_score: float = 0.0
    is_match_cut_candidate: bool = False


def _prep_frame(frame_bgr: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    resized = cv2.resize(frame_bgr, (_WORK_W, _WORK_H), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    return resized, gray


def _compute_hsv_hist(frame_bgr: np.ndarray) -> List[float]:
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, list(_HIST_BINS), [0, 180, 0, 256, 0, 256])
    cv2.normalize(hist, hist, alpha=1.0, beta=0.0, norm_type=cv2.NORM_L2)
    return [round(float(v), 5) for v in hist.flatten()]


def analyze_frame_pair(
    frame_a_bgr: np.ndarray,
    frame_b_bgr: np.ndarray,
) -> ContinuitySignature:
    """Compute dominant optical-flow vector and compact visual signature from two BGR frames."""
    small_a, gray_a = _prep_frame(frame_a_bgr)
    small_b, gray_b = _prep_frame(frame_b_bgr)

    flow = cv2.calcOpticalFlowFarneback(
        gray_a,
        gray_b,
        None,
        pyr_scale=0.5,
        levels=2,
        winsize=11,
        iterations=2,
        poly_n=5,
        poly_sigma=1.1,
        flags=0,
    )
    dx = float(np.mean(flow[..., 0]))
    dy = float(np.mean(flow[..., 1]))
    mag = float(np.mean(np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)))

    edges = cv2.Canny(gray_b, 80, 160)
    edge_density = float(np.count_nonzero(edges)) / float(edges.size)
    mean_lum = float(np.mean(gray_b)) / 255.0
    hist = _compute_hsv_hist(small_b)

    return ContinuitySignature(
        flow_dx=round(dx, 4),
        flow_dy=round(dy, 4),
        motion_magnitude=round(mag, 4),
        mean_luminance=round(mean_lum, 4),
        edge_density=round(edge_density, 4),
        color_hist=hist,
    )


def extract_continuity_signature_from_video(
    video_path: Path,
    start_time: float,
    end_time: float,
    *,
    edge: str = "end",
) -> Optional[ContinuitySignature]:
    """Bounded seek extraction of a continuity signature at the start or end of a video segment."""
    if not video_path.exists():
        return None
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None
    try:
        span = max(0.1, end_time - start_time)
        delta = min(0.25, span * 0.4)
        if edge == "start":
            t_a = max(0.0, start_time)
            t_b = min(end_time, start_time + delta)
        else:
            t_b = max(0.0, end_time - 0.04)
            t_a = max(start_time, t_b - delta)

        cap.set(cv2.CAP_PROP_POS_MSEC, t_a * 1000.0)
        ok_a, frame_a = cap.read()
        cap.set(cv2.CAP_PROP_POS_MSEC, t_b * 1000.0)
        ok_b, frame_b = cap.read()
        if not ok_a or not ok_b or frame_a is None or frame_b is None:
            return None
        return analyze_frame_pair(frame_a, frame_b)
    finally:
        cap.release()


def compute_match_cut_score(
    sig_a: ContinuitySignature,
    sig_b: ContinuitySignature,
    *,
    threshold: float = 0.62,
) -> MatchCutScore:
    """Score how smoothly scene A cuts into scene B (direction, color palette, framing)."""
    # 1. Optical-flow direction continuity
    norm_a = math.hypot(sig_a.flow_dx, sig_a.flow_dy)
    norm_b = math.hypot(sig_b.flow_dx, sig_b.flow_dy)
    if norm_a < 0.08 or norm_b < 0.08:
        dir_score = 0.5  # Neutral when either shot is mostly static
    else:
        cos_sim = (sig_a.flow_dx * sig_b.flow_dx + sig_a.flow_dy * sig_b.flow_dy) / (norm_a * norm_b)
        dir_score = max(0.0, min(1.0, (cos_sim + 1.0) * 0.5))

    # 2. Color-palette histogram cosine similarity
    if sig_a.color_hist and sig_b.color_hist and len(sig_a.color_hist) == len(sig_b.color_hist):
        va = np.asarray(sig_a.color_hist, dtype=np.float32)
        vb = np.asarray(sig_b.color_hist, dtype=np.float32)
        denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
        color_score = max(0.0, min(1.0, float(np.dot(va, vb) / denom))) if denom > 1e-8 else 0.0
    else:
        color_score = 0.0

    # 3. Framing / visual density & luminance continuity
    lum_diff = abs(sig_a.mean_luminance - sig_b.mean_luminance)
    edge_diff = abs(sig_a.edge_density - sig_b.edge_density)
    framing_score = max(0.0, min(1.0, 1.0 - (0.65 * lum_diff + 0.35 * min(1.0, edge_diff * 4.0))))

    total = round(0.45 * dir_score + 0.35 * color_score + 0.20 * framing_score, 4)
    return MatchCutScore(
        direction_continuity=round(dir_score, 4),
        color_similarity=round(color_score, 4),
        framing_similarity=round(framing_score, 4),
        total_score=total,
        is_match_cut_candidate=total >= threshold,
    )


def pair_best_match_cuts(
    candidates: List[Dict[str, Any]],
    signatures: Dict[str, Tuple[ContinuitySignature, ContinuitySignature]],
    *,
    min_score: float = 0.62,
) -> List[Dict[str, Any]]:
    """Return top compatible (from_id -> to_id) match-cut transitions among candidates."""
    pairs: List[Dict[str, Any]] = []
    ids = [str(c["id"]) for c in candidates if str(c.get("id")) in signatures]
    for id_a in ids:
        _, out_sig = signatures[id_a]
        for id_b in ids:
            if id_a == id_b:
                continue
            in_sig, _ = signatures[id_b]
            score = compute_match_cut_score(out_sig, in_sig, threshold=min_score)
            if score.is_match_cut_candidate:
                pairs.append(
                    {
                        "from_id": id_a,
                        "to_id": id_b,
                        **score.model_dump(),
                    }
                )
    pairs.sort(key=lambda p: p["total_score"], reverse=True)
    return pairs
