"""Music Import & Library Management Service (ZE-3.1).

Reuses MediaPipelineService, MediaService, probe_media_file, and FFmpeg to import
music from uploads, project media assets, extracted video audio, and permitted URLs.
Never bypasses DRM/auth protections and never claims imported audio is royalty-free.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

import httpx
from fastapi import UploadFile
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError, ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.jobs import JobOrchestrator
from app.services.media import MediaService
from app.services.media_pipeline import MediaPipelineService
from app.services.media_probe import AUDIO_EXTENSIONS, probe_media_file
from app.services.projects import ProjectService

logger = logging.getLogger("zezedit.music_import")

_DEFAULT_RIGHTS_NOTE = (
    "Source clearance is NOT verified by ZEZEdit; ensure you hold rights/license before publishing."
)
_MAX_DIRECT_URL_BYTES = 80 * 1024 * 1024  # 80 MB safety cap for audio URL fetches


class MusicTrackRecord(BaseModel):
    id: str
    project_id: str
    media_asset_id: str
    title: str
    artist: Optional[str] = None
    source_type: str = "upload"
    source_url: Optional[str] = None
    attribution_text: Optional[str] = None
    rights_note: str = _DEFAULT_RIGHTS_NOTE
    duration_seconds: float = 0.0
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    codec: Optional[str] = None
    created_at: str


class MusicImportFromLibraryRequest(BaseModel):
    media_asset_id: str
    title: Optional[str] = None
    artist: Optional[str] = None
    attribution_text: Optional[str] = None
    rights_note: Optional[str] = None


class MusicImportFromUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    title: Optional[str] = None
    artist: Optional[str] = None
    attribution_text: Optional[str] = None
    rights_note: Optional[str] = None


class MusicImportService:
    """Handles audio/music ingestion, library registration, extraction, and metadata."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.media_service = MediaService(settings=self.settings, db_path=self.db_path)
        self.project_service = ProjectService(settings=self.settings, db_path=self.db_path)
        self.jobs = JobOrchestrator(settings=self.settings, db_path=self.db_path)
        self.pipeline = MediaPipelineService(
            settings=self.settings,
            storage=self.layout,
            media_service=self.media_service,
            project_service=self.project_service,
            job_orchestrator=self.jobs,
        )
        self.ffmpeg_path = self.settings.ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
        self.ffprobe_path = self.settings.ffprobe_path or shutil.which("ffprobe") or "ffprobe"

    def _resolve_path(self, raw_path: Optional[str]) -> Path:
        p = Path(str(raw_path or ""))
        return p if p.is_absolute() else (self.layout.media / p)

    def _find_media_path(self, media_asset_id: str, raw_path: Optional[str]) -> Optional[Path]:
        p = self._resolve_path(raw_path)
        return p if p.is_file() else None

    def _find_yt_dlp(self) -> Optional[str]:
        found = shutil.which("yt-dlp")
        if found:
            return found
        # Check common Windows Python Scripts location only if executable exists
        roaming_candidate = (
            Path.home() / "AppData" / "Roaming" / "Python" / "Python314" / "Scripts" / "yt-dlp.exe"
        )
        if roaming_candidate.is_file():
            return str(roaming_candidate)
        return None

    def _row_to_track(self, row: sqlite3.Row) -> MusicTrackRecord:
        return MusicTrackRecord(
            id=str(row["id"]),
            project_id=str(row["project_id"]),
            media_asset_id=str(row["media_asset_id"]),
            title=str(row["title"]),
            artist=row["artist"],
            source_type=str(row["source_type"]),
            source_url=row["source_url"],
            attribution_text=row["attribution_text"],
            rights_note=str(row["rights_note"] or _DEFAULT_RIGHTS_NOTE),
            duration_seconds=float(row["duration_seconds"] or 0.0),
            sample_rate=row["sample_rate"],
            channels=row["channels"],
            codec=row["codec"],
            created_at=str(row["created_at"]),
        )

    def _insert_track(
        self,
        *,
        project_id: str,
        media_asset_id: str,
        title: str,
        artist: Optional[str],
        source_type: str,
        source_url: Optional[str],
        attribution_text: Optional[str],
        rights_note: Optional[str],
        duration_seconds: float,
        sample_rate: Optional[int],
        channels: Optional[int],
        codec: Optional[str],
    ) -> MusicTrackRecord:
        track_id = f"mus_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        note = (rights_note or "").strip() or _DEFAULT_RIGHTS_NOTE
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute(
                """
                INSERT INTO music_tracks (
                    id, project_id, media_asset_id, title, artist, source_type,
                    source_url, attribution_text, rights_note, duration_seconds,
                    sample_rate, channels, codec, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    track_id,
                    project_id,
                    media_asset_id,
                    title.strip() or "Untitled Track",
                    artist.strip() if artist else None,
                    source_type,
                    source_url,
                    attribution_text.strip() if attribution_text else None,
                    note,
                    round(float(duration_seconds or 0.0), 3),
                    sample_rate,
                    channels,
                    codec,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM music_tracks WHERE id = ?", (track_id,)).fetchone()
            return self._row_to_track(row)

    def list_tracks(self, project_id: str) -> List[MusicTrackRecord]:
        self.project_service.get_project(project_id)
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM music_tracks WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
            return [self._row_to_track(r) for r in rows]

    def get_track(self, track_id: str) -> MusicTrackRecord:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM music_tracks WHERE id = ?", (track_id,)).fetchone()
            if not row:
                raise NotFoundError(f"Music track '{track_id}' not found.")
            return self._row_to_track(row)

    async def import_uploaded_audio(
        self,
        project_id: str,
        upload_file: UploadFile,
        *,
        title: Optional[str] = None,
        artist: Optional[str] = None,
        attribution_text: Optional[str] = None,
        rights_note: Optional[str] = None,
    ) -> MusicTrackRecord:
        """Stream-upload an audio file via MediaPipelineService and register as reusable music track."""
        fname = Path(upload_file.filename or "audio.mp3").name
        ext = Path(fname).suffix.lower()
        if ext and ext not in AUDIO_EXTENSIONS:
            raise ValidationError(
                f"Unsupported audio extension '{ext}'. Supported audio formats: {sorted(AUDIO_EXTENSIONS)}"
            )

        asset = await self.pipeline.import_uploaded_media(
            project_id=project_id,
            upload_file=upload_file,
            generate_proxy_now=False,
            generate_thumbnail_now=False,
            require_video=False,
        )
        probe = probe_media_file(self._resolve_path(asset.storage_path), ffprobe_path=self.ffprobe_path)
        if probe.audio_stream_count == 0:
            raise ValidationError(f"Uploaded file '{fname}' contains no valid audio stream.")

        return self._insert_track(
            project_id=project_id,
            media_asset_id=asset.id,
            title=title or Path(fname).stem,
            artist=artist,
            source_type="upload",
            source_url=None,
            attribution_text=attribution_text,
            rights_note=rights_note,
            duration_seconds=float(probe.duration_seconds or asset.duration_seconds or 0.0),
            sample_rate=probe.sample_rate,
            channels=probe.channels,
            codec=probe.audio_codec,
        )

    def register_from_library_asset(
        self,
        project_id: str,
        req: MusicImportFromLibraryRequest,
    ) -> MusicTrackRecord:
        """Reuse an existing project audio asset or extract audio cleanly from a video asset."""
        asset = self.media_service.get_media_asset(project_id, req.media_asset_id)
        if found := self._find_media_path(req.media_asset_id, asset.storage_path):
            src_path = found
        else:
            raise NotFoundError(f"Media file for '{req.media_asset_id}' not found on disk.")

        probe = probe_media_file(src_path, ffprobe_path=self.ffprobe_path)
        if probe.audio_stream_count == 0:
            raise ValidationError(f"Asset '{req.media_asset_id}' contains no audio stream.")

        # If asset is already pure audio, reuse directly without unnecessary transcoding/duplication
        if probe.media_type == "audio":
            return self._insert_track(
                project_id=project_id,
                media_asset_id=asset.id,
                title=req.title or Path(asset.original_filename).stem,
                artist=req.artist,
                source_type="library",
                source_url=None,
                attribution_text=req.attribution_text,
                rights_note=req.rights_note,
                duration_seconds=float(probe.duration_seconds or asset.duration_seconds or 0.0),
                sample_rate=probe.sample_rate,
                channels=probe.channels,
                codec=probe.audio_codec,
            )

        # Video asset: extract audio track to managed MP3 and register reusable audio asset
        proj = self.project_service.get_project(project_id)
        proj_dir = self.layout.media / proj.storage_subdir
        proj_dir.mkdir(parents=True, exist_ok=True)
        out_name = f"mus_ext_{uuid.uuid4().hex[:8]}_{Path(asset.original_filename).stem}.mp3"
        out_path = proj_dir / out_name

        cmd = [
            str(self.ffmpeg_path),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-vn",
            "-acodec",
            "libmp3lame",
            "-q:a",
            "2",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
            out_path.unlink(missing_ok=True)
            raise ProcessingError(f"Failed to extract audio from video asset: {proc.stderr}")

        extracted_asset = self.pipeline.import_local_media(
            project_id=project_id,
            file_path=str(out_path),
            copy_to_storage=False,
            generate_proxy_now=False,
            generate_thumbnail_now=False,
        )
        ext_probe = probe_media_file(out_path, ffprobe_path=self.ffprobe_path)

        return self._insert_track(
            project_id=project_id,
            media_asset_id=extracted_asset.id,
            title=req.title or f"{Path(asset.original_filename).stem} (Audio)",
            artist=req.artist,
            source_type="video_extract",
            source_url=None,
            attribution_text=req.attribution_text,
            rights_note=req.rights_note,
            duration_seconds=float(ext_probe.duration_seconds or 0.0),
            sample_rate=ext_probe.sample_rate,
            channels=ext_probe.channels,
            codec=ext_probe.audio_codec,
        )

    def import_from_url(
        self,
        project_id: str,
        req: MusicImportFromUrlRequest,
    ) -> MusicTrackRecord:
        """Import music from a permitted HTTP/HTTPS URL or publicly accessible YouTube link.

        Never bypasses DRM, login walls, CAPTCHAs, or restricted sources; fails clearly with
        instructions to upload the audio file directly if retrieval is disallowed.
        """
        proj = self.project_service.get_project(project_id)
        parsed = urlparse(req.url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValidationError("Only valid http:// or https:// audio URLs are supported.")

        host = parsed.netloc.lower()
        is_yt = any(dom in host for dom in ("youtube.com", "youtu.be", "music.youtube.com"))
        ext = Path(parsed.path).suffix.lower()

        proj_dir = self.layout.media / proj.storage_subdir
        proj_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = self.layout.temp / f"music_url_{uuid.uuid4().hex[:8]}"
        temp_dir.mkdir(parents=True, exist_ok=True)

        downloaded_path: Optional[Path] = None
        detected_title = req.title
        detected_artist = req.artist

        try:
            if not is_yt and ext in AUDIO_EXTENSIONS:
                # Direct permitted HTTP audio download
                dest = proj_dir / f"mus_url_{uuid.uuid4().hex[:8]}{ext}"
                try:
                    with httpx.stream("GET", req.url.strip(), follow_redirects=True, timeout=30.0) as resp:
                        if resp.status_code in {401, 403}:
                            raise AppError(
                                code="MUSIC_URL_RESTRICTED",
                                message="Remote audio URL requires authorization or blocked access (HTTP "
                                f"{resp.status_code}). Please download or supply the audio file manually.",
                                status_code=403,
                            )
                        if resp.status_code >= 400:
                            raise AppError(
                                code="MUSIC_URL_UNAVAILABLE",
                                message=f"Could not retrieve audio URL (HTTP {resp.status_code}).",
                                status_code=502,
                            )
                        total = 0
                        with open(dest, "wb") as fh:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                total += len(chunk)
                                if total > _MAX_DIRECT_URL_BYTES:
                                    raise ValidationError("Remote audio file exceeds 80 MB import cap.")
                                fh.write(chunk)
                except AppError:
                    dest.unlink(missing_ok=True)
                    raise
                except Exception as exc:
                    dest.unlink(missing_ok=True)
                    raise AppError(
                        code="MUSIC_URL_UNAVAILABLE",
                        message=f"Could not fetch audio from URL ({exc}). Please upload the audio file directly.",
                        status_code=502,
                    )
                downloaded_path = dest
                source_type = "url"
            else:
                # Permitted yt-dlp extraction (public unauthenticated sources only; no cookie/DRM bypass)
                yt_dlp = self._find_yt_dlp()
                if not yt_dlp:
                    raise AppError(
                        code="MUSIC_URL_UNAVAILABLE",
                        message="URL extraction tool (yt-dlp) is not available on this host. Please upload an MP3/WAV file directly.",
                        status_code=501,
                    )
                out_tpl = str(temp_dir / "%(title).80s.%(ext)s")
                cmd = [
                    yt_dlp,
                    "--no-playlist",
                    "--no-warnings",
                    "--extract-audio",
                    "--audio-format",
                    "mp3",
                    "--audio-quality",
                    "0",
                    "-o",
                    out_tpl,
                    req.url.strip(),
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
                files = [p for p in temp_dir.glob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS]
                if proc.returncode != 0 or not files:
                    err_txt = (proc.stderr or proc.stdout or "Unknown extraction error").strip()
                    lower_err = err_txt.lower()
                    if any(k in lower_err for k in ("sign in", "private", "age", "drm", "forbidden", "403", "captcha")):
                        raise AppError(
                            code="MUSIC_URL_RESTRICTED",
                            message="Source URL is restricted, age/auth-gated, or DRM-protected. "
                            "Please upload a local audio file instead.",
                            status_code=403,
                        )
                    raise AppError(
                        code="MUSIC_URL_UNAVAILABLE",
                        message=f"Could not retrieve audio from URL: {err_txt[:300]}. Please upload the audio file instead.",
                        status_code=502,
                    )
                src_ext_file = files[0]
                dest = proj_dir / f"mus_yt_{uuid.uuid4().hex[:8]}_{src_ext_file.name}"
                shutil.move(str(src_ext_file), str(dest))
                downloaded_path = dest
                detected_title = detected_title or src_ext_file.stem
                source_type = "youtube" if is_yt else "url"

            # Probe and register in Media Library
            probe = probe_media_file(downloaded_path, ffprobe_path=self.ffprobe_path)
            if probe.audio_stream_count == 0:
                downloaded_path.unlink(missing_ok=True)
                raise ValidationError("Retrieved URL content contains no valid audio stream.")

            asset = self.pipeline.import_local_media(
                project_id=project_id,
                file_path=str(downloaded_path),
                copy_to_storage=False,
                generate_proxy_now=False,
                generate_thumbnail_now=False,
            )

            return self._insert_track(
                project_id=project_id,
                media_asset_id=asset.id,
                title=detected_title or downloaded_path.stem,
                artist=detected_artist,
                source_type=source_type,
                source_url=req.url.strip(),
                attribution_text=req.attribution_text,
                rights_note=req.rights_note,
                duration_seconds=float(probe.duration_seconds or 0.0),
                sample_rate=probe.sample_rate,
                channels=probe.channels,
                codec=probe.audio_codec,
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
