"""CPU-first Cross-Scene Character Re-Identification and Speaker-to-Face Linking (Task 4.3)."""

from __future__ import annotations

import logging
import math
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None
    np = None

from app.core.config import get_settings
from app.services.narrative_taxonomy import infer_interaction_mode
from app.services.neural_person_detector import (
    NeuralFaceDetection,
    detect_faces_neural,
    extract_neural_person_descriptor,
)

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
    has_sface: bool = False
    detector_kind: str = "unknown"
    mouth_roi: Optional[Tuple[int, int, int, int]] = None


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


def extract_character_descriptor(
    frame_bgr: Any,
    bbox: Tuple[int, int, int, int],
    *,
    face_det: Optional[NeuralFaceDetection] = None,
) -> List[float]:
    """Build multi-cue Re-ID descriptor (SFace + Hair/Head + Outfit) via neural_person_detector."""
    return extract_neural_person_descriptor(frame_bgr, bbox, face_det=face_det)


def _has_sface_signal(vec: Sequence[float]) -> bool:
    if len(vec) < 128:
        return False
    return sum(v * v for v in vec[:128]) > 0.02


def _pair_similarity_and_threshold(
    vec_a: Sequence[float],
    has_sface_a: bool,
    vec_b: Sequence[float],
    has_sface_b: bool,
    default_appearance_thresh: float = 0.78,
) -> Tuple[float, float]:
    """Modality-aware cosine similarity & merge threshold:
      - SFace+SFace human pair: biometric 0.60 threshold (robust to outfit & lighting changes)
      - Anime / appearance-only pair: stricter 0.78 threshold on hair/head/torso [128:192]
    """
    if has_sface_a and has_sface_b and len(vec_a) >= 128 and len(vec_b) >= 128:
        sim_face = _cosine_similarity(vec_a[:128], vec_b[:128])
        sim_app = _cosine_similarity(vec_a[128:], vec_b[128:]) if len(vec_a) > 128 and len(vec_b) > 128 else sim_face
        return (0.78 * sim_face + 0.22 * sim_app), 0.60
    if len(vec_a) > 128 and len(vec_b) > 128:
        return _cosine_similarity(vec_a[128:], vec_b[128:]), max(0.76, float(default_appearance_thresh))
    return _cosine_similarity(vec_a, vec_b), max(0.74, float(default_appearance_thresh))


def _compute_lip_region_motion(
    cur_gray: "np.ndarray",
    next_gray: "np.ndarray",
    bbox: Tuple[int, int, int, int],
    landmarks: Optional[List[Tuple[float, float]]] = None,
) -> float:
    """Measure mouth/lip articulation energy minus forehead baseline to reject silent head turns."""
    h_img, w_img = cur_gray.shape[:2]
    bx, by, bw, bh = bbox
    if landmarks and len(landmarks) >= 5:
        mx1, my1 = landmarks[3]
        mx2, my2 = landmarks[4]
        mcx = (mx1 + mx2) * 0.5
        mcy = (my1 + my2) * 0.5
        m_span = max(8.0, abs(mx2 - mx1) * 1.6)
        lx1 = max(0, int(round(mcx - m_span * 0.6)))
        lx2 = min(w_img, int(round(mcx + m_span * 0.6)))
        ly1 = max(0, int(round(mcy - m_span * 0.45)))
        ly2 = min(h_img, int(round(mcy + m_span * 0.45)))
    else:
        lx1 = max(0, int(round(bx + bw * 0.22)))
        lx2 = min(w_img, int(round(bx + bw * 0.78)))
        ly1 = max(0, int(round(by + bh * 0.56)))
        ly2 = min(h_img, int(round(by + bh * 0.90)))

    fx1 = max(0, int(round(bx + bw * 0.25)))
    fx2 = min(w_img, int(round(bx + bw * 0.75)))
    fy1 = max(0, int(round(by + bh * 0.08)))
    fy2 = min(h_img, int(round(by + bh * 0.34)))

    mouth_a = cur_gray[ly1:ly2, lx1:lx2]
    mouth_b = next_gray[ly1:ly2, lx1:lx2]
    if mouth_a.size == 0 or mouth_a.shape != mouth_b.shape:
        return 0.0
    lip_diff = float(np.mean(cv2.absdiff(mouth_a, mouth_b)))

    fore_a = cur_gray[fy1:fy2, fx1:fx2]
    fore_b = next_gray[fy1:fy2, fx1:fx2]
    fore_diff = (
        float(np.mean(cv2.absdiff(fore_a, fore_b)))
        if (fore_a.size > 0 and fore_a.shape == fore_b.shape)
        else 0.0
    )
    # Subtract 65% of forehead rigid-head motion so talking lips beat silent head nods/sways
    net_lip = max(0.0, lip_diff - fore_diff * 0.65)
    # Retain a small fallback fraction of raw head motion only when lip signal is tiny (e.g. coarse synthetic shifts)
    eff = max(net_lip, lip_diff * 0.25)
    return round(min(1.0, eff / 24.0), 4)


