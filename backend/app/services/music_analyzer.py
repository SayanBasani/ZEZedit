"""CPU-First Full-Track Music Intelligence Analyzer (ZE-3.2).

Decodes audio via FFmpeg into bounded mono 22050 Hz float32 PCM and performs
vectorized numpy STFT spectral-flux onset detection, autocorrelation + dynamic
programming beat tracking, downbeat estimation, drop detection, structural
section segmentation, and style-aware best-segment recommendation.
"""

from __future__ import annotations

import json
import logging
import math
import shutil
import sqlite3
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ProcessingError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.audio_stem_separator import (
    extract_instrumental_stem_wav,
    load_cached_stem_meta,
    resolve_stem_cache_path,
)

logger = logging.getLogger("zezedit.music_analyzer")

ANALYSIS_VERSION = "1.0.0"
_SR = 22050
_N_FFT = 1024
_HOP = 512
_FPS = _SR / _HOP  # ~43.0664 onset frames/sec


class BeatDropEvent(BaseModel):
    timestamp: float
    strength: float
    pre_drop_energy: float
    post_drop_energy: float


class MusicSection(BaseModel):
    label: str  # "intro" | "verse" | "buildup" | "drop" | "chorus" | "breakdown" | "outro"
    start_time: float
    end_time: float
    duration: float
    avg_energy: float
    peak_energy: float
    bpm_local: Optional[float] = None


class MusicSegmentRecommendation(BaseModel):
    profile: str  # "explosive" | "high" | "medium" | "low"
    start_time: float
    end_time: float
    duration: float
    avg_energy: float
    beat_count: int
    has_drop: bool = False
    reason: str = ""


class AudioTextureProfile(BaseModel):
    """ZE-15.2: Song-energy & texture profile matching viral Short audio archetypes."""

    profile_id: str  # "slowed_phonk" | "fast_funk" | "pop_sfx" | "ambient_aesthetic" | "dialogue_review"
    bass_energy_ratio: float = 0.0
    zcr: float = 0.0
    silence_ratio: float = 0.0
    rms_db: float = -20.0
    spectral_centroid_hz: float = 0.0
    spectral_flatness: float = 0.0
    dynamic_range: float = 0.0
    recommended_cut_density: str = "medium"  # "low" | "medium" | "high" | "micro"
    recommended_styles: List[str] = Field(default_factory=list)


class DetectedHookWindow(BaseModel):
    """ZE-16.2: Bar-quality-scored hook segment avoiding flat/dead dips."""

    label: str
    start_time: float
    end_time: float
    duration: float
    quality_score: float = Field(ge=0.0, le=1.0)
    avg_energy: float = 0.0
    dip_ratio: float = 0.0
    bar_count: int = 1
    mood_tag: str = "action"
    has_drop: bool = False
    reason: str = ""


class MusicTrackAnalysis(BaseModel):
    id: str
    music_track_id: str
    media_asset_id: str
    duration_seconds: float
    bpm: float
    beats: List[float] = Field(default_factory=list)
    downbeats: List[float] = Field(default_factory=list)
    drops: List[BeatDropEvent] = Field(default_factory=list)
    energy_curve: List[float] = Field(default_factory=list)  # 2 Hz (0.5s bins), normalized 0..1
    sections: List[MusicSection] = Field(default_factory=list)
    recommendations: Dict[str, MusicSegmentRecommendation] = Field(default_factory=dict)
    audio_profile: Optional[AudioTextureProfile] = None
    mood_scores: Dict[str, float] = Field(default_factory=dict)
    hooks: List[DetectedHookWindow] = Field(default_factory=list)
    stem_separation_used: Optional[str] = None
    stem_audio_path: Optional[str] = None
    is_cached: bool = False


def _estimate_major_minor_balance(spec: np.ndarray, freqs: np.ndarray) -> float:
    """Return [-1..+1] proxy: negative = minor/melancholic leaning, positive = major/bright leaning."""
    if spec.size == 0 or freqs.size == 0:
        return 0.0
    band = (freqs >= 65.0) & (freqs <= 2000.0)
    if not np.any(band):
        return 0.0
    mag_mean = np.mean(spec[:, band], axis=0)
    f_band = freqs[band]
    midi = 69.0 + 12.0 * np.log2(np.maximum(f_band, 1e-6) / 440.0)
    pcs = np.mod(np.round(midi).astype(np.int32), 12)
    chroma = np.zeros(12, dtype=np.float32)
    for pc in range(12):
        mask = pcs == pc
        if np.any(mask):
            chroma[pc] = float(np.sum(mag_mean[mask]))
    c_norm = float(np.linalg.norm(chroma))
    if c_norm < 1e-8:
        return 0.0
    chroma = chroma / c_norm

    maj_tpl = np.array([1.0, 0.0, 0.3, 0.0, 0.85, 0.3, 0.0, 0.85, 0.0, 0.3, 0.0, 0.2], dtype=np.float32)
    min_tpl = np.array([1.0, 0.0, 0.3, 0.85, 0.0, 0.3, 0.0, 0.85, 0.3, 0.0, 0.3, 0.0], dtype=np.float32)
    maj_tpl /= float(np.linalg.norm(maj_tpl))
    min_tpl /= float(np.linalg.norm(min_tpl))

    best_maj = max(float(np.dot(chroma, np.roll(maj_tpl, s))) for s in range(12))
    best_min = max(float(np.dot(chroma, np.roll(min_tpl, s))) for s in range(12))
    return float(np.clip((best_maj - best_min) * 3.5, -1.0, 1.0))


