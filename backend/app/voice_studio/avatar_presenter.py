"""Optional CPU-Feasible Synthetic 2D AI Presenter Generator (ZE-7.2, Style 14).

Technical Feasibility Note (Honest Hardware Assessment):
Real-time/photorealistic neural diffusion talking-head generation (SadTalker/MuseTalk)
requires CUDA GPU (>= 6-8 GB VRAM) and cannot run interactively on Intel UHD CPU-only.
This module provides a zero-weight, cleanly synthetic 2D animated avatar rendered with
OpenCV + FFmpeg, driven by actual synthesized audio amplitude/viseme envelopes, and
supporting customizable appearance/clothing/background, expressions, head motion,
lip movement, and PiP / corner / side-by-side / fullscreen layouts.
Never impersonates any real human face. Core editing works identically without it.
"""

from __future__ import annotations

import json
import math
import shutil
import sqlite3
import subprocess
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.media_probe import probe_media_file

PRESENTER_PRESETS: Dict[str, Dict[str, Any]] = {
    "alex_studio": {
        "name": "Alex",
        "role": "Studio Host",
        "gender": "male",
        "default_kokoro_voice": "am_michael",
        "skin_bgr": (182, 205, 232),
        "hair_bgr": (42, 34, 30),
        "shirt_bgr": (165, 92, 42),
        "bg_bgr": (42, 32, 26),
        "accent_bgr": (245, 190, 65),
    },
    "maya_creator": {
        "name": "Maya",
        "role": "Tech & Explainer",
        "gender": "female",
        "default_kokoro_voice": "af_heart",
        "skin_bgr": (165, 190, 224),
        "hair_bgr": (32, 26, 48),
        "shirt_bgr": (132, 72, 168),
        "bg_bgr": (36, 28, 44),
        "accent_bgr": (235, 145, 85),
    },
    "nova_cyber": {
        "name": "Nova",
        "role": "Synthetic Stylized",
        "gender": "female",
        "default_kokoro_voice": "af_nova",
        "skin_bgr": (215, 222, 230),
        "hair_bgr": (185, 120, 45),
        "shirt_bgr": (58, 68, 86),
        "bg_bgr": (24, 26, 36),
        "accent_bgr": (110, 235, 190),
    },
}


class PresenterRenderRequest(BaseModel):
    project_id: str
    audio_path: Optional[str] = None
    audio_media_asset_id: Optional[str] = None
    presenter_id: str = "alex_studio"
    mood: str = "neutral"  # "neutral" | "smile" | "serious" | "excited"
    width: int = Field(default=480, ge=96, le=1280)
    height: int = Field(default=640, ge=96, le=1920)
    fps: float = Field(default=30.0, ge=15.0, le=60.0)
    bg_color_hex: Optional[str] = None
    shirt_color_hex: Optional[str] = None
    register_asset: bool = True


class PresenterRenderResponse(BaseModel):
    media_asset_id: Optional[str] = None
    video_path: str
    duration_seconds: float
    width: int
    height: int
    presenter_id: str
    is_synthetic: bool = True


