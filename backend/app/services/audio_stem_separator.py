"""CPU-First Audio Stem Separation for Video-Extracted Music Tracks (ZE-28.4).

Isolates instrumental + percussion content from raw ``video_extract`` audio tracks
so dialogue, shouting, and punch SFX don't corrupt BPM, beat grids, drop detection,
spectral brightness, or mood classification.

Strategy:
1. If ``demucs`` is actually installed (CLI / importable Python package), optionally
   run ``htdemucs --two-stems=vocals`` and copy ``no_vocals.wav``.
2. Otherwise run a fast, vectorized pure-NumPy **STFT HPSS (Harmonic-Percussive
   Source Separation) + Center-Channel Dialogue Suppression** pipeline:
   - For **stereo** audio (typical movie/anime extracts), dialogue is predominantly
     panned center (L ≈ R). In the speech formant band (220–4200 Hz), sustained
     center-dominant harmonic energy is softly suppressed while preserving stereo
     instruments, sub-bass (<180 Hz), air (>4500 Hz), and centered drum hits!
   - For **mono** audio, HPSS isolates percussive transients cleanly and applies a
     gentle Wiener attenuation to narrowband sustained speech-formant harmonics
     (300–3400 Hz) while keeping bass and cymbals intact.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

logger = logging.getLogger("zezedit.audio_stem_separator")

_DEFAULT_SR = 22050
_N_FFT = 1024
_HOP = 256


def is_demucs_available() -> bool:
    """Return True only when the ``demucs`` CLI or Python package is actually available."""
    if shutil.which("demucs"):
        return True
    try:
        import importlib.util

        return importlib.util.find_spec("demucs") is not None
    except Exception:
        return False


def resolve_stem_cache_path(source_audio_path: Path) -> Path:
    """Return the deterministic cached instrumental stem path for a source audio file."""
    return source_audio_path.parent / "stems" / f"{source_audio_path.stem}_instrumental.wav"


def resolve_stem_meta_path(stem_wav_path: Path) -> Path:
    """Return the JSON metadata sidecar path paired with a cached stem WAV."""
    return stem_wav_path.with_suffix(".wav.meta.json")


def compute_source_signature(file_path: Path) -> str:
    st = file_path.stat()
    return f"{st.st_size}_{int(st.st_mtime)}"


def load_cached_stem_meta(stem_wav_path: Path, expected_sig: str) -> Optional[Dict[str, Any]]:
    """Return cached stem metadata dict when both WAV and matching sidecar signature exist."""
    meta_path = resolve_stem_meta_path(stem_wav_path)
    if not stem_wav_path.is_file() or stem_wav_path.stat().st_size == 0 or not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(meta, dict) and meta.get("source_signature") == expected_sig:
            return meta
    except Exception:
        return None
    return None


def _stft(signal: np.ndarray, n_fft: int = _N_FFT, hop: int = _HOP) -> np.ndarray:
    """Vectorized Hann-windowed rFFT STFT with reflect padding for clean ISTFT edges."""
    x = np.asarray(signal, dtype=np.float32)
    pad = n_fft // 2
    if x.size < n_fft:
        x_pad = np.pad(x, (pad, pad + (n_fft - x.size)), mode="constant")
    else:
        x_pad = np.pad(x, (pad, pad), mode="reflect")
    rem = (x_pad.size - n_fft) % hop
    if rem:
        x_pad = np.pad(x_pad, (0, hop - rem), mode="constant")
    n_frames = 1 + (x_pad.size - n_fft) // hop
    strides = (x_pad.strides[0] * hop, x_pad.strides[0])
    frames = np.lib.stride_tricks.as_strided(x_pad, shape=(n_frames, n_fft), strides=strides)
    win = np.hanning(n_fft).astype(np.float32)
    return np.fft.rfft(frames * win, axis=1)


def _istft(stft_mat: np.ndarray, target_len: int, n_fft: int = _N_FFT, hop: int = _HOP) -> np.ndarray:
    """Weighted overlap-add inverse rFFT STFT matching ``_stft``."""
    n_frames = int(stft_mat.shape[0])
    out_len = n_fft + max(0, n_frames - 1) * hop
    win = np.hanning(n_fft).astype(np.float32)
    win_sq = win * win
    frames = np.fft.irfft(stft_mat, n=n_fft, axis=1).astype(np.float32) * win[None, :]

    acc = np.zeros(out_len, dtype=np.float32)
    norm = np.zeros(out_len, dtype=np.float32)
    for idx in range(n_frames):
        pos = idx * hop
        acc[pos : pos + n_fft] += frames[idx]
        norm[pos : pos + n_fft] += win_sq

    valid = norm > 1e-6
    acc[valid] /= norm[valid]
    pad = n_fft // 2
    end = min(acc.size, pad + target_len)
    y = acc[pad:end]
    if y.size < target_len:
        y = np.pad(y, (0, target_len - y.size), mode="constant")
    return y.astype(np.float32)


def _median_filter_1d(arr: np.ndarray, win: int, axis: int) -> np.ndarray:
    """Pure-NumPy 1-D median filter along ``axis`` using edge padding + sliding window view."""
    if win <= 1 or arr.shape[axis] < 2:
        return arr.copy()
    k = win if win % 2 == 1 else win + 1
    pad = k // 2
    pad_spec = [(0, 0), (0, 0)]
    pad_spec[axis] = (pad, pad)
    padded = np.pad(arr, pad_spec, mode="edge")
    # Compute strided sliding window along target axis (memory-bounded)
    sw = np.lib.stride_tricks.sliding_window_view(padded, window_shape=k, axis=axis)
    return np.median(sw, axis=-1).astype(np.float32)


def _hpss_masks(
    mag: np.ndarray,
    *,
    harm_win: int = 13,
    perc_win: int = 11,
    power: float = 2.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute soft Wiener harmonic & percussive masks [0..1] summing to ~1."""
    # Downsample very long tracks in chunks so RAM stays tiny on low-end CPUs
    n_frames = int(mag.shape[0])
    if n_frames <= 1200:
        h_est = _median_filter_1d(mag, harm_win, axis=0)
        p_est = _median_filter_1d(mag, perc_win, axis=1)
    else:
        chunk = 1000
        overlap = harm_win
        h_est = np.empty_like(mag, dtype=np.float32)
        p_est = _median_filter_1d(mag, perc_win, axis=1)
        for s in range(0, n_frames, chunk):
            e = min(n_frames, s + chunk)
            ps = max(0, s - overlap)
            pe = min(n_frames, e + overlap)
            h_chunk = _median_filter_1d(mag[ps:pe], harm_win, axis=0)
            h_est[s:e] = h_chunk[s - ps : e - ps]

    h_pow = np.power(np.maximum(h_est, 0.0), power)
    p_pow = np.power(np.maximum(p_est, 0.0), power)
    denom = h_pow + p_pow + 1e-12
    m_h = (h_pow / denom).astype(np.float32)
    m_p = (p_pow / denom).astype(np.float32)
    return m_h, m_p