def measure_burst_lip_motion_for_turn(
    video_path: Path,
    turn_start: float,
    turn_end: float,
    detections: Sequence[CharacterDetection],
    *,
    sample_fps: float = 6.0,
    max_window_sec: float = 2.5,
) -> Dict[str, float]:
    """Decode a short grayscale burst over a dialogue turn to measure lip-ROI articulation per char_id."""
    if cv2 is None or np is None or not video_path.exists() or not detections:
        return {}
    dur = min(max_window_sec, max(0.35, float(turn_end) - float(turn_start)))
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    # Probe source frame size once via first frame file if available
    ref_shape: Optional[Tuple[int, int]] = None
    for d in detections:
        fp = Path(d.frame_path)
        if fp.exists():
            im = cv2.imread(str(fp), cv2.IMREAD_GRAYSCALE)
            if im is not None:
                ref_shape = im.shape[:2]
                break
    if ref_shape is None:
        return {}
    rh, rw = ref_shape
    # Decode downscaled burst keeping exact aspect ratio for fast CPU execution
    scale = min(1.0, 320.0 / max(1, rw))
    w = max(64, int(round(rw * scale / 2.0)) * 2)
    h = max(36, int(round(rh * scale / 2.0)) * 2)
    sx = w / float(max(1, rw))
    sy = h / float(max(1, rh))
    frame_bytes = w * h

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-ss", f"{max(0.0, turn_start):.3f}",
        "-t", f"{dur:.3f}",
        "-i", str(video_path),
        "-vf", f"fps={sample_fps:.2f},scale={w}:{h}:flags=area",
        "-f", "rawvideo",
        "-pix_fmt", "gray",
        "-",
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=frame_bytes * 4)
    except Exception:
        return {}

    prev_gray = None
    scores_by_cid: Dict[str, List[float]] = {}
    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            gray = np.frombuffer(raw, dtype=np.uint8).reshape((h, w))
            if prev_gray is not None:
                for d in detections:
                    if not d.assigned_char_id:
                        continue
                    bx, by, bw, bh = d.bbox
                    sbox = (
                        int(round(bx * sx)),
                        int(round(by * sy)),
                        max(4, int(round(bw * sx))),
                        max(4, int(round(bh * sy))),
                    )
                    m_val = _compute_lip_region_motion(prev_gray, gray, sbox)
                    scores_by_cid.setdefault(d.assigned_char_id, []).append(m_val)
            prev_gray = gray
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=8.0)
        except Exception:
            proc.kill()

    return {
        cid: round(sum(vals) / len(vals), 4)
        for cid, vals in scores_by_cid.items()
        if vals
    }


def detect_character_candidates_in_frame(
    frame_path: Path,
    scene_index: int,
    timestamp: float,
    next_frame_path: Optional[Path] = None,
) -> List[CharacterDetection]:
    """Detect person/face regions via cached YuNet + Anime ONNX and extract lip-region motion + Re-ID descriptors."""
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

    face_dets = detect_faces_neural(img, allow_structural_fallback=True)
    detections: List[CharacterDetection] = []
    boxes_seen: List[Tuple[int, int, int, int]] = []

    for fdet in face_dets:
        bx, by, bw, bh = fdet.bbox
        if any(
            abs(bx - ox) < max(bw, ow) * 0.4 and abs(by - oy) < max(bh, oh) * 0.4
            for ox, oy, ow, oh in boxes_seen
        ):
            continue

        boxes_seen.append((bx, by, bw, bh))
        desc = extract_character_descriptor(img, (bx, by, bw, bh), face_det=fdet)
        if not desc:
            continue

        local_motion = 0.0
        if next_gray is not None:
            local_motion = _compute_lip_region_motion(cur_gray, next_gray, (bx, by, bw, bh), fdet.landmarks)

        detections.append(
            CharacterDetection(
                scene_index=scene_index,
                timestamp=timestamp,
                frame_path=str(frame_path),
                bbox=(bx, by, bw, bh),
                confidence=fdet.confidence,
                descriptor=desc,
                local_motion=local_motion,
                has_sface=_has_sface_signal(desc),
                detector_kind=fdet.detector_kind,
            )
        )

    detections.sort(key=lambda d: d.bbox[0])  # left-to-right deterministic ordering
    return detections


