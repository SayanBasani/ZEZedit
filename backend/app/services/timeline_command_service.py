"""Validated command processing service: Atomic, reversible timeline editing with persistent Undo/Redo."""

from __future__ import annotations

import datetime
import json
import logging
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError, ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.timeline import (
    AddCandidateClipRequest,
    AddCandidatesBatchRequest,
    AddTextOverlayRequest,
    AudioProps,
    ClipType,
    CommandType,
    ContentProps,
    InsertClipRequest,
    LinkClipsRequest,
    MoveClipRequest,
    ReorderClipsRequest,
    RippleDeleteClipRequest,
    RippleTrimClipRequest,
    SplitClipRequest,
    TimelineClip,
    TimelineClipSummary,
    TimelineCommandRecord,
    TimelineHistoryResponse,
    TimelineRecord,
    TimelineValidationResult,
    TrackType,
    TransformProps,
    TrimClipRequest,
    UnlinkClipRequest,
    UpdateClipPropsRequest,
    CreateTransitionRequest,
    UpdateTransitionRequest,
    TimelineTransition,
    TransitionType,
    TransitionAlignment,
    VideoProps,
    ApplyMotionPresetRequest,
    CreateKeyframeRequest,
    KeyframeEasing,
    MotionGraphicsPreset,
    MotionProps,
    SetSpeedCurveRequest,
    SpeedInterpolation,
    SpeedSegment,
    TransformKeyframe,
    UpdateKeyframeRequest,
)
from app.services.timeline_service import TimelineService

logger = logging.getLogger("zezedit.timeline.commands")


