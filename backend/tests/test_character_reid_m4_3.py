"""Tests for Task 4.3: Cross-scene Character Re-ID (with/without voice) & speaker-face linking."""

from pathlib import Path
from types import SimpleNamespace
from typing import Optional, Tuple

import cv2
import numpy as np

from app.services.character_reid import CharacterReIDEngine, detect_character_candidates_in_frame
from app.services.frame_sampler import SampledSceneStrip


def _draw_person(
    img: np.ndarray,
    cx: int,
    head_y: int,
    torso_bgr: Tuple[int, int, int],
    skin_bgr: Tuple[int, int, int] = (145, 168, 215),  # YCrCb skin range
) -> None:
    """Draw a textured synthetic person (skin head + distinct outfit torso) in BGR."""
    # Textured head ellipse
    cv2.ellipse(img, (cx, head_y), (22, 26), 0, 0, 360, skin_bgr, -1)
    # Eyes/mouth texture so std > 6.0 (passes wall filter)
    cv2.circle(img, (cx - 7, head_y - 4), 3, (35, 35, 45), -1)
    cv2.circle(img, (cx + 7, head_y - 4), 3, (35, 35, 45), -1)
    cv2.line(img, (cx - 6, head_y + 10), (cx + 6, head_y + 10), (50, 50, 95), 2)
    # Distinct outfit torso below head
    cv2.rectangle(img, (cx - 32, head_y + 28), (cx + 32, head_y + 120), torso_bgr, -1)


def _save_scene_frame(path: Path, people: list[Tuple[int, Tuple[int, int, int]]], mouth_shift: Optional[int] = None) -> None:
    img = np.full((240, 420, 3), 38, dtype=np.uint8)
    for idx, (cx, torso) in enumerate(people):
        y_off = 55 + (mouth_shift if (mouth_shift and idx == 0) else 0)
        _draw_person(img, cx, y_off, torso)
    cv2.imwrite(str(path), img)


def test_cross_scene_reid_with_and_without_voice(tmp_path: Path) -> None:
    blue_jacket = (210, 80, 30)
    green_hoodie = (40, 195, 55)
    red_coat = (45, 45, 225)

    # Scene 0 (0-4s): Duo (Alpha + Beta)
    s0_f1 = tmp_path / "s0_1.jpg"
    s0_f2 = tmp_path / "s0_2.jpg"
    _save_scene_frame(s0_f1, [(120, blue_jacket), (300, green_hoodie)], mouth_shift=0)
    _save_scene_frame(s0_f2, [(120, blue_jacket), (300, green_hoodie)], mouth_shift=8)

    # Scene 1 (4-8s): Scenery only (0 people, silent)
    s1_f1 = tmp_path / "s1_1.jpg"
    _save_scene_frame(s1_f1, [])

    # Scene 2 (8-12s): Solo Alpha WITHOUT voice (silent scene!)
    s2_f1 = tmp_path / "s2_1.jpg"
    _save_scene_frame(s2_f1, [(210, blue_jacket)])

    # Scene 3 (12-16s): Solo Beta WITH voice (Speaker 2)
    s3_f1 = tmp_path / "s3_1.jpg"
    _save_scene_frame(s3_f1, [(210, green_hoodie)])

    # Scene 4 (16-20s): Group (Alpha + Beta + Gamma) non-contiguous return
    s4_f1 = tmp_path / "s4_1.jpg"
    _save_scene_frame(s4_f1, [(80, blue_jacket), (210, green_hoodie), (340, red_coat)])

    # Verify scenery frame does NOT produce false character detections
    assert detect_character_candidates_in_frame(s1_f1, scene_index=1, timestamp=6.0) == []

    strips = [
        SampledSceneStrip(0, 0.0, 4.0, [1.0, 3.0], [str(s0_f1), str(s0_f2)]),
        SampledSceneStrip(1, 4.0, 8.0, [6.0], [str(s1_f1)]),
        SampledSceneStrip(2, 8.0, 12.0, [10.0], [str(s2_f1)]),
        SampledSceneStrip(3, 12.0, 16.0, [14.0], [str(s3_f1)]),
        SampledSceneStrip(4, 16.0, 20.0, [18.0], [str(s4_f1)]),
    ]
    turns = [
        SimpleNamespace(start_time=0.5, end_time=3.5, speaker_label="Speaker 1", text="Hey listen to me"),
        SimpleNamespace(start_time=12.5, end_time=15.5, speaker_label="Speaker 2", text="I understand"),
    ]

    engine = CharacterReIDEngine(similarity_threshold=0.78)
    chars, scene_map = engine.analyze_scene_strips(strips, turns=turns)

    # Exactly 3 unique characters across the 5 scenes (Alpha, Beta, Gamma)
    assert len(chars) == 3
    assert 1 not in scene_map  # Scenery scene stayed clean

    # Scene 0 is duo, Scene 2 is solo, Scene 3 is solo, Scene 4 is group
    assert scene_map[0]["interaction_mode"] == "duo"
    assert scene_map[2]["interaction_mode"] == "solo"
    assert scene_map[3]["interaction_mode"] == "solo"
    assert scene_map[4]["interaction_mode"] == "group"

    # Same-frame distinctness: Scene 0 has 2 distinct IDs, Scene 4 has 3 distinct IDs
    assert len(set(scene_map[0]["character_ids"])) == 2
    assert len(set(scene_map[4]["character_ids"])) == 3

    # Silent Scene 2 (Alpha) matches one of the characters from Scene 0 AND Scene 4!
    alpha_id = scene_map[2]["character_ids"][0]
    beta_id = scene_map[3]["character_ids"][0]
    assert alpha_id != beta_id
    assert alpha_id in scene_map[0]["character_ids"]
    assert alpha_id in scene_map[4]["character_ids"]
    assert beta_id in scene_map[0]["character_ids"]
    assert beta_id in scene_map[4]["character_ids"]

    # Speaker binding: Alpha got Speaker 1 (higher motion in Scene 0), Beta got Speaker 2 (solo in Scene 3)
    char_by_id = {c.character_key: c for c in chars}
    assert char_by_id[alpha_id].dominant_speaker == "Speaker 1"
    assert char_by_id[beta_id].dominant_speaker == "Speaker 2"
