"""Viseme, Expression, Blink & Hand-Gesture Timeline Extractor (ZE-21.1, isolated avatar_3d module).

Converts any narration WAV into per-frame 3D animation parameters using pure NumPy + stdlib
(zero extra ML dependencies, 100% offline CPU). Also supports `silent_observer=True` mode
where the avatar gives expressive blinks, smiles, head nods, and subtle hand gestures without
moving its mouth as if speaking.
"""

from __future__ import annotations

import math
import wave
from pathlib import Path
from typing import Dict, List, Literal, Tuple

import numpy as np
from pydantic import BaseModel, Field

VisemeName = Literal["rest", "aa", "ee", "oh", "fv", "mbp"]


class Avatar3DFrameState(BaseModel):
    time_sec: float
    rms: float = Field(ge=0.0, le=1.0)
    zcr: float = Field(ge=0.0, le=1.0)
    viseme: VisemeName = "rest"
    jaw_open: float = Field(default=0.0, ge=0.0, le=1.0)
    mouth_wide: float = Field(default=0.0, ge=0.0, le=1.0)
    mouth_round: float = Field(default=0.0, ge=0.0, le=1.0)
    smile: float = Field(default=0.15, ge=0.0, le=1.0)
    brow_lift: float = Field(default=0.0, ge=-1.0, le=1.0)
    blink: float = Field(default=0.0, ge=0.0, le=1.0)
    head_pitch: float = 0.0  # radians (positive = nod down)
    head_yaw: float = 0.0    # radians (positive = turn right)
    head_roll: float = 0.0   # radians (subtle tilt)
    left_hand_raise: float = Field(default=0.0, ge=0.0, le=1.0)
    right_hand_raise: float = Field(default=0.0, ge=0.0, le=1.0)
    gesture_wave: float = Field(default=0.0, ge=-1.0, le=1.0)
    is_speaking: bool = False