class CharacterReIDEngine:
    """Two-pass Re-ID engine (modality-aware + agglomerative merge with cannot-link) & acoustic speaker linking."""

    def __init__(self, similarity_threshold: float = 0.78) -> None:
        self.similarity_threshold = similarity_threshold

    def _agglomerative_merge_clusters(
        self,
        raw_clusters: List[Dict[str, Any]],
        detections: List[CharacterDetection],
    ) -> List[Dict[str, Any]]:
        """Pass-2 average-linkage agglomerative clustering respecting strict same-frame cannot-link constraints."""
        if len(raw_clusters) <= 1:
            return raw_clusters

        merged_any = True
        while merged_any and len(raw_clusters) > 1:
            merged_any = False
            best_pair: Optional[Tuple[int, int]] = None
            best_score = -1.0

            for i in range(len(raw_clusters)):
                ci = raw_clusters[i]
                for j in range(i + 1, len(raw_clusters)):
                    cj = raw_clusters[j]
                    # Cannot-link: two detections visible in the exact same frame can NEVER merge
                    if not ci["frame_keys"].isdisjoint(cj["frame_keys"]):
                        continue
                    # Average-linkage similarity over up to 8 representative samples per cluster
                    m_i = ci["members"][:8]
                    m_j = cj["members"][:8]
                    sims: List[float] = []
                    threshes: List[float] = []
                    for di in m_i:
                        for dj in m_j:
                            sim, th = _pair_similarity_and_threshold(
                                di.descriptor,
                                di.has_sface or _has_sface_signal(di.descriptor),
                                dj.descriptor,
                                dj.has_sface or _has_sface_signal(dj.descriptor),
                                default_appearance_thresh=self.similarity_threshold,
                            )
                            sims.append(sim)
                            threshes.append(th)
                    if not sims:
                        continue
                    avg_sim = sum(sims) / len(sims)
                    avg_th = sum(threshes) / len(threshes)
                    if avg_sim >= avg_th and avg_sim > best_score:
                        best_score = avg_sim
                        best_pair = (i, j)

            if best_pair is not None:
                i, j = best_pair
                raw_clusters[i]["members"].extend(raw_clusters[j]["members"])
                raw_clusters[i]["frame_keys"].update(raw_clusters[j]["frame_keys"])
                raw_clusters.pop(j)
                merged_any = True

        return raw_clusters

    def cluster_and_link(
        self,
        detections: List[CharacterDetection],
        turns: Optional[Sequence[Any]] = None,
        scene_windows: Optional[Dict[int, Tuple[float, float]]] = None,
        video_path: Optional[Path] = None,
    ) -> Tuple[List[PersistentCharacter], Dict[int, Dict[str, Any]]]:
        """Two-pass cross-scene clustering into persistent char_XX entities + lip-motion speaker linking."""
        if not detections:
            return [], {}

        # Group detections by (scene_index, timestamp) so same-frame subjects stay distinct
        by_frame: Dict[Tuple[int, float], List[CharacterDetection]] = {}
        for det in detections:
            by_frame.setdefault((det.scene_index, round(det.timestamp, 3)), []).append(det)

        # Pass 1: Frame-constrained initial seeding (high-precision threshold avoids false centroid drift)
        raw_clusters: List[Dict[str, Any]] = []
        for frame_key in sorted(by_frame.keys()):
            frame_dets = by_frame[frame_key]
            used_idx_in_frame: set[int] = set()
            for det in frame_dets:
                det_has_sf = det.has_sface or _has_sface_signal(det.descriptor)
                best_ci: Optional[int] = None
                best_sim = -1.0
                for ci, cl_data in enumerate(raw_clusters):
                    if ci in used_idx_in_frame:
                        continue
                    rep_det = cl_data["members"][0]
                    sim, thresh = _pair_similarity_and_threshold(
                        det.descriptor,
                        det_has_sf,
                        cl_data["centroid"],
                        cl_data["has_sface"],
                        default_appearance_thresh=self.similarity_threshold,
                    )
                    # Stricter Pass-1 threshold (+0.03) avoids poisoning centroids; Pass-2 cleanly merges exact cast
                    if sim >= min(0.95, thresh + 0.03) and sim > best_sim:
                        best_sim = sim
                        best_ci = ci

                if best_ci is not None:
                    cl_data = raw_clusters[best_ci]
                    cl_data["members"].append(det)
                    cl_data["frame_keys"].add(frame_key)
                    cl_data["has_sface"] = cl_data["has_sface"] or det_has_sf
                    used_idx_in_frame.add(best_ci)
                    dim = len(det.descriptor)
                    cl_data["centroid"] = _normalize_vector([
                        sum(m.descriptor[k] for m in cl_data["members"]) / len(cl_data["members"])
                        for k in range(dim)
                    ])
                else:
                    raw_clusters.append({
                        "members": [det],
                        "frame_keys": {frame_key},
                        "centroid": list(det.descriptor),
                        "has_sface": det_has_sf,
                    })
                    used_idx_in_frame.add(len(raw_clusters) - 1)

        # Pass 2: Average-linkage agglomerative clustering with strict same-frame cannot-link
        raw_clusters = self._agglomerative_merge_clusters(raw_clusters, detections)

        # Finalize canonical char_XX records deterministically sorted by first appearance
        raw_clusters.sort(key=lambda c: min(m.timestamp for m in c["members"]))
        clusters: List[PersistentCharacter] = []
        for idx, cl_data in enumerate(raw_clusters, start=1):
            new_key = f"char_{idx:02d}"
            members: List[CharacterDetection] = cl_data["members"]
            dim = len(members[0].descriptor)
            centroid = _normalize_vector([
                sum(m.descriptor[k] for m in members) / len(members)
                for k in range(dim)
            ])
            scene_indices = sorted({m.scene_index for m in members})
            for m in members:
                m.assigned_char_id = new_key
            clusters.append(
                PersistentCharacter(
                    character_key=new_key,
                    appearance_count=len(members),
                    scene_indices=scene_indices,
                    centroid_descriptor=centroid,
                    thumbnail_path=members[0].frame_path,
                    first_seen_time=min(m.timestamp for m in members),
                    last_seen_time=max(m.timestamp for m in members),
                )
            )

        # Build per-scene character & lip-motion summary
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

        # Bind Whisper dialogue turns to visible characters using burst lip motion in duo/group shots
        cluster_map = {c.character_key: c for c in clusters}
        if turns:
            for turn in turns:
                t_start = float(getattr(turn, "start_time", turn.get("start_time", 0.0) if isinstance(turn, dict) else 0.0))
                t_end = float(getattr(turn, "end_time", turn.get("end_time", 0.0) if isinstance(turn, dict) else 0.0))
                spk = str(getattr(turn, "speaker_label", turn.get("speaker_label", "Speaker 1") if isinstance(turn, dict) else "Speaker 1"))

                matching_scenes: List[int] = []
                if scene_windows:
                    for sc_idx, (w0, w1) in scene_windows.items():
                        # Require real overlap (>=0.15s) to stop boundary speaker bleed
                        if (min(w1, t_end) - max(w0, t_start)) >= 0.15 and sc_idx in scene_char_summary:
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
                        # Prefer short burst lip-region motion from video pipe when available
                        m_map = dict(sc_info["motion_by_char"])
                        if video_path is not None and video_path.exists():
                            sc_dets = dets_by_scene.get(sc_idx, [])
                            burst_scores = measure_burst_lip_motion_for_turn(
                                video_path, t_start, t_end, sc_dets
                            )
                            for cid, b_sc in burst_scores.items():
                                if b_sc > 0.0:
                                    m_map[cid] = b_sc
                                    sc_info["motion_by_char"][cid] = max(sc_info["motion_by_char"].get(cid, 0.0), b_sc)
                        target_cid = max(cids, key=lambda cid: m_map.get(cid, 0.0))
                        vote = 0.72 if m_map.get(target_cid, 0.0) > 0.05 else 0.35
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
        video_path: Optional[Path] = None,
    ) -> Tuple[List[PersistentCharacter], Dict[int, Dict[str, Any]]]:
        """Run cross-scene character detection, 2-pass Re-ID clustering, and lip-motion speaker linking."""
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
            video_path=video_path,
        )
