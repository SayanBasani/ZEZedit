"""Music Import & Library Management Service (ZE-3.1).

Reuses MediaPipelineService, MediaService, probe_media_file, and FFmpeg to import
music from uploads, project media assets, extracted video audio, and permitted URLs.
Never bypasses DRM/auth protections and never claims imported audio is royalty-free.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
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
from app.services.audio_stem_separator import (
    extract_instrumental_stem_wav,
    resolve_stem_cache_path,
)
from app.services.media_probe import AUDIO_EXTENSIONS, probe_media_file
from app.services.music_metadata import extract_music_metadata_hints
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
    # ZE-16.1 Music Library Metadata & Global Sharing
    is_global: bool = True
    description: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    mood_tags: List[str] = Field(default_factory=list)
    genre_hint: Optional[str] = None
    user_notes: Optional[str] = None
    created_at: str
    updated_at: Optional[str] = None


class MusicTrackUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    artist: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    mood_tags: Optional[List[str]] = None
    genre_hint: Optional[str] = None
    user_notes: Optional[str] = None
    is_global: Optional[bool] = None
    rights_note: Optional[str] = None


class MusicTrackDeleteResult(BaseModel):
    deleted: bool = True
    track_id: str
    media_asset_id: str
    file_deleted: bool = False
    reason: Optional[str] = None


class MusicImportFromLibraryRequest(BaseModel):
    media_asset_id: str
    title: Optional[str] = None
    artist: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    mood_tags: Optional[List[str]] = None
    genre_hint: Optional[str] = None
    user_notes: Optional[str] = None
    is_global: bool = True
    attribution_text: Optional[str] = None
    rights_note: Optional[str] = None


class MusicImportFromUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    title: Optional[str] = None
    artist: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    mood_tags: Optional[List[str]] = None
    genre_hint: Optional[str] = None
    user_notes: Optional[str] = None
    is_global: bool = True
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
        import sys

        venv_candidate = Path(sys.executable).resolve().parent / ("yt-dlp.exe" if shutil.which("cmd") else "yt-dlp")
        if venv_candidate.is_file():
            return str(venv_candidate)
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

    def _find_js_runtime_arg(self) -> Optional[str]:
        """Detect an installed JS runtime (deno preferred, then node/bun) for yt-dlp."""
        for name in ("deno", "node", "bun"):
            exe = shutil.which(name)
            if exe:
                return f"{name}:{exe}"
        return None

    def _is_real_restriction_error(self, err_txt: str) -> bool:
        """Use strict phrase/word-boundary checks so words like 'package' or 'message' never false-match."""
        lower_err = (err_txt or "").lower()
        patterns = (
            r"sign in to confirm",
            r"sign in to view",
            r"cookies",
            r"\bprivate video\b",
            r"\bmembers[- ]only\b",
            r"\bage[- ]restricted\b",
            r"\bage[- ]gate",
            r"\bdrm\b",
            r"\bcaptcha\b",
            r"confirm you['’]?re not a bot",
            r"http error 401",
            r"http error 403",
            r"video unavailable",
            r"account associated with this video has been terminated",
        )
        return any(re.search(pat, lower_err) for pat in patterns)

    def _row_to_track(self, row: sqlite3.Row) -> MusicTrackRecord:
        keys = set(row.keys())
        tags_raw = row["tags_json"] if "tags_json" in keys else "[]"
        moods_raw = row["mood_tags_json"] if "mood_tags_json" in keys else "[]"
        try:
            tags_list = json.loads(tags_raw or "[]")
            if not isinstance(tags_list, list):
                tags_list = []
        except (TypeError, ValueError):
            tags_list = []
        try:
            moods_list = json.loads(moods_raw or "[]")
            if not isinstance(moods_list, list):
                moods_list = []
        except (TypeError, ValueError):
            moods_list = []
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
            is_global=bool(row["is_global"]) if "is_global" in keys and row["is_global"] is not None else True,
            description=row["description"] if "description" in keys else None,
            tags=tags_list,
            mood_tags=moods_list,
            genre_hint=row["genre_hint"] if "genre_hint" in keys else None,
            user_notes=row["user_notes"] if "user_notes" in keys else None,
            created_at=str(row["created_at"]),
            updated_at=row["updated_at"] if "updated_at" in keys else None,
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
        is_global: bool = True,
        description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        mood_tags: Optional[List[str]] = None,
        genre_hint: Optional[str] = None,
        user_notes: Optional[str] = None,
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
                    sample_rate, channels, codec,
                    is_global, description, tags_json, mood_tags_json, genre_hint, user_notes,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    1 if is_global else 0,
                    description.strip()[:2000] if description else None,
                    json.dumps(list(tags or [])),
                    json.dumps(list(mood_tags or [])),
                    genre_hint.strip().lower() if genre_hint else None,
                    user_notes.strip()[:2000] if user_notes else None,
                    now,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM music_tracks WHERE id = ?", (track_id,)).fetchone()
            return self._row_to_track(row)

    def list_tracks(
        self,
        project_id: Optional[str] = None,
        *,
        include_global: bool = False,
        mood: Optional[str] = None,
        query: Optional[str] = None,
    ) -> List[MusicTrackRecord]:
        if project_id:
            self.project_service.get_project(project_id)
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if project_id and include_global:
                rows = conn.execute(
                    "SELECT * FROM music_tracks WHERE project_id = ? OR is_global = 1 ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            elif project_id:
                rows = conn.execute(
                    "SELECT * FROM music_tracks WHERE project_id = ? ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM music_tracks ORDER BY created_at DESC").fetchall()

        records = [self._row_to_track(r) for r in rows]
        # Deduplicate identical (normalized title, artist) rows, keeping the newest entry
        # while leaving underlying database rows untouched for safe user-controlled cleanup.
        seen_keys: set[tuple[str, str]] = set()
        deduped: List[MusicTrackRecord] = []
        for r in records:
            norm_title = re.sub(r"\s+", " ", (r.title or "").strip().lower())
            norm_artist = re.sub(r"\s+", " ", (r.artist or "").strip().lower())
            key = (norm_title, norm_artist)
            if norm_title and key in seen_keys:
                continue
            if norm_title:
                seen_keys.add(key)
            deduped.append(r)
        records = deduped
        if mood:
            m_low = mood.strip().lower()
            records = [r for r in records if m_low in [m.lower() for m in r.mood_tags]]
        if query and query.strip():
            q_toks = query.strip().lower().split()
            filtered: List[MusicTrackRecord] = []
            for r in records:
                hay = " ".join(
                    [
                        r.title or "",
                        r.artist or "",
                        r.description or "",
                        r.genre_hint or "",
                        r.user_notes or "",
                        " ".join(r.tags),
                        " ".join(r.mood_tags),
                    ]
                ).lower()
                if all(tok in hay for tok in q_toks):
                    filtered.append(r)
            records = filtered
        return records

    def update_track(self, track_id: str, req: MusicTrackUpdateRequest) -> MusicTrackRecord:
        existing = self.get_track(track_id)
        merged_title = req.title.strip() if req.title is not None else existing.title
        merged_artist = req.artist.strip() if req.artist is not None else existing.artist
        merged_desc = req.description.strip()[:2000] if req.description is not None else existing.description
        merged_tags = req.tags if req.tags is not None else existing.tags
        merged_moods = req.mood_tags if req.mood_tags is not None else existing.mood_tags
        merged_genre = req.genre_hint.strip().lower() if req.genre_hint is not None else existing.genre_hint
        merged_notes = req.user_notes.strip()[:2000] if req.user_notes is not None else existing.user_notes
        merged_global = req.is_global if req.is_global is not None else existing.is_global
        merged_rights = (req.rights_note.strip() if req.rights_note is not None else existing.rights_note) or _DEFAULT_RIGHTS_NOTE

        # If metadata changed and mood_tags weren't explicitly provided, refresh hints safely
        if req.mood_tags is None and (req.title is not None or req.description is not None or req.tags is not None):
            hints = extract_music_metadata_hints(
                title=merged_title,
                artist=merged_artist,
                description=merged_desc,
                raw_tags=merged_tags,
                explicit_mood_tags=existing.mood_tags,
                explicit_genre_hint=merged_genre,
            )
            merged_moods = hints.mood_tags
            merged_genre = merged_genre or hints.genre_hint

        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE music_tracks
                SET title = ?, artist = ?, description = ?, tags_json = ?, mood_tags_json = ?,
                    genre_hint = ?, user_notes = ?, is_global = ?, rights_note = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged_title,
                    merged_artist or None,
                    merged_desc or None,
                    json.dumps(list(merged_tags or [])),
                    json.dumps(list(merged_moods or [])),
                    merged_genre or None,
                    merged_notes or None,
                    1 if merged_global else 0,
                    merged_rights,
                    now,
                    track_id,
                ),
            )
            conn.commit()
        return self.get_track(track_id)

    def delete_track(self, track_id: str, *, delete_file: bool = True) -> MusicTrackDeleteResult:
        """Delete a music track and its analyses/hooks; delete underlying file only if unreferenced."""
        existing = self.get_track(track_id)
        media_id = existing.media_asset_id
        file_deleted = False
        reason: Optional[str] = None

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            # Cascades music_analyses and music_hooks automatically via FK ON DELETE CASCADE
            conn.execute("DELETE FROM music_analyses WHERE music_track_id = ?", (track_id,))
            conn.execute("DELETE FROM music_hooks WHERE music_track_id = ?", (track_id,))
            conn.execute("DELETE FROM music_tracks WHERE id = ?", (track_id,))

            if delete_file:
                other_tracks = conn.execute(
                    "SELECT COUNT(*) FROM music_tracks WHERE media_asset_id = ?",
                    (media_id,),
                ).fetchone()[0]
                tl_refs = conn.execute(
                    "SELECT COUNT(*) FROM timeline_clips WHERE source_media_id = ?",
                    (media_id,),
                ).fetchone()[0]
                plan_refs = conn.execute(
                    "SELECT COUNT(*) FROM creative_editing_plans WHERE music_media_id = ?",
                    (media_id,),
                ).fetchone()[0]
                if other_tracks == 0 and tl_refs == 0 and plan_refs == 0:
                    m_row = conn.execute(
                        "SELECT storage_path FROM media_assets WHERE id = ?",
                        (media_id,),
                    ).fetchone()
                    conn.execute("DELETE FROM media_assets WHERE id = ?", (media_id,))
                    if m_row and m_row["storage_path"]:
                        disk_path = self._resolve_path(str(m_row["storage_path"]))
                        try:
                            # Guard deletion to files inside managed storage root only
                            storage_root_res = self.layout.root.resolve()
                            if disk_path.resolve().is_relative_to(storage_root_res) and disk_path.is_file():
                                disk_path.unlink(missing_ok=True)
                                file_deleted = True
                            else:
                                reason = "external file preserved"
                        except Exception as exc:
                            reason = f"file cleanup skipped: {exc}"
                else:
                    reason = (
                        f"audio file preserved (referenced by {other_tracks} tracks, "
                        f"{tl_refs} timeline clips, {plan_refs} plans)"
                    )
            else:
                reason = "delete_file=false requested"
            conn.commit()

        return MusicTrackDeleteResult(
            deleted=True,
            track_id=track_id,
            media_asset_id=media_id,
            file_deleted=file_deleted,
            reason=reason,
        )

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
        description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        mood_tags: Optional[List[str]] = None,
        genre_hint: Optional[str] = None,
        user_notes: Optional[str] = None,
        is_global: bool = True,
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

        hints = extract_music_metadata_hints(
            title=title,
            artist=artist,
            filename=Path(fname).stem,
            description=description,
            raw_tags=tags,
            ffprobe_raw_metadata=probe.raw_metadata,
            explicit_mood_tags=mood_tags,
            explicit_genre_hint=genre_hint,
        )

        return self._insert_track(
            project_id=project_id,
            media_asset_id=asset.id,
            title=hints.title or Path(fname).stem,
            artist=hints.artist,
            source_type="upload",
            source_url=None,
            attribution_text=attribution_text,
            rights_note=rights_note,
            duration_seconds=float(probe.duration_seconds or asset.duration_seconds or 0.0),
            sample_rate=probe.sample_rate,
            channels=probe.channels,
            codec=probe.audio_codec,
            is_global=is_global,
            description=hints.description,
            tags=hints.tags,
            mood_tags=hints.mood_tags,
            genre_hint=hints.genre_hint,
            user_notes=user_notes,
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
            hints = extract_music_metadata_hints(
                title=req.title,
                artist=req.artist,
                filename=Path(asset.original_filename).stem,
                description=req.description,
                raw_tags=req.tags,
                ffprobe_raw_metadata=probe.raw_metadata,
                explicit_mood_tags=req.mood_tags,
                explicit_genre_hint=req.genre_hint,
            )
            return self._insert_track(
                project_id=project_id,
                media_asset_id=asset.id,
                title=hints.title or Path(asset.original_filename).stem,
                artist=hints.artist,
                source_type="library",
                source_url=None,
                attribution_text=req.attribution_text,
                rights_note=req.rights_note,
                duration_seconds=float(probe.duration_seconds or asset.duration_seconds or 0.0),
                sample_rate=probe.sample_rate,
                channels=probe.channels,
                codec=probe.audio_codec,
                is_global=req.is_global,
                description=hints.description,
                tags=hints.tags,
                mood_tags=hints.mood_tags,
                genre_hint=hints.genre_hint,
                user_notes=req.user_notes,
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
        # ZE-28.4: Eagerly isolate instrumental+percussion stem for clean video_extract DSP analysis
        try:
            stem_out = resolve_stem_cache_path(out_path)
            extract_instrumental_stem_wav(
                out_path,
                stem_out,
                ffmpeg_path=str(self.ffmpeg_path),
                ffprobe_path=str(self.ffprobe_path),
            )
        except Exception as stem_exc:
            logger.debug("Optional stem separation skipped for %s: %s", out_path.name, stem_exc)
        ext_probe = probe_media_file(out_path, ffprobe_path=self.ffprobe_path)
        hints = extract_music_metadata_hints(
            title=req.title,
            artist=req.artist,
            filename=Path(asset.original_filename).stem,
            description=req.description,
            raw_tags=req.tags,
            ffprobe_raw_metadata=probe.raw_metadata,
            explicit_mood_tags=req.mood_tags,
            explicit_genre_hint=req.genre_hint,
        )

        return self._insert_track(
            project_id=project_id,
            media_asset_id=extracted_asset.id,
            title=hints.title or f"{Path(asset.original_filename).stem} (Audio)",
            artist=hints.artist,
            source_type="video_extract",
            source_url=None,
            attribution_text=req.attribution_text,
            rights_note=req.rights_note,
            duration_seconds=float(ext_probe.duration_seconds or 0.0),
            sample_rate=ext_probe.sample_rate,
            channels=ext_probe.channels,
            codec=ext_probe.audio_codec,
            is_global=req.is_global,
            description=hints.description,
            tags=hints.tags,
            mood_tags=hints.mood_tags,
            genre_hint=hints.genre_hint,
            user_notes=req.user_notes,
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

        clean_url = req.url.strip()
        existing_tracks = self.list_tracks(project_id, include_global=True)
        for existing in existing_tracks:
            if existing.source_url and existing.source_url.strip() == clean_url:
                return existing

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
        detected_description = req.description
        detected_tags: List[str] = list(req.tags or [])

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
                out_tpl = str(temp_dir / "track_%(id)s.%(ext)s")
                cmd = [
                    yt_dlp,
                    "--no-playlist",
                    "--no-warnings",
                    "--write-info-json",
                    "-f",
                    "bestaudio/best",
                    "--extract-audio",
                    "--audio-format",
                    "mp3",
                    "--audio-quality",
                    "0",
                ]
                ffmpeg_bin = Path(str(self.ffmpeg_path))
                if ffmpeg_bin.is_file():
                    cmd.extend(["--ffmpeg-location", str(ffmpeg_bin.parent)])
                elif shutil.which("ffmpeg"):
                    cmd.extend(["--ffmpeg-location", str(Path(shutil.which("ffmpeg") or "").parent)])
                js_rt = self._find_js_runtime_arg()
                if js_rt:
                    cmd.extend(["--js-runtimes", js_rt])
                cmd.extend(["-o", out_tpl, req.url.strip()])
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
                files = [p for p in temp_dir.glob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS]
                info_files = list(temp_dir.glob("*.info.json"))
                if info_files:
                    try:
                        meta_info = json.loads(info_files[0].read_text(encoding="utf-8", errors="replace"))
                        if isinstance(meta_info, dict):
                            detected_title = detected_title or meta_info.get("title")
                            detected_artist = detected_artist or meta_info.get("artist") or meta_info.get("uploader")
                            detected_description = detected_description or meta_info.get("description")
                            if isinstance(meta_info.get("tags"), list):
                                detected_tags.extend([str(t) for t in meta_info["tags"]])
                    except (OSError, ValueError):
                        pass
                # If yt-dlp downloaded a valid non-mp3 audio container (e.g. webm/m4a/opus) but post-proc errored, convert via FFmpeg
                if not files:
                    raw_media = [
                        p for p in temp_dir.glob("track_*")
                        if p.is_file() and not p.name.endswith(".json") and not p.name.endswith(".part")
                    ]
                    if raw_media:
                        conv_mp3 = temp_dir / "track_converted.mp3"
                        c_proc = subprocess.run(
                            [
                                str(self.ffmpeg_path), "-y", "-hide_banner", "-loglevel", "error",
                                "-i", str(raw_media[0]), "-vn", "-acodec", "libmp3lame", "-q:a", "2",
                                str(conv_mp3),
                            ],
                            capture_output=True, text=True, timeout=120, check=False,
                        )
                        if c_proc.returncode == 0 and conv_mp3.is_file() and conv_mp3.stat().st_size > 0:
                            files = [conv_mp3]

                if not files:
                    err_txt = (proc.stderr or proc.stdout or "Unknown extraction error").strip()
                    if self._is_real_restriction_error(err_txt):
                        raise AppError(
                            code="MUSIC_URL_RESTRICTED",
                            message="Source URL is restricted, age/auth-gated, or DRM-protected. "
                            "Please upload a local audio file instead.",
                            status_code=403,
                        )
                    raise AppError(
                        code="MUSIC_URL_UNAVAILABLE",
                        message=f"Could not retrieve audio from URL (stage=yt-dlp): {err_txt[:320]}. Please upload the audio file instead.",
                        status_code=502,
                    )
                src_ext_file = files[0]
                safe_title_slug = re.sub(r"[^A-Za-z0-9._-]+", "_", (detected_title or src_ext_file.stem).strip()).strip("_")[:60] or "track"
                dest = proj_dir / f"mus_yt_{uuid.uuid4().hex[:8]}_{safe_title_slug}{src_ext_file.suffix.lower()}"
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

            hints = extract_music_metadata_hints(
                title=detected_title,
                artist=detected_artist,
                filename=downloaded_path.stem,
                description=detected_description,
                raw_tags=detected_tags,
                ffprobe_raw_metadata=probe.raw_metadata,
                explicit_mood_tags=req.mood_tags,
                explicit_genre_hint=req.genre_hint,
            )

            return self._insert_track(
                project_id=project_id,
                media_asset_id=asset.id,
                title=hints.title or downloaded_path.stem,
                artist=hints.artist,
                source_type=source_type,
                source_url=req.url.strip(),
                attribution_text=req.attribution_text,
                rights_note=req.rights_note,
                duration_seconds=float(probe.duration_seconds or 0.0),
                sample_rate=probe.sample_rate,
                channels=probe.channels,
                codec=probe.audio_codec,
                is_global=req.is_global,
                description=hints.description,
                tags=hints.tags,
                mood_tags=hints.mood_tags,
                genre_hint=hints.genre_hint,
                user_notes=req.user_notes,
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
