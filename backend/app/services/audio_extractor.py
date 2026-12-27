"""Extracts and analyzes 16kHz mono WAV audio tracks from media assets using FFmpeg & FFprobe."""

import json
import logging
import math
import re
import subprocess
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    np = None

from app.core.config import get_settings
from app.core.errors import ProcessingError

logger = logging.getLogger("zezedit.audio_extractor")

_SILENCE_START_REGEX = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END_REGEX = re.compile(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)")


@dataclass
class AudioMetadata:
    has_audio: bool = True
    sample_rate: Optional[int] = 16000
    channels: Optional[int] = 1
    codec_name: Optional[str] = "pcm_s16le"
    bit_rate: Optional[int] = None
    duration_seconds: float = 0.0
    speech_density: float = 1.0
    silence_intervals: List[Dict[str, float]] = field(default_factory=list)
    prosody_windows: List[Dict[str, Any]] = field(default_factory=list)
    selected_stream_ordinal: int = 0
    selected_language: Optional[str] = None
    available_audio_tracks: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


_ISO_639_2_TO_1 = {
    "eng": "en",
    "en": "en",
    "hin": "hi",
    "hi": "hi",
    "jpn": "ja",
    "ja": "ja",
    "spa": "es",
    "es": "es",
    "fra": "fr",
    "fre": "fr",
    "fr": "fr",
    "deu": "de",
    "ger": "de",
    "de": "de",
    "kor": "ko",
    "ko": "ko",
    "zho": "zh",
    "chi": "zh",
    "zh": "zh",
    "por": "pt",
    "pt": "pt",
    "rus": "ru",
    "ru": "ru",
}


def normalize_language_code(raw_lang: Optional[str]) -> Optional[str]:
    """Normalize FFprobe audio language tag to a 2-letter Whisper ISO-639-1 code when known."""
    if not raw_lang:
        return None
    cleaned = str(raw_lang).strip().lower()
    if not cleaned or cleaned in ("und", "unknown", "none"):
        return None
    return _ISO_639_2_TO_1.get(cleaned, cleaned[:2] if len(cleaned) >= 2 and cleaned.isalpha() else None)


def select_best_audio_stream(
    streams: List[Dict[str, Any]],
    preferred_languages: Tuple[str, ...] = ("en", "hi", "ja"),
) -> Tuple[int, Dict[str, Any], Optional[str]]:
    """Choose the cleanest audio track ordinal on multi-track media (preferring English when present)."""
    if not streams:
        return 0, {}, None

    scored: List[Tuple[Tuple[int, int, int, int], int, Dict[str, Any], Optional[str]]] = []
    for ordinal, st in enumerate(streams):
        tags = st.get("tags") or {}
        disp = st.get("disposition") or {}
        norm_lang = normalize_language_code(tags.get("language"))
        title = str(tags.get("title") or "").lower()

        if norm_lang and norm_lang in preferred_languages:
            lang_rank = len(preferred_languages) - preferred_languages.index(norm_lang)
        elif norm_lang:
            lang_rank = 1
        else:
            lang_rank = 0

        # Penalize commentary/descriptive tracks relative to primary dialogue tracks
        is_commentary = 1 if ("commentary" in title or disp.get("comment") == 1) else 0
        is_default = 1 if disp.get("default") == 1 else 0
        ch = int(st.get("channels") or 0)

        rank_key = (lang_rank, 1 - is_commentary, is_default, ch)
        scored.append((rank_key, ordinal, st, norm_lang))

    # Stable tie-breaker: preserve earliest ordinal on equal rank
    scored.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    _, best_ordinal, best_stream, best_lang = scored[0]
    return best_ordinal, best_stream, best_lang


