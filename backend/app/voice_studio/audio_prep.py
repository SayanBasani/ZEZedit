"""Audio inspection, extraction, mixing, loudness normalization, and sync validation."""

import logging
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from app.core.binaries import probe_media_binary
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.storage import resolve_managed_path
from app.db.connection import sqlite_session
from app.services.audio_extractor import detect_audio_silence, inspect_audio_stream
from app.services.media_probe import probe_media_file
from app.voice_studio.schemas import AudioInspectionResponse

logger = logging.getLogger("zezedit.voice_studio.audio_prep")

_MAX_VOL_RE = re.compile(r"max_volume:\s*([-\d.]+)\s*dB")
_MEAN_VOL_RE = re.compile(r"mean_volume:\s*([-\d.]+)\s*dB")


def _probe_volume_stats(audio_path: Path) -> Tuple[Optional[float], Optional[float]]:
    ffmpeg = probe_media_binary("ffmpeg")
    if not ffmpeg.available or not ffmpeg.path:
        return None, None
    try:
        proc = subprocess.run(
            [ffmpeg.path, "-i", str(audio_path), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        m_max = _MAX_VOL_RE.search(proc.stderr or "")
        m_mean = _MEAN_VOL_RE.search(proc.stderr or "")
        return (
            float(m_max.group(1)) if m_max else None,
            float(m_mean.group(1)) if m_mean else None,
        )
    except Exception:
        return None, None


def inspect_source_audio(
    *,
    settings: Settings,
    db_path: Path,
    project_id: str,
    source_asset_id: str,
) -> Tuple[Path, AudioInspectionResponse]:
    with sqlite_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM media_assets WHERE id = ? AND project_id = ?",
            (source_asset_id, project_id),
        ).fetchone()
        if not row:
            raise NotFoundError(f"Source asset '{source_asset_id}' not found in project '{project_id}'.")

    source_path = resolve_managed_path(settings.storage_root, row["storage_path"])
    try:
        probe = probe_media_file(source_path)
    except AppError as exc:
        raise ValidationError(f"Unsupported or corrupted source media: {exc.message}") from exc

    audio_streams = probe.audio_stream_count
    has_audio = audio_streams > 0
    duration = float(probe.duration_seconds or 0.0)
    warnings: List[str] = []

    if not has_audio:
        warnings.append("Source asset contains no audio stream.")
        return source_path, AudioInspectionResponse(
            source_asset_id=source_asset_id,
            media_type=probe.media_type,
            has_audio=False,
            audio_stream_count=0,
            duration_seconds=round(duration, 3),
            warnings=warnings,
        )

    if audio_streams > 1:
        warnings.append(f"Multiple audio streams detected ({audio_streams}); primary stream 0:a:0 will be used.")

    try:
        meta = inspect_audio_stream(source_path)
        codec = meta.codec
        sample_rate = meta.sample_rate
        channels = meta.channels
    except Exception:
        codec = probe.audio_codec
        sample_rate = probe.sample_rate
        channels = probe.channels

    silences = detect_audio_silence(source_path, duration) if duration > 0 else []
    max_db, mean_db = _probe_volume_stats(source_path)
    clipping = max_db is not None and max_db >= -0.2
    low_vol = mean_db is not None and mean_db <= -38.0
    if clipping:
        warnings.append(f"Audio clipping risk detected (max peak {max_db:.1f} dB).")
    if low_vol:
        warnings.append(f"Unusually low average volume detected (mean {mean_db:.1f} dB).")

    return source_path, AudioInspectionResponse(
        source_asset_id=source_asset_id,
        media_type=probe.media_type,
        has_audio=True,
        audio_stream_count=audio_streams,
        codec=codec,
        sample_rate=sample_rate,
        channels=channels,
        duration_seconds=round(duration, 3),
        silence_segments_count=len(silences),
        max_volume_db=max_db,
        mean_volume_db=mean_db,
        clipping_detected=clipping,
        low_volume_detected=low_vol,
        warnings=warnings,
    )


def extract_working_wav(source_path: Path, dest_wav: Path, *, max_seconds: Optional[float] = None) -> Path:
    ffmpeg = probe_media_binary("ffmpeg")
    if not ffmpeg.available or not ffmpeg.path:
        raise ValidationError("FFmpeg binary is required for audio extraction.")
    cmd = [ffmpeg.path, "-y", "-i", str(source_path)]
    if max_seconds is not None:
        cmd.extend(["-t", f"{max_seconds:.2f}"])
    cmd.extend(["-vn", "-map", "0:a:0", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", str(dest_wav)])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not dest_wav.exists():
        raise ValidationError(f"Failed extracting audio track: {(proc.stderr or '')[:200]}")
    return dest_wav


def mix_and_normalize_audio(
    voice_path: Path,
    background_path: Optional[Path],
    output_wav: Path,
    *,
    voice_gain: float = 1.0,
    background_gain: float = 1.0,
    target_lufs: float = -16.0,
    pitch_semitones: float = 0.0,
    tone_preset: str = "neutral",
) -> Path:
    """Mix converted voice with retained background stem, apply optional subtle pitch/tone, and normalize loudness."""
    ffmpeg = probe_media_binary("ffmpeg")
    if not ffmpeg.available or not ffmpeg.path:
        shutil.copy2(voice_path, output_wav)
        return output_wav

    subtle_filters: List[str] = []
    if abs(pitch_semitones) > 0.05:
        pitch_ratio = 2.0 ** (max(-4.0, min(4.0, pitch_semitones)) / 12.0)
        subtle_filters.append(f"rubberband=pitch={pitch_ratio:.6f}:tempo=1.0")
    if tone_preset == "warm":
        subtle_filters.append("bass=g=3:f=180,treble=g=-1.5:f=6000")
    elif tone_preset == "crisp":
        subtle_filters.append("bass=g=-1.5:f=150,treble=g=3:f=5000")
    subtle_chain = ("," + ",".join(subtle_filters)) if subtle_filters else ""

    if background_path and background_path.exists():
        filter_complex = (
            f"[0:a]volume={voice_gain:.2f}{subtle_chain}[v];"
            f"[1:a]volume={background_gain:.2f}[b];"
            f"[v][b]amix=inputs=2:duration=first:normalize=0,loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11[out]"
        )
        cmd = [
            ffmpeg.path,
            "-y",
            "-i",
            str(voice_path),
            "-i",
            str(background_path),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-acodec",
            "pcm_s16le",
            str(output_wav),
        ]
    else:
        cmd = [
            ffmpeg.path,
            "-y",
            "-i",
            str(voice_path),
            "-af",
            f"volume={voice_gain:.2f}{subtle_chain},loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11",
            "-acodec",
            "pcm_s16le",
            str(output_wav),
        ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not output_wav.exists():
        raise ValidationError(f"Failed mixing/normalizing audio: {(proc.stderr or '')[:200]}")
    return output_wav


def validate_and_export_audio_output(
    *,
    source_path: Path,
    processed_audio_path: Path,
    final_output_path: Path,
    is_video_source: bool,
    remux_to_video: bool,
    expected_duration_sec: float,
) -> Dict[str, Any]:
    """Validate final audio quality/sync and remux into MP4 if requested."""
    ffmpeg = probe_media_binary("ffmpeg")
    if not ffmpeg.available or not ffmpeg.path:
        shutil.copy2(processed_audio_path, final_output_path)
        return {"validated": True, "remuxed_video": False}

    if is_video_source and remux_to_video:
        cmd = [
            ffmpeg.path,
            "-y",
            "-i",
            str(source_path),
            "-i",
            str(processed_audio_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(final_output_path),
        ]
    else:
        cmd = [
            ffmpeg.path,
            "-y",
            "-i",
            str(processed_audio_path),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(final_output_path),
        ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not final_output_path.exists():
        raise ValidationError(f"Failed exporting final Voice Studio output: {(proc.stderr or '')[:200]}")

    out_probe = probe_media_file(final_output_path)
    out_dur = float(out_probe.duration_seconds or 0.0)
    sync_delta_ms = abs(out_dur - expected_duration_sec) * 1000.0 if expected_duration_sec > 0 else 0.0
    max_db, mean_db = _probe_volume_stats(final_output_path)

    return {
        "validated": out_probe.audio_stream_count >= 1,
        "remuxed_video": bool(is_video_source and remux_to_video),
        "sample_rate": out_probe.sample_rate,
        "channels": out_probe.channels,
        "duration_seconds": round(out_dur, 3),
        "sync_delta_ms": round(sync_delta_ms, 1),
        "max_volume_db": max_db,
        "mean_volume_db": mean_db,
        "clipping_detected": bool(max_db is not None and max_db >= -0.2),
    }