def compute_multimood_scores(
    *,
    bpm: float,
    bass_energy_ratio: float,
    zcr: float,
    silence_ratio: float,
    rms_db: float,
    spectral_centroid_hz: float,
    spectral_flatness: float,
    dynamic_range: float,
    drop_count: int,
    major_minor_balance: float = 0.0,
    metadata_mood_hints: Optional[List[str]] = None,
) -> Dict[str, float]:
    """Score all 8 moods [0..1] from audio DSP features plus optional metadata hint boosts."""
    norm_bpm = float(np.clip((bpm - 65.0) / 115.0, 0.0, 1.0))
    norm_bright = float(np.clip(spectral_centroid_hz / 3800.0, 0.0, 1.0))
    norm_loud = float(np.clip((rms_db + 34.0) / 28.0, 0.0, 1.0))
    has_drops = min(1.0, drop_count / 2.0)
    tonal = 1.0 - float(np.clip(spectral_flatness, 0.0, 1.0))
    minor_lean = max(0.0, -major_minor_balance)
    major_lean = max(0.0, major_minor_balance)

    raw: Dict[str, float] = {
        "action": (
            0.34 * bass_energy_ratio
            + 0.24 * norm_bpm
            + 0.20 * norm_loud
            + 0.14 * has_drops
            + 0.08 * dynamic_range
        ),
        "sad": (
            0.32 * (1.0 - norm_bpm)
            + 0.26 * tonal
            + 0.18 * (1.0 - norm_bright)
            + 0.14 * minor_lean
            + 0.10 * (1.0 - has_drops)
        ),
        "romantic": (
            0.28 * (1.0 - abs(norm_bpm - 0.30))
            + 0.26 * tonal
            + 0.18 * major_lean
            + 0.16 * (1.0 - abs(norm_bright - 0.38))
            + 0.12 * (1.0 - bass_energy_ratio)
        ),
        "suspense": (
            0.28 * dynamic_range
            + 0.24 * min(1.0, silence_ratio * 4.5 + (1.0 - norm_loud) * 0.4)
            + 0.22 * (1.0 - norm_bright)
            + 0.16 * minor_lean
            + 0.10 * spectral_flatness
        ),
        "dramatic": (
            0.28 * dynamic_range
            + 0.24 * norm_loud
            + 0.20 * has_drops
            + 0.16 * tonal
            + 0.12 * minor_lean
        ),
        "comedy": (
            0.30 * norm_bright
            + 0.24 * major_lean
            + 0.22 * min(1.0, zcr * 5.0)
            + 0.14 * norm_bpm
            + 0.10 * (1.0 - bass_energy_ratio)
        ),
        "nostalgic": (
            0.28 * (1.0 - abs(norm_bright - 0.35))
            + 0.24 * tonal
            + 0.22 * (1.0 - norm_bpm)
            + 0.14 * (1.0 - dynamic_range)
            + 0.12 * (1.0 - bass_energy_ratio)
        ),
        "ambient": (
            0.30 * (1.0 - norm_loud)
            + 0.25 * (1.0 - dynamic_range)
            + 0.20 * min(1.0, silence_ratio * 5.0 + 0.25 * (1.0 - norm_bpm))
            + 0.15 * (1.0 - norm_bright)
            + 0.10 * (1.0 - has_drops)
        ),
    }

    if metadata_mood_hints:
        for rank_idx, hint in enumerate(metadata_mood_hints[:3]):
            h_low = str(hint or "").strip().lower()
            if h_low in raw:
                raw[h_low] += 0.22 if rank_idx == 0 else 0.14

    return {k: round(float(np.clip(v, 0.0, 1.0)), 3) for k, v in sorted(raw.items(), key=lambda item: item[1], reverse=True)}


