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
    is_cached: bool = False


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
                if drops and (snapped - drops[-1].timestamp) < 4.0:
                    if jump > drops[-1].strength:
                        drops[-1] = BeatDropEvent(
                            timestamp=round(snapped, 3),
                            strength=round(min(1.0, jump / 0.65), 3),
                            pre_drop_energy=round(pre_e, 3),
                            post_drop_energy=round(post_e, 3),
                        )
                else:
                    drops.append(
                        BeatDropEvent(
                            timestamp=round(snapped, 3),
                            strength=round(min(1.0, jump / 0.65), 3),
                            pre_drop_energy=round(pre_e, 3),
                            post_drop_energy=round(post_e, 3),
                        )
                    )

    # 7. Structural section segmentation from smoothed energy profile + drops
    sections = _segment_sections(energy_norm, dur, drops)

    return {
        "duration_seconds": round(dur, 3),
        "bpm": bpm,
        "beats": beats,
        "downbeats": downbeats,
        "drops": [d.model_dump() for d in drops],
        "energy_curve": [round(float(x), 4) for x in energy_norm.tolist()],
        "sections": [s.model_dump() for s in sections],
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

            if not force_refresh:
                cached = conn.execute(
                    """
                    SELECT * FROM music_analyses
                    WHERE music_track_id = ? AND source_signature = ? AND analysis_version = ?
                    """,
                    (music_track_id, sig, ANALYSIS_VERSION),
                ).fetchone()
                if cached:
                    drops_parsed = [BeatDropEvent(**d) for d in json.loads(cached["drops_json"] or "[]")]
                    secs_parsed = [MusicSection(**s) for s in json.loads(cached["sections_json"] or "[]")]
                    beats_list = json.loads(cached["beats_json"] or "[]")
                    e_curve = json.loads(cached["energy_curve_json"] or "[]")
                    recs = recommend_music_segments(
                        float(tr["duration_seconds"] or len(e_curve) * 0.5),
                        e_curve,
                        beats_list,
                        drops_parsed,
                        secs_parsed,
                        window_duration=window_duration,
                    )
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
                        is_cached=True,
                    )

        # Decode and analyze outside DB lock
        samples = self._decode_pcm_float32(file_path)
        res = analyze_pcm_signal(samples, sample_rate=_SR)
        dur = float(res["duration_seconds"])
        drops_objs = [BeatDropEvent(**d) for d in res["drops"]]
        secs_objs = [MusicSection(**s) for s in res["sections"]]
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
                    analysis_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(music_track_id, source_signature, analysis_version) DO UPDATE SET
                    bpm = excluded.bpm,
                    beat_count = excluded.beat_count,
                    beats_json = excluded.beats_json,
                    downbeats_json = excluded.downbeats_json,
                    drops_json = excluded.drops_json,
                    energy_curve_json = excluded.energy_curve_json,
                    sections_json = excluded.sections_json,
                    recommendations_json = excluded.recommendations_json,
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
                    ANALYSIS_VERSION,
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
            is_cached=False,
        )