def separate_instrumental_percussion_pcm(
    samples: np.ndarray,
    sample_rate: int = _DEFAULT_SR,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Isolate instrumental + percussion stem from mono ``(N,)`` or stereo ``(N, 2)`` PCM.

    Returns ``(clean_mono_float32, stats_dict)``.
    """
    arr = np.asarray(samples, dtype=np.float32)
    if arr.size == 0:
        return np.zeros(0, dtype=np.float32), {
            "method": "passthrough_empty",
            "input_channels": 0,
            "rms_before": 0.0,
            "rms_after": 0.0,
            "mid_suppressed_ratio": 0.0,
        }

    is_stereo = arr.ndim == 2 and arr.shape[1] >= 2
    if is_stereo:
        left = arr[:, 0]
        right = arr[:, 1]
        n_len = int(left.size)
        mid = 0.5 * (left + right)
        side = 0.5 * (left - right)
        rms_before = float(np.sqrt(np.mean(mid * mid) + 1e-12))

        if n_len < _N_FFT * 2:
            return mid.astype(np.float32), {
                "method": "passthrough_short",
                "input_channels": 2,
                "rms_before": round(rms_before, 5),
                "rms_after": round(rms_before, 5),
                "mid_suppressed_ratio": 0.0,
            }

        freqs = np.fft.rfftfreq(_N_FFT, d=1.0 / float(sample_rate)).astype(np.float32)
        s_mid = _stft(mid)
        s_side = _stft(side)
        mid_mag = np.abs(s_mid)
        side_mag = np.abs(s_side)

        # HPSS on mid channel so centered drum kicks/snares stay intact while center vocals drop
        m_h, m_p = _hpss_masks(mid_mag)

        # Detect stereo energy presence so truly dual-mono files don't wipe everything out
        side_rms = float(np.sqrt(np.mean(side * side) + 1e-12))
        stereo_ratio = side_rms / max(rms_before, 1e-6)

        vocal_band = (freqs >= 220.0) & (freqs <= 4200.0)
        # Smooth transition weights around speech edges (160–220 Hz, 4200–5200 Hz)
        band_w = np.zeros_like(freqs, dtype=np.float32)
        band_w[vocal_band] = 1.0
        lo_ramp = (freqs >= 160.0) & (freqs < 220.0)
        band_w[lo_ramp] = (freqs[lo_ramp] - 160.0) / 60.0
        hi_ramp = (freqs > 4200.0) & (freqs <= 5200.0)
        band_w[hi_ramp] = (5200.0 - freqs[hi_ramp]) / 1000.0

        if stereo_ratio >= 0.03:
            # Genuine stereo: suppress center-dominant sustained harmonic energy in speech band
            dominance = mid_mag / (mid_mag + side_mag + 1e-8)
            # Soft ramp from dominance 0.55 -> 0.80
            center_conf = np.clip((dominance - 0.55) / 0.25, 0.0, 1.0)
            # Only suppress harmonic (voice/dialogue) component, preserving percussive transients
            suppress_mask = np.clip(1.0 - 0.90 * band_w[None, :] * center_conf * m_h, 0.08, 1.0)
            mid_clean_stft = s_mid * (m_p + m_h * suppress_mask)
            # Reconstruct mono instrumental+percussion signal combining cleaned mid + stereo side music
            # using the dominant channel phase at each T-F bin (avoids canceling side instruments).
            clean_mag = np.abs(mid_clean_stft) + 0.85 * side_mag
            dom_phase = np.where(np.abs(mid_clean_stft) >= side_mag, np.angle(s_mid), np.angle(s_side))
            clean_out = _istft(clean_mag * np.exp(1j * dom_phase), target_len=n_len)
            method = "hpss_center_suppression"
            suppressed_ratio = float(np.mean(1.0 - suppress_mask[:, vocal_band])) if np.any(vocal_band) else 0.0
        else:
            # Dual-mono input: fall back to mono HPSS voice-formant attenuation
            arr = mid
            is_stereo = False

    if not is_stereo:
        mono = arr.reshape(-1)
        n_len = int(mono.size)
        rms_before = float(np.sqrt(np.mean(mono * mono) + 1e-12))
        if n_len < _N_FFT * 2:
            return mono.astype(np.float32), {
                "method": "passthrough_short",
                "input_channels": 1,
                "rms_before": round(rms_before, 5),
                "rms_after": round(rms_before, 5),
                "mid_suppressed_ratio": 0.0,
            }
        freqs = np.fft.rfftfreq(_N_FFT, d=1.0 / float(sample_rate)).astype(np.float32)
        s_mono = _stft(mono)
        mag = np.abs(s_mono)
        m_h, m_p = _hpss_masks(mag)

        # Gentle sustained-harmonic attenuation in speech formant core (300–3400 Hz)
        # Keep sub-bass (<200 Hz), cymbals/highs (>4200 Hz), and ALL percussive hits (m_p)!
        band_w = np.zeros_like(freqs, dtype=np.float32)
        core = (freqs >= 300.0) & (freqs <= 3400.0)
        band_w[core] = 1.0
        lo_ramp = (freqs >= 200.0) & (freqs < 300.0)
        band_w[lo_ramp] = (freqs[lo_ramp] - 200.0) / 100.0
        hi_ramp = (freqs > 3400.0) & (freqs <= 4200.0)
        band_w[hi_ramp] = (4200.0 - freqs[hi_ramp]) / 800.0

        # Attenuate harmonic peaks in speech core while retaining full percussive + bass energy
        suppress_mask = np.clip(1.0 - 0.68 * band_w[None, :] * m_h, 0.28, 1.0)
        clean_stft = s_mono * (m_p + m_h * suppress_mask)
        clean_out = _istft(clean_stft, target_len=n_len)
        method = "hpss_mono_voice_attenuation"
        suppressed_ratio = float(np.mean(1.0 - suppress_mask[:, core])) if np.any(core) else 0.0

    # Prevent clipping without boosting silent signals
    peak = float(np.max(np.abs(clean_out))) if clean_out.size else 0.0
    if peak > 0.99:
        clean_out = clean_out * (0.98 / peak)
    rms_after = float(np.sqrt(np.mean(clean_out * clean_out) + 1e-12))
    return clean_out.astype(np.float32), {
        "method": method,
        "input_channels": 2 if is_stereo else 1,
        "rms_before": round(rms_before, 5),
        "rms_after": round(rms_after, 5),
        "mid_suppressed_ratio": round(suppressed_ratio, 4),
    }


def _probe_audio_channels(file_path: Path, ffprobe_path: str) -> int:
    try:
        proc = subprocess.run(
            [
                str(ffprobe_path),
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=channels",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return max(1, int(proc.stdout.strip().splitlines()[0]))
    except Exception:
        pass
    return 1


def _decode_audio_pcm(
    file_path: Path,
    ffmpeg_path: str,
    *,
    channels: int,
    sample_rate: int,
) -> np.ndarray:
    ch = 2 if channels >= 2 else 1
    proc = subprocess.run(
        [
            str(ffmpeg_path),
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(file_path),
            "-vn",
            "-ac",
            str(ch),
            "-ar",
            str(sample_rate),
            "-f",
            "f32le",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"FFmpeg decode failed during stem separation: {err[:300]}")
    raw = np.frombuffer(proc.stdout, dtype=np.float32).copy()
    if ch == 2:
        n_frames = raw.size // 2
        return raw[: n_frames * 2].reshape(n_frames, 2)
    return raw


def _write_pcm16_wav_atomic(wav_path: Path, mono_samples: np.ndarray, sample_rate: int) -> None:
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    pcm16 = np.clip(mono_samples * 32767.0, -32768.0, 32767.0).astype(np.int16)
    tmp_path = wav_path.with_suffix(".tmp.wav")
    try:
        with wave.open(str(tmp_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sample_rate))
            wf.writeframes(pcm16.tobytes())
        tmp_path.replace(wav_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _try_demucs_separate(
    input_path: Path,
    output_wav_path: Path,
    *,
    timeout_sec: int = 180,
) -> Optional[Dict[str, Any]]:
    """Run optional ``demucs --two-stems=vocals -n htdemucs`` when installed."""
    demucs_exe = shutil.which("demucs")
    if not demucs_exe:
        return None
    output_wav_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zez_demucs_") as td:
        cmd = [
            demucs_exe,
            "--two-stems=vocals",
            "-n",
            "htdemucs",
            "-o",
            td,
            str(input_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)
            if proc.returncode != 0:
                logger.debug("Demucs exited %s: %s", proc.returncode, (proc.stderr or "")[:240])
                return None
            found = list(Path(td).rglob("no_vocals.wav"))
            if not found:
                return None
            tmp_dest = output_wav_path.with_suffix(".tmp.wav")
            shutil.copy2(str(found[0]), str(tmp_dest))
            tmp_dest.replace(output_wav_path)
            return {"method": "demucs_htdemucs", "input_channels": 2, "mid_suppressed_ratio": 1.0}
        except Exception as exc:
            logger.debug("Demucs separation skipped (%s); falling back to HPSS", exc)
            return None


def extract_instrumental_stem_wav(
    input_path: Path,
    output_wav_path: Path,
    *,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: Optional[str] = None,
    sample_rate: int = _DEFAULT_SR,
    try_demucs: bool = True,
) -> Dict[str, Any]:
    """Separate instrumental+percussion stem from ``input_path`` and cache atomically."""
    sig = compute_source_signature(input_path)
    stats: Optional[Dict[str, Any]] = None
    if try_demucs and is_demucs_available():
        stats = _try_demucs_separate(input_path, output_wav_path)

    if stats is None:
        probe_bin = ffprobe_path or shutil.which("ffprobe") or "ffprobe"
        channels = _probe_audio_channels(input_path, probe_bin)
        pcm = _decode_audio_pcm(input_path, ffmpeg_path, channels=channels, sample_rate=sample_rate)
        clean_mono, stats = separate_instrumental_percussion_pcm(pcm, sample_rate=sample_rate)
        _write_pcm16_wav_atomic(output_wav_path, clean_mono, sample_rate=sample_rate)

    meta: Dict[str, Any] = {
        "source_signature": sig,
        "stem_path": str(output_wav_path),
        "sample_rate": int(sample_rate),
        **stats,
    }
    try:
        meta_path = resolve_stem_meta_path(output_wav_path)
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.debug("Could not write stem sidecar meta: %s", exc)
    return meta