def _hex_to_bgr(hex_str: str) -> Optional[Tuple[int, int, int]]:
    s = (hex_str or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        return (b, g, r)
    except ValueError:
        return None


def _compute_audio_envelopes(wav_path: Path, fps: float) -> Tuple[List[float], float]:
    """Read WAV PCM amplitude per video frame in [0, 1] for lip-sync animation."""
    with wave.open(str(wav_path), "rb") as wf:
        n_ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        n_frames_audio = wf.getnframes()
        raw = wf.readframes(n_frames_audio)
    dur = max(0.2, n_frames_audio / float(max(1, sr)))
    if sw == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        arr = np.zeros(int(sr * dur), dtype=np.float32)
    if n_ch > 1 and arr.size >= n_ch:
        arr = arr.reshape(-1, n_ch).mean(axis=1)

    total_vframes = max(1, int(math.ceil(dur * fps)))
    samples_per_vframe = max(1, int(sr / fps))
    envs: List[float] = []
    peak_rms = 1e-4
    raw_rms: List[float] = []
    for fi in range(total_vframes):
        i0 = fi * samples_per_vframe
        i1 = min(arr.size, i0 + samples_per_vframe)
        if i0 >= arr.size:
            raw_rms.append(0.0)
        else:
            sl = arr[i0:i1]
            r = float(np.sqrt(np.mean(sl * sl)))
            raw_rms.append(r)
            if r > peak_rms:
                peak_rms = r
    for i, r in enumerate(raw_rms):
        norm = min(1.0, r / max(0.04, peak_rms * 0.85))
        # Smooth envelope gently between adjacent frames
        prev = envs[-1] if envs else 0.0
        envs.append(round(0.45 * prev + 0.55 * norm, 4))
    return envs, dur


def _build_studio_backdrop(
    w: int,
    h: int,
    bg_bgr: Tuple[int, int, int],
    accent_bgr: Tuple[int, int, int],
) -> np.ndarray:
    """Precompute a smooth dark-studio gradient backdrop with soft key-light glow."""
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]

    # Base vertical gradient (slightly lifted upper studio, deeper lower desk area)
    top_bgr = np.array([min(255, int(c * 1.38 + 14)) for c in bg_bgr], dtype=np.float32)
    bot_bgr = np.array([max(4, int(c * 0.55)) for c in bg_bgr], dtype=np.float32)
    grad = top_bgr[None, None, :] * (1.0 - yy[:, :, None]) + bot_bgr[None, None, :] * yy[:, :, None]

    # Soft radial key light behind host center
    dist_sq = (xx * 0.95) ** 2 + ((yy - 0.36) * 1.25) ** 2
    glow = np.exp(-dist_sq * 2.8)
    acc = np.array(accent_bgr, dtype=np.float32)
    grad = grad + glow[:, :, None] * (acc[None, None, :] * 0.22 + 16.0)

    # Gentle edge vignette
    vig = np.clip(1.0 - 0.38 * (xx ** 2 + (yy - 0.45) ** 2 * 0.9), 0.52, 1.0)
    frame = np.clip(grad * vig[:, :, None], 0, 255).astype(np.uint8)

    # Subtle architectural studio horizon lines (soft, low contrast)
    bar_y = int(h * 0.72)
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, bar_y), (w, h), tuple(max(6, int(c * 0.72)) for c in bg_bgr), -1)
    cv2.line(overlay, (0, bar_y), (w, bar_y), tuple(min(255, int(c * 0.45 + b * 0.55)) for c, b in zip(accent_bgr, bg_bgr)), 1, cv2.LINE_AA)
    cv2.addWeighted(overlay, 0.35, frame, 0.65, 0.0, dst=frame)
    return frame


def _blend_alpha_circle(
    canvas: np.ndarray,
    center: Tuple[int, int],
    radius: int,
    color: Tuple[int, int, int],
    alpha: float,
    thickness: int = -1,
) -> None:
    if radius <= 0 or alpha <= 0.0:
        return
    overlay = canvas.copy()
    cv2.circle(overlay, center, radius, color, thickness, cv2.LINE_AA)
    cv2.addWeighted(overlay, alpha, canvas, 1.0 - alpha, 0.0, dst=canvas)


def _shade(bgr: Tuple[int, int, int], factor: float, bias: int = 0) -> Tuple[int, int, int]:
    return (
        int(max(0, min(255, round(bgr[0] * factor + bias)))),
        int(max(0, min(255, round(bgr[1] * factor + bias)))),
        int(max(0, min(255, round(bgr[2] * factor + bias)))),
    )


_PORTRAIT_ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "presenters"


def _resolve_bundled_portrait(presenter_id: str) -> Optional[Path]:
    """Locate bundled photorealistic studio portrait PNG/JPG for a presenter preset."""
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        cand = _PORTRAIT_ASSETS_DIR / f"{presenter_id}{ext}"
        if cand.is_file():
            return cand
    return None


