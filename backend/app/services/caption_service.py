"""Caption and Subtitle Styler service coordinating transcript-to-caption generation,
preset styling, block merging/splitting, and sidecar export.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.timeline import (
    CaptionAnimationPreset,
    CaptionPresetModel,
    ClipType,
    ContentProps,
    GenerateCaptionsRequest,
    TimelineClip,
    TimelineRecord,
    TimelineTrack,
    TrackSubtype,
    TrackType,
    WordTiming,
)
from app.services.caption_engine import CaptionEngine
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_service import TimelineService
from app.services.word_timing_service import condition_word_timings

logger = logging.getLogger("zezedit.caption.service")


class CaptionService:
    """Manages caption track generation, style presets, block merging, and sidecars."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.timeline_service = TimelineService(settings=self.settings, db_path=self.db_path)
        self.timeline_commands = TimelineCommandService(settings=self.settings, db_path=self.db_path)
        self.caption_engine = CaptionEngine()

    def list_caption_presets(self) -> List[CaptionPresetModel]:
        """Fetch all available caption style presets from the database."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM caption_style_presets ORDER BY is_system_preset DESC, name ASC").fetchall()
            presets: List[CaptionPresetModel] = []
            for r in rows:
                presets.append(
                    CaptionPresetModel(
                        id=r["id"],
                        name=r["name"],
                        font_family=r["font_family"],
                        font_size=int(r["font_size"]),
                        font_weight=r["font_weight"],
                        color=r["color"],
                        highlight_color=r["highlight_color"],
                        outline_color=r["outline_color"],
                        outline_width=float(r["outline_width"]),
                        shadow_color=r["shadow_color"],
                        shadow_depth=float(r["shadow_depth"]),
                        alignment=r["alignment"],
                        margin_v=int(r["margin_v"]),
                        animation_preset=r["animation_preset"],
                        is_system_preset=bool(r["is_system_preset"]),
                    )
                )
            return presets

    def get_caption_preset(self, preset_id: str) -> CaptionPresetModel:
        """Fetch a single caption preset by id."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM caption_style_presets WHERE id = ?", (preset_id,)).fetchone()
            if not row:
                raise NotFoundError(f"Caption preset '{preset_id}' not found.")
            return CaptionPresetModel(
                id=row["id"],
                name=row["name"],
                font_family=row["font_family"],
                font_size=int(row["font_size"]),
                font_weight=row["font_weight"],
                color=row["color"],
                highlight_color=row["highlight_color"],
                outline_color=row["outline_color"],
                outline_width=float(row["outline_width"]),
                shadow_color=row["shadow_color"],
                shadow_depth=float(row["shadow_depth"]),
                alignment=row["alignment"],
                margin_v=int(row["margin_v"]),
                animation_preset=row["animation_preset"],
                is_system_preset=bool(row["is_system_preset"]),
            )

    def generate_caption_track_from_transcript(
        self,
        timeline_id: str,
        request: GenerateCaptionsRequest,
        executed_by: str = "user",
    ) -> Tuple[TimelineTrack, List[TimelineClip]]:
        """Generate a dedicated caption track populated with speech-synchronized caption blocks."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            tl = conn.execute("SELECT * FROM timelines WHERE id = ?", (timeline_id,)).fetchone()
            if not tl:
                raise NotFoundError(f"Timeline '{timeline_id}' not found.")

            # Resolve source media asset id
            source_media_id = request.source_media_id
            if not source_media_id:
                # Find primary video clip in timeline
                v_clip = conn.execute(
                    """
                    SELECT tc.source_media_id FROM timeline_clips tc
                    JOIN timeline_tracks tt ON tt.id = tc.track_id
                    WHERE tc.timeline_id = ? AND tt.track_type = 'video' AND tc.source_media_id IS NOT NULL
                    ORDER BY tc.timeline_start ASC LIMIT 1
                    """,
                    (timeline_id,),
                ).fetchone()
                if v_clip:
                    source_media_id = v_clip["source_media_id"]

            if not source_media_id:
                raise ValidationError("No source media asset found to generate captions from.")

            # Load transcript segments for this media asset
            segments = conn.execute(
                """
                SELECT * FROM transcript_segments
                WHERE media_asset_id = ?
                ORDER BY start_time ASC
                """,
                (source_media_id,),
            ).fetchall()

            if not segments:
                raise ValidationError(f"No speech transcript found for media asset '{source_media_id}'. Run video analysis first.")

            # Load selected style preset
            preset: Optional[CaptionPresetModel] = None
            if request.preset_id:
                try:
                    preset = self.get_caption_preset(request.preset_id)
                except NotFoundError:
                    preset = None

            font_family = preset.font_family if preset else "Inter"
            font_size = preset.font_size if preset else 48
            font_weight = preset.font_weight if preset else "bold"
            color = preset.color if preset else "#FFFFFF"
            highlight_color = preset.highlight_color if preset else "#FFD700"
            outline_color = preset.outline_color if preset else "#000000"
            outline_width = preset.outline_width if preset else 2.0
            shadow_color = preset.shadow_color if preset else "#000000"
            shadow_depth = preset.shadow_depth if preset else 1.5
            alignment = preset.alignment if preset else "center"
            margin_v = preset.margin_v if preset else 150
            anim = request.animation_preset or (
                CaptionAnimationPreset(preset.animation_preset) if preset else CaptionAnimationPreset.KARAOKE_HIGHLIGHT
            )

            # Create or find dedicated caption track
            existing_cap_track = conn.execute(
                """
                SELECT * FROM timeline_tracks
                WHERE timeline_id = ? AND track_type = 'overlay' AND track_subtype = 'caption'
                ORDER BY track_order ASC LIMIT 1
                """,
                (timeline_id,),
            ).fetchone()

            now = datetime.now(timezone.utc).isoformat()
            if existing_cap_track:
                track_id = existing_cap_track["id"]
            else:
                track_id = f"tr_{uuid.uuid4().hex[:12]}"
                max_order = conn.execute(
                    "SELECT COALESCE(MAX(track_order), -1) FROM timeline_tracks WHERE timeline_id = ?",
                    (timeline_id,),
                ).fetchone()[0]
                conn.execute(
                    """
                    INSERT INTO timeline_tracks (
                        id, timeline_id, name, track_type, track_subtype, track_order,
                        is_visible, is_muted, is_locked, height, volume, pan, is_solo,
                        ducking_enabled, ducking_target_db, ducking_source_track_id,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, 0, 0, 64, 1.0, 0.0, 0, 0, -12.0, NULL, ?, ?)
                    """,
                    (
                        track_id,
                        timeline_id,
                        request.track_name,
                        TrackType.OVERLAY.value,
                        TrackSubtype.CAPTION.value,
                        max_order + 1,
                        now,
                        now,
                    ),
                )

            # Condition words across all segments
            conditioned_words_media: List[Dict[str, Any]] = []
            for seg in segments:
                words_raw = []
                if seg["words_json"]:
                    try:
                        words_raw = json.loads(seg["words_json"])
                    except Exception:
                        words_raw = []

                if not words_raw:
                    # Synthetic fallback
                    seg_text = seg["text"].strip()
                    tokens = seg_text.split()
                    st = float(seg["start_time"])
                    et = float(seg["end_time"])
                    dur = max(0.5, et - st)
                    dt = dur / max(1, len(tokens))
                    for idx, tok in enumerate(tokens):
                        words_raw.append({
                            "word": tok,
                            "start": st + (idx * dt),
                            "end": min(et, st + ((idx + 1) * dt)),
                            "probability": 1.0,
                        })

                # Condition word timings with the 80ms target rule
                cond_res = condition_word_timings(
                    words_raw,
                    segment_start=float(seg["start_time"]),
                    segment_end=float(seg["end_time"]),
                )
                for cw in cond_res.words:
                    conditioned_words_media.append(cw.to_dict())

            # Check if video clips exist on this timeline for this source media
            video_clips = conn.execute(
                """
                SELECT timeline_start, timeline_end, source_in, source_out FROM timeline_clips
                WHERE timeline_id = ? AND source_media_id = ? AND clip_type = 'video'
                ORDER BY timeline_start ASC
                """,
                (timeline_id, source_media_id),
            ).fetchall()

            max_words = max(3, min(12, request.max_words_per_line))
            all_chunks: List[List[Dict[str, Any]]] = []

            if video_clips:
                for v_clip in video_clips:
                    v_sin = float(v_clip["source_in"])
                    v_sout = float(v_clip["source_out"])
                    v_tstart = float(v_clip["timeline_start"])
                    delta = v_tstart - v_sin

                    # Filter words falling in this clip range
                    clip_words: List[Dict[str, Any]] = []
                    for w in conditioned_words_media:
                        if w["start"] >= v_sin - 0.05 and w["end"] <= v_sout + 0.15:
                            offset_w = dict(w)
                            offset_w["start"] = max(0.0, round(w["start"] + delta, 3))
                            offset_w["end"] = max(offset_w["start"] + 0.04, round(w["end"] + delta, 3))
                            clip_words.append(offset_w)

                    # Chunk words for this clip
                    curr_chunk: List[Dict[str, Any]] = []
                    for cw in clip_words:
                        curr_chunk.append(cw)
                        w_text = cw["word"]
                        has_end_punct = w_text.endswith((".", "!", "?", "।", ":"))
                        if len(curr_chunk) >= max_words or has_end_punct:
                            all_chunks.append(curr_chunk)
                            curr_chunk = []
                    if curr_chunk:
                        all_chunks.append(curr_chunk)
            else:
                # No video clips on timeline: chunk directly across all media words
                curr_chunk: List[Dict[str, Any]] = []
                for cw in conditioned_words_media:
                    curr_chunk.append(cw)
                    w_text = cw["word"]
                    has_end_punct = w_text.endswith((".", "!", "?", "।", ":"))
                    if len(curr_chunk) >= max_words or has_end_punct:
                        all_chunks.append(curr_chunk)
                        curr_chunk = []
                if curr_chunk:
                    all_chunks.append(curr_chunk)

            # Insert caption clips
            created_clips: List[TimelineClip] = []
            for c_idx, chunk in enumerate(all_chunks):
                if not chunk:
                    continue

                chunk_st = float(chunk[0]["start"])
                chunk_et = float(chunk[-1]["end"])
                if chunk_et <= chunk_st:
                    chunk_et = chunk_st + 0.5

                full_text = " ".join(w["word"] for w in chunk)
                clip_id = f"cl_cap_{uuid.uuid4().hex[:10]}"

                word_timings = [
                    WordTiming(
                        word=w["word"],
                        start=w["start"],
                        end=w["end"],
                        probability=w.get("probability", 1.0),
                        is_estimated=w.get("is_estimated", False),
                        conditioning_reason=w.get("conditioning_reason"),
                    )
                    for w in chunk
                ]

                c_props = ContentProps(
                    text=full_text,
                    font_family=font_family,
                    font_size=font_size,
                    font_weight=font_weight,
                    color=color,
                    highlight_color=highlight_color,
                    outline_color=outline_color,
                    outline_width=outline_width,
                    shadow_color=shadow_color,
                    shadow_depth=shadow_depth,
                    alignment=alignment,
                    margin_v=margin_v,
                    animation_preset=anim,
                    preset_id=request.preset_id,
                    words=word_timings,
                )

                conn.execute(
                    """
                    INSERT INTO timeline_clips (
                        id, timeline_id, track_id, source_media_id, candidate_id, clip_type,
                        name, timeline_start, timeline_end, source_in, source_out, speed,
                        volume, opacity, transform_props, content_props, audio_props,
                        linked_clip_id, audio_stream_index, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, 0.0, 0.0, 1.0, 1.0, 1.0, ?, ?, ?, NULL, 0, ?, ?)
                    """,
                    (
                        clip_id,
                        timeline_id,
                        track_id,
                        source_media_id,
                        ClipType.CAPTION.value,
                        f"Caption #{c_idx + 1}",
                        chunk_st,
                        chunk_et,
                        json.dumps({}),
                        c_props.model_dump_json(),
                        json.dumps({"fade_in": 0.0, "fade_out": 0.0, "is_muted": False}),
                        now,
                        now,
                    ),
                )

                created_clips.append(
                    TimelineClip(
                        id=clip_id,
                        timeline_id=timeline_id,
                        track_id=track_id,
                        source_media_id=source_media_id,
                        clip_type=ClipType.CAPTION,
                        name=f"Caption #{c_idx + 1}",
                        timeline_start=chunk_st,
                        timeline_end=chunk_et,
                        content_props=c_props,
                        created_at=now,
                        updated_at=now,
                    )
                )

            # Recalculate duration & bump revision
            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.execute("UPDATE timelines SET revision = revision + 1, updated_at = ? WHERE id = ?", (now, timeline_id))
            conn.commit()

            tr_row = conn.execute("SELECT * FROM timeline_tracks WHERE id = ?", (track_id,)).fetchone()
            created_track = self.timeline_service._row_to_track(tr_row, created_clips)
            return created_track, created_clips

    def merge_caption_clips(
        self,
        timeline_id: str,
        clip_ids: List[str],
        executed_by: str = "user",
    ) -> TimelineClip:
        """Merge adjacent caption clips on the same track into a single unified caption block."""
        if len(clip_ids) < 2:
            raise ValidationError("At least two caption clips are required to merge.")

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            placeholders = ",".join("?" for _ in clip_ids)
            rows = conn.execute(
                f"SELECT * FROM timeline_clips WHERE id IN ({placeholders}) AND timeline_id = ? ORDER BY timeline_start ASC",
                (*clip_ids, timeline_id),
            ).fetchall()

            if len(rows) != len(clip_ids):
                raise NotFoundError("One or more clips to merge were not found.")

            # Validate that all clips belong to the same track and are captions
            track_ids = {r["track_id"] for r in rows}
            if len(track_ids) > 1:
                raise ValidationError("Cannot merge caption clips across different tracks.")

            target_row = rows[0]
            first_clip = self.timeline_service._row_to_clip(target_row)
            merged_start = float(rows[0]["timeline_start"])
            merged_end = float(rows[-1]["timeline_end"])

            all_words: List[WordTiming] = []
            text_parts: List[str] = []

            for r in rows:
                cl = self.timeline_service._row_to_clip(r)
                props = cl.content_props
                text_parts.append(props.text)
                all_words.extend(props.words)

            merged_text = " ".join(p.strip() for p in text_parts if p.strip())
            updated_props = first_clip.content_props.model_copy(
                update={"text": merged_text, "words": all_words}
            )

            now = datetime.now(timezone.utc).isoformat()
            # Update first clip
            conn.execute(
                """
                UPDATE timeline_clips
                SET timeline_end = ?, content_props = ?, updated_at = ?
                WHERE id = ?
                """,
                (merged_end, updated_props.model_dump_json(), now, first_clip.id),
            )

            # Delete the remaining merged clips
            delete_ids = [r["id"] for r in rows[1:]]
            del_ph = ",".join("?" for _ in delete_ids)
            conn.execute(f"DELETE FROM timeline_clips WHERE id IN ({del_ph})", delete_ids)

            self.timeline_service._recalculate_timeline_duration(conn, timeline_id)
            conn.execute("UPDATE timelines SET revision = revision + 1, updated_at = ? WHERE id = ?", (now, timeline_id))
            conn.commit()

            updated_row = conn.execute("SELECT * FROM timeline_clips WHERE id = ?", (first_clip.id,)).fetchone()
            return self.timeline_service._row_to_clip(updated_row)

    def export_sidecar(
        self,
        timeline_id: str,
        format_type: str = "srt",
        track_id: Optional[str] = None,
    ) -> str:
        """Export timeline captions directly as an SRT or WebVTT sidecar text string."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            query = "SELECT * FROM timeline_clips WHERE timeline_id = ? AND clip_type = 'caption'"
            params: List[Any] = [timeline_id]
            if track_id:
                query += " AND track_id = ?"
                params.append(track_id)
            query += " ORDER BY timeline_start ASC"

            rows = conn.execute(query, params).fetchall()
            clips = [self.timeline_service._row_to_clip(r) for r in rows]

            if not clips:
                # If no ClipType.CAPTION clips, also check ClipType.TEXT
                query_fallback = query.replace("clip_type = 'caption'", "clip_type = 'text'")
                rows = conn.execute(query_fallback, params).fetchall()
                clips = [self.timeline_service._row_to_clip(r) for r in rows]

            if format_type.lower() == "vtt" or format_type.lower() == "webvtt":
                return self.caption_engine.generate_webvtt_from_timeline_clips(clips, word_level=True)
            return self.caption_engine.generate_srt_from_timeline_clips(clips)
