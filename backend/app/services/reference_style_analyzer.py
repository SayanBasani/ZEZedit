"""ZE-15.6 Reference Style Cloner (Local Video -> Reusable Style Preset).

Analyzes any user-supplied local reference Short (.mp4/.mkv/.mov/.webm/.avi)
using FFprobe + bounded CPU FFmpeg pipes (160x90 RGB24 @ 12 fps + 22050 Hz mono PCM)
reusing `music_analyzer.analyze_pcm_signal` and `classify_song_energy`.
Maps extracted pacing, beat-sync, flash, aspect, color, blur-stack, and B&W-freeze
signatures onto ZEZEdit's 33-style registry and saves reusable presets directly via
`SavedPresetService` (zero new DB migrations, zero duplicated FFmpeg code).
"""

from __future__ import annotations

import logging
import math
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.errors import NotFoundError, ProcessingError, ValidationError
from app.services.custom_prompt_planner import (
    CreatePresetRequest,
    CreativePresetRecord,
    SavedPresetService,
)
from app.services.media_probe import probe_media_file
from app.services.music_analyzer import analyze_pcm_signal, classify_song_energy
from app.services.style_registry import StyleRegistry

logger = logging.getLogger("zezedit.reference_style_analyzer")

MAX_REFERENCE_BYTES = 120 * 1024 * 1024  # 120 MB safety cap
MAX_ANALYZE_SECONDS = 90.0
_PROBE_W = 160
_PROBE_H = 90
_PROBE_FPS = 12.0
_AUDIO_SR = 22050
_ALLOWED_EXTS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}


class ReferenceStyleTelemetry(BaseModel):
    duration_seconds: float
    width: int
    height: int
    fps: float
    aspect_ratio: str  # "9:16" | "1:1" | "16:9"
    has_audio: bool
    cut_count: int
    cuts_per_min: float
    median_shot_sec: float
    sub_1s_pct: float
    flash_per_min: float
    bw_pct: float
    avg_saturation: float
    avg_brightness: float
    has_bw_freeze_ending: bool
    is_blur_stacked: bool
    bpm: float
    bass_energy_ratio: float
    zcr: float
    silence_ratio: float
    rms_db: float
    audio_profile: str
    cut_on_beat_pct: float
    cut_timestamps: List[float] = Field(default_factory=list)


class ReferenceStyleCloneResult(BaseModel):
    suggested_name: str
    recommended_style_id: str
    recommended_style_name: str
    recommended_modifier_ids: List[str] = Field(default_factory=list)
    recommended_config: Dict[str, Any] = Field(default_factory=dict)
    telemetry: ReferenceStyleTelemetry
    summary_notes: List[str] = Field(default_factory=list)
    saved_preset: Optional[CreativePresetRecord] = None


class CloneFromAssetRequest(BaseModel):
    media_asset_id: str
    project_id: Optional[str] = None
    preset_name: Optional[str] = None
    save_preset: bool = False


def _classify_aspect(w: int, h: int) -> str:
    if w <= 0 or h <= 0:
        return "9:16"
    r = w / float(h)
    if 0.84 <= r <= 1.18:
        return "1:1"
    if r > 1.18:
        return "16:9"
    return "9:16"


def _read_video_frames_rgb(
    video_path: Path,
    ffmpeg_path: str,
    max_sec: float = MAX_ANALYZE_SECONDS,
) -> np.ndarray:
    """Decode bounded low-res RGB24 frames via FFmpeg pipe for fast CPU analysis."""
    cmd = [
        ffmpeg_path,
        "-v", "error",
        "-t", f"{max_sec:.2f}",
        "-i", str(video_path),
        "-vf", f"fps={_PROBE_FPS:.2f},scale={_PROBE_W}:{_PROBE_H}:flags=bilinear",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=90)
    if proc.returncode != 0 or not proc.stdout:
        raise ProcessingError(
            "Could not decode frames from reference video.",
            details={"stderr": proc.stderr.decode("utf-8", errors="replace")[-400:]},
        )
    frame_bytes = _PROBE_W * _PROBE_H * 3
    n_frames = len(proc.stdout) // frame_bytes
    if n_frames < 2:
        raise ValidationError("Reference video is too short to analyze (need at least 2 frames).")
    arr = np.frombuffer(proc.stdout[: n_frames * frame_bytes], dtype=np.uint8)
    return arr.reshape((n_frames, _PROBE_H, _PROBE_W, 3))


