"""Universal Searchable Moment Index, Multi-Source Pooling & Entity Overrides (ZE-2.1, ZE-2.2, ZE-2.3).

Reuses existing migration 0050 tables (`scene_narrative_metadata` and `narrative_characters`)
without duplicating video analysis or requiring schema changes.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.narrative_taxonomy import (
    ACTION_TAXONOMY,
    EMOTION_TAXONOMY,
    GENRE_TAXONOMY,
)


class MomentSearchRequest(BaseModel):
    """Query cached scene_narrative_metadata across one or multiple videos."""

    media_asset_ids: List[str] = Field(min_length=1)
    query: Optional[str] = None
    emotion: Optional[str] = None
    action: Optional[str] = None
    genre: Optional[str] = None
    character_key: Optional[str] = None
    min_motion: float = Field(default=0.0, ge=0.0)
    min_duration: float = Field(default=0.0, ge=0.0)
    limit: int = Field(default=50, ge=1, le=200)


class MomentIndexEntry(BaseModel):
    id: str
    media_asset_id: str
    analysis_run_id: str
    scene_index: int
    start_time: float
    end_time: float
    duration: float
    motion_score: float
    camera_shot: str
    character_count: int
    interaction_mode: str
    character_ids: List[str] = Field(default_factory=list)
    emotions: Dict[str, float] = Field(default_factory=dict)
    actions: Dict[str, float] = Field(default_factory=dict)
    genres: Dict[str, float] = Field(default_factory=dict)
    summary_text: str = ""
    relevance_score: float = 0.0


class EntityAppearance(BaseModel):
    scene_index: int
    start_time: float
    end_time: float
    camera_shot: str
    interaction_mode: str
    summary_text: str = ""


class EntityTimelineItem(BaseModel):
    id: str
    character_key: str
    display_name: str
    appearance_count: int
    dominant_speaker: Optional[str] = None
    thumbnail_path: Optional[str] = None
    first_seen_time: float
    last_seen_time: float
    excluded: bool = False
    appearances: List[EntityAppearance] = Field(default_factory=list)


class EntityOverrideRequest(BaseModel):
    """Manual correction action for uncertain character/entity clustering."""

    action: str  # "rename" | "merge" | "exclude" | "restore"
    character_key: str
    display_name: Optional[str] = None
    target_character_key: Optional[str] = None


class UniversalMomentIndexService:
    """Provides multi-source moment search and entity timeline/override operations."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file

    def get_taxonomy_catalog(self) -> Dict[str, List[Dict[str, Any]]]:
        """Expose all registered universal emotions, actions, and genres."""
        return {
            "emotions": [
                {"key": s.key, "description": s.description, "keywords": list(s.keywords)}
                for s in EMOTION_TAXONOMY.values()
            ],
            "actions": [
                {"key": s.key, "description": s.description, "keywords": list(s.keywords)}
                for s in ACTION_TAXONOMY.values()
            ],
            "genres": [
                {"key": s.key, "description": s.description, "keywords": list(s.keywords)}
                for s in GENRE_TAXONOMY.values()
            ],
        }

    def search_moments(self, req: MomentSearchRequest) -> List[MomentIndexEntry]:
        """Search cached narrative scenes across 1 or multiple media assets."""
        ids = [m.strip() for m in req.media_asset_ids if m and m.strip()]
        if not ids:
            raise ValidationError("At least one media_asset_id is required.")
        placeholders = ",".join("?" for _ in ids)

        q_toks = [t for t in (req.query or "").lower().split() if t]
        emo_filter = (req.emotion or "").strip().lower()
        act_filter = (req.action or "").strip().lower()
        gen_filter = (req.genre or "").strip().lower()
        char_filter = (req.character_key or "").strip()

        results: List[MomentIndexEntry] = []
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"""
                SELECT * FROM scene_narrative_metadata
                WHERE media_asset_id IN ({placeholders})
                  AND motion_score >= ?
                ORDER BY media_asset_id, start_time ASC
                """,
                (*ids, req.min_motion),
            ).fetchall()

        for row in rows:
            start = float(row["start_time"])
            end = float(row["end_time"])
            dur = max(0.0, end - start)
            if dur < req.min_duration:
                continue

            try:
                signals = json.loads(row["signals_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                signals = {}
            try:
                char_ids = [str(c) for c in json.loads(row["character_ids_json"] or "[]")]
            except (TypeError, json.JSONDecodeError):
                char_ids = []

            emotions = {str(k): float(v) for k, v in (signals.get("emotions") or {}).items()}
            actions = {str(k): float(v) for k, v in (signals.get("actions") or {}).items()}
            genres = {str(k): float(v) for k, v in (signals.get("genres") or {}).items()}
            summary = str(row["summary_text"] or "")

            if emo_filter and emotions.get(emo_filter, 0.0) <= 0.0:
                continue
            if act_filter and actions.get(act_filter, 0.0) <= 0.0:
                continue
            if gen_filter and genres.get(gen_filter, 0.0) <= 0.0:
                continue
            if char_filter and char_filter not in char_ids:
                continue

            # Score relevance across matched signals, motion, and query tokens
            score = min(1.0, float(row["motion_score"]) * 0.35)
            if emo_filter:
                score += emotions.get(emo_filter, 0.0) * 0.45
            if act_filter:
                score += actions.get(act_filter, 0.0) * 0.45
            if gen_filter:
                score += genres.get(gen_filter, 0.0) * 0.35
            if q_toks:
                haystack = f"{summary} {' '.join(emotions)} {' '.join(actions)} {' '.join(genres)}".lower()
                hits = sum(1 for tok in q_toks if tok in haystack)
                if hits == 0:
                    continue
                score += (hits / len(q_toks)) * 0.5

            results.append(
                MomentIndexEntry(
                    id=str(row["id"]),
                    media_asset_id=str(row["media_asset_id"]),
                    analysis_run_id=str(row["analysis_run_id"]),
                    scene_index=int(row["scene_index"]),
                    start_time=round(start, 3),
                    end_time=round(end, 3),
                    duration=round(dur, 3),
                    motion_score=round(float(row["motion_score"]), 4),
                    camera_shot=str(row["camera_shot"] or "medium"),
                    character_count=int(row["character_count"] or 0),
                    interaction_mode=str(row["interaction_mode"] or "scenery"),
                    character_ids=char_ids,
                    emotions=emotions,
                    actions=actions,
                    genres=genres,
                    summary_text=summary,
                    relevance_score=round(score, 4),
                )
            )

        results.sort(key=lambda r: (r.relevance_score, r.motion_score), reverse=True)
        return results[: req.limit]

    def get_entity_timeline(self, media_asset_id: str) -> List[EntityTimelineItem]:
        """Build recurring entity timeline from narrative_characters + scene_narrative_metadata."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            chars = conn.execute(
                """
                SELECT * FROM narrative_characters
                WHERE media_asset_id = ?
                ORDER BY appearance_count DESC, first_seen_time ASC
                """,
                (media_asset_id,),
            ).fetchall()
            scenes = conn.execute(
                """
                SELECT scene_index, start_time, end_time, camera_shot,
                       interaction_mode, character_ids_json, summary_text
                FROM scene_narrative_metadata
                WHERE media_asset_id = ?
                ORDER BY start_time ASC
                """,
                (media_asset_id,),
            ).fetchall()

        appearances_by_key: Dict[str, List[EntityAppearance]] = {}
        for sc in scenes:
            try:
                cids = [str(c) for c in json.loads(sc["character_ids_json"] or "[]")]
            except (TypeError, json.JSONDecodeError):
                cids = []
            app = EntityAppearance(
                scene_index=int(sc["scene_index"]),
                start_time=round(float(sc["start_time"]), 3),
                end_time=round(float(sc["end_time"]), 3),
                camera_shot=str(sc["camera_shot"] or "medium"),
                interaction_mode=str(sc["interaction_mode"] or "solo"),
                summary_text=str(sc["summary_text"] or ""),
            )
            for key in cids:
                appearances_by_key.setdefault(key, []).append(app)

        items: List[EntityTimelineItem] = []
        for ch in chars:
            ck = str(ch["character_key"])
            try:
                desc = json.loads(ch["descriptor_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                desc = {}
            apps = appearances_by_key.get(ck, [])
            items.append(
                EntityTimelineItem(
                    id=str(ch["id"]),
                    character_key=ck,
                    display_name=str(desc.get("display_name") or ck),
                    appearance_count=int(ch["appearance_count"] or len(apps)),
                    dominant_speaker=ch["dominant_speaker"],
                    thumbnail_path=ch["thumbnail_path"],
                    first_seen_time=round(float(ch["first_seen_time"] or 0.0), 3),
                    last_seen_time=round(float(ch["last_seen_time"] or 0.0), 3),
                    excluded=bool(desc.get("excluded", False)),
                    appearances=apps,
                )
            )
        return items

    def apply_entity_override(
        self,
        media_asset_id: str,
        req: EntityOverrideRequest,
    ) -> List[EntityTimelineItem]:
        """Manually rename, merge, exclude, or restore a character/entity cluster."""
        action = (req.action or "").strip().lower()
        if action not in {"rename", "merge", "exclude", "restore"}:
            raise ValidationError(f"Unsupported entity override action '{req.action}'.")

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            src = conn.execute(
                "SELECT * FROM narrative_characters WHERE media_asset_id = ? AND character_key = ?",
                (media_asset_id, req.character_key),
            ).fetchone()
            if not src:
                raise NotFoundError(f"Entity '{req.character_key}' not found for media '{media_asset_id}'.")

            try:
                src_desc = json.loads(src["descriptor_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                src_desc = {}

            if action == "rename":
                new_name = (req.display_name or "").strip()
                if not new_name:
                    raise ValidationError("display_name is required for rename.")
                src_desc["display_name"] = new_name
                conn.execute(
                    "UPDATE narrative_characters SET descriptor_json = ? WHERE id = ?",
                    (json.dumps(src_desc), src["id"]),
                )
            elif action == "exclude":
                src_desc["excluded"] = True
                conn.execute(
                    "UPDATE narrative_characters SET descriptor_json = ? WHERE id = ?",
                    (json.dumps(src_desc), src["id"]),
                )
            elif action == "restore":
                src_desc["excluded"] = False
                conn.execute(
                    "UPDATE narrative_characters SET descriptor_json = ? WHERE id = ?",
                    (json.dumps(src_desc), src["id"]),
                )
            elif action == "merge":
                target_key = (req.target_character_key or "").strip()
                if not target_key or target_key == req.character_key:
                    raise ValidationError("A distinct target_character_key is required for merge.")
                tgt = conn.execute(
                    "SELECT * FROM narrative_characters WHERE media_asset_id = ? AND character_key = ?",
                    (media_asset_id, target_key),
                ).fetchone()
                if not tgt:
                    raise NotFoundError(f"Target entity '{target_key}' not found for media '{media_asset_id}'.")

                # Remap scene references from src -> target (deduplicated)
                scenes = conn.execute(
                    "SELECT id, character_ids_json FROM scene_narrative_metadata WHERE media_asset_id = ?",
                    (media_asset_id,),
                ).fetchall()
                for sc in scenes:
                    try:
                        cids = [str(c) for c in json.loads(sc["character_ids_json"] or "[]")]
                    except (TypeError, json.JSONDecodeError):
                        continue
                    if req.character_key in cids:
                        updated = list(dict.fromkeys(target_key if c == req.character_key else c for c in cids))
                        conn.execute(
                            "UPDATE scene_narrative_metadata SET character_ids_json = ? WHERE id = ?",
                            (json.dumps(updated), sc["id"]),
                        )

                new_count = int(tgt["appearance_count"] or 0) + int(src["appearance_count"] or 0)
                first_t = min(float(tgt["first_seen_time"] or 0.0), float(src["first_seen_time"] or 0.0))
                last_t = max(float(tgt["last_seen_time"] or 0.0), float(src["last_seen_time"] or 0.0))
                conn.execute(
                    """
                    UPDATE narrative_characters
                    SET appearance_count = ?, first_seen_time = ?, last_seen_time = ?
                    WHERE id = ?
                    """,
                    (new_count, first_t, last_t, tgt["id"]),
                )
                src_desc["excluded"] = True
                src_desc["merged_into"] = target_key
                conn.execute(
                    "UPDATE narrative_characters SET descriptor_json = ? WHERE id = ?",
                    (json.dumps(src_desc), src["id"]),
                )

            conn.commit()

        return self.get_entity_timeline(media_asset_id)


# ---------------------------------------------------------------------------
# ZE-15.2: CPU-Fast Action-Impact Peak Window Extractor
# ---------------------------------------------------------------------------

def find_action_impact_peak(
    video_path: Path,
    start_time: float,
    end_time: float,
    *,
    window_sec: float = 0.85,
    sample_fps: float = 10.0,
    ffmpeg_path: str = "ffmpeg",
    max_scan_sec: float = 12.0,
) -> Tuple[float, float, float]:
    """Locate the highest-impact sub-second window inside [start_time, end_time].

    Decodes a tiny 128x72 grayscale pipe at 10fps via FFmpeg and scores each step by:
        impact = 0.55 * motion_mad + 0.30 * abs(luma_delta) + 0.15 * abs(contrast_delta)
    Returns (best_in, best_out, peak_offset_sec_from_start) with 35% wind-up / 65% payoff.
    """
    s_t = max(0.0, float(start_time))
    e_t = max(s_t + 0.1, float(end_time))
    clip_dur = e_t - s_t
    use_dur = min(clip_dur, max(0.25, float(window_sec)))
    if clip_dur <= use_dur + 0.08 or not video_path.exists():
        return round(s_t, 3), round(s_t + use_dur, 3), round(use_dur * 0.35, 3)

    scan_dur = min(clip_dur, max(1.0, float(max_scan_sec)))
    fw, fh = 128, 72
    cmd = [
        ffmpeg_path, "-v", "error",
        "-ss", f"{s_t:.3f}",
        "-t", f"{scan_dur:.3f}",
        "-i", str(video_path),
        "-an",
        "-vf", f"fps={sample_fps:.2f},scale={fw}:{fh}",
        "-f", "rawvideo", "-pix_fmt", "gray",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=20)
    except Exception:
        return round(s_t, 3), round(s_t + use_dur, 3), round(use_dur * 0.35, 3)

    frame_bytes = fw * fh
    raw = res.stdout
    n_frames = len(raw) // frame_bytes
    if n_frames < 3:
        return round(s_t, 3), round(s_t + use_dur, 3), round(use_dur * 0.35, 3)

    prev = np.frombuffer(raw[:frame_bytes], dtype=np.uint8).astype(np.float32)
    prev_luma = float(np.mean(prev))
    prev_std = float(np.std(prev))

    best_score = -1.0
    best_idx = 1
    for i in range(1, n_frames):
        cur = np.frombuffer(raw[i * frame_bytes:(i + 1) * frame_bytes], dtype=np.uint8).astype(np.float32)
        cur_luma = float(np.mean(cur))
        cur_std = float(np.std(cur))
        motion_mad = float(np.mean(np.abs(cur - prev)))
        luma_d = abs(cur_luma - prev_luma)
        std_d = abs(cur_std - prev_std)
        score = 0.55 * motion_mad + 0.30 * luma_d + 0.15 * std_d
        if score > best_score:
            best_score = score
            best_idx = i
        prev, prev_luma, prev_std = cur, cur_luma, cur_std

    peak_offset = best_idx / sample_fps
    desired_in = s_t + max(0.0, peak_offset - use_dur * 0.35)
    best_in = max(s_t, min(e_t - use_dur, desired_in))
    best_out = best_in + use_dur
    return round(best_in, 3), round(best_out, 3), round(peak_offset, 3)


def extract_peak_subclip_bounds(
    video_path: Path,
    entry: MomentIndexEntry,
    target_dur_sec: float,
    *,
    ffmpeg_path: str = "ffmpeg",
) -> Tuple[float, float, float]:
    """Convenience wrapper returning (best_in, best_out, peak_offset_sec) for a MomentIndexEntry."""
    return find_action_impact_peak(
        video_path,
        entry.start_time,
        entry.end_time,
        window_sec=target_dur_sec,
        ffmpeg_path=ffmpeg_path,
    )
