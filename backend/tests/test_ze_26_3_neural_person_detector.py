"""ZE-26.3 Verification: Neural YuNet/SFace + Anime ONNX detection eliminates YCrCb fire/wall false positives."""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from app.services.character_reid import (
    CharacterReIDEngine,
    _cosine_similarity,
    detect_character_candidates_in_frame,
    extract_character_descriptor,
)
from app.services.neural_person_detector import (
    NeuralFaceDetection,
    detect_faces_neural,
)
from app.services.subject_tracker import SubjectTracker


def test_fire_and_wooden_wall_produce_zero_false_face_detections(tmp_path: Path) -> None:
    """Scenes with skin-chroma orange fire or flat wooden/peach walls must not trigger fake faces."""
    wall = np.full((360, 640, 3), (125, 165, 225), dtype=np.uint8)
    # Add irregular flame/curtain texture inside skin YCrCb range (cr=150, cb=95)
    pts = np.array([[180, 320], [220, 120], [250, 210], [290, 90], [340, 300]], dtype=np.int32)
    cv2.fillPoly(wall, [pts], (60, 125, 240))
    wall_p = tmp_path / "fire_wall.jpg"
    cv2.imwrite(str(wall_p), wall)

    assert detect_character_candidates_in_frame(wall_p, scene_index=0, timestamp=1.0) == []
    tracker = SubjectTracker()
    dets = tracker.detect_subjects_in_frame(wall, timestamp=1.0, source_w=640, source_h=360)
    assert all(d.category != "face" for d in dets)


def test_yunet_and_sface_detect_and_separate_real_human_presenters() -> None:
    alex_p = Path(__file__).resolve().parents[1] / "app" / "voice_studio" / "assets" / "presenters" / "alex_studio.png"
    maya_p = Path(__file__).resolve().parents[1] / "app" / "voice_studio" / "assets" / "presenters" / "maya_creator.png"
    if not alex_p.exists() or not maya_p.exists():
        return

    alex_img = cv2.imread(str(alex_p))
    maya_img = cv2.imread(str(maya_p))
    a_faces = detect_faces_neural(alex_img, allow_structural_fallback=False)
    m_faces = detect_faces_neural(maya_img, allow_structural_fallback=False)
    assert len(a_faces) >= 1 and a_faces[0].detector_kind == "yunet_human"
    assert len(m_faces) >= 1 and m_faces[0].detector_kind == "yunet_human"

    d_alex = extract_character_descriptor(alex_img, a_faces[0].bbox, face_det=a_faces[0])
    d_maya = extract_character_descriptor(maya_img, m_faces[0].bbox, face_det=m_faces[0])
    assert len(d_alex) == 192
    assert len(d_maya) == 192
    # Distinct SFace facial identities must stay clearly below merge threshold
    assert _cosine_similarity(d_alex, d_maya) < 0.72


def test_anime_hair_face_identity_separates_identical_robe_uniforms() -> None:
    """Two characters wearing the exact same black Mashle robe must stay distinct via hair/head cues."""
    img_a = np.full((320, 240, 3), 230, dtype=np.uint8)
    img_b = np.full((320, 240, 3), 230, dtype=np.uint8)
    same_black_robe = (28, 25, 25)
    for img, hair_bgr in ((img_a, (35, 35, 45)), (img_b, (40, 210, 245))):
        # Hair crown + face + identical robe
        cv2.ellipse(img, (120, 62), (38, 34), 0, 0, 360, hair_bgr, -1)
        cv2.ellipse(img, (120, 74), (26, 26), 0, 0, 360, (170, 190, 225), -1)
        cv2.rectangle(img, (75, 102), (165, 260), same_black_robe, -1)

    det_a = NeuralFaceDetection(bbox=(92, 46, 56, 56), confidence=0.88, detector_kind="onnx_anime")
    det_b = NeuralFaceDetection(bbox=(92, 46, 56, 56), confidence=0.88, detector_kind="onnx_anime")
    v_a = extract_character_descriptor(img_a, det_a.bbox, face_det=det_a)
    v_b = extract_character_descriptor(img_b, det_b.bbox, face_det=det_b)
    assert _cosine_similarity(v_a, v_b) < 0.74