def detect_bar_quality_hooks(
    duration_seconds: float,
    energy_curve: List[float],
    bpm: float,
    beats: List[float],
    downbeats: List[float],
    drops: List[BeatDropEvent],
    mood_scores: Dict[str, float],
    *,
    max_hooks: int = 5,
) -> List[DetectedHookWindow]:
    """Segment track into bars, penalize flat/dead dips, and rank non-overlapping hook windows."""
    if duration_seconds <= 1.0 or not energy_curve:
        return []
    arr = np.asarray(energy_curve, dtype=np.float32)
    n_bins = int(arr.size)
    bin_sec = 0.5
    top_mood = max(mood_scores, key=lambda k: mood_scores[k]) if mood_scores else "action"
    calm_mood = max(
        ("sad", "romantic", "ambient", "nostalgic"),
        key=lambda m: mood_scores.get(m, 0.0),
    )

    # Bar boundaries from 4/4 downbeats or estimated 4-beat duration
    bar_dur = max(1.5, min(4.0, 4.0 * 60.0 / max(65.0, bpm or 120.0)))
    bar_starts: List[float] = []
    if len(downbeats) >= 3:
        bar_starts = [round(float(db), 3) for db in downbeats if 0.0 <= db < duration_seconds - 0.8]
        if not bar_starts or bar_starts[0] > 0.6:
            bar_starts.insert(0, 0.0)
    else:
        t = 0.0
        while t < duration_seconds - 0.6:
            bar_starts.append(round(t, 3))
            t += bar_dur
    if not bar_starts:
        bar_starts = [0.0]

    # Measure each bar's energy, dip status, onset activity, and drop presence
    p75 = float(np.percentile(arr, 75)) if n_bins > 0 else 0.5
    dip_thresh = max(0.24, p75 * 0.48)
    drop_times = [d.timestamp for d in drops]

    bars: List[Dict[str, Any]] = []
    for idx, b_start in enumerate(bar_starts):
        b_end = bar_starts[idx + 1] if idx + 1 < len(bar_starts) else duration_seconds
        if b_end - b_start < 0.5:
            continue
        i0 = max(0, min(n_bins - 1, int(b_start / bin_sec)))
        i1 = max(i0 + 1, min(n_bins, int(math.ceil(b_end / bin_sec))))
        sl = arr[i0:i1]
        b_mean = float(np.mean(sl))
        b_peak = float(np.max(sl))
        b_dip_frac = float(np.mean(sl < dip_thresh))
        b_onsets = sum(1 for bt in beats if b_start <= bt < b_end)
        b_has_drop = any(b_start <= dt < b_end for dt in drop_times)
        is_dead = b_mean < dip_thresh or b_dip_frac >= 0.60
        bar_q = (
            b_mean * 0.50
            + b_peak * 0.25
            + min(0.25, b_onsets * 0.04)
            + (0.20 if b_has_drop else 0.0)
            - (0.45 if is_dead else 0.0)
        )
        bars.append(
            {
                "start": b_start,
                "end": round(b_end, 3),
                "mean": b_mean,
                "peak": b_peak,
                "dip_frac": b_dip_frac,
                "is_dead": is_dead,
                "has_drop": b_has_drop,
                "quality": float(np.clip(bar_q, 0.0, 1.0)),
            }
        )

    if not bars:
        return []

    # Candidate contiguous multi-bar runs avoiding dead/dip bars!
    target_spans = (2, 3, 4) if duration_seconds >= 12.0 else (1, 2)
    cands: List[DetectedHookWindow] = []
    for span in target_spans:
        if span > len(bars):
            continue
        for i in range(0, len(bars) - span + 1):
            chunk = bars[i : i + span]
            s_t = chunk[0]["start"]
            e_t = chunk[-1]["end"]
            dur = round(e_t - s_t, 3)
            if dur < 1.5:
                continue
            avg_e = float(np.mean([b["mean"] for b in chunk]))
            avg_q = float(np.mean([b["quality"] for b in chunk]))
            dip_ratio = float(np.mean([b["dip_frac"] for b in chunk]))
            dead_count = sum(1 for b in chunk if b["is_dead"])
            has_drop = any(b["has_drop"] for b in chunk)
            # Heavily penalize windows that bridge across weak/dead bars (e.g. bars 6-7)
            dip_penalty = 0.35 * dip_ratio + 0.32 * (dead_count / float(span))
            score = float(np.clip(avg_q + (0.14 if has_drop else 0.0) - dip_penalty, 0.0, 1.0))
            reason = (
                "Strong drop bars with minimal dips"
                if has_drop and dead_count == 0
                else ("Consistent high-quality bars (dead dips excluded)" if dead_count == 0 else "Contains lower-energy dip bars")
            )
            cands.append(
                DetectedHookWindow(
                    label="",
                    start_time=round(s_t, 3),
                    end_time=round(e_t, 3),
                    duration=dur,
                    quality_score=round(score, 3),
                    avg_energy=round(avg_e, 3),
                    dip_ratio=round(dip_ratio, 3),
                    bar_count=span,
                    mood_tag=top_mood if avg_e >= 0.45 else calm_mood,
                    has_drop=has_drop,
                    reason=reason,
                )
            )

    cands.sort(key=lambda c: (c.quality_score, c.avg_energy, c.duration), reverse=True)

    # Greedily select non-overlapping top-quality hooks
    selected: List[DetectedHookWindow] = []
    for c in cands:
        if any(min(c.end_time, s.end_time) - max(c.start_time, s.start_time) > 0.35 for s in selected):
            continue
        idx_num = len(selected) + 1
        tag = "Drop Peak" if c.has_drop else ("High Energy" if c.avg_energy >= 0.55 else "Smooth Hook")
        c.label = f"Hook {idx_num} ({tag})"
        selected.append(c)
        if len(selected) >= max_hooks:
            break

    # Guarantee one usable hook if short clip didn't meet span criteria
    if not selected:
        b0 = bars[0]
        selected.append(
            DetectedHookWindow(
                label="Hook 1 (Primary)",
                start_time=round(b0["start"], 3),
                end_time=round(b0["end"], 3),
                duration=round(b0["end"] - b0["start"], 3),
                quality_score=round(b0["quality"], 3),
                avg_energy=round(b0["mean"], 3),
                dip_ratio=round(b0["dip_frac"], 3),
                bar_count=1,
                mood_tag=top_mood,
                has_drop=b0["has_drop"],
                reason="Full available segment",
            )
        )
    return selected


def classify_song_energy(
    bpm: float,
    bass_energy_ratio: float,
    zcr: float,
    silence_ratio: float,
    rms_db: float,
) -> AudioTextureProfile:
    """Classify any user-supplied song into a pacing/VFX preset profile from DSP features."""
    if bass_energy_ratio >= 0.50 and 90.0 <= bpm <= 130.0:
        pid, density = "slowed_phonk", "micro"
        styles = ["aura_sigma_freeze", "vs_crossover_blur", "season_round_progression", "action_music_sync"]
    elif bpm >= 135.0 and bass_energy_ratio >= 0.36:
        pid, density = "fast_funk", "micro"
        styles = ["sfx_amv_flash", "velocity_edit", "anime_cartoon_action", "beat_sync"]
    elif zcr >= 0.14 and bpm >= 118.0:
        pid, density = "pop_sfx", "micro"
        styles = ["sfx_amv_flash", "beat_sync", "transition_based"]
    elif silence_ratio >= 0.06 or zcr < 0.06:
        pid, density = "ambient_aesthetic", "high"
        styles = ["twixtor_scenic_aesthetic", "cinematic_mood", "emotional_montage"]
    else:
        pid, density = "dialogue_review", "medium"
        styles = ["split_commentary_presenter", "multi_clip_storytelling", "two_phase_narrative_drop"]

    return AudioTextureProfile(
        profile_id=pid,
        bass_energy_ratio=round(float(bass_energy_ratio), 3),
        zcr=round(float(zcr), 4),
        silence_ratio=round(float(silence_ratio), 3),
        rms_db=round(float(rms_db), 1),
        recommended_cut_density=density,
        recommended_styles=styles,
    )