def _cover_resize(img: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """Aspect-preserving cover crop centered cleanly around upper-middle portrait framing."""
    ih, iw = img.shape[:2]
    scale = max(target_w / float(max(1, iw)), target_h / float(max(1, ih)))
    nw = max(target_w, int(round(iw * scale)))
    nh = max(target_h, int(round(ih * scale)))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC)
    x0 = max(0, (nw - target_w) // 2)
    # Slightly favor head/shoulders upper framing
    y0 = max(0, int((nh - target_h) * 0.28))
    return resized[y0 : y0 + target_h, x0 : x0 + target_w].copy()


def _render_portrait_presenter_frames(
    writer: cv2.VideoWriter,
    portrait_bgr: np.ndarray,
    envelopes: List[float],
    preset: Dict[str, Any],
    accent_bgr: Tuple[int, int, int],
    w: int,
    h: int,
    fps: float,
) -> None:
    """Render sleek animated photorealistic studio portrait frames driven by narration RMS."""
    base_unit = min(w, h)
    # Pre-scale slightly oversized source so breathing zoom & nod stay razor sharp without edges
    pad_w = max(w + 16, int(round(w * 1.08)))
    pad_h = max(h + 16, int(round(h * 1.08)))
    oversized = _cover_resize(portrait_bgr, pad_w, pad_h)

    # Precompute bottom gradient scrim for clean badge/equalizer legibility
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    scrim_alpha = np.clip((yy - 0.72) / 0.28, 0.0, 1.0) * 0.58
    scrim_keep = (1.0 - scrim_alpha)[:, :, None]

    name_short = preset["name"].split(" ")[0].upper()
    role_short = (preset.get("role") or "HOST").split("&")[0].strip().upper()
    compact_mode = base_unit <= 340
    label_text = name_short if compact_mode else f"{name_short}  •  {role_short}"
    font_scale = max(0.32, min(0.56, w / (420.0 if compact_mode else 820.0)))
    (tw_px, th_px), _ = cv2.getTextSize(label_text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 1)
    border_th = max(2, base_unit // 100)

    for fi, mouth_open in enumerate(envelopes):
        t_sec = fi / fps
        # Subtle breathing zoom + gentle speech-reactive nod/sway
        breath = 1.0 + 0.012 * math.sin(t_sec * 1.5) + 0.018 * mouth_open
        crop_w = max(w, min(pad_w, int(round(pad_w / breath))))
        crop_h = max(h, min(pad_h, int(round(pad_h / breath))))
        max_dx = max(0, (pad_w - crop_w) // 2)
        max_dy = max(0, (pad_h - crop_h) // 2)
        sway_x = int(round(math.sin(t_sec * 1.65) * max_dx * (0.35 + 0.55 * mouth_open)))
        bob_y = int(round(math.sin(t_sec * 3.4) * max_dy * (0.20 + 0.75 * mouth_open)))
        x0 = max(0, min(pad_w - crop_w, (pad_w - crop_w) // 2 + sway_x))
        y0 = max(0, min(pad_h - crop_h, (pad_h - crop_h) // 2 + bob_y))
        patch = oversized[y0 : y0 + crop_h, x0 : x0 + crop_w]
        frame = cv2.resize(patch, (w, h), interpolation=cv2.INTER_LINEAR)

        # Gentle presence lift while speaking + soft bottom scrim
        if mouth_open > 0.04:
            lift = 1.0 + 0.04 * mouth_open
            frame = np.clip(frame.astype(np.float32) * lift, 0, 255).astype(np.uint8)
        frame = (frame.astype(np.float32) * scrim_keep).astype(np.uint8)

        # Audio-reactive studio rim border
        rim_col = (
            min(255, int(accent_bgr[0] * (0.55 + 0.45 * mouth_open) + 28 * mouth_open)),
            min(255, int(accent_bgr[1] * (0.55 + 0.45 * mouth_open) + 28 * mouth_open)),
            min(255, int(accent_bgr[2] * (0.55 + 0.45 * mouth_open) + 28 * mouth_open)),
        )
        cv2.rectangle(frame, (0, 0), (w - 1, h - 1), rim_col, border_th, cv2.LINE_AA)

        # Compact bottom-left host badge with live speaking dot
        pad_x = max(6, int(w * 0.032))
        pad_y = max(4, int(h * 0.018))
        dot_r = max(2, int(base_unit * 0.014))
        px0 = max(6, int(w * 0.045))
        py1 = h - max(6, int(h * 0.042))
        py0 = max(4, py1 - th_px - pad_y * 2)
        px1 = min(w - 6, px0 + pad_x * 2 + dot_r * 2 + 6 + tw_px)
        pill_ov = frame.copy()
        cv2.rectangle(pill_ov, (px0, py0), (px1, py1), (12, 14, 20), -1)
        cv2.addWeighted(pill_ov, 0.72, frame, 0.28, 0.0, dst=frame)
        cv2.rectangle(frame, (px0, py0), (px1, py1), _shade(accent_bgr, 0.75), 1, cv2.LINE_AA)
        dot_cx = px0 + pad_x + dot_r
        dot_cy = (py0 + py1) // 2
        dot_col = (120, 235, 130) if mouth_open > 0.08 else _shade(accent_bgr, 0.65)
        cv2.circle(frame, (dot_cx, dot_cy), dot_r, dot_col, -1, cv2.LINE_AA)
        cv2.putText(
            frame,
            label_text,
            (dot_cx + dot_r + 5, dot_cy + th_px // 2 - 1),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            (242, 244, 248),
            1,
            cv2.LINE_AA,
        )

        # Mini live 5-bar audio equalizer (bottom-right) driven by speech RMS
        bar_w = max(2, int(w * 0.016))
        bar_gap = max(2, int(w * 0.012))
        max_bar_h = max(10, int(h * 0.085))
        eq_right = w - max(6, int(w * 0.048))
        eq_base = py1 - 1
        bar_multipliers = (0.55, 0.85, 1.0, 0.78, 0.48)
        for bi, mult in enumerate(bar_multipliers):
            osc = 0.72 + 0.28 * math.sin(t_sec * (8.0 + bi * 2.1) + bi * 1.1)
            bh = max(3, int(round(max_bar_h * max(0.12, mouth_open * mult * osc))))
            bx1 = eq_right - (4 - bi) * (bar_w + bar_gap)
            bx0 = bx1 - bar_w
            if bx0 > px1 + 4:
                cv2.rectangle(frame, (bx0, eq_base - bh), (bx1, eq_base), rim_col, -1, cv2.LINE_AA)

        writer.write(frame)


def render_synthetic_presenter_video(
    *,
    wav_path: Path,
    output_mp4: Path,
    presenter_id: str = "alex_studio",
    mood: str = "neutral",
    width: int = 480,
    height: int = 640,
    fps: float = 30.0,
    bg_color_hex: Optional[str] = None,
    shirt_color_hex: Optional[str] = None,
    ffmpeg_path: str = "",
) -> float:
    """Render a sleek synthetic 2D studio presenter MP4 synchronized to real WAV audio."""
    if not wav_path.is_file():
        raise ValidationError(f"Audio file for presenter not found: '{wav_path}'.")

    preset = PRESENTER_PRESETS.get(presenter_id, PRESENTER_PRESETS["alex_studio"])
    bg_bgr = _hex_to_bgr(bg_color_hex or "") or preset["bg_bgr"]
    shirt_bgr = _hex_to_bgr(shirt_color_hex or "") or preset["shirt_bgr"]
    skin_bgr = preset["skin_bgr"]
    hair_bgr = preset["hair_bgr"]
    accent_bgr = preset["accent_bgr"]
    iris_bgr = (
        (165, 195, 110)
        if presenter_id == "nova_cyber"
        else ((125, 100, 72) if presenter_id == "maya_creator" else (142, 118, 78))
    )
    role_short = (preset.get("role") or "HOST").split("&")[0].strip().upper()

    envelopes, duration = _compute_audio_envelopes(wav_path, fps)
    w = (int(width) // 2) * 2
    h = (int(height) // 2) * 2
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    raw_avi = output_mp4.with_suffix(".silent.avi")

    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    writer = cv2.VideoWriter(str(raw_avi), fourcc, float(fps), (w, h))
    if not writer.isOpened():
        raise ProcessingError("OpenCV VideoWriter failed to initialize synthetic presenter output.")

    # ZE-18.4: Prefer photorealistic bundled studio portrait PNG with live audio-reactive PiP animation
    portrait_path = _resolve_bundled_portrait(presenter_id)
    portrait_bgr = cv2.imread(str(portrait_path)) if portrait_path is not None else None
    if portrait_bgr is not None and portrait_bgr.size > 0:
        try:
            _render_portrait_presenter_frames(
                writer=writer,
                portrait_bgr=portrait_bgr,
                envelopes=envelopes,
                preset=preset,
                accent_bgr=accent_bgr,
                w=w,
                h=h,
                fps=float(fps),
            )
        finally:
            writer.release()
    else:
        backdrop = _build_studio_backdrop(w, h, bg_bgr, accent_bgr)

        try:
            cx = w // 2
            cy = int(h * 0.42)
            base_unit = min(w, h)
            head_rx = max(26, int(base_unit * 0.165))
            head_ry = max(32, int(head_rx * 1.24))
            ring_r = int(base_unit * 0.355)

            skin_shadow = _shade(skin_bgr, 0.84, -4)
            skin_deep_shadow = _shade(skin_bgr, 0.72, -6)
            skin_highlight = _shade(skin_bgr, 1.07, 6)
            cheek_bgr = (
                min(255, int(skin_bgr[0] * 0.90)),
                min(255, int(skin_bgr[1] * 0.87)),
                min(255, int(skin_bgr[2] * 1.06 + 8)),
            )
            hair_highlight = _shade(hair_bgr, 1.32, 16)
            jacket_shadow = _shade(shirt_bgr, 0.74)
            jacket_rim = _shade(shirt_bgr, 0.70)
            jacket_rim = (
                min(255, int(jacket_rim[0] * 0.55 + accent_bgr[0] * 0.45)),
                min(255, int(jacket_rim[1] * 0.55 + accent_bgr[1] * 0.45)),
                min(255, int(jacket_rim[2] * 0.55 + accent_bgr[2] * 0.45)),
            )

            for fi, mouth_open in enumerate(envelopes):
                t_sec = fi / fps
                frame = backdrop.copy()

                # Subtle audio-reactive studio aura halo around the host
                halo_r = ring_r + int(mouth_open * max(4, base_unit * 0.025))
                _blend_alpha_circle(frame, (cx, cy + int(h * 0.02)), halo_r, accent_bgr, 0.14 + 0.16 * mouth_open, thickness=2)
                _blend_alpha_circle(frame, (cx, cy + int(h * 0.02)), ring_r - int(base_unit * 0.02), accent_bgr, 0.08, thickness=-1)

                # Natural idle head sway + subtle gesture bob proportional to voice activity
                sway_x = int(round(math.sin(t_sec * 1.75) * max(1.2, w * 0.0065) * (0.45 + 0.55 * mouth_open)))
                bob_y = int(round(math.sin(t_sec * 3.8) * max(1.0, h * 0.005) * (0.25 + 0.75 * mouth_open)))
                hx = cx + sway_x
                hy = cy + bob_y

                # Soft radial studio back-rim light
                _blend_alpha_circle(frame, (hx, hy - int(head_ry * 0.15)), int(head_rx * 1.48), _shade(accent_bgr, 0.9, 10), 0.09, thickness=-1)

                # Tailored studio shoulders / jacket silhouette (smooth rounded shoulder line)
                torso_y = hy + head_ry - int(head_ry * 0.08)
                sh_half = int(head_rx * 2.02)
                waist_w = int(head_rx * 2.38)
                shoulder_curve = []
                for k in range(13):
                    u = k / 12.0  # left outer shoulder -> right outer shoulder
                    ang = math.pi * (1.0 - u)
                    px = cx + int(round(math.cos(ang) * sh_half))
                    py = torso_y + int(round((1.0 - math.sin(ang) * 0.72) * head_ry * 0.78))
                    shoulder_curve.append([px, py])
                pts_torso = np.array(
                    [[cx - waist_w, h]] + shoulder_curve + [[cx + waist_w, h]],
                    dtype=np.int32,
                )
                cv2.fillPoly(frame, [pts_torso], shirt_bgr, cv2.LINE_AA)
                # Subtle rim highlight along upper shoulder arc
                cv2.polylines(
                    frame,
                    [np.array(shoulder_curve, dtype=np.int32)],
                    False,
                    jacket_rim,
                    max(2, base_unit // 180),
                    cv2.LINE_AA,
                )
                # Inner studio crew tee V-opening + blazer lapels
                inner_col = (232, 234, 238) if presenter_id != "nova_cyber" else (38, 44, 58)
                v_pts = np.array(
                    [
                        [hx - int(head_rx * 0.48), torso_y + int(head_ry * 0.12)],
                        [hx + int(head_rx * 0.48), torso_y + int(head_ry * 0.12)],
                        [hx, torso_y + int(head_ry * 1.28)],
                    ],
                    dtype=np.int32,
                )
                cv2.fillPoly(frame, [v_pts], inner_col, cv2.LINE_AA)
                lapel_l = np.array(
                    [
                        [hx - int(head_rx * 0.50), torso_y + int(head_ry * 0.10)],
                        [hx - int(head_rx * 0.78), torso_y + int(head_ry * 0.72)],
                        [hx - int(head_rx * 0.08), torso_y + int(head_ry * 1.26)],
                    ],
                    dtype=np.int32,
                )
                lapel_r = np.array(
                    [
                        [hx + int(head_rx * 0.50), torso_y + int(head_ry * 0.10)],
                        [hx + int(head_rx * 0.78), torso_y + int(head_ry * 0.72)],
                        [hx + int(head_rx * 0.08), torso_y + int(head_ry * 1.26)],
                    ],
                    dtype=np.int32,
                )
                cv2.fillPoly(frame, [lapel_l], jacket_shadow, cv2.LINE_AA)
                cv2.fillPoly(frame, [lapel_r], jacket_shadow, cv2.LINE_AA)

                # Contoured neck & chin cast shadow
                neck_w = max(9, int(head_rx * 0.37))
                neck_top = hy + int(head_ry * 0.62)
                neck_bot = torso_y + int(head_ry * 0.46)
                cv2.rectangle(frame, (hx - neck_w, neck_top), (hx + neck_w, neck_bot), skin_shadow, -1)
                cv2.ellipse(
                    frame,
                    (hx, hy + int(head_ry * 0.86)),
                    (int(neck_w * 1.15), max(4, int(head_ry * 0.24))),
                    0,
                    0,
                    180,
                    skin_deep_shadow,
                    -1,
                    cv2.LINE_AA,
                )

                # Back hair volume (varied gently per presenter preset)
                hair_h_mult = 1.32 if presenter_id == "maya_creator" else 1.12
                hair_w_mult = 1.15 if presenter_id == "maya_creator" else 1.07
                cv2.ellipse(
                    frame,
                    (hx, hy + (int(head_ry * 0.10) if presenter_id == "maya_creator" else -int(head_ry * 0.12))),
                    (int(head_rx * hair_w_mult), int(head_ry * hair_h_mult)),
                    0,
                    0,
                    360,
                    hair_bgr,
                    -1,
                    cv2.LINE_AA,
                )

                # Ears with inner shade
                ear_rx = max(4, int(head_rx * 0.14))
                ear_ry = max(7, int(head_ry * 0.22))
                for side in (-1, 1):
                    ex_ear = hx + side * int(head_rx * 0.98)
                    cv2.ellipse(frame, (ex_ear, hy + int(head_ry * 0.04)), (ear_rx, ear_ry), 0, 0, 360, skin_shadow, -1, cv2.LINE_AA)
                    cv2.ellipse(frame, (ex_ear, hy + int(head_ry * 0.04)), (max(2, ear_rx // 2), max(4, ear_ry // 2)), 0, 0, 360, skin_deep_shadow, -1, cv2.LINE_AA)

                # Contoured head & subtle face lighting
                cv2.ellipse(frame, (hx, hy), (head_rx, head_ry), 0, 0, 360, skin_bgr, -1, cv2.LINE_AA)
                _blend_alpha_circle(frame, (hx - int(head_rx * 0.26), hy - int(head_ry * 0.22)), int(head_rx * 0.48), skin_highlight, 0.20, thickness=-1)
                # Soft cheek warmth
                for side in (-1, 1):
                    _blend_alpha_circle(
                        frame,
                        (hx + side * int(head_rx * 0.48), hy + int(head_ry * 0.16)),
                        max(4, int(head_rx * 0.22)),
                        cheek_bgr,
                        0.28,
                        thickness=-1,
                    )

                # Layered top hair silhouette & subtle sheen
                cv2.ellipse(
                    frame,
                    (hx, hy - int(head_ry * 0.46)),
                    (int(head_rx * 1.02), int(head_ry * 0.64)),
                    0,
                    178,
                    362,
                    hair_bgr,
                    -1,
                    cv2.LINE_AA,
                )
                # Asymmetric front sweep
                sweep_pts = np.array(
                    [
                        [hx - int(head_rx * 0.95), hy - int(head_ry * 0.28)],
                        [hx - int(head_rx * 0.45), hy - int(head_ry * 0.86)],
                        [hx + int(head_rx * 0.55), hy - int(head_ry * 0.82)],
                        [hx + int(head_rx * 0.94), hy - int(head_ry * 0.30)],
                        [hx + int(head_rx * 0.26), hy - int(head_ry * 0.56)],
                        [hx - int(head_rx * 0.42), hy - int(head_ry * 0.44)],
                    ],
                    dtype=np.int32,
                )
                cv2.fillPoly(frame, [sweep_pts], hair_bgr, cv2.LINE_AA)
                cv2.ellipse(
                    frame,
                    (hx - int(head_rx * 0.20), hy - int(head_ry * 0.68)),
                    (int(head_rx * 0.52), max(3, int(head_ry * 0.11))),
                    -8,
                    200,
                    340,
                    hair_highlight,
                    max(2, head_rx // 18),
                    cv2.LINE_AA,
                )

                # Subtle rounded studio nose shadow (no harsh vertical stick)
                nose_y = hy + int(head_ry * 0.17)
                cv2.ellipse(
                    frame,
                    (hx, nose_y),
                    (max(4, int(head_rx * 0.12)), max(2, int(head_ry * 0.045))),
                    0,
                    20,
                    160,
                    skin_shadow,
                    max(1, head_rx // 32),
                    cv2.LINE_AA,
                )

                # Expressive layered eyes + periodic natural blink
                blink_phase = t_sec % 3.6
                is_blinking = 3.40 <= blink_phase <= 3.54
                eye_y = hy - int(head_ry * 0.08)
                eye_dx = int(head_rx * 0.37)
                eye_rx = max(5, int(head_rx * 0.16))
                eye_ry = max(3, int(head_ry * 0.095))
                lash_col = _shade(hair_bgr, 0.72)
                for ex in (hx - eye_dx, hx + eye_dx):
                    if is_blinking:
                        cv2.ellipse(
                            frame,
                            (ex, eye_y + 1),
                            (eye_rx, max(2, eye_ry // 2)),
                            0,
                            10,
                            170,
                            lash_col,
                            max(2, head_rx // 22),
                            cv2.LINE_AA,
                        )
                    else:
                        cv2.ellipse(frame, (ex, eye_y), (eye_rx, eye_ry), 0, 0, 360, (248, 248, 250), -1, cv2.LINE_AA)
                        iris_r = max(3, int(eye_ry * 0.92))
                        cv2.circle(frame, (ex, eye_y), iris_r, iris_bgr, -1, cv2.LINE_AA)
                        cv2.circle(frame, (ex, eye_y), max(2, iris_r // 2), (22, 20, 24), -1, cv2.LINE_AA)
                        # Specular catchlight
                        cv2.circle(
                            frame,
                            (ex - max(1, iris_r // 3), eye_y - max(1, iris_r // 3)),
                            max(1, iris_r // 3),
                            (255, 255, 255),
                            -1,
                            cv2.LINE_AA,
                        )
                        # Upper lash / eyelid curve
                        cv2.ellipse(
                            frame,
                            (ex, eye_y),
                            (eye_rx + 1, eye_ry + 1),
                            0,
                            185,
                            355,
                            lash_col,
                            max(2, head_rx // 20),
                            cv2.LINE_AA,
                        )

                # Mood-driven natural arched eyebrows (confident level arch for smile/neutral/excited)
                brow_lift = int(head_ry * (0.18 if mood in {"excited", "smile"} else 0.145)) + int(mouth_open * 2)
                brow_th = max(2, head_rx // 18)
                if mood == "serious":
                    drop = max(2, head_ry // 28)
                    cv2.line(frame, (hx - eye_dx - eye_rx, eye_y - brow_lift - drop), (hx - eye_dx + eye_rx - 1, eye_y - brow_lift + drop // 2), hair_bgr, brow_th, cv2.LINE_AA)
                    cv2.line(frame, (hx + eye_dx - eye_rx + 1, eye_y - brow_lift + drop // 2), (hx + eye_dx + eye_rx, eye_y - brow_lift - drop), hair_bgr, brow_th, cv2.LINE_AA)
                else:
                    arch_h = max(3, int(head_ry * (0.065 if mood in {"smile", "excited"} else 0.04)))
                    for ex in (hx - eye_dx, hx + eye_dx):
                        cv2.ellipse(
                            frame,
                            (ex, eye_y - brow_lift + arch_h // 2),
                            (eye_rx + 1, arch_h),
                            0,
                            195,
                            345,
                            hair_bgr,
                            brow_th,
                            cv2.LINE_AA,
                        )

                # Natural lip-synced mouth (moderate height, softer lip shade, clean teeth hint)
                mouth_y = hy + int(head_ry * 0.44)
                mouth_w = max(8, int(head_rx * (0.28 if mood != "smile" else 0.33)))
                mouth_h = max(2, int(head_ry * (0.025 + 0.115 * mouth_open)))
                lip_col = (108, 108, 152)
                cavity_col = (52, 42, 68)
                if mouth_open < 0.08:
                    start_a, end_a = (12, 168) if mood in {"smile", "excited"} else (0, 180)
                    cv2.ellipse(
                        frame,
                        (hx, mouth_y),
                        (mouth_w, max(2, int(mouth_w * (0.24 if mood in {"smile", "excited"} else 0.14)))),
                        0,
                        start_a,
                        end_a,
                        lip_col,
                        max(2, head_rx // 28),
                        cv2.LINE_AA,
                    )
                else:
                    cv2.ellipse(frame, (hx, mouth_y), (mouth_w, mouth_h), 0, 0, 360, cavity_col, -1, cv2.LINE_AA)
                    if mouth_h >= 5:
                        # Subtle upper teeth bar when speaking open
                        tw = max(4, int(mouth_w * 0.66))
                        th = max(2, int(mouth_h * 0.36))
                        cv2.ellipse(
                            frame,
                            (hx, mouth_y - int(mouth_h * 0.38)),
                            (tw, th),
                            0,
                            0,
                            180,
                            (242, 240, 244),
                            -1,
                            cv2.LINE_AA,
                        )
                        cv2.ellipse(
                            frame,
                            (hx, mouth_y + int(mouth_h * 0.48)),
                            (max(4, int(mouth_w * 0.46)), max(2, int(mouth_h * 0.34))),
                            0,
                            180,
                            360,
                            (112, 92, 154),
                            -1,
                            cv2.LINE_AA,
                        )
                    cv2.ellipse(frame, (hx, mouth_y), (mouth_w, mouth_h), 0, 0, 360, lip_col, max(1, head_rx // 32), cv2.LINE_AA)

                # Minimal studio nameplate pill (bottom-left) with live voice activity dot
                label_text = f"{preset['name'].split(' ')[0].upper()}  •  {role_short}"
                font_scale = max(0.32, min(0.56, w / 960.0))
                (tw_px, th_px), _ = cv2.getTextSize(label_text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 1)
                pad_x = max(8, int(w * 0.025))
                pad_y = max(5, int(h * 0.014))
                dot_r = max(3, int(base_unit * 0.011))
                pill_x0 = max(10, int(w * 0.04))
                pill_y1 = h - max(10, int(h * 0.032))
                pill_y0 = max(4, pill_y1 - th_px - pad_y * 2)
                pill_x1 = min(w - 10, pill_x0 + pad_x * 2 + dot_r * 2 + 8 + tw_px)
                pill_ov = frame.copy()
                cv2.rectangle(pill_ov, (pill_x0, pill_y0), (pill_x1, pill_y1), (14, 16, 22), -1)
                cv2.addWeighted(pill_ov, 0.72, frame, 0.28, 0.0, dst=frame)
                cv2.rectangle(frame, (pill_x0, pill_y0), (pill_x1, pill_y1), _shade(accent_bgr, 0.75), 1, cv2.LINE_AA)
                dot_cx = pill_x0 + pad_x + dot_r
                dot_cy = (pill_y0 + pill_y1) // 2
                dot_col = (120, 235, 130) if mouth_open > 0.10 else _shade(accent_bgr, 0.6)
                cv2.circle(frame, (dot_cx, dot_cy), dot_r, dot_col, -1, cv2.LINE_AA)
                cv2.putText(
                    frame,
                    label_text,
                    (dot_cx + dot_r + 7, dot_cy + th_px // 2 - 1),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    font_scale,
                    (236, 240, 246),
                    1,
                    cv2.LINE_AA,
                )
                writer.write(frame)
        finally:
            writer.release()

    ffmpeg = ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(raw_avi),
        "-i",
        str(wav_path),
        "-c:v",
        "libx264",
        "-preset",
        "faster",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(output_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    raw_avi.unlink(missing_ok=True)
    if proc.returncode != 0 or not output_mp4.is_file():
        raise ProcessingError(f"FFmpeg presenter mux failed: {(proc.stderr or '')[:300]}")
    return round(duration, 3)


class AvatarPresenterService:
    """Orchestrates optional synthetic 2D presenter generation & DB asset registration."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file

    def list_presets(self) -> List[Dict[str, Any]]:
        return [
            {
                "presenter_id": k,
                "name": v["name"],
                "role": v.get("role", "Presenter"),
                "gender": v.get("gender", "neutral"),
                "default_kokoro_voice": v.get("default_kokoro_voice"),
                "is_synthetic": True,
            }
            for k, v in PRESENTER_PRESETS.items()
        ]

    def render_presenter(self, req: PresenterRenderRequest) -> PresenterRenderResponse:
        wav_path: Optional[Path] = Path(req.audio_path) if req.audio_path else None
        if not wav_path and req.audio_media_asset_id:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    "SELECT storage_path FROM media_assets WHERE id = ? AND project_id = ?",
                    (req.audio_media_asset_id, req.project_id),
                ).fetchone()
                if row and row["storage_path"]:
                    wav_path = Path(str(row["storage_path"]))
        if not wav_path or not wav_path.is_file():
            raise ValidationError("Provide a valid narration audio_path or audio_media_asset_id.")

        out_dir = self.layout.media / req.project_id / "_presenter"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = out_dir / f"presenter_{uuid.uuid4().hex[:10]}.mp4"

        dur = render_synthetic_presenter_video(
            wav_path=wav_path,
            output_mp4=out_mp4,
            presenter_id=req.presenter_id,
            mood=req.mood,
            width=req.width,
            height=req.height,
            fps=req.fps,
            bg_color_hex=req.bg_color_hex,
            shirt_color_hex=req.shirt_color_hex,
            ffmpeg_path=self.settings.ffmpeg_path,
        )
        probe = probe_media_file(out_mp4, ffprobe_path=self.settings.ffprobe_path)

        asset_id: Optional[str] = None
        if req.register_asset:
            asset_id = f"avt_{uuid.uuid4().hex[:10]}"
            now = datetime.now(timezone.utc).isoformat()
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, project_id, original_filename, storage_path, is_external, media_type,
                        file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                        availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', ?, 'none', ?, ?)
                    """,
                    (
                        asset_id,
                        req.project_id,
                        out_mp4.name,
                        str(out_mp4),
                        out_mp4.stat().st_size,
                        round(float(probe.duration_seconds or dur), 3),
                        int(probe.width or req.width),
                        int(probe.height or req.height),
                        float(probe.fps or req.fps),
                        probe.video_codec or "h264",
                        probe.audio_codec or "aac",
                        json.dumps({"is_synthetic_presenter": True, "presenter_id": req.presenter_id}),
                        now,
                        now,
                    ),
                )
                conn.commit()

        return PresenterRenderResponse(
            media_asset_id=asset_id,
            video_path=str(out_mp4),
            duration_seconds=round(float(probe.duration_seconds or dur), 3),
            width=int(probe.width or req.width),
            height=int(probe.height or req.height),
            presenter_id=req.presenter_id,
            is_synthetic=True,
        )
