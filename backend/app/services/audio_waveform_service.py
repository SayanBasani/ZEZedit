"""Audio waveform peak extraction and caching service for timeline visualization."""

from __future__ import annotations

import datetime
import json
import logging
import math
import os
import shutil
import sqlite3
import subprocess
import uuid
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError, ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.timeline import WaveformResponse, WaveformStatusResponse

logger = logging.getLogger("zezedit.audio.waveform")


class AudioWaveformService:
    """Extracts, caches, and provides audio amplitude peaks for timeline display."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.ffmpeg_path = self.settings.ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
        self.ffprobe_path = self.settings.ffprobe_path or shutil.which("ffprobe") or "ffprobe"

    def get_waveform(
        self,
        media_asset_id: str,
        sample_rate: int = 100,
        generate_if_missing: bool = True,
    ) -> WaveformResponse:
        """Fetch cached waveform peaks for a media asset, generating if missing."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            media = conn.execute(
                "SELECT * FROM media_assets WHERE id = ?",
                (media_asset_id,),
            ).fetchone()
            if not media:
                raise NotFoundError(f"Media asset '{media_asset_id}' not found.")

            file_path = self._resolve_media_path(media)
            if not file_path or not file_path.exists():
                raise NotFoundError(f"Media file on disk '{file_path}' does not exist.")

            stat = file_path.stat()
            source_sig = f"{stat.st_size}_{int(stat.st_mtime)}"

            # Check cache
            cached = conn.execute(
                """
                SELECT * FROM audio_waveform_cache
                WHERE media_asset_id = ? AND source_signature = ? AND sample_rate = ?
                """,
                (media_asset_id, source_sig, sample_rate),
            ).fetchone()

            if cached:
                peaks_blob = cached["peaks_blob"]
                decompressed = zlib.decompress(peaks_blob)
                peaks = [round(b / 255.0, 4) for b in decompressed]
                return WaveformResponse(
                    media_asset_id=media_asset_id,
                    source_signature=source_sig,
                    channels=int(cached["channels"]),
                    sample_rate=int(cached["sample_rate"]),
                    duration_seconds=float(cached["duration_seconds"]),
                    peak_count=len(peaks),
                    peaks=peaks,
                    is_cached=True,
                )

        if not generate_if_missing:
            raise NotFoundError(f"Waveform for media '{media_asset_id}' not found in cache.")

        return self.generate_waveform(media_asset_id=media_asset_id, sample_rate=sample_rate)

    def generate_waveform(
        self,
        media_asset_id: str,
        sample_rate: int = 100,
    ) -> WaveformResponse:
        """Extract amplitude peaks via FFmpeg 8kHz mono PCM stream and cache them in SQLite."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            media = conn.execute(
                "SELECT * FROM media_assets WHERE id = ?",
                (media_asset_id,),
            ).fetchone()
            if not media:
                raise NotFoundError(f"Media asset '{media_asset_id}' not found.")

            file_path = self._resolve_media_path(media)
            if not file_path or not file_path.exists():
                raise NotFoundError(f"Media file on disk '{file_path}' does not exist.")

            stat = file_path.stat()
            source_sig = f"{stat.st_size}_{int(stat.st_mtime)}"
            dur_sec = float(media["duration_seconds"] or 0.0)

            # Check if file has audio stream
            has_audio = self.has_audio_stream(file_path)
            if not has_audio:
                logger.info("Media '%s' contains no audio stream; returning flat waveform", media_asset_id)
                return WaveformResponse(
                    media_asset_id=media_asset_id,
                    source_signature=source_sig,
                    channels=0,
                    sample_rate=sample_rate,
                    duration_seconds=dur_sec,
                    peak_count=0,
                    peaks=[],
                    is_cached=False,
                )

            # Extract 8000 Hz 16-bit mono PCM via FFmpeg stdout
            # Sample rate is points per second (default 100) -> 80 samples per peak window
            pcm_rate = 8000
            samples_per_peak = max(1, pcm_rate // sample_rate)
            cmd = [
                str(self.ffmpeg_path),
                "-hide_banner",
                "-loglevel", "error",
                "-i", str(file_path),
                "-vn",
                "-ac", "1",
                "-ar", str(pcm_rate),
                "-f", "s16le",
                "-",
            ]

            logger.info("Starting waveform extraction for media '%s' (%s)", media_asset_id, file_path.name)
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=65536,
                )
            except Exception as e:
                raise ProcessingError(f"Failed to start FFmpeg for waveform extraction: {e}")

            peaks_bytes = bytearray()
            chunk_size = samples_per_peak * 2  # 2 bytes per s16le sample

            max_val = 0
            count = 0
            while True:
                raw = proc.stdout.read(chunk_size)
                if not raw:
                    break

                # Parse 16-bit signed integers (little endian)
                n_samples = len(raw) // 2
                cur_max = 0
                for i in range(n_samples):
                    val = int.from_bytes(raw[i*2:(i+1)*2], byteorder="little", signed=True)
                    abs_val = abs(val)
                    if abs_val > cur_max:
                        cur_max = abs_val

                # Normalize 0..32767 to 0..255 byte
                peak_byte = min(255, int((cur_max / 32768.0) * 255.0))
                peaks_bytes.append(peak_byte)

            proc.stdout.close()
            proc.wait()

            if proc.returncode != 0 and len(peaks_bytes) == 0:
                err = proc.stderr.read().decode("utf-8", errors="replace")
                logger.error("FFmpeg waveform extraction failed: %s", err)
                raise ProcessingError(f"FFmpeg waveform extraction failed: {err}")

            actual_duration = round(len(peaks_bytes) / sample_rate, 4) if peaks_bytes else dur_sec
            compressed_blob = zlib.compress(bytes(peaks_bytes), level=6)
            cache_id = f"wf_{uuid.uuid4().hex[:12]}"
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute(
                """
                INSERT OR REPLACE INTO audio_waveform_cache (
                    id, media_asset_id, source_signature, channels, sample_rate,
                    duration_seconds, peaks_blob, created_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    cache_id,
                    media_asset_id,
                    source_sig,
                    sample_rate,
                    actual_duration,
                    compressed_blob,
                    now,
                ),
            )
            conn.commit()

            peaks = [round(b / 255.0, 4) for b in peaks_bytes]
            logger.info("Extracted %d waveform peaks for media '%s' in %.2fs", len(peaks), media_asset_id, actual_duration)

            return WaveformResponse(
                media_asset_id=media_asset_id,
                source_signature=source_sig,
                channels=1,
                sample_rate=sample_rate,
                duration_seconds=actual_duration,
                peak_count=len(peaks),
                peaks=peaks,
                is_cached=True,
            )

    def has_audio_stream(self, file_path: Path) -> bool:
        """Inspect file streams using ffprobe to check if an audio stream exists."""
        cmd = [
            str(self.ffprobe_path),
            "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_type,channels,sample_rate",
            "-of", "json",
            str(file_path),
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10.0)
            if res.returncode == 0:
                data = json.loads(res.stdout.decode("utf-8", errors="replace"))
                streams = data.get("streams", [])
                return len(streams) > 0
            return False
        except Exception as e:
            logger.warning("ffprobe audio stream check error for '%s': %s", file_path, e)
            return False

    def _resolve_media_path(self, media_row: sqlite3.Row) -> Optional[Path]:
        raw_p = media_row["storage_path"]
        if not raw_p:
            return None
        p_obj = Path(raw_p)
        return p_obj if p_obj.is_absolute() else (self.layout.media / raw_p)