def analyze_pcm_signal(
    samples: np.ndarray,
    sample_rate: int = _SR,
) -> Dict[str, Any]:
    """Pure numpy DSP analysis of a 1-D mono float32 signal in [-1, 1]."""
    n_samples = int(samples.size)
    if n_samples < _N_FFT * 2:
        dur = round(n_samples / float(sample_rate), 3) if n_samples > 0 else 0.0
        return {
            "duration_seconds": dur,
            "bpm": 120.0,
            "beats": [],
            "downbeats": [],
            "drops": [],
            "energy_curve": [0.0],
            "sections": [
                MusicSection(
                    label="verse",
                    start_time=0.0,
                    end_time=max(0.1, dur),
                    duration=max(0.1, dur),
                    avg_energy=0.0,
                    peak_energy=0.0,
                ).model_dump()
            ],
        }

    dur = float(n_samples) / float(sample_rate)
    fps = float(sample_rate) / float(_HOP)

    # 1. Framed STFT magnitude (vectorized stride trick)
    n_frames = 1 + (n_samples - _N_FFT) // _HOP
    strides = (samples.strides[0] * _HOP, samples.strides[0])
    frames = np.lib.stride_tricks.as_strided(
        samples,
        shape=(n_frames, _N_FFT),
        strides=strides,
    )
    window = np.hanning(_N_FFT).astype(np.float32)
    spec = np.abs(np.fft.rfft(frames * window, axis=1))
    freqs = np.fft.rfftfreq(_N_FFT, d=1.0 / sample_rate)

    # 2. Dual-band spectral flux onset envelope (kick/bass weighted + full band)
    low_mask = (freqs >= 25.0) & (freqs <= 220.0)
    spec_diff = np.maximum(0.0, np.diff(spec, axis=0, prepend=spec[:1]))
    bass_flux = np.sum(spec_diff[:, low_mask], axis=1)
    full_flux = np.sum(spec_diff, axis=1)

    def _safe_norm(arr: np.ndarray) -> np.ndarray:
        mx = float(np.percentile(arr, 99)) if arr.size > 0 else 0.0
        return np.clip(arr / mx, 0.0, 1.5) if mx > 1e-8 else np.zeros_like(arr)

    onset_raw = 0.65 * _safe_norm(bass_flux) + 0.35 * _safe_norm(full_flux)
    # Local adaptive baseline subtraction so sustained dense choruses keep sharp peaks
    win_half = max(2, int(round(0.25 * fps)))
    kernel = np.ones(2 * win_half + 1, dtype=np.float32) / float(2 * win_half + 1)
    local_mean = np.convolve(onset_raw, kernel, mode="same")
    onset_env = np.maximum(0.0, onset_raw - 0.85 * local_mean)
    peak_env = float(np.max(onset_env))
    if peak_env > 1e-8:
        onset_env = onset_env / peak_env

    # RMS energy per frame and per 0.5s bin
    frame_rms = np.sqrt(np.mean((frames * frames), axis=1))
    bin_frames = max(1, int(round(0.5 * fps)))
    n_bins = max(1, int(math.ceil(n_frames / bin_frames)))
    energy_bins = np.zeros(n_bins, dtype=np.float32)
    bass_rms = np.sum(spec[:, low_mask] ** 2, axis=1)
    bass_bins = np.zeros(n_bins, dtype=np.float32)
    for bi in range(n_bins):
        s_i = bi * bin_frames
        e_i = min(n_frames, s_i + bin_frames)
        energy_bins[bi] = float(np.mean(frame_rms[s_i:e_i]))
        bass_bins[bi] = float(np.mean(bass_rms[s_i:e_i]))
    max_e = float(np.max(energy_bins))
    energy_norm = (energy_bins / max_e) if max_e > 1e-8 else np.zeros_like(energy_bins)

    # 3. Tempo estimation via weighted onset autocorrelation over [65, 195] BPM
    ac_raw = np.correlate(onset_env, onset_env, mode="full")[n_frames - 1 :]
    min_lag = max(2, int(round(60.0 / 195.0 * fps)))
    max_lag = min(n_frames - 2, int(round(60.0 / 65.0 * fps)))
    bpm = 120.0
    if max_lag > min_lag and peak_env > 1e-8:
        lags = np.arange(min_lag, max_lag + 1)
        bpms = 60.0 * fps / lags
        # Gentle log-normal prior centered around 120 BPM reduces octave/half-tempo confusion
        prior = np.exp(-0.5 * ((np.log2(bpms / 120.0)) / 0.55) ** 2)
        scores = ac_raw[lags] * prior
        best_lag = int(lags[int(np.argmax(scores))])
        # Sub-frame parabolic refinement around best_lag
        if 1 <= best_lag < len(ac_raw) - 1:
            y0, y1, y2 = float(ac_raw[best_lag - 1]), float(ac_raw[best_lag]), float(ac_raw[best_lag + 1])
            denom = 2.0 * (y0 - 2.0 * y1 + y2)
            delta = (y0 - y2) / denom if abs(denom) > 1e-9 else 0.0
            delta = max(-0.5, min(0.5, delta))
            period_frames = float(best_lag) + delta
        else:
            period_frames = float(best_lag)
        bpm = round(float(np.clip(60.0 * fps / max(1.0, period_frames), 65.0, 195.0)), 2)

    # 4. Dynamic Programming beat tracker (combines onset hits + constant period continuity)
    beats: List[float] = []
    if peak_env > 1e-6 and dur >= 1.5:
        period = 60.0 / bpm * fps
        dp = np.zeros(n_frames, dtype=np.float32)
        back = np.full(n_frames, -1, dtype=np.int32)
        tightness = 8.0

        lo_off = max(1, int(round(period * 0.65)))
        hi_off = max(lo_off + 1, int(round(period * 1.35)))
        offsets = np.arange(-hi_off, -lo_off + 1)
        penalties = -tightness * (np.log(np.maximum(1.0, -offsets) / period) ** 2)

        for t in range(n_frames):
            dp[t] = onset_env[t]
            valid = offsets + t
            mask = valid >= 0
            if np.any(mask):
                cand_idx = valid[mask]
                cand_scores = dp[cand_idx] + penalties[mask]
                best_k = int(np.argmax(cand_scores))
                if cand_scores[best_k] > 0.0:
                    dp[t] = onset_env[t] + float(cand_scores[best_k])
                    back[t] = int(cand_idx[best_k])

        # Trace back from best ending beat within final 1.8 periods
        tail_start = max(0, int(round(n_frames - 1.8 * period)))
        curr = tail_start + int(np.argmax(dp[tail_start:]))
        beat_frames_rev: List[int] = []
        while curr >= 0:
            beat_frames_rev.append(curr)
            curr = int(back[curr])
        beat_frames = sorted(set(beat_frames_rev))

        # Keep true strong beat sequence matching local onset peaks
        beats = [round(bf / fps, 3) for bf in beat_frames if bf < n_frames]

    # 5. Downbeats (select best 4/4 phase offset)
    downbeats: List[float] = []
    if len(beats) >= 4:
        phase_scores = [0.0, 0.0, 0.0, 0.0]
        for idx, bt in enumerate(beats):
            f_idx = min(n_frames - 1, max(0, int(round(bt * fps))))
            e_idx = min(n_bins - 1, int(bt / 0.5))
            phase_scores[idx % 4] += float(onset_env[f_idx]) * 0.6 + float(energy_norm[e_idx]) * 0.4
        best_phase = int(np.argmax(phase_scores))
        downbeats = [beats[i] for i in range(best_phase, len(beats), 4)]
    elif beats:
        downbeats = beats[::4]

    # 6. Drop detection (sudden post-buildup RMS + bass surge aligned near downbeat/beat)
    drops: List[BeatDropEvent] = []
    if n_bins >= 6:
        # 0.5s bins -> look at 2.0s before (4 bins) vs 1.5s after (3 bins)
        win_pre = 4
        win_post = 3
        for bi in range(2, n_bins - 1):
            pre_slice = energy_norm[max(0, bi - win_pre) : bi]
            post_slice = energy_norm[bi : min(n_bins, bi + win_post)]
            pre_e = float(np.mean(pre_slice))
            post_e = float(np.mean(post_slice))
            jump = post_e - pre_e
            if jump >= 0.24 and post_e >= 0.45:
                t_raw = bi * 0.5
                # Snap drop to closest beat within ±0.35s if available
                snapped = t_raw
                if beats:
                    nearest = min(beats, key=lambda b: abs(b - t_raw))
                    if abs(nearest - t_raw) <= 0.35:
                        snapped = nearest
                # Avoid duplicate drop markers within 4.0s
                norm_jump = round(min(1.0, jump / 0.65), 3)
                if drops and (snapped - drops[-1].timestamp) < 4.0:
                    if norm_jump > drops[-1].strength:
                        drops[-1] = BeatDropEvent(
                            timestamp=round(snapped, 3),
                            strength=norm_jump,
                            pre_drop_energy=round(pre_e, 3),
                            post_drop_energy=round(post_e, 3),
                        )
                else:
                    drops.append(
                        BeatDropEvent(
                            timestamp=round(snapped, 3),
                            strength=norm_jump,
                            pre_drop_energy=round(pre_e, 3),
                            post_drop_energy=round(post_e, 3),
                        )
                    )

    # 7. Structural section segmentation from smoothed energy profile + drops
    sections = _segment_sections(energy_norm, dur, drops)

    # 8. ZE-15.2 & ZE-16.2: Song-energy texture, spectral brightness/flatness, major/minor proxy & multi-mood scores
    total_power = float(np.sum(spec ** 2) + 1e-12)
    bass_power = float(np.sum(spec[:, low_mask] ** 2))
    bass_energy_ratio = bass_power / total_power
    zcr_val = float(np.mean(np.abs(np.diff(np.signbit(samples)))))
    rms_all = float(np.sqrt(np.mean(samples ** 2) + 1e-12))
    rms_db_val = 20.0 * math.log10(max(rms_all, 1e-6))
    silence_r = float(np.mean(20.0 * np.log10(np.maximum(frame_rms, 1e-6)) < -35.0))

    mag_sum = np.sum(spec, axis=1) + 1e-9
    centroid_per_frame = np.sum(spec * freqs[None, :], axis=1) / mag_sum
    spec_centroid_hz = float(np.mean(centroid_per_frame))
    geom_mean = np.exp(np.mean(np.log(np.maximum(spec, 1e-9)), axis=1))
    arith_mean = np.mean(spec, axis=1) + 1e-9
    spec_flatness = float(np.mean(np.clip(geom_mean / arith_mean, 0.0, 1.0)))
    dyn_range = float(np.clip(np.std(energy_norm) * 2.5, 0.0, 1.0)) if energy_norm.size > 1 else 0.0
    maj_min = _estimate_major_minor_balance(spec, freqs)

    audio_profile = classify_song_energy(bpm, bass_energy_ratio, zcr_val, silence_r, rms_db_val)
    audio_profile.spectral_centroid_hz = round(spec_centroid_hz, 1)
    audio_profile.spectral_flatness = round(spec_flatness, 3)
    audio_profile.dynamic_range = round(dyn_range, 3)

    mood_scores = compute_multimood_scores(
        bpm=bpm,
        bass_energy_ratio=bass_energy_ratio,
        zcr=zcr_val,
        silence_ratio=silence_r,
        rms_db=rms_db_val,
        spectral_centroid_hz=spec_centroid_hz,
        spectral_flatness=spec_flatness,
        dynamic_range=dyn_range,
        drop_count=len(drops),
        major_minor_balance=maj_min,
    )
    hooks = detect_bar_quality_hooks(
        dur,
        [float(x) for x in energy_norm.tolist()],
        bpm,
        beats,
        downbeats,
        drops,
        mood_scores,
    )

    return {
        "duration_seconds": round(dur, 3),
        "bpm": bpm,
        "beats": beats,
        "downbeats": downbeats,
        "drops": [d.model_dump() for d in drops],
        "energy_curve": [round(float(x), 4) for x in energy_norm.tolist()],
        "sections": [s.model_dump() for s in sections],
        "audio_profile": audio_profile.model_dump(),
        "major_minor_balance": round(float(maj_min), 4),
        "mood_scores": mood_scores,
        "hooks": [h.model_dump() for h in hooks],
    }