def inspect_audio_stream(
    input_path: Path,
    preferred_languages: Tuple[str, ...] = ("en", "hi", "ja"),
) -> AudioMetadata:
    """Inspect input media for audio streams and select the best track via FFprobe."""
    settings = get_settings()
    ffprobe_bin = settings.ffprobe_path or "ffprobe"

    if not input_path.exists():
        raise ProcessingError(f"Input media file does not exist: {input_path}")

    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-select_streams", "a",
        "-show_entries", "stream=index,codec_name,channels,sample_rate,bit_rate,duration,disposition:stream_tags=language,title",
        "-show_entries", "format=duration,bit_rate",
        "-of", "json",
        str(input_path),
    ]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        probe_data = json.loads(proc.stdout)
    except Exception as exc:
        logger.warning("FFprobe audio inspection failed for %s: %s", input_path.name, exc)
        return AudioMetadata(has_audio=False, duration_seconds=0.0, speech_density=0.0)

    streams = probe_data.get("streams", [])
    if not streams:
        # No audio stream found
        fmt = probe_data.get("format", {})
        dur = float(fmt.get("duration", 0.0))
        logger.info("Media %s contains NO audio streams.", input_path.name)
        return AudioMetadata(
            has_audio=False,
            sample_rate=None,
            channels=None,
            codec_name=None,
            bit_rate=None,
            duration_seconds=dur,
            speech_density=0.0,
            silence_intervals=[{"start": 0.0, "end": dur, "duration": dur}] if dur > 0 else [],
        )

    # Select best audio stream across multi-track containers (e.g. MKV with hin/eng/jpn)
    best_ordinal, st, selected_lang = select_best_audio_stream(streams, preferred_languages=preferred_languages)
    fmt = probe_data.get("format", {})
    dur = float(st.get("duration") or fmt.get("duration") or 0.0)
    sr = int(st["sample_rate"]) if "sample_rate" in st and str(st["sample_rate"]).isdigit() else None
    ch = int(st["channels"]) if "channels" in st else None
    br = int(st.get("bit_rate") or fmt.get("bit_rate") or 0) or None

    tracks_summary = [
        {
            "ordinal": idx,
            "stream_index": s.get("index"),
            "language": (s.get("tags") or {}).get("language"),
            "title": (s.get("tags") or {}).get("title"),
            "codec_name": s.get("codec_name"),
            "channels": s.get("channels"),
        }
        for idx, s in enumerate(streams)
    ]

    if len(streams) > 1:
        logger.info(
            "Multi-track audio detected on %s (%d tracks); selected ordinal %d (lang=%s)",
            input_path.name,
            len(streams),
            best_ordinal,
            selected_lang or "auto",
        )

    return AudioMetadata(
        has_audio=True,
        sample_rate=sr,
        channels=ch,
        codec_name=st.get("codec_name"),
        bit_rate=br,
        duration_seconds=dur,
        speech_density=1.0,
        selected_stream_ordinal=best_ordinal,
        selected_language=selected_lang,
        available_audio_tracks=tracks_summary,
    )


