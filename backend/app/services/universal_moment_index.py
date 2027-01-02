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
    limit: int = Field(default=50, ge=1, le=1000)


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
    # ZE-26.1: Optional Phase 25 anime action / flash / flow / 50ms audio telemetry enrichment
    anime_action_score: Optional[float] = None
    camera_pan_suspect: bool = False
    flash_timestamps: List[float] = Field(default_factory=list)
    audio_impact_timestamps: List[float] = Field(default_factory=list)
    lighting_burst_timestamps: List[float] = Field(default_factory=list)


def load_anime_action_telemetry(
    conn: sqlite3.Connection,
    media_asset_ids: List[str],
    *,
    analysis_run_id: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """Load saved Phase 25 anime_action_telemetry dicts keyed by media_asset_id."""
    ids = [str(m).strip() for m in media_asset_ids if m and str(m).strip()]
    if not ids:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    try:
        conn.row_factory = sqlite3.Row
        if analysis_run_id:
            rows = conn.execute(
                "SELECT media_asset_id, stage_details_json FROM analysis_runs WHERE id = ?",
                (analysis_run_id,),
            ).fetchall()
        else:
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"""
                SELECT media_asset_id, stage_details_json FROM analysis_runs
                WHERE media_asset_id IN ({placeholders}) AND status = 'completed'
                ORDER BY created_at DESC
                """,
                ids,
            ).fetchall()
        for r in rows:
            mid = str(r["media_asset_id"])
            if mid in out:
                continue
            try:
                details = json.loads(r["stage_details_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                details = {}
            tel = details.get("anime_action_telemetry")
            if isinstance(tel, dict) and tel:
                out[mid] = tel
    except Exception:
        return {}
    return out


def summarize_interval_anime_telemetry(
    start_time: float,
    end_time: float,
    telemetry: Optional[Dict[str, Any]],
    *,
    scene_index: Optional[int] = None,
) -> Dict[str, Any]:
    """Summarize Phase 25 impact/flash/sakuga/50ms-audio evidence inside [start_time, end_time].

    Separates uniform camera pans (`directional_coherence >= 0.85` with zero shake, flashes, bursts,
    or audio impacts) from real action peaks so dialogue panning shots are suppressed.
    """
    if not telemetry or not isinstance(telemetry, dict):
        return {
            "has_telemetry": False,
            "flash_timestamps": [],
            "audio_impact_timestamps": [],
            "lighting_burst_timestamps": [],
            "sakuga_max": 0.0,
            "optical_flow_speed": 0.0,
            "camera_shake_score": 0.0,
            "scene_weight": 0.0,
            "anime_action_score": 0.0,
            "camera_pan_suspect": False,
            "best_peak_timestamp": None,
        }

    s0 = float(start_time)
    s1 = float(end_time)
    span = max(0.5, s1 - s0)

    flashes = [
        round(float(t), 3)
        for t in (telemetry.get("flash_timestamps") or [])
        if s0 <= float(t) <= s1
    ]
    aud_hits = [
        round(float(t), 3)
        for t in (telemetry.get("audio_peak_timestamps") or [])
        if s0 <= float(t) <= s1
    ]

    bursts = []
    burst_peaks: List[float] = []
    burst_peak_val = 0.0
    for b in (telemetry.get("lighting_bursts") or []):
        if not isinstance(b, dict):
            continue
        bs = float(b.get("start_time", 0.0) or 0.0)
        be = float(b.get("end_time", 0.0) or 0.0)
        if be >= s0 and bs <= s1:
            bursts.append(b)
            pk = float(b.get("peak_timestamp", (bs + be) * 0.5) or 0.0)
            if s0 <= pk <= s1:
                burst_peaks.append(round(pk, 3))
            burst_peak_val = max(burst_peak_val, float(b.get("peak_intensity", 0.0) or 0.0))

    sakuga_max = 0.0
    flow_speed_max = 0.0
    shake_max = 0.0
    best_sakuga_peak: Optional[float] = None
    best_sakuga_combined = -1.0
    pan_suspect = False
    has_chaotic_or_shaky = False
    for w in (telemetry.get("sakuga_windows") or []):
        if not isinstance(w, dict):
            continue
        ws = float(w.get("start_time", 0.0) or 0.0)
        we = float(w.get("end_time", 0.0) or 0.0)
        if we >= s0 and ws <= s1:
            sk = float(w.get("sakuga_motion_score", 0.0) or 0.0)
            fl = float(w.get("optical_flow_speed", 0.0) or 0.0)
            sh = float(w.get("camera_shake_score", 0.0) or 0.0)
            coh = float(w.get("directional_coherence", 0.0) or 0.0)
            sakuga_max = max(sakuga_max, sk)
            flow_speed_max = max(flow_speed_max, fl)
            shake_max = max(shake_max, sh)
            comb = 0.55 * sk + 0.30 * fl + 0.15 * sh
            if comb > best_sakuga_combined:
                best_sakuga_combined = comb
                pk = float(w.get("peak_timestamp", (ws + we) * 0.5) or 0.0)
                if s0 <= pk <= s1:
                    best_sakuga_peak = round(pk, 3)
            if w.get("flow_refined") and coh >= 0.85 and sh < 0.08:
                pan_suspect = True
            elif sh >= 0.08 or (w.get("flow_refined") and coh < 0.72):
                has_chaotic_or_shaky = True

    weights_map = telemetry.get("scene_action_weights") or {}
    scene_w = 0.0
    if scene_index is not None and str(scene_index) in weights_map:
        scene_w = float(weights_map.get(str(scene_index)) or 0.0)

    # Pure smooth pan without flashes, bursts, or audio hits is likely a camera pan over dialogue
    pure_camera_pan = bool(
        pan_suspect
        and not has_chaotic_or_shaky
        and not flashes
        and not bursts
        and not aud_hits
    )

    flash_score = min(1.0, max(burst_peak_val, len(flashes) / max(1.0, span * 0.5)))
    aud_score = min(1.0, len(aud_hits) / max(1.0, span * 0.65))
    sakuga_blend = max(sakuga_max, 0.65 * sakuga_max + 0.35 * flow_speed_max)

    raw_score = (
        0.34 * sakuga_blend
        + 0.28 * flash_score
        + 0.24 * aud_score
        + 0.14 * max(scene_w, shake_max)
    )
    if scene_w > 0.0:
        raw_score = max(raw_score, scene_w * 0.85)
    if pure_camera_pan:
        raw_score *= 0.35

    best_peak: Optional[float] = None
    if flashes and aud_hits:
        # Closest flash + 50ms audio collision = ideal AMV impact anchor
        best_pair = min(
            ((f_t, min(abs(f_t - a_t) for a_t in aud_hits)) for f_t in flashes),
            key=lambda x: x[1],
        )
        best_peak = best_pair[0]
    elif flashes:
        best_peak = flashes[len(flashes) // 2]
    elif burst_peaks:
        best_peak = burst_peaks[len(burst_peaks) // 2]
    elif best_sakuga_peak is not None:
        best_peak = best_sakuga_peak
    elif aud_hits:
        best_peak = aud_hits[len(aud_hits) // 2]

    return {
        "has_telemetry": True,
        "flash_timestamps": flashes,
        "audio_impact_timestamps": aud_hits,
        "lighting_burst_timestamps": burst_peaks,
        "sakuga_max": round(sakuga_max, 4),
        "optical_flow_speed": round(flow_speed_max, 4),
        "camera_shake_score": round(shake_max, 4),
        "scene_weight": round(scene_w, 4),
        "anime_action_score": round(min(1.0, max(0.0, raw_score)), 4),
        "camera_pan_suspect": pure_camera_pan,
        "best_peak_timestamp": best_peak,
    }


def enrich_moment_with_telemetry(
    entry: MomentIndexEntry,
    telemetry: Optional[Dict[str, Any]],
) -> MomentIndexEntry:
    """Attach Phase 25 telemetry metrics onto a MomentIndexEntry non-destructively."""
    summary = summarize_interval_anime_telemetry(
        entry.start_time,
        entry.end_time,
        telemetry,
        scene_index=entry.scene_index,
    )
    if not summary["has_telemetry"]:
        return entry

    entry.anime_action_score = summary["anime_action_score"]
    entry.camera_pan_suspect = summary["camera_pan_suspect"]
    entry.flash_timestamps = summary["flash_timestamps"]
    entry.audio_impact_timestamps = summary["audio_impact_timestamps"]
    entry.lighting_burst_timestamps = summary["lighting_burst_timestamps"]

    if summary["camera_pan_suspect"] and entry.motion_score > 0.45:
        # Damp raw pixel-diff score when dense optical flow confirms a smooth camera pan
        entry.motion_score = round(entry.motion_score * 0.45, 4)
    elif summary["anime_action_score"] >= 0.42:
        entry.motion_score = round(max(entry.motion_score, summary["anime_action_score"]), 4)
        if summary["anime_action_score"] > float(entry.actions.get("physical_action_combat", 0.0)):
            entry.actions["physical_action_combat"] = summary["anime_action_score"]
    return entry


def find_telemetry_impact_peak(
    entry: MomentIndexEntry,
    target_dur_sec: float,
) -> Optional[Tuple[float, float, float]]:
    """O(1) peak subclip finder using saved Phase 25 flash/burst/audio timestamps."""
    clip_dur = max(0.1, float(entry.end_time) - float(entry.start_time))
    use_dur = min(clip_dur, max(0.25, float(target_dur_sec)))
    candidates: List[float] = []
    flashes = list(entry.flash_timestamps or [])
    auds = list(entry.audio_impact_timestamps or [])
    bursts = list(entry.lighting_burst_timestamps or [])
    if flashes and auds:
        best_f = min(flashes, key=lambda f_t: min(abs(f_t - a_t) for a_t in auds))
        candidates.append(best_f)
    elif flashes:
        candidates.append(flashes[len(flashes) // 2])
    elif bursts:
        candidates.append(bursts[len(bursts) // 2])
    elif auds:
        candidates.append(auds[len(auds) // 2])
    if not candidates:
        return None

    peak_ts = max(entry.start_time, min(entry.end_time, float(candidates[0])))
    if clip_dur <= use_dur + 0.08:
        return round(entry.start_time, 3), round(entry.end_time, 3), round(max(0.0, peak_ts - entry.start_time), 3)

    desired_in = peak_ts - use_dur * 0.35
    best_in = max(entry.start_time, min(entry.end_time - use_dur, desired_in))
    best_out = best_in + use_dur
    return round(best_in, 3), round(best_out, 3), round(max(0.0, peak_ts - best_in), 3)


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
        seen_scene_keys = set()
        telemetry_by_asset: Dict[str, Dict[str, Any]] = {}
        extra_scene_rows: List[sqlite3.Row] = []
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"""
                SELECT * FROM scene_narrative_metadata
                WHERE media_asset_id IN ({placeholders})
                ORDER BY media_asset_id, start_time ASC
                """,
                ids,
            ).fetchall()
            telemetry_by_asset = load_anime_action_telemetry(conn, ids)
            if (rows or telemetry_by_asset) and not emo_filter and not gen_filter and not char_filter and not q_toks:
                extra_scene_rows = conn.execute(
                    f"""
                    SELECT id, media_asset_id, analysis_run_id, scene_index, start_time, end_time, change_score
                    FROM video_scenes
                    WHERE media_asset_id IN ({placeholders})
                    ORDER BY media_asset_id, start_time ASC
                    """,
                    ids,
                ).fetchall()

        for row in rows:
            start = float(row["start_time"])
            end = float(row["end_time"])
            dur = max(0.0, end - start)
            if dur < req.min_duration:
                continue

            mid = str(row["media_asset_id"])
            sc_idx = int(row["scene_index"])
            seen_scene_keys.add((mid, sc_idx))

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

            entry = MomentIndexEntry(
                id=str(row["id"]),
                media_asset_id=mid,
                analysis_run_id=str(row["analysis_run_id"]),
                scene_index=sc_idx,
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
            )
            entry = enrich_moment_with_telemetry(entry, telemetry_by_asset.get(mid))
            if entry.motion_score < req.min_motion and (entry.anime_action_score or 0.0) < req.min_motion:
                continue

            if emo_filter and entry.emotions.get(emo_filter, 0.0) <= 0.0:
                continue
            if act_filter and entry.actions.get(act_filter, 0.0) <= 0.0:
                continue
            if gen_filter and entry.genres.get(gen_filter, 0.0) <= 0.0:
                continue
            if char_filter and char_filter not in char_ids:
                continue

            # Score relevance across matched signals, motion, Phase 25 telemetry, and query tokens
            score = min(1.0, float(entry.motion_score) * 0.35)
            if entry.anime_action_score is not None:
                score += float(entry.anime_action_score) * 0.45
            if entry.camera_pan_suspect:
                score *= 0.50
            if emo_filter:
                score += entry.emotions.get(emo_filter, 0.0) * 0.45
            if act_filter:
                score += entry.actions.get(act_filter, 0.0) * 0.45
            if gen_filter:
                score += entry.genres.get(gen_filter, 0.0) * 0.35
            if q_toks:
                haystack = f"{summary} {' '.join(entry.emotions)} {' '.join(entry.actions)} {' '.join(entry.genres)}".lower()
                hits = sum(1 for tok in q_toks if tok in haystack)
                if hits == 0:
                    continue
                score += (hits / len(q_toks)) * 0.5

            entry.relevance_score = round(score, 4)
            results.append(entry)

        # ZE-26.1 / ZE-29.6: Surface un-indexed video_scenes whether telemetry exists or not
        # (prevents partial scene_narrative_metadata runs like 36/336 from dropping 89% of the episode).
        for row in extra_scene_rows:
            mid = str(row["media_asset_id"])
            sc_idx = int(row["scene_index"])
            if (mid, sc_idx) in seen_scene_keys:
                continue
            start = float(row["start_time"])
            end = float(row["end_time"])
            dur = max(0.0, end - start)
            if dur < max(0.25, req.min_duration):
                continue

            base_chg = float(row["change_score"] or 0.3)
            tel = telemetry_by_asset.get(mid)
            if tel:
                summary = summarize_interval_anime_telemetry(start, end, tel, scene_index=sc_idx)
                a_score = float(summary["anime_action_score"])
                if summary["camera_pan_suspect"] or a_score < 0.38:
                    continue
                motion = round(max(base_chg, a_score), 4)
                if motion < req.min_motion:
                    continue
                actions = {"physical_action_combat": a_score}
                if summary["flash_timestamps"] or summary["lighting_burst_timestamps"]:
                    actions["explosion_impact"] = round(max(a_score * 0.85, 0.4), 4)
                if act_filter and actions.get(act_filter, 0.0) <= 0.0:
                    continue
                entry = MomentIndexEntry(
                    id=str(row["id"]),
                    media_asset_id=mid,
                    analysis_run_id=str(row["analysis_run_id"]),
                    scene_index=sc_idx,
                    start_time=round(start, 3),
                    end_time=round(end, 3),
                    duration=round(dur, 3),
                    motion_score=motion,
                    camera_shot="medium",
                    character_count=0,
                    interaction_mode="action",
                    actions=actions,
                    genres={"action": a_score},
                    summary_text=f"High-action scene {sc_idx + 1} ({start:.1f}s-{end:.1f}s)",
                    relevance_score=round(motion * 0.35 + a_score * 0.55, 4),
                    anime_action_score=a_score,
                    camera_pan_suspect=False,
                    flash_timestamps=summary["flash_timestamps"],
                    audio_impact_timestamps=summary["audio_impact_timestamps"],
                    lighting_burst_timestamps=summary["lighting_burst_timestamps"],
                )
                results.append(entry)
            else:
                # ZE-29.6 fallback: keep un-indexed video_scenes visible when Phase 25 telemetry is absent
                motion = round(max(0.0, min(1.0, base_chg)), 4)
                if motion < req.min_motion:
                    continue
                actions = {}
                genres: Dict[str, float] = {}
                interaction_mode = "unknown"
                if motion >= 0.48:
                    actions["physical_action_combat"] = motion
                    genres["action"] = motion
                    interaction_mode = "action"
                else:
                    genres["ambient"] = 0.35
                if act_filter and actions.get(act_filter, 0.0) <= 0.0:
                    continue
                if emo_filter:
                    continue
                if gen_filter and genres.get(gen_filter, 0.0) <= 0.0:
                    continue
                if q_toks:
                    continue
                entry = MomentIndexEntry(
                    id=str(row["id"]),
                    media_asset_id=mid,
                    analysis_run_id=str(row["analysis_run_id"]),
                    scene_index=sc_idx,
                    start_time=round(start, 3),
                    end_time=round(end, 3),
                    duration=round(dur, 3),
                    motion_score=motion,
                    camera_shot="medium",
                    character_count=0,
                    interaction_mode=interaction_mode,
                    actions=actions,
                    genres=genres,
                    summary_text=f"Scene {sc_idx + 1} ({start:.1f}s-{end:.1f}s)",
                    relevance_score=round(motion * 0.55, 4),
                    anime_action_score=None,
                    camera_pan_suspect=False,
                )
                results.append(entry)

        results.sort(key=lambda r: (r.relevance_score, r.anime_action_score or 0.0, r.motion_score), reverse=True)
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