class TimelineCommandService:
    """Processes validated editing commands with reversible state transitions and persistent undo/redo."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.timeline_service = TimelineService(self.settings, self.db_path)

    # -------------------------------------------------------------------------
    # Core Editing Commands
    # -------------------------------------------------------------------------

    def insert_clip(
        self,
        timeline_id: str,
        request: InsertClipRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Insert a clip onto a track, checking bounds and recording reversible history."""
        if request.duration <= 0.0:
            raise ValidationError(f"Clip duration must be positive, got {request.duration}s.")
        if request.timeline_start < 0.0:
            raise ValidationError(f"Timeline start must be non-negative, got {request.timeline_start}s.")
        if request.source_in < 0.0:
            raise ValidationError(f"Source in-point must be non-negative, got {request.source_in}s.")

        timeline_end = round(request.timeline_start + request.duration, 4)
        if request.source_out is not None and request.source_out > request.source_in:
            source_out = round(float(request.source_out), 4)
        else:
            source_out = round(request.source_in + request.duration * request.speed, 4)
        clip_id = f"cl_{uuid.uuid4().hex[:12]}"
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tl = self._get_timeline_row(conn, timeline_id)
            tr = conn.execute(
                "SELECT * FROM timeline_tracks WHERE id = ? AND timeline_id = ?",
                (request.track_id, timeline_id),
            ).fetchone()
            if not tr:
                raise NotFoundError(f"Track '{request.track_id}' not found in timeline '{timeline_id}'.")
            if bool(tr["is_locked"]):
                raise ValidationError(f"Cannot insert clip into locked track '{tr['name']}'.")

            # Validate source media if present
            if request.source_media_id:
                media = conn.execute(
                    "SELECT duration_seconds FROM media_assets WHERE id = ?",
                    (request.source_media_id,),
                ).fetchone()
                if not media:
                    raise NotFoundError(f"Source media '{request.source_media_id}' not found.")
                media_dur = float(media["duration_seconds"] or 0.0)
                if media_dur > 0 and source_out > media_dur + 0.1:
                    logger.warning(
                        "Clip source_out (%.2fs) exceeds source duration (%.2fs); clamping",
                        source_out, media_dur
                    )

            t_props = request.transform_props.model_dump() if request.transform_props else {}
            c_props = request.content_props.model_dump() if request.content_props else {}
            a_props = request.audio_props.model_dump() if request.audio_props else {}
            v_props = request.video_props.model_dump() if request.video_props else {}
            m_props = request.motion_props.model_dump() if request.motion_props else {}

            conn.execute(
                """
                INSERT INTO timeline_clips (
                    id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                    timeline_start, timeline_end, source_in, source_out, speed,
                    volume, opacity, transform_props, content_props, audio_props, video_props, motion_props,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1.0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id,
                    timeline_id,
                    request.track_id,
                    request.source_media_id,
                    request.candidate_id,
                    request.clip_type.value,
                    request.name,
                    request.timeline_start,
                    timeline_end,
                    request.source_in,
                    source_out,
                    request.speed,
                    request.volume,
                    json.dumps(t_props),
                    json.dumps(c_props),
                    json.dumps(a_props),
                    json.dumps(v_props),
                    json.dumps(m_props),
                    now,
                    now,
                ),
            )

            # Record history
            payload = {
                "clip_id": clip_id,
                "track_id": request.track_id,
                "source_media_id": request.source_media_id,
                "candidate_id": request.candidate_id,
                "clip_type": request.clip_type.value,
                "name": request.name,
                "timeline_start": request.timeline_start,
                "timeline_end": timeline_end,
                "source_in": request.source_in,
                "source_out": source_out,
                "speed": request.speed,
                "volume": request.volume,
                "transform_props": t_props,
                "content_props": c_props,
                "audio_props": a_props,
            }
            inverse_payload = {"clip_id": clip_id}

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.INSERT_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Insert clip '{request.name}' at {request.timeline_start:.2f}s",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def add_candidate_clip(
        self,
        timeline_id: str,
        request: AddCandidateClipRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Add a discovered highlight candidate to a timeline track, preserving crop/edit state."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cand = conn.execute(
                "SELECT * FROM shorts_candidates WHERE id = ?",
                (request.candidate_id,),
            ).fetchone()
            if not cand:
                raise NotFoundError(f"Candidate '{request.candidate_id}' not found.")

            # Check if custom edits exist in candidate_clip_edits
            edit = conn.execute(
                "SELECT * FROM candidate_clip_edits WHERE candidate_id = ?",
                (request.candidate_id,),
            ).fetchone()

            if edit:
                start_time = float(edit["edited_start_time"])
                end_time = float(edit["edited_end_time"])
                reframing_plan_id = edit["reframing_plan_id"]
            else:
                start_time = float(cand["start_time"])
                end_time = float(cand["end_time"])
                reframing_plan_id = None

            duration = round(end_time - start_time, 4)
            if duration <= 0:
                raise ValidationError(f"Candidate clip duration must be positive ({duration}s).")

            # Determine track
            track_id = request.track_id
            if not track_id:
                # Find default video track
                tr = conn.execute(
                    "SELECT id FROM timeline_tracks WHERE timeline_id = ? AND track_type = 'video' ORDER BY track_order ASC LIMIT 1",
                    (timeline_id,),
                ).fetchone()
                if not tr:
                    raise NotFoundError(f"No video track found on timeline '{timeline_id}'.")
                track_id = tr["id"]

            # Determine timeline_start
            if request.timeline_start is not None:
                tl_start = round(request.timeline_start, 4)
            else:
                # Append to end of current clips on this track
                max_row = conn.execute(
                    "SELECT COALESCE(MAX(timeline_end), 0.0) as next_start FROM timeline_clips WHERE track_id = ?",
                    (track_id,),
                ).fetchone()
                tl_start = round(float(max_row["next_start"]), 4)

            title = cand["suggested_title"] or cand["title"] or f"Highlight ({cand['id'][:8]})"
            media_id = cand["media_asset_id"]

        clip_req = InsertClipRequest(
            track_id=track_id,
            source_media_id=media_id,
            candidate_id=request.candidate_id,
            clip_type=ClipType.VIDEO,
            name=title,
            timeline_start=tl_start,
            duration=duration,
            source_in=round(start_time, 4),
            transform_props=TransformProps(crop_reference=reframing_plan_id),
        )
        return self.insert_clip(timeline_id, clip_req, executed_by=executed_by)

    def add_candidates_batch(
        self,
        timeline_id: str,
        request: AddCandidatesBatchRequest,
        executed_by: str = "user",
    ) -> List[TimelineClip]:
        """Batch append multiple highlight candidates to the timeline sequence."""
        created_clips: List[TimelineClip] = []
        for cand_id in request.candidate_ids:
            clip = self.add_candidate_clip(
                timeline_id=timeline_id,
                request=AddCandidateClipRequest(
                    candidate_id=cand_id,
                    track_id=request.track_id,
                ),
                executed_by=executed_by,
            )
            created_clips.append(clip)
        return created_clips

    def reorder_clips(
        self,
        timeline_id: str,
        request: ReorderClipsRequest,
        executed_by: str = "user",
    ) -> List[TimelineClip]:
        """Reorder clips deterministically on a track, packing sequentially when ripple is True."""
        clip_ids = request.clip_ids or request.ordered_clip_ids or []
        if not clip_ids:
            return []

        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            target_track_id = request.track_id
            if not target_track_id:
                # Infer track from the first clip
                c_row = conn.execute("SELECT track_id FROM timeline_clips WHERE id = ?", (clip_ids[0],)).fetchone()
                if c_row:
                    target_track_id = c_row["track_id"]
                else:
                    tr_first = conn.execute(
                        "SELECT id FROM timeline_tracks WHERE timeline_id = ? AND track_type = 'video' ORDER BY track_order ASC LIMIT 1",
                        (timeline_id,),
                    ).fetchone()
                    if tr_first:
                        target_track_id = tr_first["id"]
                    else:
                        raise NotFoundError(f"Track not found for reordering clips on timeline '{timeline_id}'.")

            tr = conn.execute(
                "SELECT * FROM timeline_tracks WHERE id = ? AND timeline_id = ?",
                (target_track_id, timeline_id),
            ).fetchone()
            if not tr:
                raise NotFoundError(f"Track '{target_track_id}' not found in timeline '{timeline_id}'.")
            if bool(tr["is_locked"]):
                raise ValidationError(f"Cannot reorder clips on locked track '{tr['name']}'.")

            # Fetch all clips on track
            rows = conn.execute(
                "SELECT * FROM timeline_clips WHERE track_id = ?",
                (target_track_id,),
            ).fetchall()
            existing_clips = {r["id"]: dict(r) for r in rows}

            # Validate all requested IDs exist on this track
            for c_id in clip_ids:
                if c_id not in existing_clips:
                    raise NotFoundError(f"Clip '{c_id}' not found on track '{target_track_id}'.")

            # Preserve any clips on the track that weren't in clip_ids at the end
            remaining_ids = [c_id for c_id in existing_clips if c_id not in clip_ids]
            full_ordered_ids = list(clip_ids) + remaining_ids

            # Stash before-state for undo
            before_state = [
                {
                    "clip_id": c_id,
                    "timeline_start": float(existing_clips[c_id]["timeline_start"]),
                    "timeline_end": float(existing_clips[c_id]["timeline_end"]),
                }
                for c_id in full_ordered_ids
            ]

            after_state = []
            curr_start = 0.0
            for c_id in full_ordered_ids:
                c_dur = round(float(existing_clips[c_id]["timeline_end"]) - float(existing_clips[c_id]["timeline_start"]), 4)
                new_start = round(curr_start, 4)
                new_end = round(curr_start + c_dur, 4)
                conn.execute(
                    "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                    (new_start, new_end, now, c_id),
                )
                after_state.append({
                    "clip_id": c_id,
                    "timeline_start": new_start,
                    "timeline_end": new_end,
                })
                if request.ripple:
                    curr_start = new_end
                else:
                    curr_start = round(float(existing_clips[c_id]["timeline_start"]), 4)

            # Record history
            payload = {
                "track_id": target_track_id,
                "reordered_clips": after_state,
            }
            inverse_payload = {
                "track_id": target_track_id,
                "reordered_clips": before_state,
            }

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type="ReorderClips",
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Reorder {len(clip_ids)} clips on track '{tr['name']}'",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            # Return refreshed clips in order
            updated_rows = conn.execute(
                "SELECT * FROM timeline_clips WHERE track_id = ? ORDER BY timeline_start ASC",
                (target_track_id,),
            ).fetchall()
            return [self.timeline_service._row_to_clip(r) for r in updated_rows]

    def validate_sequence(self, timeline_id: str) -> TimelineValidationResult:
        """Validate entire timeline sequence before export."""
        errors: List[str] = []
        warnings: List[str] = []
        clips_summary: List[TimelineClipSummary] = []

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tl_row = conn.execute("SELECT * FROM timelines WHERE id = ?", (timeline_id,)).fetchone()
            if not tl_row:
                raise NotFoundError(f"Timeline '{timeline_id}' not found.")

            clip_rows = conn.execute(
                """
                SELECT c.*, m.original_filename, m.duration_seconds as media_duration,
                       m.storage_path as media_storage_path, m.availability_status as media_availability
                FROM timeline_clips c
                LEFT JOIN media_assets m ON c.source_media_id = m.id
                WHERE c.timeline_id = ?
                ORDER BY c.timeline_start ASC
                """,
                (timeline_id,),
            ).fetchall()

            if not clip_rows:
                errors.append("Timeline contains no clips. Add at least one clip before rendering.")

            total_dur = round(float(tl_row["duration"]), 4)
            if total_dur <= 0.0 and clip_rows:
                errors.append(f"Timeline total duration ({total_dur}s) is invalid.")

            prev_end = 0.0
            for r in clip_rows:
                c_err: Optional[str] = None
                sin = round(float(r["source_in"]), 4)
                sout = round(float(r["source_out"]), 4)
                t_start = round(float(r["timeline_start"]), 4)
                t_end = round(float(r["timeline_end"]), 4)
                dur = round(t_end - t_start, 4)

                # Time validity checks
                if dur <= 0:
                    c_err = f"Clip '{r['name']}' has zero or negative duration ({dur}s)."
                    errors.append(c_err)
                elif sin >= sout:
                    c_err = f"Clip '{r['name']}' has invalid source bounds (in: {sin}s >= out: {sout}s)."
                    errors.append(c_err)
                elif t_start < 0:
                    c_err = f"Clip '{r['name']}' has negative timeline start ({t_start}s)."
                    errors.append(c_err)

                # Source media presence and accessibility checks
                if r["source_media_id"]:
                    if not r["original_filename"]:
                        c_err = f"Clip '{r['name']}' references non-existent media ID '{r['source_media_id']}'."
                        errors.append(c_err)
                    elif r["media_availability"] == "missing":
                        c_err = f"Source video '{r['original_filename']}' is missing or inaccessible on disk."
                        errors.append(c_err)
                    else:
                        raw_p = r["media_storage_path"]
                        if not raw_p:
                            p = None
                        else:
                            p_obj = Path(raw_p)
                            p = p_obj if p_obj.is_absolute() else (self.layout.media / raw_p)

                        if not p or not p.exists():
                            c_err = f"Source file does not exist on disk: {raw_p}"
                            errors.append(c_err)
                        else:
                            # Bound check against media duration
                            m_dur = float(r["media_duration"] or 0.0)
                            if m_dur > 0 and sout > m_dur + 0.5:
                                c_err = f"Clip '{r['name']}' source out ({sout}s) exceeds media duration ({m_dur:.2f}s)."
                                errors.append(c_err)

                # Gap warning
                if t_start > prev_end + 0.1 and prev_end > 0.0:
                    warnings.append(f"Gap detected between {prev_end:.2f}s and {t_start:.2f}s before clip '{r['name']}'.")
                prev_end = max(prev_end, t_end)

                clips_summary.append(
                    TimelineClipSummary(
                        clip_id=r["id"],
                        name=r["name"],
                        track_id=r["track_id"],
                        candidate_id=r["candidate_id"] if "candidate_id" in r.keys() else None,
                        source_media_id=r["source_media_id"],
                        source_media_name=r["original_filename"],
                        timeline_start=t_start,
                        timeline_end=t_end,
                        duration=dur,
                        source_in=sin,
                        source_out=sout,
                        is_valid=(c_err is None),
                        validation_error=c_err,
                    )
                )

        return TimelineValidationResult(
            timeline_id=timeline_id,
            is_valid=(len(errors) == 0),
            errors=errors,
            warnings=warnings,
            clip_count=len(clips_summary),
            total_duration=total_dur,
            clips=clips_summary,
        )

    def move_clip(
        self,
        timeline_id: str,
        request: MoveClipRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Move a clip to a new start time or track, synchronizing linked clips."""
        if request.new_timeline_start < 0.0:
            raise ValidationError("New timeline start must be non-negative.")

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{request.clip_id}' not found in timeline '{timeline_id}'.")

            old_start = float(clip["timeline_start"])
            old_end = float(clip["timeline_end"])
            old_track_id = clip["track_id"]
            duration = round(old_end - old_start, 4)

            target_track_id = request.new_track_id or old_track_id
            target_track = conn.execute(
                "SELECT * FROM timeline_tracks WHERE id = ? AND timeline_id = ?",
                (target_track_id, timeline_id),
            ).fetchone()
            if not target_track:
                raise NotFoundError(f"Target track '{target_track_id}' not found.")
            if bool(target_track["is_locked"]):
                raise ValidationError("Cannot move clip to a locked track.")

            new_start = round(request.new_timeline_start, 4)
            new_end = round(new_start + duration, 4)
            delta = round(new_start - old_start, 4)
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, track_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_start, new_end, target_track_id, now, request.clip_id),
            )

            payload: Dict[str, Any] = {
                "clip_id": request.clip_id,
                "new_timeline_start": new_start,
                "new_track_id": target_track_id,
            }
            inverse_payload: Dict[str, Any] = {
                "clip_id": request.clip_id,
                "new_timeline_start": old_start,
                "new_track_id": old_track_id,
            }

            # If linked clip exists, shift it synchronously
            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            if linked_clip_id:
                linked_clip = conn.execute(
                    "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                    (linked_clip_id, timeline_id),
                ).fetchone()
                if linked_clip:
                    linked_tr = conn.execute(
                        "SELECT * FROM timeline_tracks WHERE id = ?",
                        (linked_clip["track_id"],),
                    ).fetchone()
                    if linked_tr and bool(linked_tr["is_locked"]):
                        raise ValidationError("Cannot move clip: its linked partner is on a locked track.")

                    l_old_start = float(linked_clip["timeline_start"])
                    l_dur = round(float(linked_clip["timeline_end"]) - l_old_start, 4)
                    l_new_start = round(max(0.0, l_old_start + delta), 4)
                    l_new_end = round(l_new_start + l_dur, 4)

                    conn.execute(
                        """
                        UPDATE timeline_clips
                        SET timeline_start = ?, timeline_end = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (l_new_start, l_new_end, now, linked_clip_id),
                    )
                    payload["linked_clip_id"] = linked_clip_id
                    payload["linked_new_start"] = l_new_start
                    inverse_payload["linked_clip_id"] = linked_clip_id
                    inverse_payload["linked_new_start"] = l_old_start

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.MOVE_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Move clip '{clip['name']}' from {old_start:.2f}s to {new_start:.2f}s",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (request.clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def trim_clip(
        self,
        timeline_id: str,
        request: TrimClipRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Trim left or right boundary of a clip, synchronizing linked clips."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{request.clip_id}' not found.")

            tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (clip["track_id"],)).fetchone()
            if tr and bool(tr["is_locked"]):
                raise ValidationError("Cannot trim clip on a locked track.")

            old_start = float(clip["timeline_start"])
            old_end = float(clip["timeline_end"])
            old_sin = float(clip["source_in"])
            old_sout = float(clip["source_out"])
            speed = float(clip["speed"])

            new_start = round(request.new_timeline_start if request.new_timeline_start is not None else old_start, 4)
            new_end = round(request.new_timeline_end if request.new_timeline_end is not None else old_end, 4)

            if new_start < 0.0:
                raise ValidationError("Timeline start cannot be negative.")
            if new_end <= new_start:
                raise ValidationError(f"Invalid trim: end time ({new_end:.2f}s) must be greater than start ({new_start:.2f}s).")

            # Calculate source in/out shifts based on delta
            delta_start = round(new_start - old_start, 4)
            delta_end = round(new_end - old_end, 4)

            new_sin = round(request.new_source_in if request.new_source_in is not None else old_sin + (delta_start * speed), 4)
            new_sout = round(request.new_source_out if request.new_source_out is not None else old_sout + (delta_end * speed), 4)

            if new_sin < 0.0:
                new_sin = 0.0
            if new_sout <= new_sin:
                new_sout = round(new_sin + (new_end - new_start) * speed, 4)

            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_start, new_end, new_sin, new_sout, now, request.clip_id),
            )

            payload: Dict[str, Any] = {
                "clip_id": request.clip_id,
                "timeline_start": new_start,
                "timeline_end": new_end,
                "source_in": new_sin,
                "source_out": new_sout,
            }
            inverse_payload: Dict[str, Any] = {
                "clip_id": request.clip_id,
                "timeline_start": old_start,
                "timeline_end": old_end,
                "source_in": old_sin,
                "source_out": old_sout,
            }

            # If linked clip exists, trim it synchronously
            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            if linked_clip_id:
                linked_clip = conn.execute(
                    "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                    (linked_clip_id, timeline_id),
                ).fetchone()
                if linked_clip:
                    linked_tr = conn.execute(
                        "SELECT * FROM timeline_tracks WHERE id = ?",
                        (linked_clip["track_id"],),
                    ).fetchone()
                    if linked_tr and bool(linked_tr["is_locked"]):
                        raise ValidationError("Cannot trim clip: its linked partner is on a locked track.")

                    l_old_start = float(linked_clip["timeline_start"])
                    l_old_end = float(linked_clip["timeline_end"])
                    l_old_sin = float(linked_clip["source_in"])
                    l_old_sout = float(linked_clip["source_out"])
                    l_speed = float(linked_clip["speed"])

                    l_new_start = round(max(0.0, l_old_start + delta_start), 4)
                    l_new_end = round(max(l_new_start + 0.05, l_old_end + delta_end), 4)
                    l_new_sin = round(max(0.0, l_old_sin + (delta_start * l_speed)), 4)
                    l_new_sout = round(max(l_new_sin + 0.05, l_old_sout + (delta_end * l_speed)), 4)

                    conn.execute(
                        """
                        UPDATE timeline_clips
                        SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (l_new_start, l_new_end, l_new_sin, l_new_sout, now, linked_clip_id),
                    )
                    payload["linked_clip_id"] = linked_clip_id
                    payload["linked_timeline_start"] = l_new_start
                    payload["linked_timeline_end"] = l_new_end
                    payload["linked_source_in"] = l_new_sin
                    payload["linked_source_out"] = l_new_sout

                    inverse_payload["linked_clip_id"] = linked_clip_id
                    inverse_payload["linked_timeline_start"] = l_old_start
                    inverse_payload["linked_timeline_end"] = l_old_end
                    inverse_payload["linked_source_in"] = l_old_sin
                    inverse_payload["linked_source_out"] = l_old_sout

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.TRIM_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Trim clip '{clip['name']}' to [{new_start:.2f}s - {new_end:.2f}s]",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (request.clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def split_clip(
        self,
        timeline_id: str,
        request: SplitClipRequest,
        executed_by: str = "user",
    ) -> Tuple[TimelineClip, TimelineClip]:
        """Split a clip at an exact timeline timestamp into two adjacent clips, splitting linked clips synchronously."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{request.clip_id}' not found.")

            tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (clip["track_id"],)).fetchone()
            if tr and bool(tr["is_locked"]):
                raise ValidationError("Cannot split clip on a locked track.")

            c_start = float(clip["timeline_start"])
            c_end = float(clip["timeline_end"])
            split_t = round(request.split_time, 4)

            if split_t <= c_start + 0.05 or split_t >= c_end - 0.05:
                raise ValidationError(
                    f"Split time {split_t:.2f}s must be strictly inside clip bounds [{c_start:.2f}s - {c_end:.2f}s]."
                )

            speed = float(clip["speed"])
            orig_sin = float(clip["source_in"])
            orig_sout = float(clip["source_out"])

            left_end = split_t
            right_start = split_t
            left_sout = round(orig_sin + (split_t - c_start) * speed, 4)
            right_sin = left_sout
            right_sout = orig_sout

            new_clip_id = f"cl_{uuid.uuid4().hex[:12]}"
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            # Check if linked clip exists and also spans split_t
            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            linked_right_clip_id = None
            orig_linked_sout = None
            orig_linked_end = None

            if linked_clip_id:
                linked_clip = conn.execute(
                    "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                    (linked_clip_id, timeline_id),
                ).fetchone()
                if linked_clip:
                    l_tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (linked_clip["track_id"],)).fetchone()
                    if l_tr and bool(l_tr["is_locked"]):
                        raise ValidationError("Cannot split clip: linked partner is on a locked track.")

                    l_start = float(linked_clip["timeline_start"])
                    l_end = float(linked_clip["timeline_end"])
                    if l_start + 0.05 < split_t < l_end - 0.05:
                        linked_right_clip_id = f"cl_{uuid.uuid4().hex[:12]}"
                        l_speed = float(linked_clip["speed"])
                        orig_l_sin = float(linked_clip["source_in"])
                        orig_linked_sout = float(linked_clip["source_out"])
                        orig_linked_end = l_end

                        left_l_sout = round(orig_l_sin + (split_t - l_start) * l_speed, 4)
                        right_l_sin = left_l_sout

            # Partition words and text if splitting a caption clip
            left_content_props = clip["content_props"]
            right_content_props = clip["content_props"]
            try:
                cp_dict = json.loads(clip["content_props"]) if isinstance(clip["content_props"], str) else clip["content_props"]
                if isinstance(cp_dict, dict) and "words" in cp_dict and cp_dict["words"]:
                    left_words = [w for w in cp_dict["words"] if float(w.get("start", 0)) < split_t]
                    right_words = [w for w in cp_dict["words"] if float(w.get("start", 0)) >= split_t]
                    if left_words and right_words:
                        left_cp = dict(cp_dict)
                        left_cp["words"] = left_words
                        left_cp["text"] = " ".join(w.get("word", "") for w in left_words).strip()
                        left_content_props = json.dumps(left_cp)

                        right_cp = dict(cp_dict)
                        right_cp["words"] = right_words
                        right_cp["text"] = " ".join(w.get("word", "") for w in right_words).strip()
                        right_content_props = json.dumps(right_cp)
            except Exception:
                pass

            # Split motion_props (keyframes & speed segments)
            left_motion_props = clip["motion_props"] if "motion_props" in clip.keys() else "{}"
            right_motion_props = "{}"
            try:
                mp_dict = json.loads(clip["motion_props"]) if ("motion_props" in clip.keys() and isinstance(clip["motion_props"], str)) else (clip.get("motion_props") or {})
                if isinstance(mp_dict, dict):
                    t_split_local = split_t - c_start
                    kfs = mp_dict.get("keyframes", [])
                    left_kfs = [k for k in kfs if float(k.get("time_offset", 0)) <= t_split_local]
                    right_kfs = []
                    for k in kfs:
                        if float(k.get("time_offset", 0)) > t_split_local:
                            k_copy = dict(k)
                            k_copy["id"] = f"kf_{uuid.uuid4().hex[:8]}"
                            k_copy["time_offset"] = round(float(k.get("time_offset", 0)) - t_split_local, 4)
                            right_kfs.append(k_copy)

                    left_mp = dict(mp_dict)
                    left_mp["keyframes"] = left_kfs
                    left_motion_props = json.dumps(left_mp)

                    right_mp = dict(mp_dict)
                    right_mp["keyframes"] = right_kfs
                    right_motion_props = json.dumps(right_mp)
            except Exception:
                pass

            # 1. Update left primary clip
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_end = ?, source_out = ?, content_props = ?, motion_props = ?, updated_at = ?
                WHERE id = ?
                """,
                (left_end, left_sout, left_content_props, left_motion_props, now, request.clip_id),
            )

            # 2. Insert right primary clip (temporarily unlinked so FK succeeds)
            video_props_json = clip["video_props"] if "video_props" in clip.keys() else "{}"
            conn.execute(
                """
                INSERT INTO timeline_clips (
                    id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                    timeline_start, timeline_end, source_in, source_out, speed,
                    volume, opacity, transform_props, content_props, audio_props, video_props, motion_props,
                    linked_clip_id, audio_stream_index, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_clip_id,
                    timeline_id,
                    clip["track_id"],
                    clip["source_media_id"],
                    clip["candidate_id"] if "candidate_id" in clip.keys() else None,
                    clip["clip_type"],
                    f"{clip['name']} (Part 2)",
                    right_start,
                    c_end,
                    right_sin,
                    right_sout,
                    speed,
                    float(clip["volume"]),
                    float(clip["opacity"]),
                    clip["transform_props"],
                    right_content_props,
                    clip["audio_props"],
                    video_props_json,
                    right_motion_props,
                    None,
                    int(clip["audio_stream_index"]) if "audio_stream_index" in clip.keys() else 0,
                    now,
                    now,
                ),
            )

            # 3. If linked clip exists, update left and insert right
            if linked_right_clip_id and linked_clip_id:
                conn.execute(
                    """
                    UPDATE timeline_clips
                    SET timeline_end = ?, source_out = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (split_t, left_l_sout, now, linked_clip_id),
                )
                conn.execute(
                    """
                    INSERT INTO timeline_clips (
                        id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                        timeline_start, timeline_end, source_in, source_out, speed,
                        volume, opacity, transform_props, content_props, audio_props,
                        linked_clip_id, audio_stream_index, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        linked_right_clip_id,
                        timeline_id,
                        linked_clip["track_id"],
                        linked_clip["source_media_id"],
                        linked_clip["candidate_id"] if "candidate_id" in linked_clip.keys() else None,
                        linked_clip["clip_type"],
                        f"{linked_clip['name']} (Part 2)",
                        split_t,
                        l_end,
                        right_l_sin,
                        orig_linked_sout,
                        l_speed,
                        float(linked_clip["volume"]),
                        float(linked_clip["opacity"]),
                        linked_clip["transform_props"],
                        linked_clip["content_props"],
                        linked_clip["audio_props"],
                        new_clip_id,
                        int(linked_clip["audio_stream_index"]) if "audio_stream_index" in linked_clip.keys() else 0,
                        now,
                        now,
                    ),
                )
                conn.execute(
                    "UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?",
                    (linked_right_clip_id, now, new_clip_id),
                )

            payload: Dict[str, Any] = {
                "left_clip_id": request.clip_id,
                "right_clip_id": new_clip_id,
                "split_time": split_t,
            }
            inverse_payload: Dict[str, Any] = {
                "left_clip_id": request.clip_id,
                "right_clip_id": new_clip_id,
                "orig_end": c_end,
                "orig_sout": orig_sout,
                "orig_content_props": clip["content_props"],
                "orig_motion_props": clip["motion_props"] if "motion_props" in clip.keys() else "{}",
            }
            if linked_right_clip_id:
                payload["linked_left_clip_id"] = linked_clip_id
                payload["linked_right_clip_id"] = linked_right_clip_id
                inverse_payload["linked_left_clip_id"] = linked_clip_id
                inverse_payload["linked_right_clip_id"] = linked_right_clip_id
                inverse_payload["orig_linked_end"] = orig_linked_end
                inverse_payload["orig_linked_sout"] = orig_linked_sout

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.SPLIT_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Split clip '{clip['name']}' at {split_t:.2f}s",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            left_row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (request.clip_id,)).fetchone()
            right_row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (new_clip_id,)).fetchone()
            return (
                self.timeline_service._row_to_clip(left_row),
                self.timeline_service._row_to_clip(right_row),
            )

    def delete_clip(
        self,
        timeline_id: str,
        clip_id: str,
        executed_by: str = "user",
    ) -> None:
        """Delete a clip from a timeline with reversible undo recovery."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found in timeline '{timeline_id}'.")

            tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (clip["track_id"],)).fetchone()
            if tr and bool(tr["is_locked"]):
                raise ValidationError("Cannot delete clip on a locked track.")

            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            if linked_clip_id:
                conn.execute("UPDATE timeline_clips SET linked_clip_id = NULL, updated_at = ? WHERE id = ?", (now, linked_clip_id))

            # Capture any attached transitions before deletion so they can be restored on undo
            trans_rows = conn.execute(
                "SELECT * FROM timeline_transitions WHERE from_clip_id = ? OR to_clip_id = ?",
                (clip_id, clip_id),
            ).fetchall()
            attached_transitions = [
                {
                    "id": tr["id"],
                    "timeline_id": tr["timeline_id"],
                    "track_id": tr["track_id"],
                    "from_clip_id": tr["from_clip_id"],
                    "to_clip_id": tr["to_clip_id"],
                    "transition_type": tr["transition_type"],
                    "duration_seconds": float(tr["duration_seconds"]),
                    "alignment": tr["alignment"],
                    "created_at": tr["created_at"],
                }
                for tr in trans_rows
            ]

            inverse_payload = self._clip_row_to_dict(clip)
            inverse_payload["attached_transitions"] = attached_transitions
            payload = {"clip_id": clip_id}

            conn.execute("DELETE FROM timeline_clips WHERE id = ?", (clip_id,))

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.DELETE_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Delete clip '{clip['name']}'",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

    def link_clips(
        self,
        timeline_id: str,
        request: LinkClipsRequest,
        executed_by: str = "user",
    ) -> Tuple[TimelineClip, TimelineClip]:
        """Pair two clips (typically video and audio) to move, trim, and split synchronously."""
        if request.clip_a_id == request.clip_b_id:
            raise ValidationError("Cannot link a clip to itself.")

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            c1 = conn.execute("SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?", (request.clip_a_id, timeline_id)).fetchone()
            c2 = conn.execute("SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?", (request.clip_b_id, timeline_id)).fetchone()
            if not c1:
                raise NotFoundError(f"Clip '{request.clip_a_id}' not found in timeline '{timeline_id}'.")
            if not c2:
                raise NotFoundError(f"Clip '{request.clip_b_id}' not found in timeline '{timeline_id}'.")

            tr1 = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (c1["track_id"],)).fetchone()
            tr2 = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (c2["track_id"],)).fetchone()
            if (tr1 and bool(tr1["is_locked"])) or (tr2 and bool(tr2["is_locked"])):
                raise ValidationError("Cannot link clips residing on locked tracks.")

            old_link_a = c1["linked_clip_id"] if "linked_clip_id" in c1.keys() else None
            old_link_b = c2["linked_clip_id"] if "linked_clip_id" in c2.keys() else None

            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            if old_link_a and old_link_a != c2["id"]:
                conn.execute("UPDATE timeline_clips SET linked_clip_id = NULL, updated_at = ? WHERE id = ?", (now, old_link_a))
            if old_link_b and old_link_b != c1["id"]:
                conn.execute("UPDATE timeline_clips SET linked_clip_id = NULL, updated_at = ? WHERE id = ?", (now, old_link_b))

            conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (c2["id"], now, c1["id"]))
            conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (c1["id"], now, c2["id"]))

            payload = {"clip_a_id": c1["id"], "clip_b_id": c2["id"]}
            inverse_payload = {
                "clip_a_id": c1["id"],
                "clip_a_prev_link": old_link_a,
                "clip_b_id": c2["id"],
                "clip_b_prev_link": old_link_b,
            }

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.LINK_CLIPS.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Link clip '{c1['name']}' with '{c2['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            c1_upd = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (c1["id"],)).fetchone()
            c2_upd = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (c2["id"],)).fetchone()
            return (self.timeline_service._row_to_clip(c1_upd), self.timeline_service._row_to_clip(c2_upd))

    def unlink_clip(
        self,
        timeline_id: str,
        request: UnlinkClipRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Sever the link between a clip and its partner."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            c = conn.execute("SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?", (request.clip_id, timeline_id)).fetchone()
            if not c:
                raise NotFoundError(f"Clip '{request.clip_id}' not found in timeline '{timeline_id}'.")

            linked_id = c["linked_clip_id"] if "linked_clip_id" in c.keys() else None
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute("UPDATE timeline_clips SET linked_clip_id = NULL, updated_at = ? WHERE id = ?", (now, c["id"]))
            if linked_id:
                conn.execute("UPDATE timeline_clips SET linked_clip_id = NULL, updated_at = ? WHERE id = ?", (now, linked_id))

            payload = {"clip_id": c["id"], "linked_clip_id": linked_id}
            inverse_payload = {"clip_id": c["id"], "linked_clip_id": linked_id}

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.UNLINK_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Unlink clip '{c['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            c_upd = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (c["id"],)).fetchone()
            return self.timeline_service._row_to_clip(c_upd)

    def ripple_delete_clip(
        self,
        timeline_id: str,
        request: RippleDeleteClipRequest,
        executed_by: str = "user",
    ) -> List[TimelineClip]:
        """Delete a clip, automatically deleting its linked partner and rippling subsequent clips left."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{request.clip_id}' not found in timeline '{timeline_id}'.")

            tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (clip["track_id"],)).fetchone()
            if tr and bool(tr["is_locked"]):
                raise ValidationError("Cannot ripple delete clip on a locked track.")

            clips_to_delete = [clip]
            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            if linked_clip_id:
                linked_clip = conn.execute(
                    "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                    (linked_clip_id, timeline_id),
                ).fetchone()
                if linked_clip:
                    l_tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (linked_clip["track_id"],)).fetchone()
                    if l_tr and bool(l_tr["is_locked"]):
                        raise ValidationError("Cannot ripple delete: linked partner is on a locked track.")
                    clips_to_delete.append(linked_clip)

            del_start = float(clip["timeline_start"])
            del_end = float(clip["timeline_end"])
            del_dur = round(del_end - del_start, 4)

            # Determine tracks eligible for ripple shifting
            if request.shift_all_unlocked:
                unlocked_tracks = conn.execute(
                    "SELECT id FROM timeline_tracks WHERE timeline_id = ? AND is_locked = 0",
                    (timeline_id,),
                ).fetchall()
                shift_track_ids = {r["id"] for r in unlocked_tracks}
            else:
                shift_track_ids = {c["track_id"] for c in clips_to_delete}

            deleted_ids = {c["id"] for c in clips_to_delete}
            deleted_clips_data = [self._clip_row_to_dict(c) for c in clips_to_delete]

            shifted_clips_before = []
            shifted_clips_after = []
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            placeholders = ",".join("?" for _ in shift_track_ids)
            query = f"""
                SELECT * FROM timeline_clips
                WHERE timeline_id = ? AND track_id IN ({placeholders})
                ORDER BY timeline_start ASC
            """
            candidates = conn.execute(query, [timeline_id] + list(shift_track_ids)).fetchall()
            for cand in candidates:
                if cand["id"] in deleted_ids:
                    continue
                c_start = float(cand["timeline_start"])
                c_end = float(cand["timeline_end"])
                if c_start >= del_end - 0.001:
                    new_start = round(max(0.0, c_start - del_dur), 4)
                    new_end = round(max(new_start + 0.05, c_end - del_dur), 4)
                    shifted_clips_before.append({
                        "clip_id": cand["id"],
                        "timeline_start": c_start,
                        "timeline_end": c_end,
                    })
                    shifted_clips_after.append({
                        "clip_id": cand["id"],
                        "timeline_start": new_start,
                        "timeline_end": new_end,
                    })
                    conn.execute(
                        "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                        (new_start, new_end, now, cand["id"]),
                    )

            # Delete the target clip(s)
            for c_id in deleted_ids:
                conn.execute("DELETE FROM timeline_clips WHERE id = ?", (c_id,))

            payload = {
                "deleted_clip_ids": list(deleted_ids),
                "shifted_clips": shifted_clips_after,
            }
            inverse_payload = {
                "deleted_clips_data": deleted_clips_data,
                "shifted_clips": shifted_clips_before,
            }

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.RIPPLE_DELETE_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Ripple delete clip '{clip['name']}' (closed {del_dur:.2f}s gap)",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            remaining = conn.execute(
                "SELECT * FROM timeline_clips WHERE timeline_id = ? ORDER BY timeline_start ASC",
                (timeline_id,),
            ).fetchall()
            return [self.timeline_service._row_to_clip(r) for r in remaining]

    def ripple_trim_clip(
        self,
        timeline_id: str,
        request: RippleTrimClipRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Trim a clip and ripple subsequent clips on unlocked tracks."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{request.clip_id}' not found.")

            tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (clip["track_id"],)).fetchone()
            if tr and bool(tr["is_locked"]):
                raise ValidationError("Cannot ripple trim clip on a locked track.")

            old_start = float(clip["timeline_start"])
            old_end = float(clip["timeline_end"])
            old_sin = float(clip["source_in"])
            old_sout = float(clip["source_out"])
            speed = float(clip["speed"])

            new_start = round(request.new_timeline_start if request.new_timeline_start is not None else old_start, 4)
            new_end = round(request.new_timeline_end if request.new_timeline_end is not None else old_end, 4)

            if new_start < 0.0:
                raise ValidationError("Timeline start cannot be negative.")
            if new_end <= new_start:
                raise ValidationError(f"Invalid trim: end time ({new_end:.2f}s) must be greater than start ({new_start:.2f}s).")

            delta_start = round(new_start - old_start, 4)
            delta_end = round(new_end - old_end, 4)

            new_sin = round(request.new_source_in if request.new_source_in is not None else old_sin + (delta_start * speed), 4)
            new_sout = round(request.new_source_out if request.new_source_out is not None else old_sout + (delta_end * speed), 4)

            if new_sin < 0.0:
                new_sin = 0.0
            if new_sout <= new_sin:
                new_sout = round(new_sin + (new_end - new_start) * speed, 4)

            net_dur_change = round((new_end - new_start) - (old_end - old_start), 4)
            shift_amount = net_dur_change

            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_start, new_end, new_sin, new_sout, now, request.clip_id),
            )

            if request.shift_all_unlocked:
                unlocked_tracks = conn.execute(
                    "SELECT id FROM timeline_tracks WHERE timeline_id = ? AND is_locked = 0",
                    (timeline_id,),
                ).fetchall()
                shift_track_ids = {r["id"] for r in unlocked_tracks}
            else:
                shift_track_ids = {clip["track_id"]}

            clips_to_ignore = {request.clip_id}
            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            linked_data_payload = {}
            linked_data_inverse = {}

            if linked_clip_id:
                linked_clip = conn.execute(
                    "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                    (linked_clip_id, timeline_id),
                ).fetchone()
                if linked_clip:
                    l_tr = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (linked_clip["track_id"],)).fetchone()
                    if l_tr and bool(l_tr["is_locked"]):
                        raise ValidationError("Cannot ripple trim: linked partner is on a locked track.")

                    clips_to_ignore.add(linked_clip_id)
                    shift_track_ids.add(linked_clip["track_id"])

                    l_old_start = float(linked_clip["timeline_start"])
                    l_old_end = float(linked_clip["timeline_end"])
                    l_old_sin = float(linked_clip["source_in"])
                    l_old_sout = float(linked_clip["source_out"])
                    l_speed = float(linked_clip["speed"])

                    l_new_start = round(max(0.0, l_old_start + delta_start), 4)
                    l_new_end = round(max(l_new_start + 0.05, l_old_end + delta_end), 4)
                    l_new_sin = round(max(0.0, l_old_sin + (delta_start * l_speed)), 4)
                    l_new_sout = round(max(l_new_sin + 0.05, l_old_sout + (delta_end * l_speed)), 4)

                    conn.execute(
                        """
                        UPDATE timeline_clips
                        SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (l_new_start, l_new_end, l_new_sin, l_new_sout, now, linked_clip_id),
                    )
                    linked_data_payload = {
                        "linked_clip_id": linked_clip_id,
                        "linked_timeline_start": l_new_start,
                        "linked_timeline_end": l_new_end,
                        "linked_source_in": l_new_sin,
                        "linked_source_out": l_new_sout,
                    }
                    linked_data_inverse = {
                        "linked_clip_id": linked_clip_id,
                        "linked_timeline_start": l_old_start,
                        "linked_timeline_end": l_old_end,
                        "linked_source_in": l_old_sin,
                        "linked_source_out": l_old_sout,
                    }

            shifted_clips_before = []
            shifted_clips_after = []

            if abs(shift_amount) > 0.001:
                placeholders = ",".join("?" for _ in shift_track_ids)
                query = f"""
                    SELECT * FROM timeline_clips
                    WHERE timeline_id = ? AND track_id IN ({placeholders})
                    ORDER BY timeline_start ASC
                """
                candidates = conn.execute(query, [timeline_id] + list(shift_track_ids)).fetchall()
                for cand in candidates:
                    if cand["id"] in clips_to_ignore:
                        continue
                    c_start = float(cand["timeline_start"])
                    c_end = float(cand["timeline_end"])
                    threshold = old_end if delta_end != 0 else old_start
                    if c_start >= threshold - 0.001:
                        c_new_start = round(max(0.0, c_start + shift_amount), 4)
                        c_new_end = round(max(c_new_start + 0.05, c_end + shift_amount), 4)
                        shifted_clips_before.append({
                            "clip_id": cand["id"],
                            "timeline_start": c_start,
                            "timeline_end": c_end,
                        })
                        shifted_clips_after.append({
                            "clip_id": cand["id"],
                            "timeline_start": c_new_start,
                            "timeline_end": c_new_end,
                        })
                        conn.execute(
                            "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                            (c_new_start, c_new_end, now, cand["id"]),
                        )

            payload = {
                "clip_id": request.clip_id,
                "timeline_start": new_start,
                "timeline_end": new_end,
                "source_in": new_sin,
                "source_out": new_sout,
                "shifted_clips": shifted_clips_after,
                **linked_data_payload,
            }
            inverse_payload = {
                "clip_id": request.clip_id,
                "timeline_start": old_start,
                "timeline_end": old_end,
                "source_in": old_sin,
                "source_out": old_sout,
                "shifted_clips": shifted_clips_before,
                **linked_data_inverse,
            }

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.RIPPLE_TRIM_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Ripple trim clip '{clip['name']}' by {shift_amount:+.2f}s",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (request.clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def duplicate_clip(
        self,
        timeline_id: str,
        clip_id: str,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Duplicate an existing clip and append it right after."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found.")

            duration = round(float(clip["timeline_end"]) - float(clip["timeline_start"]), 4)
            new_start = round(float(clip["timeline_end"]), 4)
            new_end = round(new_start + duration, 4)
            new_id = f"cl_{uuid.uuid4().hex[:12]}"
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute(
                """
                INSERT INTO timeline_clips (
                    id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                    timeline_start, timeline_end, source_in, source_out, speed,
                    volume, opacity, transform_props, content_props, audio_props, video_props, motion_props,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id,
                    timeline_id,
                    clip["track_id"],
                    clip["source_media_id"],
                    clip["candidate_id"] if "candidate_id" in clip.keys() else None,
                    clip["clip_type"],
                    f"{clip['name']} (Copy)",
                    new_start,
                    new_end,
                    float(clip["source_in"]),
                    float(clip["source_out"]),
                    float(clip["speed"]),
                    float(clip["volume"]),
                    float(clip["opacity"]),
                    clip["transform_props"],
                    clip["content_props"],
                    clip["audio_props"],
                    clip["video_props"] if "video_props" in clip.keys() else "{}",
                    clip["motion_props"] if "motion_props" in clip.keys() else "{}",
                    now,
                    now,
                ),
            )

            payload = {"clip_id": new_id}
            inverse_payload = {"clip_id": new_id}

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.DUPLICATE_CLIP.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Duplicate clip '{clip['name']}'",
                executed_by=executed_by,
            )

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (new_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def update_clip_props(
        self,
        timeline_id: str,
        request: UpdateClipPropsRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Update volume, speed, transform, or content properties with undo tracking."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{request.clip_id}' not found.")

            old_state = {
                "name": clip["name"],
                "speed": float(clip["speed"]),
                "volume": float(clip["volume"]),
                "opacity": float(clip["opacity"]),
                "transform_props": json.loads(clip["transform_props"] or "{}"),
                "content_props": json.loads(clip["content_props"] or "{}"),
                "audio_props": json.loads(clip["audio_props"] or "{}"),
                "video_props": json.loads(clip["video_props"] or "{}") if "video_props" in clip.keys() else {},
                "motion_props": json.loads(clip["motion_props"] or "{}") if "motion_props" in clip.keys() else {},
            }

            updates = []
            params = []
            if request.name is not None:
                updates.append("name = ?")
                params.append(request.name)
            if request.speed is not None:
                if request.speed <= 0.1 or request.speed > 10.0:
                    raise ValidationError("Speed must be between 0.1 and 10.0.")
                updates.append("speed = ?")
                params.append(request.speed)
            if request.volume is not None:
                updates.append("volume = ?")
                params.append(max(0.0, request.volume))
            if request.opacity is not None:
                updates.append("opacity = ?")
                params.append(max(0.0, min(1.0, request.opacity)))
            if request.transform_props is not None:
                updates.append("transform_props = ?")
                params.append(json.dumps(request.transform_props.model_dump()))
            if request.content_props is not None:
                updates.append("content_props = ?")
                params.append(json.dumps(request.content_props.model_dump()))
            if request.audio_props is not None:
                updates.append("audio_props = ?")
                params.append(json.dumps(request.audio_props.model_dump()))
            if request.video_props is not None:
                updates.append("video_props = ?")
                params.append(json.dumps(request.video_props.model_dump()))
            if request.motion_props is not None:
                updates.append("motion_props = ?")
                params.append(json.dumps(request.motion_props.model_dump()))

            if updates:
                now = datetime.datetime.now(datetime.timezone.utc).isoformat()
                updates.append("updated_at = ?")
                params.append(now)
                params.append(request.clip_id)
                conn.execute(f"UPDATE timeline_clips SET {', '.join(updates)} WHERE id = ?", params)

                new_row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (request.clip_id,)).fetchone()
                new_state = {
                    "name": new_row["name"],
                    "speed": float(new_row["speed"]),
                    "volume": float(new_row["volume"]),
                    "opacity": float(new_row["opacity"]),
                    "transform_props": json.loads(new_row["transform_props"] or "{}"),
                    "content_props": json.loads(new_row["content_props"] or "{}"),
                    "audio_props": json.loads(new_row["audio_props"] or "{}"),
                    "video_props": json.loads(new_row["video_props"] or "{}") if "video_props" in new_row.keys() else {},
                    "motion_props": json.loads(new_row["motion_props"] or "{}") if "motion_props" in new_row.keys() else {},
                }

                self._record_command(
                    conn=conn,
                    timeline_id=timeline_id,
                    command_type=CommandType.UPDATE_CLIP_PROPS.value,
                    payload={"clip_id": request.clip_id, "state": new_state},
                    inverse_payload={"clip_id": request.clip_id, "state": old_state},
                    description=f"Update properties for clip '{clip['name']}'",
                    executed_by=executed_by,
                )
                conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (request.clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def add_text_overlay(
        self,
        timeline_id: str,
        request: AddTextOverlayRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Add a text overlay clip, locating or creating an overlay track automatically."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            target_track_id = request.track_id
            if not target_track_id:
                # Find first overlay track
                track_row = conn.execute(
                    "SELECT id FROM timeline_tracks WHERE timeline_id = ? AND track_type = ? ORDER BY track_order ASC LIMIT 1",
                    (timeline_id, TrackType.OVERLAY.value),
                ).fetchone()
                if track_row:
                    target_track_id = track_row["id"]
                else:
                    # Create overlay track
                    tr_id = f"tr_{uuid.uuid4().hex[:12]}"
                    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
                    conn.execute(
                        """
                        INSERT INTO timeline_tracks (
                            id, timeline_id, name, track_type, track_subtype,
                            track_order, is_visible, is_muted, is_locked, height,
                            created_at, updated_at
                        ) VALUES (?, ?, 'Overlays', 'overlay', 'text', 0, 1, 0, 0, 56, ?, ?)
                        """,
                        (tr_id, timeline_id, now, now),
                    )
                    target_track_id = tr_id

        return self.insert_clip(
            timeline_id=timeline_id,
            request=InsertClipRequest(
                track_id=target_track_id,
                clip_type=ClipType.TEXT,
                name=f"Text: {request.text[:20]}",
                timeline_start=request.timeline_start,
                duration=request.duration,
                content_props=ContentProps(
                    text=request.text,
                    font_size=request.font_size,
                    color=request.color,
                    alignment=request.alignment,
                ),
                transform_props=TransformProps(x=request.x, y=request.y),
            ),
            executed_by=executed_by,
        )

    # -------------------------------------------------------------------------
    # P3.3 Video Transitions & Visual Effects Commands
    # -------------------------------------------------------------------------

    def create_transition(
        self,
        timeline_id: str,
        request: CreateTransitionRequest,
        executed_by: str = "user",
    ) -> TimelineTransition:
        """Create a transition between two adjacent clips on a video track."""
        if request.from_clip_id == request.to_clip_id:
            raise ValidationError("from_clip_id and to_clip_id must be different clips.")

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            c1 = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.from_clip_id, timeline_id),
            ).fetchone()
            c2 = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (request.to_clip_id, timeline_id),
            ).fetchone()
            if not c1:
                raise NotFoundError(f"Clip '{request.from_clip_id}' not found in timeline '{timeline_id}'.")
            if not c2:
                raise NotFoundError(f"Clip '{request.to_clip_id}' not found in timeline '{timeline_id}'.")

            target_track_id = request.track_id or c1["track_id"]
            if c1["track_id"] != target_track_id or c2["track_id"] != target_track_id:
                raise ValidationError("Both clips must reside on the same target track.")

            track = conn.execute(
                "SELECT * FROM timeline_tracks WHERE id = ? AND timeline_id = ?",
                (target_track_id, timeline_id),
            ).fetchone()
            if not track:
                raise NotFoundError(f"Track '{target_track_id}' not found.")
            if track["track_type"] != "video":
                raise ValidationError("Transitions can only be applied to video tracks.")

            # Validate chronological ordering and adjacency
            c1_start, c1_end = float(c1["timeline_start"]), float(c1["timeline_end"])
            c2_start, c2_end = float(c2["timeline_start"]), float(c2["timeline_end"])
            if c1_start >= c2_start:
                raise ValidationError("from_clip must precede to_clip in timeline sequence.")

            gap = abs(c2_start - c1_end)
            if gap > 0.05:
                raise ValidationError(f"Clips are not adjacent (gap of {gap:.2f}s). Transitions require touching clips.")

            c1_dur = max(0.01, c1_end - c1_start)
            c2_dur = max(0.01, c2_end - c2_start)
            max_allowed = min(c1_dur, c2_dur)
            dur = request.duration_seconds
            if dur <= 0.0:
                raise ValidationError("Transition duration must be strictly positive.")
            if dur > max_allowed:
                raise ValidationError(
                    f"Transition duration ({dur:.2f}s) cannot exceed available clip duration ({max_allowed:.2f}s)."
                )

            # Prevent duplicate transition on the same boundary
            existing = conn.execute(
                """
                SELECT id FROM timeline_transitions
                WHERE timeline_id = ? AND track_id = ? AND from_clip_id = ? AND to_clip_id = ?
                """,
                (timeline_id, target_track_id, request.from_clip_id, request.to_clip_id),
            ).fetchone()
            if existing:
                raise ValidationError(f"A transition already exists between '{c1['name']}' and '{c2['name']}'.")

            trans_id = f"trans_{uuid.uuid4().hex[:12]}"
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            t_type = request.transition_type.value if hasattr(request.transition_type, "value") else str(request.transition_type)
            align = request.alignment.value if hasattr(request.alignment, "value") else str(request.alignment)

            conn.execute(
                """
                INSERT INTO timeline_transitions (
                    id, timeline_id, track_id, from_clip_id, to_clip_id,
                    transition_type, duration_seconds, alignment, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trans_id,
                    timeline_id,
                    target_track_id,
                    request.from_clip_id,
                    request.to_clip_id,
                    t_type,
                    dur,
                    align,
                    now,
                    now,
                ),
            )

            state = {
                "id": trans_id,
                "timeline_id": timeline_id,
                "track_id": target_track_id,
                "from_clip_id": request.from_clip_id,
                "to_clip_id": request.to_clip_id,
                "transition_type": t_type,
                "duration_seconds": dur,
                "alignment": align,
                "created_at": now,
                "updated_at": now,
            }

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.ADD_TRANSITION.value,
                payload={"transition_id": trans_id, "state": state},
                inverse_payload={"transition_id": trans_id},
                description=f"Add {t_type} transition between '{c1['name']}' and '{c2['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_transitions WHERE id = ?", (trans_id,)).fetchone()
            return self.timeline_service._row_to_transition(row)

    def update_transition(
        self,
        timeline_id: str,
        transition_id: str,
        request: UpdateTransitionRequest,
        executed_by: str = "user",
    ) -> TimelineTransition:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            trans = conn.execute(
                "SELECT * FROM timeline_transitions WHERE id = ? AND timeline_id = ?",
                (transition_id, timeline_id),
            ).fetchone()
            if not trans:
                raise NotFoundError(f"Transition '{transition_id}' not found.")

            c1 = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (trans["from_clip_id"],)).fetchone()
            c2 = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (trans["to_clip_id"],)).fetchone()
            if c1 and c2:
                c1_dur = max(0.01, float(c1["timeline_end"]) - float(c1["timeline_start"]))
                c2_dur = max(0.01, float(c2["timeline_end"]) - float(c2["timeline_start"]))
                max_allowed = min(c1_dur, c2_dur)
            else:
                max_allowed = 5.0

            old_state = {
                "id": trans["id"],
                "timeline_id": trans["timeline_id"],
                "track_id": trans["track_id"],
                "from_clip_id": trans["from_clip_id"],
                "to_clip_id": trans["to_clip_id"],
                "transition_type": trans["transition_type"],
                "duration_seconds": float(trans["duration_seconds"]),
                "alignment": trans["alignment"],
                "created_at": trans["created_at"],
                "updated_at": trans["updated_at"],
            }

            updates = []
            params = []
            if request.transition_type is not None:
                updates.append("transition_type = ?")
                params.append(request.transition_type.value if hasattr(request.transition_type, "value") else str(request.transition_type))
            if request.duration_seconds is not None:
                if request.duration_seconds <= 0.0:
                    raise ValidationError("Duration must be strictly positive.")
                if request.duration_seconds > max_allowed:
                    raise ValidationError(f"Duration ({request.duration_seconds:.2f}s) cannot exceed available clip duration ({max_allowed:.2f}s).")
                updates.append("duration_seconds = ?")
                params.append(request.duration_seconds)
            if request.alignment is not None:
                updates.append("alignment = ?")
                params.append(request.alignment.value if hasattr(request.alignment, "value") else str(request.alignment))

            if updates:
                now = datetime.datetime.now(datetime.timezone.utc).isoformat()
                updates.append("updated_at = ?")
                params.append(now)
                params.append(transition_id)
                conn.execute(f"UPDATE timeline_transitions SET {', '.join(updates)} WHERE id = ?", params)

                new_row = conn.execute("SELECT * FROM timeline_transitions WHERE id = ?", (transition_id,)).fetchone()
                new_state = {
                    "id": new_row["id"],
                    "timeline_id": new_row["timeline_id"],
                    "track_id": new_row["track_id"],
                    "from_clip_id": new_row["from_clip_id"],
                    "to_clip_id": new_row["to_clip_id"],
                    "transition_type": new_row["transition_type"],
                    "duration_seconds": float(new_row["duration_seconds"]),
                    "alignment": new_row["alignment"],
                    "created_at": new_row["created_at"],
                    "updated_at": new_row["updated_at"],
                }

                self._record_command(
                    conn=conn,
                    timeline_id=timeline_id,
                    command_type=CommandType.UPDATE_TRANSITION.value,
                    payload={"transition_id": transition_id, "state": new_state},
                    inverse_payload={"transition_id": transition_id, "state": old_state},
                    description=f"Update transition '{transition_id}'",
                    executed_by=executed_by,
                )
                conn.commit()

            row = conn.execute("SELECT * FROM timeline_transitions WHERE id = ?", (transition_id,)).fetchone()
            return self.timeline_service._row_to_transition(row)

    def delete_transition(
        self,
        timeline_id: str,
        transition_id: str,
        executed_by: str = "user",
    ) -> None:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            trans = conn.execute(
                "SELECT * FROM timeline_transitions WHERE id = ? AND timeline_id = ?",
                (transition_id, timeline_id),
            ).fetchone()
            if not trans:
                raise NotFoundError(f"Transition '{transition_id}' not found.")

            old_state = {
                "id": trans["id"],
                "timeline_id": trans["timeline_id"],
                "track_id": trans["track_id"],
                "from_clip_id": trans["from_clip_id"],
                "to_clip_id": trans["to_clip_id"],
                "transition_type": trans["transition_type"],
                "duration_seconds": float(trans["duration_seconds"]),
                "alignment": trans["alignment"],
                "created_at": trans["created_at"],
                "updated_at": trans["updated_at"],
            }

            conn.execute("DELETE FROM timeline_transitions WHERE id = ?", (transition_id,))

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.DELETE_TRANSITION.value,
                payload={"transition_id": transition_id},
                inverse_payload={"transition_id": transition_id, "state": old_state},
                description=f"Delete transition '{transition_id}'",
                executed_by=executed_by,
            )
            conn.commit()

    # -------------------------------------------------------------------------
    # P3.4 Transform Keyframes, Speed Ramping & Motion Graphics
    # -------------------------------------------------------------------------

    def add_keyframe(
        self,
        timeline_id: str,
        clip_id: str,
        request: CreateKeyframeRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Add or replace a spatial transform keyframe on a clip at a relative time offset."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found.")

            c_dur = float(clip["timeline_end"]) - float(clip["timeline_start"])
            t_offset = max(0.0, min(c_dur, round(request.time_offset, 4)))

            old_motion_dict = json.loads(clip["motion_props"] or "{}") if "motion_props" in clip.keys() else {}
            old_mp = MotionProps(**old_motion_dict)

            # Check if keyframe already exists near this time
            new_kf = TransformKeyframe(
                id=f"kf_{uuid.uuid4().hex[:8]}",
                time_offset=t_offset,
                x=request.x,
                y=request.y,
                scale=request.scale,
                rotation=request.rotation,
                opacity=request.opacity,
                easing=request.easing,
            )
            # Filter out any existing keyframe at identical timestamp within 0.02s
            remaining_kfs = [k for k in old_mp.keyframes if abs(k.time_offset - t_offset) >= 0.02]
            remaining_kfs.append(new_kf)
            remaining_kfs.sort(key=lambda k: k.time_offset)

            new_mp = old_mp.model_copy(update={"keyframes": remaining_kfs})
            new_motion_dict = new_mp.model_dump()
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute(
                "UPDATE timeline_clips SET motion_props = ?, updated_at = ? WHERE id = ?",
                (json.dumps(new_motion_dict), now, clip_id),
            )

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.ADD_KEYFRAME.value,
                payload={"clip_id": clip_id, "motion_props": new_motion_dict},
                inverse_payload={"clip_id": clip_id, "motion_props": old_motion_dict},
                description=f"Add keyframe at {t_offset:.2f}s on clip '{clip['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def update_keyframe(
        self,
        timeline_id: str,
        clip_id: str,
        keyframe_id: str,
        request: UpdateKeyframeRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Update properties of an existing transform keyframe."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found.")

            c_dur = float(clip["timeline_end"]) - float(clip["timeline_start"])
            old_motion_dict = json.loads(clip["motion_props"] or "{}") if "motion_props" in clip.keys() else {}
            old_mp = MotionProps(**old_motion_dict)

            found = False
            updated_kfs = []
            for kf in old_mp.keyframes:
                if kf.id == keyframe_id:
                    found = True
                    t_off = kf.time_offset if request.time_offset is None else max(0.0, min(c_dur, round(request.time_offset, 4)))
                    x = kf.x if request.x is None else request.x
                    y = kf.y if request.y is None else request.y
                    scale = kf.scale if request.scale is None else request.scale
                    rot = kf.rotation if request.rotation is None else request.rotation
                    op = kf.opacity if request.opacity is None else request.opacity
                    eas = kf.easing if request.easing is None else request.easing
                    updated_kfs.append(TransformKeyframe(
                        id=kf.id, time_offset=t_off, x=x, y=y, scale=scale, rotation=rot, opacity=op, easing=eas
                    ))
                else:
                    updated_kfs.append(kf)

            if not found:
                raise NotFoundError(f"Keyframe '{keyframe_id}' not found on clip '{clip_id}'.")

            updated_kfs.sort(key=lambda k: k.time_offset)
            new_mp = old_mp.model_copy(update={"keyframes": updated_kfs})
            new_motion_dict = new_mp.model_dump()
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute(
                "UPDATE timeline_clips SET motion_props = ?, updated_at = ? WHERE id = ?",
                (json.dumps(new_motion_dict), now, clip_id),
            )

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.UPDATE_KEYFRAME.value,
                payload={"clip_id": clip_id, "motion_props": new_motion_dict},
                inverse_payload={"clip_id": clip_id, "motion_props": old_motion_dict},
                description=f"Update keyframe '{keyframe_id}' on clip '{clip['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def delete_keyframe(
        self,
        timeline_id: str,
        clip_id: str,
        keyframe_id: str,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Remove a transform keyframe from a clip."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found.")

            old_motion_dict = json.loads(clip["motion_props"] or "{}") if "motion_props" in clip.keys() else {}
            old_mp = MotionProps(**old_motion_dict)

            found = any(k.id == keyframe_id for k in old_mp.keyframes)
            if not found:
                raise NotFoundError(f"Keyframe '{keyframe_id}' not found on clip '{clip_id}'.")

            remaining_kfs = [k for k in old_mp.keyframes if k.id != keyframe_id]
            new_mp = old_mp.model_copy(update={"keyframes": remaining_kfs})
            new_motion_dict = new_mp.model_dump()
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute(
                "UPDATE timeline_clips SET motion_props = ?, updated_at = ? WHERE id = ?",
                (json.dumps(new_motion_dict), now, clip_id),
            )

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.DELETE_KEYFRAME.value,
                payload={"clip_id": clip_id, "motion_props": new_motion_dict},
                inverse_payload={"clip_id": clip_id, "motion_props": old_motion_dict},
                description=f"Delete keyframe '{keyframe_id}' from clip '{clip['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def set_speed_curve(
        self,
        timeline_id: str,
        clip_id: str,
        request: SetSpeedCurveRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Configure piecewise speed ramping curve with audio synchronization and ripple updates."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found.")

            c_sin = float(clip["source_in"])
            c_sout = float(clip["source_out"])
            src_dur = max(0.1, c_sout - c_sin)
            old_end = float(clip["timeline_end"])
            old_start = float(clip["timeline_start"])

            old_motion_dict = json.loads(clip["motion_props"] or "{}") if "motion_props" in clip.keys() else {}
            old_mp = MotionProps(**old_motion_dict)

            segments: List[SpeedSegment] = []
            if request.preset_name:
                p_name = request.preset_name.lower().strip()
                if p_name in ("hero", "speed_ramp_hero"):
                    # 0 to 30% normal, 30% to 70% slow-mo 0.5x, 70% to 100% fast 1.5x
                    t1 = round(src_dur * 0.3, 3)
                    t2 = round(src_dur * 0.7, 3)
                    segments = [
                        SpeedSegment(start_offset=0.0, end_offset=t1, speed=1.0),
                        SpeedSegment(start_offset=t1, end_offset=t2, speed=0.5),
                        SpeedSegment(start_offset=t2, end_offset=src_dur, speed=1.5),
                    ]
                elif p_name in ("bullet_time", "matrix"):
                    # 0 to 20% normal, 20% to 80% 0.25x slow-mo, 80% to 100% 2.0x
                    t1 = round(src_dur * 0.2, 3)
                    t2 = round(src_dur * 0.8, 3)
                    segments = [
                        SpeedSegment(start_offset=0.0, end_offset=t1, speed=1.0),
                        SpeedSegment(start_offset=t1, end_offset=t2, speed=0.25),
                        SpeedSegment(start_offset=t2, end_offset=src_dur, speed=2.0),
                    ]
                elif p_name in ("slow_motion", "slowmo"):
                    segments = [SpeedSegment(start_offset=0.0, end_offset=src_dur, speed=0.5)]
                elif p_name in ("fast_forward", "fast"):
                    segments = [SpeedSegment(start_offset=0.0, end_offset=src_dur, speed=2.0)]
                else:
                    segments = request.segments
            else:
                segments = request.segments

            if not segments:
                segments = [SpeedSegment(start_offset=0.0, end_offset=src_dur, speed=float(clip["speed"]))]

            new_mp = old_mp.model_copy(update={"speed_segments": segments})
            new_timeline_dur = new_mp.calculate_effective_duration(src_dur, float(clip["speed"]))
            new_end = round(old_start + new_timeline_dur, 4)
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            new_motion_dict = new_mp.model_dump()
            conn.execute(
                "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                (new_end, json.dumps(new_motion_dict), now, clip_id),
            )

            # Sync linked audio if requested
            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            old_linked_state = None
            new_linked_state = None
            if request.sync_linked_audio and linked_clip_id:
                linked_row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (linked_clip_id,)).fetchone()
                if linked_row:
                    old_linked_state = {
                        "timeline_end": float(linked_row["timeline_end"]),
                        "motion_props": json.loads(linked_row["motion_props"] or "{}") if "motion_props" in linked_row.keys() else {},
                    }
                    new_linked_state = {
                        "timeline_end": new_end,
                        "motion_props": new_motion_dict,
                    }
                    conn.execute(
                        "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                        (new_end, json.dumps(new_motion_dict), now, linked_clip_id),
                    )

            payload = {
                "clip_id": clip_id,
                "timeline_end": new_end,
                "motion_props": new_motion_dict,
                "linked_clip_id": linked_clip_id,
                "new_linked_state": new_linked_state,
            }
            inverse_payload = {
                "clip_id": clip_id,
                "timeline_end": old_end,
                "motion_props": old_motion_dict,
                "linked_clip_id": linked_clip_id,
                "old_linked_state": old_linked_state,
            }

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.SET_SPEED_CURVE.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Set speed curve on clip '{clip['name']}' (duration: {new_timeline_dur:.2f}s)",
                executed_by=executed_by,
            )
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def clear_speed_curve(
        self,
        timeline_id: str,
        clip_id: str,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Clear dynamic speed segments on a clip, restoring static speed."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found.")

            c_sin = float(clip["source_in"])
            c_sout = float(clip["source_out"])
            src_dur = max(0.1, c_sout - c_sin)
            old_end = float(clip["timeline_end"])
            old_start = float(clip["timeline_start"])

            old_motion_dict = json.loads(clip["motion_props"] or "{}") if "motion_props" in clip.keys() else {}
            old_mp = MotionProps(**old_motion_dict)

            new_mp = old_mp.model_copy(update={"speed_segments": []})
            new_timeline_dur = round(src_dur / max(0.1, float(clip["speed"])), 4)
            new_end = round(old_start + new_timeline_dur, 4)
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            new_motion_dict = new_mp.model_dump()

            conn.execute(
                "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                (new_end, json.dumps(new_motion_dict), now, clip_id),
            )

            linked_clip_id = clip["linked_clip_id"] if "linked_clip_id" in clip.keys() else None
            old_linked_state = None
            new_linked_state = None
            if linked_clip_id:
                linked_row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (linked_clip_id,)).fetchone()
                if linked_row:
                    old_linked_state = {
                        "timeline_end": float(linked_row["timeline_end"]),
                        "motion_props": json.loads(linked_row["motion_props"] or "{}") if "motion_props" in linked_row.keys() else {},
                    }
                    new_linked_state = {
                        "timeline_end": new_end,
                        "motion_props": new_motion_dict,
                    }
                    conn.execute(
                        "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                        (new_end, json.dumps(new_motion_dict), now, linked_clip_id),
                    )

            payload = {
                "clip_id": clip_id,
                "timeline_end": new_end,
                "motion_props": new_motion_dict,
                "linked_clip_id": linked_clip_id,
                "new_linked_state": new_linked_state,
            }
            inverse_payload = {
                "clip_id": clip_id,
                "timeline_end": old_end,
                "motion_props": old_motion_dict,
                "linked_clip_id": linked_clip_id,
                "old_linked_state": old_linked_state,
            }

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.SET_SPEED_CURVE.value,
                payload=payload,
                inverse_payload=inverse_payload,
                description=f"Clear speed curve on clip '{clip['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def apply_motion_preset(
        self,
        timeline_id: str,
        clip_id: str,
        request: ApplyMotionPresetRequest,
        executed_by: str = "user",
    ) -> TimelineClip:
        """Apply a motion graphics preset template (lower third, animated banner, title) to a clip."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            clip = conn.execute(
                "SELECT * FROM timeline_clips WHERE id = ? AND timeline_id = ?",
                (clip_id, timeline_id),
            ).fetchone()
            if not clip:
                raise NotFoundError(f"Clip '{clip_id}' not found.")

            preset_row = conn.execute(
                "SELECT * FROM motion_graphics_presets WHERE id = ?",
                (request.preset_id,),
            ).fetchone()
            if not preset_row:
                raise NotFoundError(f"Motion graphics preset '{request.preset_id}' not found.")

            template_data = json.loads(preset_row["template_data_json"] or "{}")

            old_motion_dict = json.loads(clip["motion_props"] or "{}") if "motion_props" in clip.keys() else {}
            old_mp = MotionProps(**old_motion_dict)

            title_t = request.title_text if request.title_text is not None else template_data.get("title", clip["name"])
            sub_t = request.subtitle_text if request.subtitle_text is not None else template_data.get("subtitle", "")
            pri_c = request.primary_color or template_data.get("primary_color", "#FFFFFF")
            acc_c = request.accent_color or template_data.get("accent_color", "#3B82F6")
            bg_c = template_data.get("bg_color", "#111827")
            bg_o = float(template_data.get("bg_opacity", 0.85))
            anim_type = preset_row["animation_type"]

            new_mp = old_mp.model_copy(update={
                "motion_graphics_preset_id": preset_row["id"],
                "title_text": title_t,
                "subtitle_text": sub_t,
                "primary_color": pri_c,
                "accent_color": acc_c,
                "bg_color": bg_c,
                "bg_opacity": bg_o,
                "animation_type": anim_type,
            })
            new_motion_dict = new_mp.model_dump()
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()

            conn.execute(
                "UPDATE timeline_clips SET motion_props = ?, updated_at = ? WHERE id = ?",
                (json.dumps(new_motion_dict), now, clip_id),
            )

            self._record_command(
                conn=conn,
                timeline_id=timeline_id,
                command_type=CommandType.APPLY_MOTION_PRESET.value,
                payload={"clip_id": clip_id, "motion_props": new_motion_dict},
                inverse_payload={"clip_id": clip_id, "motion_props": old_motion_dict},
                description=f"Apply motion preset '{preset_row['name']}' to clip '{clip['name']}'",
                executed_by=executed_by,
            )
            conn.commit()

            row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (clip_id,)).fetchone()
            return self.timeline_service._row_to_clip(row)

    def list_motion_presets(self, category: Optional[str] = None) -> List[MotionGraphicsPreset]:
        """Fetch all motion graphics lower thirds, title cards, and animated banner templates."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if category:
                rows = conn.execute(
                    "SELECT * FROM motion_graphics_presets WHERE category = ? ORDER BY created_at ASC",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM motion_graphics_presets ORDER BY category ASC, created_at ASC"
                ).fetchall()

            return [
                MotionGraphicsPreset(
                    id=r["id"],
                    name=r["name"],
                    category=r["category"],
                    template_data_json=r["template_data_json"],
                    animation_type=r["animation_type"],
                    duration_seconds=float(r["duration_seconds"]),
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                )
                for r in rows
            ]

    # -------------------------------------------------------------------------
    # Persistent Undo & Redo Engine
    # -------------------------------------------------------------------------

    def get_history(self, timeline_id: str) -> TimelineHistoryResponse:
        """Fetch command history and available undo/redo states."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tl = self._get_timeline_row(conn, timeline_id)
            current_revision = int(tl["revision"])

            rows = conn.execute(
                "SELECT * FROM timeline_commands WHERE timeline_id = ? ORDER BY revision_after ASC",
                (timeline_id,),
            ).fetchall()

            history = []
            for r in rows:
                history.append(
                    TimelineCommandRecord(
                        id=r["id"],
                        timeline_id=r["timeline_id"],
                        command_type=r["command_type"],
                        payload=json.loads(r["payload"]),
                        inverse_payload=json.loads(r["inverse_payload"]),
                        revision_before=int(r["revision_before"]),
                        revision_after=int(r["revision_after"]),
                        description=r["description"],
                        executed_by=r["executed_by"],
                        is_undone=bool(r["is_undone"]),
                        created_at=r["created_at"],
                    )
                )

            # Check if undo is available (at least one non-undone command)
            can_undo = any(not h.is_undone for h in history)
            # Check if redo is available (at least one undone command)
            can_redo = any(h.is_undone for h in history)

            return TimelineHistoryResponse(
                timeline_id=timeline_id,
                current_revision=current_revision,
                can_undo=can_undo,
                can_redo=can_redo,
                history=history,
            )

    def undo(self, timeline_id: str) -> TimelineRecord:
        """Revert the most recent applied operation using its recorded inverse payload."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tl = self._get_timeline_row(conn, timeline_id)

            # Find the latest command that is not undone
            cmd = conn.execute(
                """
                SELECT * FROM timeline_commands
                WHERE timeline_id = ? AND is_undone = 0
                ORDER BY revision_after DESC LIMIT 1
                """,
                (timeline_id,),
            ).fetchone()

            if not cmd:
                raise ValidationError("No actions available to undo.")

            cmd_type = cmd["command_type"]
            inverse_payload = json.loads(cmd["inverse_payload"])

            self._apply_inverse(conn, timeline_id, cmd_type, inverse_payload)

            # Mark command as undone and bump timeline revision
            new_rev = int(tl["revision"]) + 1
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn.execute("UPDATE timeline_commands SET is_undone = 1 WHERE id = ?", (cmd["id"],))
            conn.execute(
                "UPDATE timelines SET revision = ?, updated_at = ? WHERE id = ?",
                (new_rev, now, timeline_id),
            )
            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            return self.timeline_service.get_timeline(timeline_id)

    def redo(self, timeline_id: str) -> TimelineRecord:
        """Reapply the next undone operation."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tl = self._get_timeline_row(conn, timeline_id)

            # Find the earliest undone command
            cmd = conn.execute(
                """
                SELECT * FROM timeline_commands
                WHERE timeline_id = ? AND is_undone = 1
                ORDER BY revision_after ASC LIMIT 1
                """,
                (timeline_id,),
            ).fetchone()

            if not cmd:
                raise ValidationError("No actions available to redo.")

            cmd_type = cmd["command_type"]
            payload = json.loads(cmd["payload"])

            self._apply_forward(conn, timeline_id, cmd_type, payload)

            new_rev = int(tl["revision"]) + 1
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn.execute("UPDATE timeline_commands SET is_undone = 0 WHERE id = ?", (cmd["id"],))
            conn.execute(
                "UPDATE timelines SET revision = ?, updated_at = ? WHERE id = ?",
                (new_rev, now, timeline_id),
            )
            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.commit()

            return self.timeline_service.get_timeline(timeline_id)

    # -------------------------------------------------------------------------
    # Private Helpers
    # -------------------------------------------------------------------------

    def _clip_row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        keys = row.keys()
        return {
            "id": row["id"],
            "timeline_id": row["timeline_id"],
            "track_id": row["track_id"],
            "source_media_id": row["source_media_id"],
            "candidate_id": row["candidate_id"] if "candidate_id" in keys else None,
            "clip_type": row["clip_type"],
            "name": row["name"],
            "timeline_start": float(row["timeline_start"]),
            "timeline_end": float(row["timeline_end"]),
            "source_in": float(row["source_in"]),
            "source_out": float(row["source_out"]),
            "speed": float(row["speed"]),
            "volume": float(row["volume"]),
            "opacity": float(row["opacity"]) if "opacity" in keys else 1.0,
            "transform_props": json.loads(row["transform_props"] or "{}") if isinstance(row["transform_props"], str) else (row["transform_props"] or {}),
            "content_props": json.loads(row["content_props"] or "{}") if isinstance(row["content_props"], str) else (row["content_props"] or {}),
            "audio_props": json.loads(row["audio_props"] or "{}") if isinstance(row["audio_props"], str) else (row["audio_props"] or {}),
            "video_props": json.loads(row["video_props"] or "{}") if "video_props" in keys and isinstance(row["video_props"], str) else (row["video_props"] or {} if "video_props" in keys else {}),
            "motion_props": json.loads(row["motion_props"] or "{}") if "motion_props" in keys and isinstance(row["motion_props"], str) else (row["motion_props"] or {} if "motion_props" in keys else {}),
            "linked_clip_id": row["linked_clip_id"] if "linked_clip_id" in keys else None,
            "audio_stream_index": int(row["audio_stream_index"]) if "audio_stream_index" in keys else 0,
        }

    def _insert_clip_dict(self, conn: sqlite3.Connection, d: Dict[str, Any]) -> None:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO timeline_clips (
                id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                timeline_start, timeline_end, source_in, source_out, speed,
                volume, opacity, transform_props, content_props, audio_props, video_props, motion_props,
                linked_clip_id, audio_stream_index, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                d["id"],
                d["timeline_id"],
                d["track_id"],
                d.get("source_media_id"),
                d.get("candidate_id"),
                d["clip_type"],
                d["name"],
                float(d["timeline_start"]),
                float(d["timeline_end"]),
                float(d["source_in"]),
                float(d["source_out"]),
                float(d.get("speed", 1.0)),
                float(d.get("volume", 1.0)),
                float(d.get("opacity", 1.0)),
                json.dumps(d.get("transform_props") or {}),
                json.dumps(d.get("content_props") or {}),
                json.dumps(d.get("audio_props") or {}),
                json.dumps(d.get("video_props") or {}),
                json.dumps(d.get("motion_props") or {}),
                d.get("linked_clip_id"),
                int(d.get("audio_stream_index", 0)),
                now,
                now,
            ),
        )

    def _get_timeline_row(self, conn: sqlite3.Connection, timeline_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM timelines WHERE id = ?", (timeline_id,)).fetchone()
        if not row:
            raise NotFoundError(f"Timeline '{timeline_id}' not found.")
        return row

    def _record_command(
        self,
        conn: sqlite3.Connection,
        timeline_id: str,
        command_type: str,
        payload: Dict[str, Any],
        inverse_payload: Dict[str, Any],
        description: str,
        executed_by: str,
    ) -> None:
        tl = self._get_timeline_row(conn, timeline_id)
        current_rev = int(tl["revision"])
        next_rev = current_rev + 1

        # Truncate any previous redo branch beyond this point
        conn.execute(
            "DELETE FROM timeline_commands WHERE timeline_id = ? AND is_undone = 1",
            (timeline_id,),
        )

        cmd_id = f"cmd_{uuid.uuid4().hex[:12]}"
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()

        conn.execute(
            """
            INSERT INTO timeline_commands (
                id, timeline_id, command_type, payload, inverse_payload,
                revision_before, revision_after, description, executed_by,
                is_undone, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                cmd_id,
                timeline_id,
                command_type,
                json.dumps(payload),
                json.dumps(inverse_payload),
                current_rev,
                next_rev,
                description,
                executed_by,
                now,
            ),
        )

        conn.execute(
            "UPDATE timelines SET revision = ?, updated_at = ? WHERE id = ?",
            (next_rev, now, timeline_id),
        )

    def _apply_inverse(
        self,
        conn: sqlite3.Connection,
        timeline_id: str,
        cmd_type: str,
        inv: Dict[str, Any],
    ) -> None:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if cmd_type == CommandType.INSERT_CLIP.value:
            conn.execute("DELETE FROM timeline_clips WHERE id = ?", (inv["clip_id"],))

        elif cmd_type == CommandType.DELETE_CLIP.value:
            self._insert_clip_dict(conn, inv)
            if inv.get("linked_clip_id"):
                conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (inv["id"], now, inv["linked_clip_id"]))
            for tr_data in inv.get("attached_transitions", []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO timeline_transitions (
                        id, timeline_id, track_id, from_clip_id, to_clip_id,
                        transition_type, duration_seconds, alignment, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tr_data["id"], tr_data["timeline_id"], tr_data["track_id"],
                        tr_data["from_clip_id"], tr_data["to_clip_id"],
                        tr_data["transition_type"], tr_data["duration_seconds"],
                        tr_data["alignment"], tr_data["created_at"], now,
                    ),
                )

        elif cmd_type == CommandType.MOVE_CLIP.value:
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = timeline_start + (timeline_end - timeline_start),
                    track_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (inv["new_timeline_start"], inv["new_track_id"], now, inv["clip_id"]),
            )
            if inv.get("linked_clip_id") and "linked_new_start" in inv:
                conn.execute(
                    """
                    UPDATE timeline_clips
                    SET timeline_start = ?, timeline_end = timeline_start + (timeline_end - timeline_start),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (inv["linked_new_start"], now, inv["linked_clip_id"]),
                )

        elif cmd_type == CommandType.TRIM_CLIP.value:
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                WHERE id = ?
                """,
                (inv["timeline_start"], inv["timeline_end"], inv["source_in"], inv["source_out"], now, inv["clip_id"]),
            )
            if inv.get("linked_clip_id") and "linked_timeline_start" in inv:
                conn.execute(
                    """
                    UPDATE timeline_clips
                    SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (inv["linked_timeline_start"], inv["linked_timeline_end"], inv["linked_source_in"], inv["linked_source_out"], now, inv["linked_clip_id"]),
                )

        elif cmd_type == CommandType.SPLIT_CLIP.value:
            r_ids = [inv["right_clip_id"]]
            if inv.get("linked_right_clip_id"):
                r_ids.append(inv["linked_right_clip_id"])
            placeholders = ",".join("?" for _ in r_ids)
            conn.execute(f"UPDATE timeline_clips SET linked_clip_id = NULL WHERE id IN ({placeholders})", r_ids)
            conn.execute("DELETE FROM timeline_clips WHERE id = ?", (inv["right_clip_id"],))
            if inv.get("orig_content_props") is not None or inv.get("orig_motion_props") is not None:
                orig_cp = inv.get("orig_content_props") or "{}"
                orig_mp = inv.get("orig_motion_props") or "{}"
                conn.execute(
                    "UPDATE timeline_clips SET timeline_end = ?, source_out = ?, content_props = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                    (inv["orig_end"], inv["orig_sout"], orig_cp, orig_mp, now, inv["left_clip_id"]),
                )
            else:
                conn.execute(
                    "UPDATE timeline_clips SET timeline_end = ?, source_out = ?, updated_at = ? WHERE id = ?",
                    (inv["orig_end"], inv["orig_sout"], now, inv["left_clip_id"]),
                )
            if inv.get("linked_right_clip_id"):
                conn.execute("DELETE FROM timeline_clips WHERE id = ?", (inv["linked_right_clip_id"],))
                conn.execute(
                    "UPDATE timeline_clips SET timeline_end = ?, source_out = ?, updated_at = ? WHERE id = ?",
                    (inv["orig_linked_end"], inv["orig_linked_sout"], now, inv["linked_left_clip_id"]),
                )

        elif cmd_type == CommandType.DUPLICATE_CLIP.value:
            conn.execute("DELETE FROM timeline_clips WHERE id = ?", (inv["clip_id"],))

        elif cmd_type == CommandType.UPDATE_CLIP_PROPS.value:
            state = inv["state"]
            conn.execute(
                """
                UPDATE timeline_clips
                SET name = ?, speed = ?, volume = ?, opacity = ?,
                    transform_props = ?, content_props = ?, audio_props = ?, video_props = ?, motion_props = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    state["name"],
                    state["speed"],
                    state["volume"],
                    state["opacity"],
                    json.dumps(state["transform_props"]),
                    json.dumps(state["content_props"]),
                    json.dumps(state["audio_props"]),
                    json.dumps(state.get("video_props") or {}),
                    json.dumps(state.get("motion_props") or {}),
                    now,
                    inv["clip_id"],
                ),
            )

        elif cmd_type == CommandType.ADD_TRANSITION.value:
            conn.execute("DELETE FROM timeline_transitions WHERE id = ?", (inv["transition_id"],))

        elif cmd_type == CommandType.UPDATE_TRANSITION.value:
            st = inv["state"]
            conn.execute(
                """
                UPDATE timeline_transitions
                SET transition_type = ?, duration_seconds = ?, alignment = ?, updated_at = ?
                WHERE id = ?
                """,
                (st["transition_type"], st["duration_seconds"], st["alignment"], now, inv["transition_id"]),
            )

        elif cmd_type == CommandType.DELETE_TRANSITION.value:
            st = inv["state"]
            conn.execute(
                """
                INSERT INTO timeline_transitions (
                    id, timeline_id, track_id, from_clip_id, to_clip_id,
                    transition_type, duration_seconds, alignment, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    st["id"], st["timeline_id"], st["track_id"], st["from_clip_id"], st["to_clip_id"],
                    st["transition_type"], st["duration_seconds"], st["alignment"], st["created_at"], now,
                ),
            )

        elif cmd_type == "ReorderClips":
            for item in inv.get("reordered_clips", []):
                conn.execute(
                    "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                    (item["timeline_start"], item["timeline_end"], now, item["clip_id"]),
                )

        elif cmd_type == CommandType.LINK_CLIPS.value:
            conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (inv.get("clip_a_prev_link"), now, inv["clip_a_id"]))
            conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (inv.get("clip_b_prev_link"), now, inv["clip_b_id"]))

        elif cmd_type == CommandType.UNLINK_CLIP.value:
            if inv.get("linked_clip_id"):
                conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (inv["linked_clip_id"], now, inv["clip_id"]))
                conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (inv["clip_id"], now, inv["linked_clip_id"]))

        elif cmd_type == CommandType.RIPPLE_DELETE_CLIP.value:
            for c_data in inv.get("deleted_clips_data", []):
                self._insert_clip_dict(conn, c_data)
            for sc in inv.get("shifted_clips", []):
                conn.execute(
                    "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                    (sc["timeline_start"], sc["timeline_end"], now, sc["clip_id"]),
                )

        elif cmd_type == CommandType.RIPPLE_TRIM_CLIP.value:
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                WHERE id = ?
                """,
                (inv["timeline_start"], inv["timeline_end"], inv["source_in"], inv["source_out"], now, inv["clip_id"]),
            )
            if inv.get("linked_clip_id") and "linked_timeline_start" in inv:
                conn.execute(
                    """
                    UPDATE timeline_clips
                    SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (inv["linked_timeline_start"], inv["linked_timeline_end"], inv["linked_source_in"], inv["linked_source_out"], now, inv["linked_clip_id"]),
                )
            for sc in inv.get("shifted_clips", []):
                conn.execute(
                    "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                    (sc["timeline_start"], sc["timeline_end"], now, sc["clip_id"]),
                )

        elif cmd_type in (
            CommandType.ADD_KEYFRAME.value,
            CommandType.UPDATE_KEYFRAME.value,
            CommandType.DELETE_KEYFRAME.value,
            CommandType.APPLY_MOTION_PRESET.value,
        ):
            conn.execute(
                "UPDATE timeline_clips SET motion_props = ?, updated_at = ? WHERE id = ?",
                (json.dumps(inv["motion_props"]), now, inv["clip_id"]),
            )

        elif cmd_type == CommandType.SET_SPEED_CURVE.value:
            conn.execute(
                "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                (inv["timeline_end"], json.dumps(inv["motion_props"]), now, inv["clip_id"]),
            )
            if inv.get("linked_clip_id") and inv.get("old_linked_state"):
                st = inv["old_linked_state"]
                conn.execute(
                    "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                    (st["timeline_end"], json.dumps(st["motion_props"]), now, inv["linked_clip_id"]),
                )

    def _apply_forward(
        self,
        conn: sqlite3.Connection,
        timeline_id: str,
        cmd_type: str,
        payload: Dict[str, Any],
    ) -> None:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if cmd_type == CommandType.INSERT_CLIP.value:
            conn.execute(
                """
                INSERT INTO timeline_clips (
                    id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                    timeline_start, timeline_end, source_in, source_out, speed,
                    volume, opacity, transform_props, content_props, audio_props,
                    linked_clip_id, audio_stream_index, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1.0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["clip_id"],
                    timeline_id,
                    payload["track_id"],
                    payload["source_media_id"],
                    payload.get("candidate_id"),
                    payload["clip_type"],
                    payload["name"],
                    payload["timeline_start"],
                    payload["timeline_end"],
                    payload["source_in"],
                    payload["source_out"],
                    payload["speed"],
                    payload["volume"],
                    json.dumps(payload["transform_props"]),
                    json.dumps(payload["content_props"]),
                    json.dumps(payload["audio_props"]),
                    payload.get("linked_clip_id"),
                    payload.get("audio_stream_index", 0),
                    now,
                    now,
                ),
            )

        elif cmd_type == CommandType.DELETE_CLIP.value:
            conn.execute("DELETE FROM timeline_clips WHERE id = ?", (payload["clip_id"],))

        elif cmd_type == CommandType.MOVE_CLIP.value:
            clip = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (payload["clip_id"],)).fetchone()
            dur = float(clip["timeline_end"]) - float(clip["timeline_start"])
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, track_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    payload["new_timeline_start"],
                    round(payload["new_timeline_start"] + dur, 4),
                    payload["new_track_id"],
                    now,
                    payload["clip_id"],
                ),
            )
            if payload.get("linked_clip_id") and "linked_new_start" in payload:
                l_clip = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (payload["linked_clip_id"],)).fetchone()
                if l_clip:
                    l_dur = float(l_clip["timeline_end"]) - float(l_clip["timeline_start"])
                    conn.execute(
                        """
                        UPDATE timeline_clips
                        SET timeline_start = ?, timeline_end = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            payload["linked_new_start"],
                            round(payload["linked_new_start"] + l_dur, 4),
                            now,
                            payload["linked_clip_id"],
                        ),
                    )

        elif cmd_type == "ReorderClips":
            for item in payload.get("reordered_clips", []):
                conn.execute(
                    "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                    (item["timeline_start"], item["timeline_end"], now, item["clip_id"]),
                )

        elif cmd_type == CommandType.TRIM_CLIP.value:
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                WHERE id = ?
                """,
                (payload["timeline_start"], payload["timeline_end"], payload["source_in"], payload["source_out"], now, payload["clip_id"]),
            )
            if payload.get("linked_clip_id") and "linked_timeline_start" in payload:
                conn.execute(
                    """
                    UPDATE timeline_clips
                    SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (payload["linked_timeline_start"], payload["linked_timeline_end"], payload["linked_source_in"], payload["linked_source_out"], now, payload["linked_clip_id"]),
                )

        elif cmd_type == CommandType.SPLIT_CLIP.value:
            split_t = payload["split_time"]
            left_clip = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (payload["left_clip_id"],)).fetchone()
            dur = float(left_clip["timeline_end"]) - float(left_clip["timeline_start"])
            speed = float(left_clip["speed"])
            orig_sin = float(left_clip["source_in"])
            orig_sout = float(left_clip["source_out"])
            orig_end = float(left_clip["timeline_end"])

            conn.execute(
                "UPDATE timeline_clips SET timeline_end = ?, source_out = ?, updated_at = ? WHERE id = ?",
                (split_t, orig_sin + (split_t - float(left_clip["timeline_start"])) * speed, now, payload["left_clip_id"]),
            )
            conn.execute(
                """
                INSERT INTO timeline_clips (
                    id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                    timeline_start, timeline_end, source_in, source_out, speed,
                    volume, opacity, transform_props, content_props, audio_props,
                    linked_clip_id, audio_stream_index, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["right_clip_id"],
                    timeline_id,
                    left_clip["track_id"],
                    left_clip["source_media_id"],
                    left_clip["candidate_id"] if "candidate_id" in left_clip.keys() else None,
                    left_clip["clip_type"],
                    f"{left_clip['name']} (Part 2)",
                    split_t,
                    orig_end,
                    orig_sin + (split_t - float(left_clip["timeline_start"])) * speed,
                    orig_sout,
                    speed,
                    float(left_clip["volume"]),
                    float(left_clip["opacity"]),
                    left_clip["transform_props"],
                    left_clip["content_props"],
                    left_clip["audio_props"],
                    payload.get("linked_right_clip_id"),
                    int(left_clip["audio_stream_index"]) if "audio_stream_index" in left_clip.keys() else 0,
                    now,
                    now,
                ),
            )
            if payload.get("linked_left_clip_id") and payload.get("linked_right_clip_id"):
                l_left_clip = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (payload["linked_left_clip_id"],)).fetchone()
                if l_left_clip:
                    l_speed = float(l_left_clip["speed"])
                    orig_l_sin = float(l_left_clip["source_in"])
                    orig_l_sout = float(l_left_clip["source_out"])
                    orig_l_end = float(l_left_clip["timeline_end"])

                    conn.execute(
                        "UPDATE timeline_clips SET timeline_end = ?, source_out = ?, updated_at = ? WHERE id = ?",
                        (split_t, orig_l_sin + (split_t - float(l_left_clip["timeline_start"])) * l_speed, now, payload["linked_left_clip_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO timeline_clips (
                            id, timeline_id, track_id, source_media_id, candidate_id, clip_type, name,
                            timeline_start, timeline_end, source_in, source_out, speed,
                            volume, opacity, transform_props, content_props, audio_props,
                            linked_clip_id, audio_stream_index, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            payload["linked_right_clip_id"],
                            timeline_id,
                            l_left_clip["track_id"],
                            l_left_clip["source_media_id"],
                            l_left_clip["candidate_id"] if "candidate_id" in l_left_clip.keys() else None,
                            l_left_clip["clip_type"],
                            f"{l_left_clip['name']} (Part 2)",
                            split_t,
                            orig_l_end,
                            orig_l_sin + (split_t - float(l_left_clip["timeline_start"])) * l_speed,
                            orig_l_sout,
                            l_speed,
                            float(l_left_clip["volume"]),
                            float(l_left_clip["opacity"]),
                            l_left_clip["transform_props"],
                            l_left_clip["content_props"],
                            l_left_clip["audio_props"],
                            payload["right_clip_id"],
                            int(l_left_clip["audio_stream_index"]) if "audio_stream_index" in l_left_clip.keys() else 0,
                            now,
                            now,
                        ),
                    )

        elif cmd_type == CommandType.DUPLICATE_CLIP.value:
            pass

        elif cmd_type == CommandType.UPDATE_CLIP_PROPS.value:
            state = payload["state"]
            conn.execute(
                """
                UPDATE timeline_clips
                SET name = ?, speed = ?, volume = ?, opacity = ?,
                    transform_props = ?, content_props = ?, audio_props = ?, video_props = ?, motion_props = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    state["name"],
                    state["speed"],
                    state["volume"],
                    state["opacity"],
                    json.dumps(state["transform_props"]),
                    json.dumps(state["content_props"]),
                    json.dumps(state["audio_props"]),
                    json.dumps(state.get("video_props") or {}),
                    json.dumps(state.get("motion_props") or {}),
                    now,
                    payload["clip_id"],
                ),
            )

        elif cmd_type == CommandType.ADD_TRANSITION.value:
            st = payload["state"]
            conn.execute(
                """
                INSERT INTO timeline_transitions (
                    id, timeline_id, track_id, from_clip_id, to_clip_id,
                    transition_type, duration_seconds, alignment, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    st["id"], st["timeline_id"], st["track_id"], st["from_clip_id"], st["to_clip_id"],
                    st["transition_type"], st["duration_seconds"], st["alignment"], st["created_at"], now,
                ),
            )

        elif cmd_type == CommandType.UPDATE_TRANSITION.value:
            st = payload["state"]
            conn.execute(
                """
                UPDATE timeline_transitions
                SET transition_type = ?, duration_seconds = ?, alignment = ?, updated_at = ?
                WHERE id = ?
                """,
                (st["transition_type"], st["duration_seconds"], st["alignment"], now, payload["transition_id"]),
            )

        elif cmd_type == CommandType.DELETE_TRANSITION.value:
            conn.execute("DELETE FROM timeline_transitions WHERE id = ?", (payload["transition_id"],))

        elif cmd_type == CommandType.LINK_CLIPS.value:
            conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (payload["clip_b_id"], now, payload["clip_a_id"]))
            conn.execute("UPDATE timeline_clips SET linked_clip_id = ?, updated_at = ? WHERE id = ?", (payload["clip_a_id"], now, payload["clip_b_id"]))

        elif cmd_type == CommandType.UNLINK_CLIP.value:
            conn.execute("UPDATE timeline_clips SET linked_clip_id = NULL, updated_at = ? WHERE id = ?", (now, payload["clip_id"]))
            if payload.get("linked_clip_id"):
                conn.execute("UPDATE timeline_clips SET linked_clip_id = NULL, updated_at = ? WHERE id = ?", (now, payload["linked_clip_id"]))

        elif cmd_type == CommandType.RIPPLE_DELETE_CLIP.value:
            for c_id in payload.get("deleted_clip_ids", []):
                conn.execute("DELETE FROM timeline_clips WHERE id = ?", (c_id,))
            for sc in payload.get("shifted_clips", []):
                conn.execute(
                    "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                    (sc["timeline_start"], sc["timeline_end"], now, sc["clip_id"]),
                )

        elif cmd_type == CommandType.RIPPLE_TRIM_CLIP.value:
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                WHERE id = ?
                """,
                (payload["timeline_start"], payload["timeline_end"], payload["source_in"], payload["source_out"], now, payload["clip_id"]),
            )
            if payload.get("linked_clip_id") and "linked_timeline_start" in payload:
                conn.execute(
                    """
                    UPDATE timeline_clips
                    SET timeline_start = ?, timeline_end = ?, source_in = ?, source_out = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (payload["linked_timeline_start"], payload["linked_timeline_end"], payload["linked_source_in"], payload["linked_source_out"], now, payload["linked_clip_id"]),
                )
            for sc in payload.get("shifted_clips", []):
                conn.execute(
                    "UPDATE timeline_clips SET timeline_start = ?, timeline_end = ?, updated_at = ? WHERE id = ?",
                    (sc["timeline_start"], sc["timeline_end"], now, sc["clip_id"]),
                )

        elif cmd_type in (
            CommandType.ADD_KEYFRAME.value,
            CommandType.UPDATE_KEYFRAME.value,
            CommandType.DELETE_KEYFRAME.value,
            CommandType.APPLY_MOTION_PRESET.value,
        ):
            conn.execute(
                "UPDATE timeline_clips SET motion_props = ?, updated_at = ? WHERE id = ?",
                (json.dumps(payload["motion_props"]), now, payload["clip_id"]),
            )

        elif cmd_type == CommandType.SET_SPEED_CURVE.value:
            conn.execute(
                "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                (payload["timeline_end"], json.dumps(payload["motion_props"]), now, payload["clip_id"]),
            )
            if payload.get("linked_clip_id") and payload.get("new_linked_state"):
                st = payload["new_linked_state"]
                conn.execute(
                    "UPDATE timeline_clips SET timeline_end = ?, motion_props = ?, updated_at = ? WHERE id = ?",
                    (st["timeline_end"], json.dumps(st["motion_props"]), now, payload["linked_clip_id"]),
                )