def _segment_sections(
    energy_norm: np.ndarray,
    duration: float,
    drops: List[BeatDropEvent],
) -> List[MusicSection]:
    """Label continuous musical sections without assuming rigid song templates."""
    if duration <= 0.0 or energy_norm.size == 0:
        return []
    n_bins = int(energy_norm.size)
    bin_sec = 0.5
    if duration <= 6.0 or n_bins < 8:
        avg_e = float(np.mean(energy_norm))
        pk_e = float(np.max(energy_norm))
        return [
            MusicSection(
                label="drop" if avg_e >= 0.65 else ("breakdown" if avg_e < 0.3 else "verse"),
                start_time=0.0,
                end_time=round(duration, 3),
                duration=round(duration, 3),
                avg_energy=round(avg_e, 3),
                peak_energy=round(pk_e, 3),
            )
        ]

    # Smooth 0.5s energy curve with 2.0s box filter and detect coarse regime changes (>= 3.0s chunks)
    k = np.ones(4, dtype=np.float32) / 4.0
    smooth = np.convolve(energy_norm, k, mode="same")
    low_t = float(np.percentile(smooth, 35))
    high_t = float(np.percentile(smooth, 72))

    # Quantize each bin into low(0) / mid(1) / high(2), merge spans < 2.5s
    levels = [2 if v >= high_t else (0 if v <= low_t else 1) for v in smooth]
    boundaries = [0]
    for i in range(1, n_bins):
        if levels[i] != levels[i - 1] and (i - boundaries[-1]) >= 5:
            boundaries.append(i)
    if n_bins - boundaries[-1] < 4 and len(boundaries) > 1:
        boundaries[-1] = n_bins
    else:
        boundaries.append(n_bins)

    drop_times = [d.timestamp for d in drops]
    sections: List[MusicSection] = []
    for idx in range(len(boundaries) - 1):
        b0, b1 = boundaries[idx], boundaries[idx + 1]
        s_t = round(b0 * bin_sec, 3)
        e_t = round(min(duration, b1 * bin_sec), 3)
        if e_t <= s_t:
            continue
        sl = energy_norm[b0:b1]
        avg_e = float(np.mean(sl))
        pk_e = float(np.max(sl))
        lvl = levels[b0]

        has_drop_near_start = any(abs(dt - s_t) <= 2.0 for dt in drop_times)
        next_lvl = levels[boundaries[idx + 1]] if idx + 1 < len(boundaries) - 1 and boundaries[idx + 1] < n_bins else None

        if idx == 0 and lvl <= 1 and s_t < 1.0 and (e_t - s_t) <= duration * 0.4:
            label = "intro"
        elif idx == len(boundaries) - 2 and lvl <= 1 and len(sections) >= 2:
            label = "outro"
        elif has_drop_near_start or (lvl == 2 and any(s_t <= dt <= e_t for dt in drop_times)):
            label = "drop"
        elif lvl == 2:
            label = "chorus"
        elif next_lvl == 2 or any(0.0 < (dt - e_t) <= 1.5 for dt in drop_times):
            label = "buildup"
        elif lvl == 0:
            label = "breakdown"
        else:
            label = "verse"

        sections.append(
            MusicSection(
                label=label,
                start_time=s_t,
                end_time=e_t,
                duration=round(e_t - s_t, 3),
                avg_energy=round(avg_e, 3),
                peak_energy=round(pk_e, 3),
            )
        )
    return sections


