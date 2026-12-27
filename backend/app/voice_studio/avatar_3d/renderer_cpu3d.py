"""CPU-Safe Articulated 3D Avatar Frame Renderer (ZE-21.1, isolated avatar_3d module).

Uses pure NumPy + OpenCV 3D perspective projection, Euler head/arm transforms, Lambert/Phong
directional studio lighting, viseme-driven jaw/mouth articulation, blinking eyelids, expressive
brows, and animated articulated hands/gestures. Runs 100% offline with zero GPU or browser dependency.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np

from app.voice_studio.avatar_3d.viseme_timeline import Avatar3DFrameState

AVATAR_3D_PRESETS: Dict[str, Dict[str, Any]] = {
    "neo_3d": {
        "name": "Neo 3D",
        "role": "3D Studio Host",
        "gender": "male",
        "default_kokoro_voice": "am_michael",
        "skin_bgr": (176, 198, 228),
        "hair_bgr": (38, 32, 28),
        "jacket_bgr": (132, 74, 42),
        "shirt_bgr": (228, 232, 238),
        "accent_bgr": (241, 102, 99),
        "bg_top_bgr": (34, 28, 26),
        "bg_bot_bgr": (16, 14, 18),
    },
    "aria_3d": {
        "name": "Aria 3D",
        "role": "3D Creator Host",
        "gender": "female",
        "default_kokoro_voice": "af_heart",
        "skin_bgr": (184, 206, 234),
        "hair_bgr": (42, 30, 58),
        "jacket_bgr": (148, 72, 162),
        "shirt_bgr": (240, 236, 245),
        "accent_bgr": (153, 211, 52),
        "bg_top_bgr": (40, 28, 44),
        "bg_bot_bgr": (16, 14, 24),
    },
    "zen_3d": {
        "name": "Zen 3D",
        "role": "3D Stylized Host",
        "gender": "female",
        "default_kokoro_voice": "af_nova",
        "skin_bgr": (196, 214, 236),
        "hair_bgr": (155, 105, 58),
        "jacket_bgr": (68, 76, 98),
        "shirt_bgr": (44, 48, 62),
        "accent_bgr": (195, 225, 78),
        "bg_top_bgr": (26, 30, 42),
        "bg_bot_bgr": (12, 14, 22),
    },
}


def _rot_matrix(pitch: float, yaw: float, roll: float) -> np.ndarray:
    cx, sx = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cz, sz = math.cos(roll), math.sin(roll)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float32)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float32)
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float32)
    return rz @ ry @ rx


def _shade_color(base_bgr: Tuple[int, int, int], normal: np.ndarray, light_dir: np.ndarray, rim: float = 0.0) -> Tuple[int, int, int]:
    n = normal / max(1e-5, float(np.linalg.norm(normal)))
    diff = max(0.0, float(np.dot(n, light_dir)))
    ambient = 0.42
    spec = math.pow(max(0.0, float(n[2]) * 0.6 + diff * 0.4), 10) * 0.22
    intensity = ambient + 0.58 * diff + spec + rim
    return tuple(int(max(0, min(255, round(c * intensity)))) for c in base_bgr)  # type: ignore[return-value]


def _make_background(width: int, height: int, top_bgr: Tuple[int, int, int], bot_bgr: Tuple[int, int, int], accent_bgr: Tuple[int, int, int]) -> np.ndarray:
    ys = np.linspace(0.0, 1.0, height, dtype=np.float32).reshape(height, 1, 1)
    top = np.array(top_bgr, dtype=np.float32).reshape(1, 1, 3)
    bot = np.array(bot_bgr, dtype=np.float32).reshape(1, 1, 3)
    img = (top * (1.0 - ys) + bot * ys)
    # Soft radial studio key-light halo behind head
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dx = (xx - width * 0.5) / max(1.0, width * 0.46)
    dy = (yy - height * 0.36) / max(1.0, height * 0.46)
    glow = np.clip(1.0 - (dx * dx + dy * dy), 0.0, 1.0) ** 2.2
    acc = np.array(accent_bgr, dtype=np.float32).reshape(1, 1, 3)
    img = np.clip(img + glow[:, :, None] * (acc * 0.20 + 18.0), 0, 255).astype(np.uint8)
    return img


def render_3d_avatar_frame(
    state: Avatar3DFrameState,
    width: int,
    height: int,
    preset_id: str = "neo_3d",
    base_bg: np.ndarray | None = None,
    silent_observer: bool = False,
) -> np.ndarray:
    """Render one studio-shaded articulated 3D avatar frame."""
    preset = AVATAR_3D_PRESETS.get(preset_id, AVATAR_3D_PRESETS["neo_3d"])
    skin: Tuple[int, int, int] = preset["skin_bgr"]
    hair: Tuple[int, int, int] = preset["hair_bgr"]
    jacket: Tuple[int, int, int] = preset["jacket_bgr"]
    shirt: Tuple[int, int, int] = preset["shirt_bgr"]
    accent: Tuple[int, int, int] = preset["accent_bgr"]
    is_female = preset["gender"] == "female"

    frame = (
        base_bg.copy()
        if base_bg is not None
        else _make_background(width, height, preset["bg_top_bgr"], preset["bg_bot_bgr"], accent)
    )

    scale = min(width, height)
    focal = scale * 1.95
    cam_z = 3.2
    cx, cy = width * 0.5, height * 0.45

    def project(pt: np.ndarray) -> Tuple[int, int, float]:
        z = max(0.4, cam_z - float(pt[2]))
        sx = int(round(cx + (float(pt[0]) * focal) / z))
        sy = int(round(cy - (float(pt[1]) * focal) / z))
        return sx, sy, float(pt[2])

    light_dir = np.array([0.42, 0.55, 0.72], dtype=np.float32)
    light_dir /= float(np.linalg.norm(light_dir))

    # Subtle breathing offset
    breath_y = 0.018 * math.sin(state.time_sec * 1.9) + 0.012 * state.rms
    head_rot = _rot_matrix(state.head_pitch, state.head_yaw, state.head_roll)
    head_pivot = np.array([0.0, 0.08 + breath_y, 0.0], dtype=np.float32)

    def head_pt(x: float, y: float, z: float) -> Tuple[int, int, float]:
        local = np.array([x, y, z], dtype=np.float32)
        world = head_pivot + (head_rot @ local)
        return project(world)

    # 1. Back hair volume (for female / layered silhouettes)
    if is_female:
        bh_x, bh_y, _ = head_pt(0.0, 0.02, -0.18)
        cv2.ellipse(
            frame,
            (bh_x, bh_y + int(scale * 0.05)),
            (int(scale * 0.255), int(scale * 0.305)),
            math.degrees(state.head_roll) * 0.4,
            0,
            360,
            _shade_color(hair, np.array([-0.2, 0.1, 0.4], dtype=np.float32), light_dir),
            -1,
            cv2.LINE_AA,
        )

    # 2. 3D Shaded Torso / Shoulders / Lapels
    sh_l = project(np.array([-0.46, -0.34 + breath_y * 0.6, -0.05], dtype=np.float32))
    sh_r = project(np.array([0.46, -0.34 + breath_y * 0.6, -0.05], dtype=np.float32))
    hip_l = project(np.array([-0.52, -0.96, -0.02], dtype=np.float32))
    hip_r = project(np.array([0.52, -0.96, -0.02], dtype=np.float32))
    torso_poly = np.array([sh_l[:2], sh_r[:2], hip_r[:2], hip_l[:2]], dtype=np.int32)
    cv2.fillConvexPoly(
        frame,
        torso_poly,
        _shade_color(jacket, np.array([0.12, 0.25, 0.92], dtype=np.float32), light_dir),
        cv2.LINE_AA,
    )
    # Shoulder round caps for smooth 3D volume
    for sh_pt, nx in ((sh_l, -0.35), (sh_r, 0.35)):
        cv2.circle(
            frame,
            sh_pt[:2],
            max(8, int(scale * 0.12)),
            _shade_color(jacket, np.array([nx, 0.42, 0.84], dtype=np.float32), light_dir),
            -1,
            cv2.LINE_AA,
        )
    # Inner shirt collar V-shape
    nk_l = project(np.array([-0.14, -0.26 + breath_y * 0.7, 0.06], dtype=np.float32))
    nk_r = project(np.array([0.14, -0.26 + breath_y * 0.7, 0.06], dtype=np.float32))
    nk_b = project(np.array([0.0, -0.58 + breath_y * 0.5, 0.10], dtype=np.float32))
    cv2.fillConvexPoly(
        frame,
        np.array([nk_l[:2], nk_r[:2], nk_b[:2]], dtype=np.int32),
        _shade_color(shirt, np.array([0.0, 0.22, 0.97], dtype=np.float32), light_dir),
        cv2.LINE_AA,
    )

    # 3. Articulated 3D Arms & Expressive Hands (Real Gesture Motion!)
    for side, raise_val in ((-1.0, state.left_hand_raise), (1.0, state.right_hand_raise)):
        wave_off = state.gesture_wave * 0.08 * side
        shoulder_w = np.array([side * 0.44, -0.35 + breath_y * 0.6, 0.02], dtype=np.float32)
        elbow_w = np.array([side * (0.48 - 0.08 * raise_val), -0.68 + 0.16 * raise_val, 0.16 * raise_val], dtype=np.float32)
        wrist_w = np.array([side * (0.38 - 0.14 * raise_val) + wave_off, -0.56 + 0.42 * raise_val, 0.28 + 0.22 * raise_val], dtype=np.float32)

        p_sh = project(shoulder_w)[:2]
        p_el = project(elbow_w)[:2]
        p_wr = project(wrist_w)[:2]
        arm_col = _shade_color(jacket, np.array([side * 0.3, 0.25, 0.9], dtype=np.float32), light_dir)
        arm_thick = max(6, int(scale * 0.085))
        cv2.line(frame, p_sh, p_el, arm_col, arm_thick, cv2.LINE_AA)
        cv2.line(frame, p_el, p_wr, arm_col, max(5, int(arm_thick * 0.86)), cv2.LINE_AA)

        # Draw palm + curled fingers only when hand rises into frame
        if raise_val > 0.10 or p_wr[1] < height - 6:
            palm_r = max(5, int(scale * 0.052))
            palm_col = _shade_color(skin, np.array([side * 0.15, 0.35, 0.92], dtype=np.float32), light_dir)
            cv2.circle(frame, p_wr, palm_r, palm_col, -1, cv2.LINE_AA)
            # 3 expressive fingers fanning gently when emphasizing
            for fi in (-1, 0, 1):
                fang = -math.pi * 0.5 + side * (-0.28 + fi * 0.22) + state.gesture_wave * 0.18
                flen = palm_r * (1.25 if fi == 0 else 1.05)
                fx = int(round(p_wr[0] + math.cos(fang) * flen))
                fy = int(round(p_wr[1] + math.sin(fang) * flen))
                cv2.line(frame, p_wr, (fx, fy), palm_col, max(2, int(palm_r * 0.44)), cv2.LINE_AA)

    # 4. Neck cylinder shading
    neck_top = head_pt(0.0, -0.18, -0.02)[:2]
    neck_bot = project(np.array([0.0, -0.32 + breath_y * 0.6, -0.02], dtype=np.float32))[:2]
    cv2.line(
        frame,
        neck_top,
        neck_bot,
        _shade_color(skin, np.array([-0.15, -0.1, 0.85], dtype=np.float32), light_dir),
        max(10, int(scale * 0.135)),
        cv2.LINE_AA,
    )

    # 5. Sculpted 3D Head with layered sphere shading
    hx, hy, _ = head_pt(0.0, 0.08, 0.04)
    rx_px = max(14, int(scale * 0.215))
    ry_px = max(16, int(scale * 0.255))
    # Back silhouette shadow
    cv2.ellipse(
        frame,
        (hx, hy),
        (rx_px, ry_px),
        math.degrees(state.head_roll),
        0,
        360,
        _shade_color(skin, np.array([-0.45, -0.25, 0.55], dtype=np.float32), light_dir),
        -1,
        cv2.LINE_AA,
    )
    # Mid lit plane
    lx_off = int(rx_px * 0.10 + math.sin(state.head_yaw) * rx_px * 0.08)
    ly_off = int(-ry_px * 0.08)
    cv2.ellipse(
        frame,
        (hx + lx_off, hy + ly_off),
        (int(rx_px * 0.86), int(ry_px * 0.88)),
        math.degrees(state.head_roll),
        0,
        360,
        _shade_color(skin, np.array([0.22, 0.28, 0.93], dtype=np.float32), light_dir),
        -1,
        cv2.LINE_AA,
    )
    # Soft cheek / forehead specular highlight
    cv2.ellipse(
        frame,
        (hx + int(rx_px * 0.22), hy - int(ry_px * 0.22)),
        (int(rx_px * 0.34), int(ry_px * 0.28)),
        math.degrees(state.head_roll),
        0,
        360,
        _shade_color(skin, np.array([0.45, 0.55, 0.95], dtype=np.float32), light_dir, rim=0.06),
        -1,
        cv2.LINE_AA,
    )

    # 6. Top 3D Hair Crown
    crown_x, crown_y, _ = head_pt(0.0, 0.27, 0.05)
    cv2.ellipse(
        frame,
        (crown_x, crown_y),
        (int(rx_px * 1.06), int(ry_px * (0.48 if is_female else 0.40))),
        math.degrees(state.head_roll),
        180,
        360,
        _shade_color(hair, np.array([0.25, 0.55, 0.80], dtype=np.float32), light_dir),
        -1,
        cv2.LINE_AA,
    )

    # 7. Eyes with Irises, Catchlights & Real Blinking Eyelids
    eye_r = max(3, int(scale * 0.029))
    for side in (-1.0, 1.0):
        ex, ey, _ = head_pt(side * 0.125, 0.12, 0.22)
        if state.blink > 0.72:
            cv2.line(frame, (ex - eye_r, ey), (ex + eye_r, ey), hair, max(2, int(scale * 0.008)), cv2.LINE_AA)
        else:
            open_h = max(2, int(round(eye_r * 0.85 * (1.0 - state.blink * 0.85))))
            cv2.ellipse(frame, (ex, ey), (eye_r, open_h), 0, 0, 360, (242, 244, 248), -1, cv2.LINE_AA)
            iris_col = (120, 78, 42) if not is_female else (95, 118, 62)
            iris_r = max(2, int(eye_r * 0.58))
            cv2.circle(frame, (ex, ey), iris_r, iris_col, -1, cv2.LINE_AA)
            cv2.circle(frame, (ex, ey), max(1, int(iris_r * 0.52)), (22, 20, 26), -1, cv2.LINE_AA)
            # Specular catchlight dot
            cv2.circle(frame, (ex + max(1, iris_r // 2), ey - max(1, iris_r // 2)), max(1, iris_r // 3), (255, 255, 255), -1, cv2.LINE_AA)

        # Expressive Eyebrow Arch
        brow_y_off = 0.195 + state.brow_lift * 0.028
        bx_in, by_in, _ = head_pt(side * 0.06, brow_y_off + (0.006 if state.smile > 0.4 else -0.004), 0.23)
        bx_out, by_out, _ = head_pt(side * 0.185, brow_y_off - 0.006, 0.20)
        cv2.line(frame, (bx_in, by_in), (bx_out, by_out), hair, max(2, int(scale * 0.011)), cv2.LINE_AA)

    # 8. Soft 3D Nose Bridge Shadow
    nt_x, nt_y, _ = head_pt(0.0, 0.08, 0.26)
    nb_x, nb_y, _ = head_pt(0.0, 0.01, 0.28)
    nose_col = _shade_color(skin, np.array([-0.35, -0.15, 0.72], dtype=np.float32), light_dir)
    cv2.line(frame, (nt_x, nt_y), (nb_x, nb_y), nose_col, max(2, int(scale * 0.014)), cv2.LINE_AA)

    # 9. Viseme-Driven Mouth & Smile Articulation
    mx, my, _ = head_pt(0.0, -0.075, 0.25)
    mw = max(6, int(scale * (0.065 + 0.032 * state.mouth_wide + 0.016 * state.smile)))
    mh = max(2, int(scale * (0.008 + 0.045 * state.jaw_open)))
    lip_col = (102, 86, 178) if is_female else (92, 84, 148)
    if state.jaw_open < 0.10:
        # Expressive smiling/neutral closed curve
        smile_curve = int(scale * (0.018 * state.smile - 0.006))
        pts = np.array(
            [
                [mx - mw, my - smile_curve],
                [mx, my + max(1, smile_curve)],
                [mx + mw, my - smile_curve],
            ],
            dtype=np.int32,
        )
        cv2.polylines(frame, [pts], False, lip_col, max(2, int(scale * 0.012)), cv2.LINE_AA)
    else:
        mouth_w = int(mw * (0.72 if state.mouth_round > 0.5 else 1.0))
        cv2.ellipse(frame, (mx, my), (mouth_w, mh), 0, 0, 360, (44, 34, 48), -1, cv2.LINE_AA)
        # Upper teeth highlight on bright vowels / smiles
        if state.jaw_open > 0.22 and state.mouth_wide > 0.35:
            cv2.ellipse(frame, (mx, my - max(1, int(mh * 0.35))), (int(mouth_w * 0.72), max(1, int(mh * 0.28))), 0, 0, 180, (238, 240, 244), -1, cv2.LINE_AA)
        cv2.ellipse(frame, (mx, my), (mouth_w, mh), 0, 0, 360, lip_col, max(2, int(scale * 0.009)), cv2.LINE_AA)

    # 10. Audio-Reactive Studio Rim Border & Compact Live Pill
    border_thick = max(3, int(scale * (0.012 + 0.012 * state.rms)))
    cv2.rectangle(frame, (0, 0), (width - 1, height - 1), accent, border_thick)
    badge_label = "3D OBSERVER" if silent_observer else "3D HOST"
    if width >= 120:
        pill_h = max(18, int(scale * 0.095))
        pill_y0 = height - pill_h - max(6, border_thick)
        overlay = frame.copy()
        cv2.rectangle(overlay, (border_thick + 6, pill_y0), (width - border_thick - 6, height - border_thick - 4), (16, 18, 26), -1)
        cv2.addWeighted(overlay, 0.72, frame, 0.28, 0, frame)
        dot_col = (52, 211, 153) if state.is_speaking else (148, 163, 184)
        cv2.circle(frame, (border_thick + 16, pill_y0 + pill_h // 2), max(3, int(pill_h * 0.20)), dot_col, -1, cv2.LINE_AA)
        cv2.putText(
            frame,
            badge_label,
            (border_thick + 26, pill_y0 + pill_h // 2 + 4),
            cv2.FONT_HERSHEY_SIMPLEX,
            max(0.32, min(0.55, scale / 640.0)),
            (236, 240, 246),
            1,
            cv2.LINE_AA,
        )
    return frame