def _read_audio_pcm(
    video_path: Path,
    ffmpeg_path: str,
    max_sec: float = MAX_ANALYZE_SECONDS,
) -> np.ndarray:
    """Decode bounded mono 22050 Hz float32 PCM audio via FFmpeg pipe."""
    cmd = [
        ffmpeg_path,
        "-v", "error",
        "-t", f"{max_sec:.2f}",
        "-i", str(video_path),
        "-vn",
        "-ac", "1",
        "-ar", str(_AUDIO_SR),
        "-f", "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        return np.zeros(0, dtype=np.float32)
    n_s = len(proc.stdout) // 4
    if n_s == 0:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(proc.stdout[: n_s * 4], dtype=np.float32).copy()


def _detect_cuts_and_flashes(frames: np.ndarray) -> Tuple[List[float], int, float, float]:
    """Return (cut_timestamps, flash_count, avg_bw_pct, tail_bw_freeze_flag_score)."""
    n = frames.shape[0]
    f32 = frames.astype(np.float32)
    # Frame-to-frame mean absolute RGB diff (0..255)
    diffs = np.mean(np.abs(np.diff(f32, axis=0)), axis=(1, 2, 3))
    luma = 0.299 * f32[:, :, :, 0] + 0.587 * f32[:, :, :, 1] + 0.114 * f32[:, :, :, 2]
    luma_mean = np.mean(luma, axis=(1, 2))
    luma_jump = np.abs(np.diff(luma_mean))

    # Adaptive + absolute cut threshold (robust to both anime flat fills and dark edits)
    med_diff = float(np.median(diffs)) if diffs.size > 0 else 0.0
    cut_thresh = max(24.0, med_diff * 2.6 + 10.0)
    min_gap_frames = max(2, int(round(_PROBE_FPS * 0.20)))  # >= 0.20s apart

    cut_indices: List[int] = []
    last_i = -min_gap_frames
    for i, d in enumerate(diffs):
        if float(d) >= cut_thresh and (i - last_i) >= min_gap_frames:
            cut_indices.append(i + 1)
            last_i = i

    # Impact flash spikes: sharp luminance spike (>= 26/255) or bright white frame jump
    flash_thresh = max(26.0, float(np.percentile(luma_jump, 90)) * 1.6) if luma_jump.size > 4 else 28.0
    flash_indices: List[int] = []
    last_f = -2
    for i, lj in enumerate(luma_jump):
        if (float(lj) >= flash_thresh and float(lj) >= 24.0) or (float(luma_mean[i + 1]) >= 225.0 and float(luma_mean[i]) < 200.0):
            if i - last_f >= 2:
                flash_indices.append(i + 1)
                last_f = i

    # Saturation / grayscale stats via HSV
    sats: List[float] = []
    bw_frames = 0
    is_bw_arr = np.zeros(n, dtype=np.bool_)
    for i in range(n):
        hsv = cv2.cvtColor(frames[i], cv2.COLOR_RGB2HSV)
        mean_sat = float(np.mean(hsv[:, :, 1])) / 255.0
        sats.append(mean_sat)
        if mean_sat < 0.09:
            bw_frames += 1
            is_bw_arr[i] = True

    bw_pct = round(100.0 * bw_frames / float(max(1, n)), 1)

    # Check tail 18% for B&W freeze drop (high grayscale ratio + low frame diff)
    tail_start = max(0, int(n * 0.80))
    tail_bw_ratio = float(np.mean(is_bw_arr[tail_start:])) if n > 4 else 0.0
    tail_diff = float(np.mean(diffs[max(0, tail_start - 1):])) if diffs.size > 2 else 99.0
    earlier_bw_ratio = float(np.mean(is_bw_arr[:tail_start])) if tail_start > 0 else 0.0
    # True freeze ending: tail is heavily B&W (>70%), calmer than full video, AND not entire video already B&W
    tail_freeze_score = (
        1.0
        if (tail_bw_ratio >= 0.70 and earlier_bw_ratio < 0.55 and tail_diff < 12.0)
        else (0.7 if (tail_bw_ratio >= 0.80 and earlier_bw_ratio < 0.45) else 0.0)
    )

    cut_ts = [round(idx / _PROBE_FPS, 3) for idx in cut_indices]
    return cut_ts, len(flash_indices), bw_pct, tail_freeze_score


def _detect_blur_stack(frames: np.ndarray) -> bool:
    """Detect vertical 3-zone blur-stack layout (sharp center vs much softer top/bottom bars)."""
    n, h, _w, _ = frames.shape
    sample_idx = np.linspace(0, n - 1, min(8, n), dtype=int)
    top_end = int(h * 0.22)
    mid_start, mid_end = int(h * 0.30), int(h * 0.70)
    bot_start = int(h * 0.78)
    ratios: List[float] = []
    for i in sample_idx:
        gray = cv2.cvtColor(frames[i], cv2.COLOR_RGB2GRAY)
        top_var = float(cv2.Laplacian(gray[:top_end, :], cv2.CV_32F).var())
        mid_var = float(cv2.Laplacian(gray[mid_start:mid_end, :], cv2.CV_32F).var())
        bot_var = float(cv2.Laplacian(gray[bot_start:, :], cv2.CV_32F).var())
        edge_var = max(1.0, (top_var + bot_var) * 0.5)
        if mid_var > 45.0:
            ratios.append(mid_var / edge_var)
    return bool(ratios and float(np.median(ratios)) >= 3.2)


def analyze_reference_video(
    video_path: Path,
    ffmpeg_path: str,
    ffprobe_path: str,
) -> ReferenceStyleTelemetry:
    """Extract frame- and audio-level editing telemetry from a local reference video."""
    probe = probe_media_file(video_path, ffprobe_path=ffprobe_path)
    width = int(probe.width or 0)
    height = int(probe.height or 0)
    duration = float(probe.duration_seconds or 0.0)
    fps = float(probe.fps or 30.0)
    if width <= 0 or height <= 0:
        raise ValidationError("File does not contain a readable video stream.")

    frames = _read_video_frames_rgb(video_path, ffmpeg_path, max_sec=MAX_ANALYZE_SECONDS)
    analyzed_dur = max(0.25, frames.shape[0] / _PROBE_FPS)
    duration = max(duration, analyzed_dur)

    cut_ts, flash_count, bw_pct, tail_freeze_score = _detect_cuts_and_flashes(frames)
    is_blur_stacked = _detect_blur_stack(frames) if _classify_aspect(width, height) == "9:16" else False

    # Shot lengths from cut boundaries
    boundaries = [0.0] + cut_ts + [analyzed_dur]
    shot_lens = [boundaries[i + 1] - boundaries[i] for i in range(len(boundaries) - 1) if (boundaries[i + 1] - boundaries[i]) >= 0.08]
    median_shot = round(float(np.median(shot_lens)), 3) if shot_lens else round(analyzed_dur, 3)
    sub_1s_pct = round(100.0 * sum(1 for d in shot_lens if d < 1.0) / float(max(1, len(shot_lens))), 1)
    cuts_per_min = round(len(cut_ts) * 60.0 / analyzed_dur, 1)
    flash_per_min = round(flash_count * 60.0 / analyzed_dur, 1)

    # Mean saturation & brightness across sampled frames
    sat_vals = [float(np.mean(cv2.cvtColor(frames[i], cv2.COLOR_RGB2HSV)[:, :, 1])) / 255.0 for i in range(0, frames.shape[0], max(1, frames.shape[0] // 24))]
    luma_vals = [float(np.mean(frames[i])) / 255.0 for i in range(0, frames.shape[0], max(1, frames.shape[0] // 24))]
    avg_sat = round(float(np.mean(sat_vals)), 3)
    avg_bri = round(float(np.mean(luma_vals)), 3)

    # Audio DSP reuse from music_analyzer.py
    pcm = _read_audio_pcm(video_path, ffmpeg_path, max_sec=MAX_ANALYZE_SECONDS)
    has_audio = pcm.size >= 2048
    if has_audio:
        a_info = analyze_pcm_signal(pcm, sample_rate=_AUDIO_SR)
        bpm = float(a_info.get("bpm") or 120.0)
        beats = [float(b) for b in (a_info.get("beats") or [])]
        raw_prof = a_info.get("audio_profile")
        if isinstance(raw_prof, dict):
            prof_id = str(raw_prof.get("profile_id") or "pop_sfx")
            bass_ratio = float(raw_prof.get("bass_energy_ratio") or 0.0)
            zcr = float(raw_prof.get("zcr") or 0.0)
            silence_ratio = float(raw_prof.get("silence_ratio") or 0.0)
            rms_db = float(raw_prof.get("rms_db") or -20.0)
        else:
            # Compute lightweight fallback texture metrics
            rms = float(np.sqrt(np.mean(pcm * pcm)))
            rms_db = round(20.0 * math.log10(max(1e-6, rms)), 1)
            zcr = round(float(np.mean(np.abs(np.diff(np.sign(pcm))) > 0)), 4)
            silence_ratio = round(float(np.mean(np.abs(pcm) < 0.01)), 3)
            spec = np.abs(np.fft.rfft(pcm[: min(pcm.size, _AUDIO_SR * 10)])) ** 2
            freqs = np.fft.rfftfreq(min(pcm.size, _AUDIO_SR * 10), d=1.0 / _AUDIO_SR)
            total_p = float(np.sum(spec)) + 1e-9
            bass_ratio = round(float(np.sum(spec[freqs <= 220.0]) / total_p), 3)
            prof_id = classify_song_energy(bpm, bass_ratio, zcr, silence_ratio, rms_db).profile_id

        # Percentage of cuts within ±120ms of any detected beat
        if cut_ts and beats:
            beat_arr = np.array(beats, dtype=np.float32)
            hits = sum(1 for ct in cut_ts if float(np.min(np.abs(beat_arr - ct))) <= 0.12)
            cut_on_beat_pct = round(100.0 * hits / float(len(cut_ts)), 1)
        else:
            cut_on_beat_pct = 0.0
    else:
        bpm, bass_ratio, zcr, silence_ratio, rms_db = 0.0, 0.0, 0.0, 1.0, -60.0
        prof_id = "dialogue_review"
        cut_on_beat_pct = 0.0

    return ReferenceStyleTelemetry(
        duration_seconds=round(duration, 2),
        width=width,
        height=height,
        fps=round(fps, 2),
        aspect_ratio=_classify_aspect(width, height),
        has_audio=has_audio,
        cut_count=len(cut_ts),
        cuts_per_min=cuts_per_min,
        median_shot_sec=median_shot,
        sub_1s_pct=sub_1s_pct,
        flash_per_min=flash_per_min,
        bw_pct=bw_pct,
        avg_saturation=avg_sat,
        avg_brightness=avg_bri,
        has_bw_freeze_ending=tail_freeze_score >= 0.7,
        is_blur_stacked=is_blur_stacked,
        bpm=round(bpm, 1),
        bass_energy_ratio=round(bass_ratio, 3),
        zcr=round(zcr, 4),
        silence_ratio=round(silence_ratio, 3),
        rms_db=round(rms_db, 1),
        audio_profile=prof_id,
        cut_on_beat_pct=cut_on_beat_pct,
        cut_timestamps=cut_ts[:120],
    )


def map_telemetry_to_recipe(
    t: ReferenceStyleTelemetry,
    *,
    source_name: str = "Reference",
    custom_name: Optional[str] = None,
) -> ReferenceStyleCloneResult:
    """Translate extracted frame/audio telemetry into a reusable ZEZEdit StyleRegistry preset."""
    reg = StyleRegistry()

    # Determine best-matching primary style ID from real measured signature
    if t.has_bw_freeze_ending and t.cut_count >= 2:
        style_id = "aura_sigma_freeze"
    elif t.is_blur_stacked and t.median_shot_sec <= 1.2:
        style_id = "vs_crossover_blur"
    elif t.median_shot_sec <= 0.65 and t.flash_per_min >= 20.0:
        style_id = "sfx_amv_flash"
    elif t.aspect_ratio == "1:1" and t.median_shot_sec <= 1.6 and (t.bass_energy_ratio >= 0.45 or t.flash_per_min >= 12.0):
        style_id = "season_round_progression"
    elif t.audio_profile == "ambient_aesthetic" and t.median_shot_sec <= 1.4:
        style_id = "twixtor_scenic_aesthetic"
    elif t.audio_profile == "dialogue_review" and t.median_shot_sec > 1.3:
        style_id = "multi_clip_storytelling"
    elif t.cut_on_beat_pct >= 55.0 and t.bass_energy_ratio >= 0.45:
        style_id = "action_music_sync"
    elif t.sub_1s_pct >= 60.0:
        style_id = "velocity_edit"
    elif t.avg_saturation < 0.28:
        style_id = "cinematic_mood"
    else:
        style_id = "beat_sync" if t.has_audio else "action_compilation"

    spec = reg.get_style(style_id)

    # Pacing & layout mapping
    if t.median_shot_sec <= 0.90:
        cut_density = "micro"
    elif t.median_shot_sec <= 1.80:
        cut_density = "high"
    elif t.median_shot_sec <= 3.50:
        cut_density = "medium"
    else:
        cut_density = "low"

    if t.is_blur_stacked:
        layout_template = "blur_stack_vs"
    elif t.aspect_ratio == "1:1":
        layout_template = "square_1x1"
    else:
        layout_template = spec.defaults.layout_template or "full_bleed"

    # Build grounded VFX overrides from measured flash / shake / B&W freeze traits
    vfx_profile: Dict[str, Any] = dict(spec.defaults.vfx_profile or {})
    if t.flash_per_min >= 25.0:
        vfx_profile["impact_flash_duration_sec"] = 0.09
        vfx_profile["impact_flash_mode"] = "white"
        vfx_profile["shake_intensity"] = max(float(vfx_profile.get("shake_intensity", 0.0)), 0.55)
    elif t.flash_per_min >= 10.0:
        vfx_profile["impact_flash_duration_sec"] = 0.07
        vfx_profile["impact_flash_mode"] = "white"
    if t.has_bw_freeze_ending:
        vfx_profile["bw_freeze_hold_sec"] = 1.2

    # Compatible modifiers only
    allowed_mods = set(spec.compatible_modifiers or [])
    mods: List[str] = []
    if t.cut_on_beat_pct >= 50.0 and "beat_sync" in allowed_mods:
        mods.append("beat_sync")
    if t.flash_per_min >= 25.0 and "sound_design" in allowed_mods:
        mods.append("sound_design")

    overrides: Dict[str, Any] = {
        "subtitles_enabled": False,  # Mandatory default OFF
        "cut_density": cut_density,
        "recommended_aspect": t.aspect_ratio,
        "layout_template": layout_template,
    }
    recommended_config: Dict[str, Any] = {
        "target_duration_sec": round(max(6.0, min(60.0, t.duration_seconds)), 1),
        "cut_density": cut_density,
        "layout_template": layout_template,
        "overrides": overrides,
    }

    stem = Path(source_name).stem.replace("_", " ").replace("-", " ").strip()[:40] or "Cloned"
    suggested_name = (custom_name or f"Cloned: {stem} ({spec.name.split()[0]})").strip()[:120]

    notes = [
        f"Aspect {t.aspect_ratio} ({t.width}x{t.height} @ {t.fps:.0f}fps), median shot {t.median_shot_sec:.2f}s ({t.sub_1s_pct:.0f}% <1s).",
        f"Detected {t.cut_count} cuts ({t.cuts_per_min:.0f}/min) and {t.flash_per_min:.1f} flashes/min; B&W frames {t.bw_pct:.1f}%.",
    ]
    if t.has_audio:
        notes.append(
            f"Audio profile '{t.audio_profile}' (~{t.bpm:.0f} BPM, {int(round(t.bass_energy_ratio * 100))}% bass, {t.cut_on_beat_pct:.0f}% cuts on beat)."
        )
    if t.has_bw_freeze_ending:
        notes.append("Detected desaturated B&W freeze-frame ending — enabled bw_freeze outro.")
    if t.is_blur_stacked:
        notes.append("Detected 3-zone vertical blur-stack framing — enabled blur_stack_vs layout.")

    return ReferenceStyleCloneResult(
        suggested_name=suggested_name,
        recommended_style_id=style_id,
        recommended_style_name=spec.name,
        recommended_modifier_ids=mods,
        recommended_config=recommended_config,
        telemetry=t,
        summary_notes=notes,
    )


def clone_reference_video(
    settings: Settings,
    db_path: Path,
    *,
    video_path: Path,
    source_name: str,
    project_id: Optional[str] = None,
    preset_name: Optional[str] = None,
    save_preset: bool = False,
) -> ReferenceStyleCloneResult:
    """Analyze a local reference video and optionally persist it as a reusable preset."""
    if not video_path.exists():
        raise NotFoundError("Reference video file not found.")
    ext = video_path.suffix.lower()
    if ext and ext not in _ALLOWED_EXTS:
        raise ValidationError(f"Unsupported reference video format '{ext}'. Use MP4, MKV, MOV, or WebM.")

    telemetry = analyze_reference_video(
        video_path,
        ffmpeg_path=settings.ffmpeg_path,
        ffprobe_path=settings.ffprobe_path,
    )
    result = map_telemetry_to_recipe(
        telemetry,
        source_name=source_name,
        custom_name=preset_name,
    )

    if save_preset:
        preset_svc = SavedPresetService(settings=settings, db_path=db_path)
        saved = preset_svc.create_preset(
            CreatePresetRequest(
                project_id=project_id,
                name=result.suggested_name,
                description=" | ".join(result.summary_notes)[:400],
                primary_style_id=result.recommended_style_id,
                modifier_ids=result.recommended_modifier_ids,
                config=result.recommended_config,
                is_favorite=False,
            )
        )
        result.saved_preset = saved

    return result
