"""ZE-16.3 Manual Hook Windows, Prompt Notes & Safe Audio Streaming Service.

Uses the existing `music_hooks` table from migration 0056 (zero extra migrations).
Manual / pinned hooks always outrank AI-detected hooks, and editing or pinning an
AI hook promotes it to `source='manual'` so future re-analysis never overwrites it.
"""

from __future__ import annotations

import mimetypes
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.music_metadata import SUPPORTED_MUSIC_MOODS

_AUDIO_MIME_MAP = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".wma": "audio/x-ms-wma",
}


class MusicHookRecord(BaseModel):
    id: str
    music_track_id: str
    source: str  # "manual" | "ai"
    label: str
    start_time: float
    end_time: float
    duration: float
    mood_tag: Optional[str] = None
    energy_score: Optional[float] = None
    prompt_note: Optional[str] = None
    is_pinned: bool = False
    created_at: str
    updated_at: str


class CreateMusicHookRequest(BaseModel):
    label: str = Field(default="Custom Hook", min_length=1, max_length=120)
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)
    mood_tag: Optional[str] = None
    energy_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    prompt_note: Optional[str] = Field(default=None, max_length=1000)
    is_pinned: bool = True


class UpdateMusicHookRequest(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=120)
    start_time: Optional[float] = Field(default=None, ge=0.0)
    end_time: Optional[float] = Field(default=None, gt=0.0)
    mood_tag: Optional[str] = None
    energy_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    prompt_note: Optional[str] = Field(default=None, max_length=1000)
    is_pinned: Optional[bool] = None