def recommend_music_segments(
    duration_seconds: float,
    energy_curve: List[float],
    beats: List[float],
    drops: List[BeatDropEvent],
    sections: List[MusicSection],
    *,
    window_duration: float = 30.0,
) -> Dict[str, MusicSegmentRecommendation]:
    """Recommend best music segment per creative energy profile."""
    if duration_seconds <= 0.1 or not energy_curve:
        return {}

    win_dur = min(duration_seconds, max(3.0, float(window_duration)))
    bin_sec = 0.5
    win_bins = max(1, int(round(win_dur / bin_sec)))
    arr = np.asarray(energy_curve, dtype=np.float32)
    n_bins = int(arr.size)

    def _beats_in(s_t: float, e_t: float) -> int:
        return sum(1 for b in beats if s_t <= b <= e_t)

    def _has_drop_in(s_t: float, e_t: float) -> bool:
        return any(s_t <= d.timestamp <= e_t for d in drops)

    recs: Dict[str, MusicSegmentRecommendation] = {}
    max_start_bin = max(0, n_bins - win_bins)
    drop_times = [d.timestamp for d in drops]

    for profile in ("explosive", "high", "medium", "low"):
        best_score = -1e9
        best_start = 0.0
        for b0 in range(0, max_start_bin + 1):
            s_t = b0 * bin_sec
            e_t = min(duration_seconds, s_t + win_dur)
            sl = arr[b0 : b0 + win_bins]
            mean_e = float(np.mean(sl))
            pk_e = float(np.max(sl))
            has_drop = any(s_t <= dt <= e_t for dt in drop_times)
            # Prefer segments starting near buildup->drop or clean boundary
            drop_bonus = 0.35 if has_drop and profile in {"explosive", "high"} else 0.0
            if profile == "explosive":
                score = mean_e * 0.55 + pk_e * 0.45 + drop_bonus
            elif profile == "high":
                score = mean_e * 0.70 + pk_e * 0.30 + drop_bonus
            elif profile == "medium":
                # Dynamic contrast between first half and second half
                mid = max(1, len(sl) // 2)
                rise = max(0.0, float(np.mean(sl[mid:]) - np.mean(sl[:mid])))
                score = mean_e * 0.5 + rise * 0.8
            else:  # low / emotional / calm
                score = (1.0 - abs(mean_e - 0.32)) - pk_e * 0.25
            if score > best_score:
                best_score = score
                best_start = s_t

        # Snap start slightly toward nearest beat/downbeat if within 0.4s
        if beats and best_start > 0.4:
            nearest_b = min(beats, key=lambda b: abs(b - best_start))
            if abs(nearest_b - best_start) <= 0.4:
                best_start = max(0.0, nearest_b)
        best_end = round(min(duration_seconds, best_start + win_dur), 3)
        best_start = round(max(0.0, best_end - win_dur), 3)
        b_s = int(best_start / bin_sec)
        b_e = min(n_bins, max(b_s + 1, int(best_end / bin_sec)))
        avg_e = float(np.mean(arr[b_s:b_e]))
        has_drop = _has_drop_in(best_start, best_end)

        recs[profile] = MusicSegmentRecommendation(
            profile=profile,
            start_time=best_start,
            end_time=best_end,
            duration=round(best_end - best_start, 3),
            avg_energy=round(avg_e, 3),
            beat_count=_beats_in(best_start, best_end),
            has_drop=has_drop,
            reason=(
                "Captures buildup into beat drop peak"
                if has_drop and profile in {"explosive", "high"}
                else ("Sustained dynamic musical progression" if profile != "low" else "Lower-intensity melodic window suited for emotional/calm pacing")
            ),
        )
    return recs


class MusicAnalyzerService:
    """Decodes audio via FFmpeg, runs CPU beat/drop/section analysis, and caches in SQLite."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.ffmpeg_path = self.settings.ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"

    def _decode_pcm_float32(self, file_path: Path) -> np.ndarray:
        cmd = [
            str(self.ffmpeg_path),
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(file_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(_SR),
            "-f",
            "f32le",
            "-",
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
        if proc.returncode != 0 or not proc.stdout:
            err = proc.stderr.decode("utf-8", errors="replace")
            raise ProcessingError(f"FFmpeg audio decode failed for '{file_path.name}': {err}")
        return np.frombuffer(proc.stdout, dtype=np.float32).copy()

    def analyze_track(
        self,
        music_track_id: str,
        *,
        window_duration: float = 30.0,
        force_refresh: bool = False,
    ) -> MusicTrackAnalysis:
        """Analyze full audio track (or return cached SQLite analysis if file unchanged)."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tr = conn.execute("SELECT * FROM music_tracks WHERE id = ?", (music_track_id,)).fetchone()
            if not tr:
                raise NotFoundError(f"Music track '{music_track_id}' not found.")
            media = conn.execute(
                "SELECT id, storage_path FROM media_assets WHERE id = ?",
                (tr["media_asset_id"],),
            ).fetchone()
            if not media or not media["storage_path"]:
                raise NotFoundError(f"Media asset '{tr['media_asset_id']}' file missing.")
            raw_p = str(media["storage_path"])
            p_obj = Path(raw_p)
            file_path = p_obj if p_obj.is_absolute() else (self.layout.media / p_obj)
            if not file_path.is_file():
                raise NotFoundError(f"Audio file not found on disk: '{file_path}'.")

            stat = file_path.stat()
            sig = f"{stat.st_size}_{int(stat.st_mtime)}"
            source_type = str(tr["source_type"] or "") if "source_type" in set(tr.keys()) else ""

            track_mood_hints: List[str] = []
            if "mood_tags_json" in set(tr.keys()) and tr["mood_tags_json"]:
                try:
                    parsed_m = json.loads(tr["mood_tags_json"])
                    if isinstance(parsed_m, list):
                        track_mood_hints = [str(x) for x in parsed_m]
                except (TypeError, ValueError):
                    track_mood_hints = []

            if not force_refresh:
                cached = conn.execute(
                    """
                    SELECT * FROM music_analyses
                    WHERE music_track_id = ? AND source_signature = ? AND analysis_version = ?
                    """,
                    (music_track_id, sig, ANALYSIS_VERSION),
                ).fetchone()
                c_keys = set(cached.keys()) if cached else set()
                has_persisted_profile = bool(
                    cached
                    and "audio_profile_json" in c_keys
                    and cached["audio_profile_json"]
                    and cached["audio_profile_json"] != "{}"
                )
                if cached and has_persisted_profile:
                    drops_parsed = [BeatDropEvent(**d) for d in json.loads(cached["drops_json"] or "[]")]
                    secs_parsed = [MusicSection(**s) for s in json.loads(cached["sections_json"] or "[]")]
                    beats_list = json.loads(cached["beats_json"] or "[]")
                    e_curve = json.loads(cached["energy_curve_json"] or "[]")
                    persisted_prof = AudioTextureProfile(**json.loads(cached["audio_profile_json"]))
                    persisted_moods = json.loads(cached["mood_scores_json"] or "{}") if "mood_scores_json" in c_keys else {}
                    persisted_hooks = [
                        DetectedHookWindow(**h)
                        for h in (json.loads(cached["hooks_json"] or "[]") if "hooks_json" in c_keys else [])
                    ]
                    recs = recommend_music_segments(
                        float(tr["duration_seconds"] or len(e_curve) * 0.5),
                        e_curve,
                        beats_list,
                        drops_parsed,
                        secs_parsed,
                        window_duration=window_duration,
                    )
                    stem_used: Optional[str] = None
                    stem_p_str: Optional[str] = None
                    if source_type == "video_extract":
                        s_cand = resolve_stem_cache_path(file_path)
                        s_meta = load_cached_stem_meta(s_cand, sig)
                        if s_meta:
                            stem_used = str(s_meta.get("method") or "") or None
                            stem_p_str = str(s_cand)
                    return MusicTrackAnalysis(
                        id=str(cached["id"]),
                        music_track_id=music_track_id,
                        media_asset_id=str(tr["media_asset_id"]),
                        duration_seconds=round(float(tr["duration_seconds"] or len(e_curve) * 0.5), 3),
                        bpm=float(cached["bpm"]),
                        beats=beats_list,
                        downbeats=json.loads(cached["downbeats_json"] or "[]"),
                        drops=drops_parsed,
                        energy_curve=e_curve,
                        sections=secs_parsed,
                        recommendations=recs,
                        audio_profile=persisted_prof,
                        mood_scores=persisted_moods,
                        hooks=persisted_hooks,
                        stem_separation_used=stem_used,
                        stem_audio_path=stem_p_str,
                        is_cached=True,
                    )

        # ZE-28.4: Isolate instrumental+percussion stem on video_extract tracks before DSP analysis
        decode_target = file_path
        stem_separation_used: Optional[str] = None
        stem_audio_path: Optional[str] = None
        if source_type == "video_extract":
            stem_cand = resolve_stem_cache_path(file_path)
            stem_meta = load_cached_stem_meta(stem_cand, sig)
            if stem_meta is None:
                try:
                    stem_meta = extract_instrumental_stem_wav(
                        file_path,
                        stem_cand,
                        ffmpeg_path=str(self.ffmpeg_path),
                        sample_rate=_SR,
                    )
                except Exception as exc:
                    logger.warning(
                        "Stem separation failed for video_extract track %s (%s); analyzing raw mix",
                        music_track_id,
                        exc,
                    )
                    stem_meta = None
            if stem_meta and stem_cand.is_file():
                decode_target = stem_cand
                stem_separation_used = str(stem_meta.get("method") or "") or None
                stem_audio_path = str(stem_cand)

        # Decode and analyze outside DB lock
        samples = self._decode_pcm_float32(decode_target)
        res = analyze_pcm_signal(samples, sample_rate=_SR)
        dur = float(res["duration_seconds"])
        drops_objs = [BeatDropEvent(**d) for d in res["drops"]]
        secs_objs = [MusicSection(**s) for s in res["sections"]]
        audio_prof_obj = AudioTextureProfile(**res["audio_profile"]) if res.get("audio_profile") else None

        # Fuse optional track metadata mood hints without mutating raw DSP audio_profile
        mood_scores_map = dict(res.get("mood_scores") or {})
        if track_mood_hints and audio_prof_obj is not None:
            mood_scores_map = compute_multimood_scores(
                bpm=res["bpm"],
                bass_energy_ratio=audio_prof_obj.bass_energy_ratio,
                zcr=audio_prof_obj.zcr,
                silence_ratio=audio_prof_obj.silence_ratio,
                rms_db=audio_prof_obj.rms_db,
                spectral_centroid_hz=audio_prof_obj.spectral_centroid_hz,
                spectral_flatness=audio_prof_obj.spectral_flatness,
                dynamic_range=audio_prof_obj.dynamic_range,
                drop_count=len(drops_objs),
                major_minor_balance=float(res.get("major_minor_balance", 0.0)),
                metadata_mood_hints=track_mood_hints,
            )
        hooks_objs = detect_bar_quality_hooks(
            dur,
            res["energy_curve"],
            res["bpm"],
            res["beats"],
            res["downbeats"],
            drops_objs,
            mood_scores_map,
        )
        recs = recommend_music_segments(
            dur,
            res["energy_curve"],
            res["beats"],
            drops_objs,
            secs_objs,
            window_duration=window_duration,
        )

        aid = f"ma_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO music_analyses (
                    id, music_track_id, media_asset_id, source_signature, bpm,
                    beat_count, beats_json, downbeats_json, drops_json,
                    energy_curve_json, sections_json, recommendations_json,
                    audio_profile_json, mood_scores_json, hooks_json,
                    analysis_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(music_track_id, source_signature, analysis_version) DO UPDATE SET
                    bpm = excluded.bpm,
                    beat_count = excluded.beat_count,
                    beats_json = excluded.beats_json,
                    downbeats_json = excluded.downbeats_json,
                    drops_json = excluded.drops_json,
                    energy_curve_json = excluded.energy_curve_json,
                    sections_json = excluded.sections_json,
                    recommendations_json = excluded.recommendations_json,
                    audio_profile_json = excluded.audio_profile_json,
                    mood_scores_json = excluded.mood_scores_json,
                    hooks_json = excluded.hooks_json,
                    created_at = excluded.created_at
                """,
                (
                    aid,
                    music_track_id,
                    str(tr["media_asset_id"]),
                    sig,
                    res["bpm"],
                    len(res["beats"]),
                    json.dumps(res["beats"]),
                    json.dumps(res["downbeats"]),
                    json.dumps(res["drops"]),
                    json.dumps(res["energy_curve"]),
                    json.dumps(res["sections"]),
                    json.dumps({k: v.model_dump() for k, v in recs.items()}),
                    audio_prof_obj.model_dump_json() if audio_prof_obj else "{}",
                    json.dumps(mood_scores_map),
                    json.dumps([h.model_dump() for h in hooks_objs]),
                    ANALYSIS_VERSION,
                    now,
                ),
            )
            # Refresh AI-detected hooks inside music_hooks WITHOUT touching manual pinned hooks!
            conn.execute(
                "DELETE FROM music_hooks WHERE music_track_id = ? AND source = 'ai'",
                (music_track_id,),
            )
            for h in hooks_objs:
                conn.execute(
                    """
                    INSERT INTO music_hooks (
                        id, music_track_id, source, label, start_time, end_time,
                        mood_tag, energy_score, prompt_note, is_pinned, created_at, updated_at
                    ) VALUES (?, ?, 'ai', ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        f"hk_ai_{uuid.uuid4().hex[:10]}",
                        music_track_id,
                        h.label,
                        h.start_time,
                        h.end_time,
                        h.mood_tag,
                        h.quality_score,
                        h.reason,
                        now,
                        now,
                    ),
                )
            conn.execute(
                "UPDATE music_tracks SET duration_seconds = ? WHERE id = ? AND (duration_seconds IS NULL OR duration_seconds <= 0)",
                (dur, music_track_id),
            )
            conn.commit()

        return MusicTrackAnalysis(
            id=aid,
            music_track_id=music_track_id,
            media_asset_id=str(tr["media_asset_id"]),
            duration_seconds=dur,
            bpm=res["bpm"],
            beats=res["beats"],
            downbeats=res["downbeats"],
            drops=drops_objs,
            energy_curve=res["energy_curve"],
            sections=secs_objs,
            recommendations=recs,
            audio_profile=audio_prof_obj,
            mood_scores=mood_scores_map,
            hooks=hooks_objs,
            stem_separation_used=stem_separation_used,
            stem_audio_path=stem_audio_path,
            is_cached=False,
        )