def detect_audio_silence(
    audio_path: Path,
    duration_seconds: float,
    noise_db: float = -30.0,
    min_silence_duration: float = 0.5,
) -> Tuple[List[Dict[str, float]], float]:
    """Detect silence intervals using FFmpeg's silencedetect audio filter.
    
    Returns (silence_intervals, speech_density_ratio).
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"

    if not audio_path.exists():
        return [], 1.0

    cmd = [
        ffmpeg_bin,
        "-y",
        "-nostats",
        "-i", str(audio_path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_duration}",
        "-f", "null",
        "-",
    ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except Exception as exc:
        logger.warning("Silence detection run failed: %s", exc)
        return [], 1.0

    intervals: List[Dict[str, float]] = []
    current_start: Optional[float] = None

    for line in (proc.stderr or "").splitlines():
        if "silence_start:" in line:
            m = _SILENCE_START_REGEX.search(line)
            if m:
                try:
                    current_start = float(m.group(1))
                except ValueError:
                    pass
        elif "silence_end:" in line:
            m = _SILENCE_END_REGEX.search(line)
            if m:
                try:
                    s_end = float(m.group(1))
                    s_dur = float(m.group(2))
                    s_start = current_start if current_start is not None else max(0.0, s_end - s_dur)
                    intervals.append({
                        "start": round(s_start, 3),
                        "end": round(s_end, 3),
                        "duration": round(s_dur, 3),
                    })
                    current_start = None
                except ValueError:
                    pass

    # If stream ended during silence
    if current_start is not None and duration_seconds > current_start:
        s_dur = duration_seconds - current_start
        intervals.append({
            "start": round(current_start, 3),
            "end": round(duration_seconds, 3),
            "duration": round(s_dur, 3),
        })

    total_silence = sum(i["duration"] for i in intervals)
    total_dur = max(duration_seconds, 0.001)
    speech_density = round(max(0.0, min(1.0, (total_dur - total_silence) / total_dur)), 3)

    return intervals, speech_density


def extract_audio_16k_mono(
    input_path: Path,
    output_path: Path,
    max_duration_seconds: Optional[float] = None,
    return_metadata: bool = False,
) -> Any:
    """Extract audio track as 16kHz mono 16-bit PCM WAV.
    
    16kHz mono 16-bit PCM is the required format for Whisper speech recognition.
    If the source file has no audio stream, synthesizes a silent 16kHz mono track
    so Whisper and subsequent analysis stages execute without error.
    
    If return_metadata is True, returns (output_path, AudioMetadata).
    Otherwise returns output_path for backward compatibility.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"

    if not input_path.exists():
        raise ProcessingError(f"Input media file does not exist: {input_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Inspect source media audio stream
    meta = inspect_audio_stream(input_path)

    effective_duration = meta.duration_seconds
    if max_duration_seconds is not None and max_duration_seconds > 0:
        effective_duration = min(effective_duration or max_duration_seconds, max_duration_seconds)

    if not meta.has_audio:
        # Synthesize silent 16kHz mono PCM WAV
        logger.info("Synthesizing silent 16kHz mono WAV for audio-less media: %s", input_path.name)
        synth_dur = max(effective_duration, 1.0)
        cmd = [
            ffmpeg_bin,
            "-y",
            "-loglevel", "error",
            "-f", "lavfi",
            "-i", "anullsrc=r=16000:cl=mono",
            "-t", str(synth_dur),
            "-c:a", "pcm_s16le",
            str(output_path),
        ]
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as exc:
            raise ProcessingError(f"Failed to synthesize silent audio track: {exc.stderr}") from exc
        meta.speech_density = 0.0
        return (output_path, meta) if return_metadata else output_path

    # 2. Extract selected audio track
    stream_map = f"0:a:{meta.selected_stream_ordinal}"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel", "error",
        "-i", str(input_path),
        "-map", stream_map,
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-c:a", "pcm_s16le",
    ]

    if max_duration_seconds is not None and max_duration_seconds > 0:
        cmd.extend(["-t", str(max_duration_seconds)])

    cmd.append(str(output_path))

    logger.info("Extracting 16kHz mono WAV: %s -> %s", input_path.name, output_path.name)
    try:
        subprocess.run(cmd, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr or ""
        logger.error("FFmpeg audio extraction failed: %s", stderr)
        raise ProcessingError(f"Audio extraction failed: {stderr.strip()[:200]}") from exc

    if not output_path.exists() or output_path.stat().st_size == 0:
        raise ProcessingError("FFmpeg produced an empty or missing audio file.")

    # 3. Detect silence, speech density, and window-level audio prosody
    dur = effective_duration if effective_duration > 0 else 1.0
    silence_intervals, speech_density = detect_audio_silence(output_path, duration_seconds=dur)
    meta.silence_intervals = silence_intervals
    meta.speech_density = speech_density
    try:
        meta.prosody_windows = analyze_audio_prosody(output_path)
    except Exception as exc:
        logger.warning("Audio prosody extraction skipped: %s", exc)
        meta.prosody_windows = []

    return (output_path, meta) if return_metadata else output_path


def extract_audio_chunk(
    input_path: Path,
    output_path: Path,
    start_time: float,
    duration_seconds: float,
) -> Path:
    """Extract a bounded 16kHz mono audio chunk at [start_time, start_time + duration_seconds].
    
    Uses input seeking (-ss before -i) to avoid reading unnecessary frames or audio into memory.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"

    if not input_path.exists():
        raise ProcessingError(f"Input media file does not exist: {input_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel", "error",
        "-ss", f"{max(0.0, start_time):.3f}",
        "-t", f"{max(0.1, duration_seconds):.3f}",
        "-i", str(input_path),
        "-map", "0:a:0?",
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-c:a", "pcm_s16le",
        str(output_path),
    ]

    try:
        subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=60.0)
    except subprocess.TimeoutExpired:
        raise ProcessingError(f"Audio chunk extraction timed out at {start_time:.1f}s")
    except subprocess.CalledProcessError as exc:
        raise ProcessingError(f"Audio chunk extraction failed: {exc.stderr}") from exc

    if not output_path.exists() or output_path.stat().st_size == 0:
        # Fallback to silent chunk if no audio stream
        cmd_synth = [
            ffmpeg_bin,
            "-y",
            "-loglevel", "error",
            "-f", "lavfi",
            "-i", "anullsrc=r=16000:cl=mono",
            "-t", f"{duration_seconds:.3f}",
            "-c:a", "pcm_s16le",
            str(output_path),
        ]
        subprocess.run(cmd_synth, capture_output=True, text=True, check=True, timeout=15.0)

    return output_path



def _classify_prosody_emotions(
    rms_db: float,
    peak_db: float,
    zcr_norm: float,
    energy_delta_db: float,
    speech_pace_wpm: float,
) -> Tuple[str, Dict[str, float]]:
    """Map acoustic energy, brightness, impact bursts, and speech pace into emotion priors."""
    if rms_db <= -50.0:
        return "silent", {"sadness": 0.25, "neutral_calm": 0.65}

    if rms_db >= -14.0 or (peak_db >= -3.0 and zcr_norm >= 0.22):
        energy_level = "explosive"
    elif rms_db >= -21.0:
        energy_level = "intense"
    elif rms_db >= -32.0:
        energy_level = "moderate"
    else:
        energy_level = "quiet"

    emotions: Dict[str, float] = {}
    if energy_level in ("intense", "explosive"):
        emotions["anger"] = round(min(1.0, 0.45 + max(0.0, zcr_norm - 0.15) * 1.4 + (0.2 if speech_pace_wpm >= 145 else 0.0)), 4)
        emotions["confidence_attitude"] = round(min(1.0, 0.40 + (0.25 if rms_db >= -18.0 else 0.10)), 4)
        emotions["joy"] = round(min(1.0, 0.30 + (0.25 if 0.10 <= zcr_norm <= 0.28 and speech_pace_wpm >= 120 else 0.0)), 4)
    elif energy_level == "quiet":
        emotions["sadness"] = round(min(1.0, 0.42 + (0.25 if speech_pace_wpm <= 105 else 0.0)), 4)
        emotions["neutral_calm"] = 0.45
    else:
        emotions["neutral_calm"] = 0.55

    if energy_delta_db >= 7.5 or (peak_db - rms_db >= 14.0 and rms_db >= -32.0):
        emotions["surprise"] = round(min(1.0, 0.45 + max(0.0, energy_delta_db - 6.0) * 0.05), 4)
        emotions["fear_tension"] = round(min(1.0, emotions.get("fear_tension", 0.30) + 0.25), 4)

    return energy_level, emotions


def analyze_audio_prosody(
    wav_path: Path,
    windows: Optional[List[Tuple[float, float]]] = None,
    transcript_segments: Optional[List[Dict[str, Any]]] = None,
    window_seconds: float = 3.0,
) -> List[Dict[str, Any]]:
    """Compute bounded window-level acoustic prosody (RMS dB, peak, dynamic contrast, ZCR, emotion priors) from 16kHz PCM WAV."""
    if np is None or not wav_path.exists() or wav_path.stat().st_size <= 44:
        return []

    try:
        with wave.open(str(wav_path), "rb") as wf:
            sample_rate = wf.getframerate()
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            n_frames = wf.getnframes()
            if sample_rate <= 0 or n_frames <= 0 or sample_width != 2:
                return []
            raw_bytes = wf.readframes(n_frames)
    except Exception as exc:
        logger.warning("Failed to open WAV for prosody analysis: %s", exc)
        return []

    samples = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    total_dur = len(samples) / float(sample_rate)
    if total_dur <= 0.05:
        return []

    if windows:
        target_windows = [(max(0.0, float(s)), min(total_dur, float(e))) for s, e in windows if float(e) > float(s)]
    else:
        step = max(0.5, float(window_seconds))
        target_windows = []
        t = 0.0
        while t < total_dur - 0.05:
            target_windows.append((round(t, 3), round(min(total_dur, t + step), 3)))
            t += step

    seg_list = transcript_segments or []
    results: List[Dict[str, Any]] = []
    prev_rms_db: Optional[float] = None

    for s_t, e_t in target_windows:
        i0 = max(0, int(round(s_t * sample_rate)))
        i1 = min(len(samples), int(round(e_t * sample_rate)))
        if i1 <= i0:
            continue
        chunk = samples[i0:i1]
        rms = float(np.sqrt(np.mean(np.square(chunk))))
        peak = float(np.max(np.abs(chunk)))
        rms_db = round(max(-60.0, min(0.0, 20.0 * math.log10(max(rms, 1.0) / 32768.0))), 2)
        peak_db = round(max(-60.0, min(0.0, 20.0 * math.log10(max(peak, 1.0) / 32768.0))), 2)
        sign_changes = float(np.sum(np.diff(np.signbit(chunk)))) if len(chunk) > 1 else 0.0
        zcr_norm = round(min(1.0, (sign_changes / max(1, len(chunk) - 1)) * 2.0), 4)
        delta_db = round(rms_db - prev_rms_db, 2) if prev_rms_db is not None else 0.0
        prev_rms_db = rms_db

        # Speech pace estimate if transcript segments overlap this window
        words_in_win = 0
        for seg in seg_list:
            ss = float(seg.get("start_time", 0.0))
            se = float(seg.get("end_time", 0.0))
            if se > s_t and ss < e_t:
                text = str(seg.get("text", "")).strip()
                if text:
                    words_in_win += len(text.split())
        win_dur_min = max(0.01, (e_t - s_t) / 60.0)
        pace_wpm = round(words_in_win / win_dur_min, 1)

        energy_level, prosody_emotions = _classify_prosody_emotions(
            rms_db=rms_db,
            peak_db=peak_db,
            zcr_norm=zcr_norm,
            energy_delta_db=delta_db,
            speech_pace_wpm=pace_wpm,
        )
        results.append({
            "start_time": round(s_t, 3),
            "end_time": round(e_t, 3),
            "rms_db": rms_db,
            "peak_db": peak_db,
            "dynamic_contrast_db": round(peak_db - rms_db, 2),
            "energy_delta_db": delta_db,
            "zcr_norm": zcr_norm,
            "speech_pace_wpm": pace_wpm,
            "energy_level": energy_level,
            "prosody_emotions": prosody_emotions,
        })

    return results


# ---------------------------------------------------------------------------
# ZE-25.3 — High-Resolution 50ms Audio Transient & Sub-Bass Impact Detector
# ---------------------------------------------------------------------------


@dataclass
class AudioImpactMarker:
    """Sub-second acoustic hit marker (sword clash, punch, explosion, bass drop)."""

    timestamp: float
    kind: str  # "sub_bass_hit" | "clash_transient" | "combined_drop"
    intensity: float  # normalized [0.0, 1.0]
    onset_flux: float
    sub_bass_db: float
    high_band_ratio: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AudioTransientTelemetry:
    """50-100ms spectral-flux + sub-bass impact analysis for tight AMV/montage sync."""

    window_ms: float
    sample_rate: int
    duration_seconds: float
    impact_markers: List[AudioImpactMarker] = field(default_factory=list)
    peak_timestamps: List[float] = field(default_factory=list)
    energy_curve: List[Dict[str, float]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "window_ms": self.window_ms,
            "sample_rate": self.sample_rate,
            "duration_seconds": self.duration_seconds,
            "impact_markers": [m.to_dict() for m in self.impact_markers],
            "peak_timestamps": self.peak_timestamps,
            "energy_curve": self.energy_curve,
        }


def analyze_audio_transients(
    wav_path: Path,
    *,
    window_ms: float = 50.0,
    min_gap_sec: float = 0.22,
    flux_z_threshold: float = 2.2,
    min_rms_db: float = -34.0,
    max_curve_points: int = 2400,
) -> AudioTransientTelemetry:
    """Analyze a 16kHz PCM WAV in 50ms Hann-windowed frames via NumPy rfft.

    Detects:
      - sub_bass_hit: sharp 20-160 Hz energy jumps (explosions, slams, bass drops)
      - clash_transient: sharp 2.5-7.5 kHz spectral-flux spikes (swords, punches, crackles)
      - combined_drop: simultaneous broadband onset + sub-bass punch
    """
    win_ms = max(25.0, min(150.0, float(window_ms)))
    if np is None or not wav_path.exists() or wav_path.stat().st_size <= 44:
        return AudioTransientTelemetry(
            window_ms=win_ms,
            sample_rate=16000,
            duration_seconds=0.0,
        )

    try:
        with wave.open(str(wav_path), "rb") as wf:
            sample_rate = wf.getframerate()
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            n_frames = wf.getnframes()
            if sample_rate <= 0 or n_frames <= 0 or sample_width != 2:
                return AudioTransientTelemetry(
                    window_ms=win_ms,
                    sample_rate=max(1, sample_rate),
                    duration_seconds=0.0,
                )
            raw_bytes = wf.readframes(n_frames)
    except Exception as exc:
        logger.warning("Failed to read WAV for transient detection (%s): %s", wav_path.name, exc)
        return AudioTransientTelemetry(
            window_ms=win_ms,
            sample_rate=16000,
            duration_seconds=0.0,
        )

    samples = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    total_dur = len(samples) / float(sample_rate)
    hop = max(256, int(round(sample_rate * (win_ms / 1000.0))))
    if len(samples) < hop:
        return AudioTransientTelemetry(
            window_ms=win_ms,
            sample_rate=sample_rate,
            duration_seconds=round(total_dur, 3),
        )

    n_windows = len(samples) // hop
    hann = np.hanning(hop).astype(np.float32)
    freqs = np.fft.rfftfreq(hop, d=1.0 / sample_rate)
    bass_mask = (freqs >= 20.0) & (freqs <= 160.0)
    high_mask = (freqs >= 2500.0) & (freqs <= min(7500.0, sample_rate * 0.48))

    flux_vals = np.zeros(n_windows, dtype=np.float32)
    bass_vals = np.zeros(n_windows, dtype=np.float32)
    high_vals = np.zeros(n_windows, dtype=np.float32)
    rms_db_vals = np.full(n_windows, -60.0, dtype=np.float32)
    prev_mag: Optional["np.ndarray"] = None

    for idx in range(n_windows):
        seg = samples[idx * hop : (idx + 1) * hop]
        rms = float(np.sqrt(np.mean(seg * seg)))
        rms_db = max(-60.0, min(0.0, 20.0 * math.log10(max(rms, 1e-6))))
        rms_db_vals[idx] = rms_db

        spec = np.abs(np.fft.rfft(seg * hann))
        bass_e = float(np.sqrt(np.mean(spec[bass_mask] ** 2))) if np.any(bass_mask) else 0.0
        high_e = float(np.sqrt(np.mean(spec[high_mask] ** 2))) if np.any(high_mask) else 0.0
        total_e = float(np.sqrt(np.mean(spec ** 2))) + 1e-6
        bass_vals[idx] = bass_e
        high_vals[idx] = high_e / total_e

        if prev_mag is not None:
            diff = spec - prev_mag
            flux_vals[idx] = float(np.sum(diff[diff > 0.0]))
        prev_mag = spec

    # Adaptive baseline using median + MAD so silence returns 0 markers and loud battles keep hits sharp
    med_flux = float(np.median(flux_vals))
    mad_flux = float(np.median(np.abs(flux_vals - med_flux))) * 1.4826
    flux_scale = max(mad_flux, float(np.mean(flux_vals)) * 0.25, 1e-3)
    flux_max = max(float(np.max(flux_vals)), 1e-3)

    bass_delta = np.zeros(n_windows, dtype=np.float32)
    if n_windows > 1:
        bass_delta[1:] = np.maximum(0.0, bass_vals[1:] - bass_vals[:-1])
    med_bass = float(np.median(bass_delta))
    mad_bass = float(np.median(np.abs(bass_delta - med_bass))) * 1.4826
    bass_scale = max(mad_bass, float(np.mean(bass_delta)) * 0.35, 1e-3)
    bass_max = max(float(np.max(bass_vals)), 1e-4)

    markers: List[AudioImpactMarker] = []
    peak_times: List[float] = []
    last_marker_t = -999.0

    for idx in range(1, n_windows):
        if rms_db_vals[idx] < min_rms_db:
            continue
        ts = round((idx * hop) / float(sample_rate), 3)
        if ts - last_marker_t < min_gap_sec:
            continue

        z_flux = (float(flux_vals[idx]) - med_flux) / flux_scale
        z_bass = (float(bass_delta[idx]) - med_bass) / bass_scale
        hi_ratio = float(high_vals[idx])

        is_flux_hit = z_flux >= flux_z_threshold
        is_bass_hit = z_bass >= flux_z_threshold and float(bass_vals[idx]) >= (bass_max * 0.32)

        if not (is_flux_hit or is_bass_hit):
            continue

        if is_flux_hit and is_bass_hit:
            kind = "combined_drop"
        elif is_bass_hit:
            kind = "sub_bass_hit"
        else:
            kind = "clash_transient" if hi_ratio >= 0.40 else "sub_bass_hit"

        bass_db = round(max(-60.0, min(0.0, 20.0 * math.log10(max(float(bass_vals[idx]) / max(1.0, hop * 0.15), 1e-6)))), 2)
        norm_flux = min(1.0, float(flux_vals[idx]) / flux_max)
        norm_bass = min(1.0, float(bass_vals[idx]) / bass_max)
        intensity = round(min(1.0, max(0.35, 0.55 * norm_flux + 0.45 * norm_bass)), 4)

        markers.append(
            AudioImpactMarker(
                timestamp=ts,
                kind=kind,
                intensity=intensity,
                onset_flux=round(norm_flux, 4),
                sub_bass_db=bass_db,
                high_band_ratio=round(min(1.0, hi_ratio), 4),
            )
        )
        peak_times.append(ts)
        last_marker_t = ts

    # Compact energy curve (stride-capped so JSON stays tiny even on 2-hour movies)
    stride = max(1, int(math.ceil(n_windows / max(1, max_curve_points))))
    energy_curve: List[Dict[str, float]] = []
    for idx in range(0, n_windows, stride):
        energy_curve.append(
            {
                "t": round((idx * hop) / float(sample_rate), 3),
                "flux": round(min(1.0, float(flux_vals[idx]) / flux_max), 4),
                "bass": round(min(1.0, float(bass_vals[idx]) / bass_max), 4),
                "rms_db": round(float(rms_db_vals[idx]), 2),
            }
        )

    logger.info(
        "Audio transient scan on %s: %.1fs (%.0fms windows), %d impact markers",
        wav_path.name,
        total_dur,
        win_ms,
        len(markers),
    )
    return AudioTransientTelemetry(
        window_ms=win_ms,
        sample_rate=sample_rate,
        duration_seconds=round(total_dur, 3),
        impact_markers=markers,
        peak_timestamps=peak_times,
        energy_curve=energy_curve,
    )