def _read_wav_mono(wav_path: Path) -> Tuple[np.ndarray, int, float]:
    with wave.open(str(wav_path), "rb") as wf:
        n_ch = max(1, wf.getnchannels())
        sw = wf.getsampwidth()
        sr = max(1, wf.getframerate())
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    dur = max(0.2, n_frames / float(sr))
    if sw == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sw == 4:
        arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        arr = np.zeros(n_frames * n_ch, dtype=np.float32)
    if n_ch > 1 and arr.size >= n_ch:
        arr = arr[: (arr.size // n_ch) * n_ch].reshape(-1, n_ch).mean(axis=1)
    return arr, sr, dur


def _blink_curve(t: float, period: float = 3.4, offset: float = 0.8) -> float:
    phase = (t + offset) % period
    # Crisp 0.16s natural blink
    if phase < 0.07:
        return math.sin((phase / 0.07) * (math.pi * 0.5))
    if phase < 0.16:
        return math.cos(((phase - 0.07) / 0.09) * (math.pi * 0.5))
    return 0.0


def _classify_viseme(rms: float, zcr: float, prev_rms: float) -> Tuple[VisemeName, float, float, float]:
    """Map acoustic energy + brightness proxy into natural lip-sync shapes."""
    if rms < 0.09:
        return "rest", 0.0, 0.05, 0.0
    # Rapid closure on sudden drops suggests bilabial M/B/P
    if prev_rms > 0.25 and rms < 0.18:
        return "mbp", 0.06, 0.12, 0.0
    if zcr >= 0.22:
        # High-frequency fricative / dental F/V/S
        return "fv", min(0.32, 0.14 + rms * 0.20), 0.58, 0.05
    if zcr >= 0.13:
        # Bright vowel EE/IH
        return "ee", min(0.62, 0.25 + rms * 0.42), 0.82, 0.08
    if rms >= 0.48:
        # Strong open vowel AA/AH
        return "aa", min(0.95, 0.40 + rms * 0.65), 0.42, 0.30
    # Rounded warm vowel OH/OO
    return "oh", min(0.72, 0.22 + rms * 0.55), 0.18, 0.85


def compute_viseme_and_gesture_timeline(
    wav_path: Path,
    fps: float = 30.0,
    mood: str = "neutral",
    silent_observer: bool = False,
) -> Tuple[List[Avatar3DFrameState], float]:
    """Return frame-aligned 3D avatar states (lip-sync, blink, smile, head, hands)."""
    samples, sr, dur = _read_wav_mono(wav_path)
    fps = max(15.0, min(60.0, float(fps)))
    total_frames = max(1, int(round(dur * fps)))
    hop = max(1, int(sr / fps))

    raw_rms: List[float] = []
    raw_zcr: List[float] = []
    for i in range(total_frames):
        s0 = i * hop
        s1 = min(samples.size, s0 + hop)
        chunk = samples[s0:s1]
        if chunk.size < 2:
            raw_rms.append(0.0)
            raw_zcr.append(0.0)
            continue
        rms_val = float(np.sqrt(np.mean(chunk * chunk)))
        signs = np.signbit(chunk)
        zcr_val = float(np.mean(signs[:-1] != signs[1:]))
        raw_rms.append(rms_val)
        raw_zcr.append(zcr_val)

    peak_rms = max(max(raw_rms, default=0.01), 0.01)
    norm_rms = [min(1.0, r / peak_rms) for r in raw_rms]

    # Mood baselines
    mood_key = (mood or "neutral").strip().lower()
    mood_map: Dict[str, Tuple[float, float, float]] = {
        # (base_smile, base_brow_lift, gesture_scale)
        "neutral": (0.20, 0.02, 0.55),
        "smile": (0.68, 0.18, 0.72),
        "excited": (0.82, 0.45, 0.96),
        "serious": (0.04, -0.24, 0.35),
    }
    base_smile, base_brow, gesture_scale = mood_map.get(mood_key, mood_map["neutral"])

    states: List[Avatar3DFrameState] = []
    smooth_rms = 0.0
    smooth_jaw = 0.0
    smooth_wide = 0.0
    smooth_round = 0.0
    smooth_lh = 0.0
    smooth_rh = 0.0
    prev_r = 0.0

    for i in range(total_frames):
        t = i / fps
        r_inst = norm_rms[i]
        z_inst = min(1.0, raw_zcr[i] * 2.2)
        smooth_rms = smooth_rms * 0.55 + r_inst * 0.45

        if silent_observer:
            viseme: VisemeName = "rest"
            t_jaw, t_wide, t_round = 0.0, 0.08, 0.0
            speaking = False
            # Silent observer still reacts warmly with nods, smiles & subtle hand reactions
            react_pulse = max(0.0, math.sin(t * 1.45)) * (0.28 + 0.40 * smooth_rms)
            target_lh = react_pulse * gesture_scale * 0.45
            target_rh = max(0.0, math.cos(t * 1.25 - 0.6)) * (0.25 + 0.45 * smooth_rms) * gesture_scale * 0.55
            head_pitch = 0.05 * math.sin(t * 2.2) + 0.06 * smooth_rms
            head_yaw = 0.07 * math.sin(t * 0.95)
            head_roll = 0.04 * math.sin(t * 0.72 + 0.5)
        else:
            viseme, t_jaw, t_wide, t_round = _classify_viseme(smooth_rms, z_inst, prev_r)
            speaking = smooth_rms >= 0.11
            # Expressive conversational hand gestures rising on vocal emphasis peaks
            wave_l = 0.5 + 0.5 * math.sin(t * 2.4 + 0.4)
            wave_r = 0.5 + 0.5 * math.sin(t * 2.1 + 1.8)
            emphasis = min(1.0, smooth_rms * 1.35) if speaking else 0.0
            target_lh = emphasis * wave_l * gesture_scale * 0.85
            target_rh = emphasis * (0.35 + 0.65 * wave_r) * gesture_scale
            head_pitch = (0.045 * smooth_rms * math.sin(t * 4.5)) + 0.025 * math.sin(t * 1.3)
            head_yaw = 0.065 * math.sin(t * 1.15)
            head_roll = 0.032 * math.sin(t * 0.85 + 0.3)

        prev_r = smooth_rms
        smooth_jaw = smooth_jaw * 0.42 + t_jaw * 0.58
        smooth_wide = smooth_wide * 0.45 + t_wide * 0.55
        smooth_round = smooth_round * 0.45 + t_round * 0.55
        smooth_lh = smooth_lh * 0.78 + target_lh * 0.22
        smooth_rh = smooth_rh * 0.78 + target_rh * 0.22

        smile = max(0.0, min(1.0, base_smile + (0.14 * smooth_rms if mood_key != "serious" else 0.0)))
        brow_lift = max(-1.0, min(1.0, base_brow + 0.28 * smooth_rms * (0.5 + 0.5 * math.sin(t * 3.1))))
        blink = _blink_curve(t)
        gesture_wave = math.sin(t * 4.2) * max(smooth_lh, smooth_rh)

        states.append(
            Avatar3DFrameState(
                time_sec=round(t, 4),
                rms=round(smooth_rms, 4),
                zcr=round(z_inst, 4),
                viseme=viseme,
                jaw_open=round(smooth_jaw, 4),
                mouth_wide=round(smooth_wide, 4),
                mouth_round=round(smooth_round, 4),
                smile=round(smile, 4),
                brow_lift=round(brow_lift, 4),
                blink=round(blink, 4),
                head_pitch=round(head_pitch, 4),
                head_yaw=round(head_yaw, 4),
                head_roll=round(head_roll, 4),
                left_hand_raise=round(smooth_lh, 4),
                right_hand_raise=round(smooth_rh, 4),
                gesture_wave=round(gesture_wave, 4),
                is_speaking=speaking,
            )
        )

    return states, dur
