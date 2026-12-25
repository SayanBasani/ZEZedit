"""CPU-first Cross-Scene Character Re-Identification and Speaker-to-Face Linking (Task 4.3)."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None
    np = None

from app.services.narrative_taxonomy import infer_interaction_mode

logger = logging.getLogger("zezedit.character_reid")


@dataclass
class CharacterDetection:
    """Single detected person/face candidate inside one scene frame."""

    scene_index: int
    timestamp: float
    frame_path: str
    bbox: Tuple[int, int, int, int]  # (x, y, w, h)
    confidence: float
    descriptor: List[float] = field(default_factory=list)
    local_motion: float = 0.0
    assigned_char_id: Optional[str] = None


@dataclass
class PersistentCharacter:
    """Cross-scene character entity clustered across contiguous and non-contiguous scenes."""

    character_key: str  # e.g., char_01
    appearance_count: int
    scene_indices: List[int] = field(default_factory=list)
    dominant_speaker: Optional[str] = None
    speaker_votes: Dict[str, float] = field(default_factory=dict)
    centroid_descriptor: List[float] = field(default_factory=list)
    thumbnail_path: Optional[str] = None
    first_seen_time: float = 0.0
    last_seen_time: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "character_key": self.character_key,
            "appearance_count": self.appearance_count,
            "scene_indices": list(self.scene_indices),
            "dominant_speaker": self.dominant_speaker,
            "speaker_votes": {k: round(v, 3) for k, v in self.speaker_votes.items()},
            "thumbnail_path": self.thumbnail_path,
            "first_seen_time": round(self.first_seen_time, 3),
            "last_seen_time": round(self.last_seen_time, 3),
        }


def _cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    na = math.sqrt(sum(a * a for a in vec_a))
    nb = math.sqrt(sum(b * b for b in vec_b))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def _normalize_vector(vals: Sequence[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vals))
    if norm <= 1e-9:
        return [0.0 for _ in vals]
    return [round(float(v) / norm, 6) for v in vals]


def _normalize_crop_lighting(crop_bgr: Any) -> Any:
    """Normalize local brightness via CLAHE on Lab L-channel while preserving hue/chroma."""
    lab = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2Lab)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    l_eq = clahe.apply(l_ch)
    merged = cv2.merge((l_eq, a_ch, b_ch))
    return cv2.cvtColor(merged, cv2.COLOR_Lab2BGR)


def extract_character_descriptor(frame_bgr: Any, bbox: Tuple[int, int, int, int]) -> List[float]:
    """Build a lighting-normalized L2 descriptor combining head Lab cues + upper-torso outfit histogram."""
    if cv2 is None or np is None or frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []

    h_img, w_img = frame_bgr.shape[:2]
    bx, by, bw, bh = bbox
    x1 = max(0, bx)
    y1 = max(0, by)
    x2 = min(w_img, bx + max(1, bw))
    y2 = min(h_img, by + max(1, bh))
    head_crop = frame_bgr[y1:y2, x1:x2]
    if head_crop.size == 0:
        return []

    # 1. Head Lab histogram after CLAHE luminance normalization (skin + hair chroma weighted above L)
    head_norm = _normalize_crop_lighting(cv2.resize(head_crop, (48, 48), interpolation=cv2.INTER_AREA))
    head_lab = cv2.cvtColor(head_norm, cv2.COLOR_BGR2Lab)
    hist_l = cv2.calcHist([head_lab], [0], None, [8], [0, 256]).flatten() * 0.45
    hist_a = cv2.calcHist([head_lab], [1], None, [8], [0, 256]).flatten() * 1.15
    hist_b = cv2.calcHist([head_lab], [2], None, [8], [0, 256]).flatten() * 1.15
    head_hist = np.concatenate([hist_l, hist_a, hist_b]).astype(np.float32)
    if head_hist.sum() > 0:
        head_hist /= head_hist.sum()

    # 2. Upper-torso / outfit region directly below head box (strongest cross-scene cue)
    tx1 = max(0, int(bx - bw * 0.35))
    tx2 = min(w_img, int(bx + bw * 1.35))
    ty1 = min(h_img - 1, y2)
    ty2 = min(h_img, int(y2 + max(bh * 1.4, h_img * 0.25)))
    if ty2 - ty1 >= 8 and tx2 - tx1 >= 8:
        torso_crop = frame_bgr[ty1:ty2, tx1:tx2]
    else:
        torso_crop = head_crop

    torso_norm = _normalize_crop_lighting(cv2.resize(torso_crop, (48, 48), interpolation=cv2.INTER_AREA))
    torso_hsv = cv2.cvtColor(torso_norm, cv2.COLOR_BGR2HSV)
    hist_h = cv2.calcHist([torso_hsv], [0], None, [12], [0, 180]).flatten() * 1.35
    hist_s = cv2.calcHist([torso_hsv], [1], None, [8], [0, 256]).flatten() * 1.0
    hist_v = cv2.calcHist([torso_hsv], [2], None, [8], [0, 256]).flatten() * 0.35
    torso_hist = np.concatenate([hist_h, hist_s, hist_v]).astype(np.float32)
    if torso_hist.sum() > 0:
        torso_hist /= torso_hist.sum()

    # 3. Low-res spatial luminance signature of normalized torso (weighted gently)
    gray_patch = cv2.cvtColor(cv2.resize(torso_norm, (6, 6), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).flatten().astype(np.float32)
    if gray_patch.std() > 1e-4:
        gray_patch = (gray_patch - gray_patch.mean()) / (gray_patch.std() * 6.0)
    else:
        gray_patch = np.zeros_like(gray_patch)

    # Weight outfit (torso hue/sat) strongly, then head chroma, then coarse layout
    combined = np.concatenate([head_hist * 0.85, torso_hist * 1.45, gray_patch * 0.25])
    return _normalize_vector(combined.tolist())


def detect_character_candidates_in_frame(
    frame_path: Path,
    scene_index: int,
    timestamp: float,
    next_frame_path: Optional[Path] = None,
) -> List[CharacterDetection]:
    """Detect non-scenery person/face regions in a frame and compute Re-ID descriptors."""
    if cv2 is None or np is None or not frame_path.exists():
        return []

    img = cv2.imread(str(frame_path))
    if img is None or img.size == 0:
        return []

    next_gray = None
    if next_frame_path and next_frame_path.exists():
        n_img = cv2.imread(str(next_frame_path), cv2.IMREAD_GRAYSCALE)
        if n_img is not None and n_img.shape[:2] == img.shape[:2]:
            next_gray = n_img
    cur_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    h, w = img.shape[:2]
    frame_area = float(max(1, h * w))
    ycrcb = cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb)
    skin_mask = cv2.inRange(ycrcb, (20, 133, 77), (250, 173, 127))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    skin_mask = cv2.morphologyEx(skin_mask, cv2.MORPH_OPEN, kernel)
    skin_mask = cv2.morphologyEx(skin_mask, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(skin_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    detections: List[CharacterDetection] = []
    boxes_seen: List[Tuple[int, int, int, int]] = []

    for cnt in contours:
        area = cv2.contourArea(cnt)
        # Strict area bounds: avoid tiny speck noise and giant walls/floors
        if area < frame_area * 0.0035 or area > frame_area * 0.45:
            continue
        bx, by, bw, bh = cv2.boundingRect(cnt)
        if bw < 18 or bh < 18:
            continue
        aspect = bh / float(max(1, bw))
        if not (0.55 <= aspect <= 2.4):
            continue

        # Reject flat untextured blobs (walls/curtains) unless sufficient edge energy
        roi_gray = cur_gray[by:by + bh, bx:bx + bw]
        if roi_gray.size == 0 or float(np.std(roi_gray)) < 6.0:
            continue

        # Skip near-duplicate overlapping boxes
        if any(
            abs(bx - ox) < max(bw, ow) * 0.4 and abs(by - oy) < max(bh, oh) * 0.4
            for ox, oy, ow, oh in boxes_seen
        ):
            continue

        boxes_seen.append((bx, by, bw, bh))
        desc = extract_character_descriptor(img, (bx, by, bw, bh))
        if not desc:
            continue

        local_motion = 0.0
        if next_gray is not None:
            patch_a = cur_gray[by:by + bh, bx:bx + bw]
            patch_b = next_gray[by:by + bh, bx:bx + bw]
            if patch_a.size > 0 and patch_a.shape == patch_b.shape:
                local_motion = round(min(1.0, float(np.mean(cv2.absdiff(patch_a, patch_b))) / 32.0), 4)

        conf = round(min(0.95, 0.65 + min(0.25, (area / frame_area) * 4.0)), 3)
        detections.append(
            CharacterDetection(
                scene_index=scene_index,
                timestamp=timestamp,
                frame_path=str(frame_path),
                bbox=(bx, by, bw, bh),
                confidence=conf,
                descriptor=desc,
                local_motion=local_motion,
            )
        )

    detections.sort(key=lambda d: d.bbox[0])  # left-to-right deterministic ordering
    return detections


class CharacterReIDEngine:
    """Clusters character detections across non-contiguous scenes and links speakers to characters."""

    def __init__(self, similarity_threshold: float = 0.74) -> None:
        self.similarity_threshold = similarity_threshold

    def cluster_and_link(
        self,
        detections: List[CharacterDetection],
        turns: Optional[Sequence[Any]] = None,
        scene_windows: Optional[Dict[int, Tuple[float, float]]] = None,
    ) -> Tuple[List[PersistentCharacter], Dict[int, Dict[str, Any]]]:
        """Cluster detections across scenes into persistent char_XX entities and link speech speakers."""
        if not detections:
            return [], {}

        # Group detections by (scene_index, timestamp) so same-frame subjects stay distinct
        by_frame: Dict[Tuple[int, float], List[CharacterDetection]] = {}
        for det in detections:
            by_frame.setdefault((det.scene_index, round(det.timestamp, 3)), []).append(det)

        clusters: List[PersistentCharacter] = []

        for frame_key in sorted(by_frame.keys()):
            frame_dets = by_frame[frame_key]
            used_clusters_in_frame: set[str] = set()

            # Greedy best-match within same frame so two people in one shot never collapse into 1 char_id
            for det in frame_dets:
                best_cluster: Optional[PersistentCharacter] = None
                best_sim = -1.0
                for cl in clusters:
                    if cl.character_key in used_clusters_in_frame:
                        continue
                    sim = _cosine_similarity(det.descriptor, cl.centroid_descriptor)
                    if sim >= self.similarity_threshold and sim > best_sim:
                        best_sim = sim
                        best_cluster = cl

                if best_cluster is not None:
                    det.assigned_char_id = best_cluster.character_key
                    used_clusters_in_frame.add(best_cluster.character_key)
                    best_cluster.appearance_count += 1
                    if det.scene_index not in best_cluster.scene_indices:
                        best_cluster.scene_indices.append(det.scene_index)
                    best_cluster.first_seen_time = min(best_cluster.first_seen_time, det.timestamp)
                    best_cluster.last_seen_time = max(best_cluster.last_seen_time, det.timestamp)
                    # Running centroid update (normalized)
                    n = float(best_cluster.appearance_count)
                    updated = [
                        ((c * (n - 1.0)) + d) / n
                        for c, d in zip(best_cluster.centroid_descriptor, det.descriptor)
                    ]
                    best_cluster.centroid_descriptor = _normalize_vector(updated)
                else:
                    new_key = f"char_{len(clusters) + 1:02d}"
                    det.assigned_char_id = new_key
                    used_clusters_in_frame.add(new_key)
                    clusters.append(
                        PersistentCharacter(
                            character_key=new_key,
                            appearance_count=1,
                            scene_indices=[det.scene_index],
                            centroid_descriptor=list(det.descriptor),
                            thumbnail_path=det.frame_path,
                            first_seen_time=det.timestamp,
                            last_seen_time=det.timestamp,
                        )
                    )

        # Build per-scene character & motion summary
        scene_char_summary: Dict[int, Dict[str, Any]] = {}
        dets_by_scene: Dict[int, List[CharacterDetection]] = {}
        for det in detections:
            dets_by_scene.setdefault(det.scene_index, []).append(det)

        for sc_idx, sc_dets in dets_by_scene.items():
            ordered_chars: List[str] = []
            max_simultaneous = 0
            per_frame_groups: Dict[float, List[str]] = {}
            motion_by_char: Dict[str, float] = {}
            for d in sc_dets:
                if d.assigned_char_id:
                    per_frame_groups.setdefault(round(d.timestamp, 3), []).append(d.assigned_char_id)
                    if d.assigned_char_id not in ordered_chars:
                        ordered_chars.append(d.assigned_char_id)
                    motion_by_char[d.assigned_char_id] = max(
                        motion_by_char.get(d.assigned_char_id, 0.0),
                        d.local_motion,
                    )
            for grp in per_frame_groups.values():
                max_simultaneous = max(max_simultaneous, len(set(grp)))
            char_count = max(max_simultaneous, len(ordered_chars))
            scene_char_summary[sc_idx] = {
                "character_ids": ordered_chars,
                "character_count": char_count,
                "interaction_mode": infer_interaction_mode(char_count),
                "motion_by_char": motion_by_char,
                "speaker_bindings": {},
            }

        # Bind Whisper dialogue turns to visible characters (if turns provided)
        cluster_map = {c.character_key: c for c in clusters}
        if turns:
            for turn in turns:
                t_start = float(getattr(turn, "start_time", turn.get("start_time", 0.0) if isinstance(turn, dict) else 0.0))
                t_end = float(getattr(turn, "end_time", turn.get("end_time", 0.0) if isinstance(turn, dict) else 0.0))
                spk = str(getattr(turn, "speaker_label", turn.get("speaker_label", "Speaker 1") if isinstance(turn, dict) else "Speaker 1"))

                # Find overlapping scene detections (or via scene_windows)
                matching_scenes: List[int] = []
                if scene_windows:
                    for sc_idx, (w0, w1) in scene_windows.items():
                        if w1 >= t_start and w0 <= t_end and sc_idx in scene_char_summary:
                            matching_scenes.append(sc_idx)
                if not matching_scenes:
                    for d in detections:
                        if t_start - 1.5 <= d.timestamp <= t_end + 1.5 and d.scene_index not in matching_scenes:
                            matching_scenes.append(d.scene_index)

                for sc_idx in matching_scenes:
                    sc_info = scene_char_summary.get(sc_idx)
                    if not sc_info or not sc_info["character_ids"]:
                        continue
                    cids = sc_info["character_ids"]
                    if len(cids) == 1:
                        target_cid = cids[0]
                        vote = 1.0
                    else:
                        # In duo/group scenes, favor visible character with highest head/face motion
                        m_map = sc_info["motion_by_char"]
                        target_cid = max(cids, key=lambda cid: m_map.get(cid, 0.0))
                        vote = 0.65 if m_map.get(target_cid, 0.0) > 0.05 else 0.35
                    cluster_map[target_cid].speaker_votes[spk] = cluster_map[target_cid].speaker_votes.get(spk, 0.0) + vote
                    sc_info["speaker_bindings"][spk] = target_cid

        for cl in clusters:
            cl.scene_indices.sort()
            if cl.speaker_votes:
                cl.dominant_speaker = max(cl.speaker_votes, key=cl.speaker_votes.get)

        return clusters, scene_char_summary

    def analyze_scene_strips(
        self,
        scene_strips: Sequence[Any],
        turns: Optional[Sequence[Any]] = None,
    ) -> Tuple[List[PersistentCharacter], Dict[int, Dict[str, Any]]]:
        """Run cross-scene character detection, Re-ID clustering, and speaker linking across sampled strips."""
        all_detections: List[CharacterDetection] = []
        scene_windows: Dict[int, Tuple[float, float]] = {}

        for idx, strip in enumerate(scene_strips):
            sc_idx = int(strip.scene_index) if getattr(strip, "scene_index", None) is not None else idx
            scene_windows[sc_idx] = (float(strip.start_time), float(strip.end_time))
            f_paths = list(getattr(strip, "frame_paths", []) or [])
            f_times = list(getattr(strip, "timestamps", []) or [])
            for f_i, fp in enumerate(f_paths):
                ts = float(f_times[f_i]) if f_i < len(f_times) else float(strip.start_time)
                next_fp = Path(f_paths[f_i + 1]) if (f_i + 1) < len(f_paths) else None
                dets = detect_character_candidates_in_frame(
                    Path(fp),
                    scene_index=sc_idx,
                    timestamp=ts,
                    next_frame_path=next_fp,
                )
                all_detections.extend(dets)

        return self.cluster_and_link(
            detections=all_detections,
            turns=turns,
            scene_windows=scene_windows,
        )