class MusicHooksService:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file

    def _get_track_row(self, conn: sqlite3.Connection, music_track_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM music_tracks WHERE id = ?", (music_track_id,)).fetchone()
        if not row:
            raise NotFoundError(f"Music track '{music_track_id}' not found.")
        return row

    def _row_to_hook(self, row: sqlite3.Row) -> MusicHookRecord:
        s_t = float(row["start_time"])
        e_t = float(row["end_time"])
        return MusicHookRecord(
            id=str(row["id"]),
            music_track_id=str(row["music_track_id"]),
            source=str(row["source"]),
            label=str(row["label"]),
            start_time=round(s_t, 3),
            end_time=round(e_t, 3),
            duration=round(max(0.0, e_t - s_t), 3),
            mood_tag=row["mood_tag"],
            energy_score=round(float(row["energy_score"]), 3) if row["energy_score"] is not None else None,
            prompt_note=row["prompt_note"],
            is_pinned=bool(row["is_pinned"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def _validate_bounds(self, start_time: float, end_time: float, track_duration: float) -> None:
        if end_time <= start_time:
            raise ValidationError("Hook end_time must be greater than start_time.")
        if (end_time - start_time) < 0.5:
            raise ValidationError("Hook window must be at least 0.5 seconds long.")
        if track_duration > 0.0 and end_time > (track_duration + 0.5):
            raise ValidationError(
                f"Hook end_time ({end_time:.2f}s) exceeds track duration ({track_duration:.2f}s)."
            )

    def _normalize_mood(self, mood_tag: Optional[str]) -> Optional[str]:
        if mood_tag is None or not str(mood_tag).strip():
            return None
        clean = str(mood_tag).strip().lower()
        if clean not in SUPPORTED_MUSIC_MOODS:
            raise ValidationError(
                f"Unsupported mood_tag '{mood_tag}'. Allowed: {list(SUPPORTED_MUSIC_MOODS)}"
            )
        return clean

    def list_hooks(
        self,
        music_track_id: str,
        *,
        mood: Optional[str] = None,
    ) -> List[MusicHookRecord]:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            self._get_track_row(conn, music_track_id)
            rows = conn.execute(
                """
                SELECT * FROM music_hooks
                WHERE music_track_id = ?
                ORDER BY
                    CASE WHEN is_pinned = 1 THEN 0 ELSE 1 END ASC,
                    CASE WHEN source = 'manual' THEN 0 ELSE 1 END ASC,
                    COALESCE(energy_score, 0.0) DESC,
                    start_time ASC
                """,
                (music_track_id,),
            ).fetchall()
        hooks = [self._row_to_hook(r) for r in rows]
        if mood and mood.strip():
            m_low = mood.strip().lower()
            hooks = [h for h in hooks if (h.mood_tag or "").lower() == m_low]
        return hooks

    def create_hook(self, music_track_id: str, req: CreateMusicHookRequest) -> MusicHookRecord:
        mood = self._normalize_mood(req.mood_tag)
        now = datetime.now(timezone.utc).isoformat()
        hid = f"hk_man_{uuid.uuid4().hex[:10]}"
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tr = self._get_track_row(conn, music_track_id)
            self._validate_bounds(req.start_time, req.end_time, float(tr["duration_seconds"] or 0.0))
            conn.execute(
                """
                INSERT INTO music_hooks (
                    id, music_track_id, source, label, start_time, end_time,
                    mood_tag, energy_score, prompt_note, is_pinned, created_at, updated_at
                ) VALUES (?, ?, 'manual', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    hid,
                    music_track_id,
                    req.label.strip(),
                    round(float(req.start_time), 3),
                    round(float(req.end_time), 3),
                    mood,
                    round(float(req.energy_score), 3) if req.energy_score is not None else None,
                    req.prompt_note.strip() if req.prompt_note else None,
                    1 if req.is_pinned else 0,
                    now,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM music_hooks WHERE id = ?", (hid,)).fetchone()
            return self._row_to_hook(row)

    def update_hook(
        self,
        music_track_id: str,
        hook_id: str,
        req: UpdateMusicHookRequest,
    ) -> MusicHookRecord:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tr = self._get_track_row(conn, music_track_id)
            existing = conn.execute(
                "SELECT * FROM music_hooks WHERE id = ? AND music_track_id = ?",
                (hook_id, music_track_id),
            ).fetchone()
            if not existing:
                raise NotFoundError(f"Music hook '{hook_id}' not found on track '{music_track_id}'.")

            s_t = float(req.start_time if req.start_time is not None else existing["start_time"])
            e_t = float(req.end_time if req.end_time is not None else existing["end_time"])
            self._validate_bounds(s_t, e_t, float(tr["duration_seconds"] or 0.0))

            mood = self._normalize_mood(req.mood_tag) if req.mood_tag is not None else existing["mood_tag"]
            label = req.label.strip() if req.label is not None else str(existing["label"])
            energy = (
                round(float(req.energy_score), 3)
                if req.energy_score is not None
                else existing["energy_score"]
            )
            note = (
                (req.prompt_note.strip() or None)
                if req.prompt_note is not None
                else existing["prompt_note"]
            )
            is_pinned = int(req.is_pinned) if req.is_pinned is not None else int(existing["is_pinned"])
            # Promote edited/pinned AI hooks to 'manual' so future re-analysis never erases user edits
            new_source = "manual" if (existing["source"] == "manual" or is_pinned == 1 or req.prompt_note is not None or req.start_time is not None or req.end_time is not None) else "ai"
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                UPDATE music_hooks
                SET source = ?, label = ?, start_time = ?, end_time = ?,
                    mood_tag = ?, energy_score = ?, prompt_note = ?, is_pinned = ?, updated_at = ?
                WHERE id = ? AND music_track_id = ?
                """,
                (
                    new_source,
                    label,
                    round(s_t, 3),
                    round(e_t, 3),
                    mood,
                    energy,
                    note,
                    is_pinned,
                    now,
                    hook_id,
                    music_track_id,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM music_hooks WHERE id = ?", (hook_id,)).fetchone()
            return self._row_to_hook(row)

    def delete_hook(self, music_track_id: str, hook_id: str) -> None:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            self._get_track_row(conn, music_track_id)
            cur = conn.execute(
                "DELETE FROM music_hooks WHERE id = ? AND music_track_id = ?",
                (hook_id, music_track_id),
            )
            if cur.rowcount == 0:
                raise NotFoundError(f"Music hook '{hook_id}' not found on track '{music_track_id}'.")
            conn.commit()

    def resolve_track_audio_file(self, music_track_id: str) -> Tuple[Path, str]:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tr = self._get_track_row(conn, music_track_id)
            media = conn.execute(
                "SELECT storage_path FROM media_assets WHERE id = ?",
                (tr["media_asset_id"],),
            ).fetchone()
            if not media or not media["storage_path"]:
                raise NotFoundError(f"Audio file for track '{music_track_id}' is missing.")
            raw_p = str(media["storage_path"])
            p_obj = Path(raw_p)
            path = p_obj if p_obj.is_absolute() else (self.layout.media / p_obj)
            if not path.is_file():
                raise NotFoundError(f"Audio file not found on disk for track '{music_track_id}'.")
            ext = path.suffix.lower()
            mime = _AUDIO_MIME_MAP.get(ext) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            return path, mime
