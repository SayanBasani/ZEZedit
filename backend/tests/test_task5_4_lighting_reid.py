"""Task 5.4 tests: lighting-normalized character Re-ID across dark/bright scenes without collapsing distinct cast."""

from pathlib import Path

import cv2
import numpy as np

from app.services.character_reid import CharacterReIDEngine, detect_character_candidates_in_frame
from app.services.frame_sampler import SampledSceneStrip


def _draw_lit_person(path: Path, torso_bgr: tuple[int, int, int], brightness_scale: float) -> None:
    img = np.full((240, 320, 3), int(35 * brightness_scale), dtype=np.uint8)
    cx, hy = 160, 60
    skin = tuple(int(min(255, max(10, c * brightness_scale))) for c in (145, 168, 215))
    torso = tuple(int(min(255, max(10, c * brightness_scale))) for c in torso_bgr)
    cv2.ellipse(img, (cx, hy), (24, 28), 0, 0, 360, skin, -1)
    cv2.circle(img, (cx - 7, hy - 4), 3, (30, 30, 40), -1)
    cv2.circle(img, (cx + 7, hy - 4), 3, (30, 30, 40), -1)
    cv2.line(img, (cx - 6, hy + 10), (cx + 6, hy + 10), (45, 45, 90), 2)
    cv2.rectangle(img, (cx - 34, hy + 30), (cx + 34, hy + 128), torso, -1)
    cv2.imwrite(str(path), img)


def test_lighting_normalized_reid_matches_same_character_across_brightness_shifts(tmp_path: Path):
    f_bright = tmp_path / "bright.jpg"
    f_shadow = tmp_path / "shadow.jpg"
    f_other = tmp_path / "other.jpg"

    blue_outfit = (210, 85, 35)
    red_outfit = (35, 45, 220)

    _draw_lit_person(f_bright, blue_outfit, brightness_scale=1.15)
    _draw_lit_person(f_shadow, blue_outfit, brightness_scale=0.55)
    _draw_lit_person(f_other, red_outfit, brightness_scale=1.0)

    assert len(detect_character_candidates_in_frame(f_bright, 0, 1.0)) == 1
    assert len(detect_character_candidates_in_frame(f_shadow, 1, 5.0)) == 1
    assert len(detect_character_candidates_in_frame(f_other, 2, 10.0)) == 1

    strips = [
        SampledSceneStrip(0, 0.0, 3.0, [1.0], [str(f_bright)]),
        SampledSceneStrip(1, 4.0, 7.0, [5.0], [str(f_shadow)]),
        SampledSceneStrip(2, 9.0, 12.0, [10.0], [str(f_other)]),
    ]
    engine = CharacterReIDEngine()
    chars, scene_map = engine.analyze_scene_strips(strips)

    # Bright and shadow appearances of blue_outfit must unify into 1 ID, while red_outfit remains distinct
    assert len(chars) == 2
    assert scene_map[0]["character_ids"] == scene_map[1]["character_ids"]
    assert scene_map[2]["character_ids"] != scene_map[0]["character_ids"]
