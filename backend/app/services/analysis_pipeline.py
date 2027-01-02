"""Orchestrates multi-stage video analysis: audio, whisper, dialogue, scenes, visual frames & vision."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.storage import StorageLayout
from app.core.errors import NotFoundError, ProcessingError, MediaFileMissingError, StorageQuotaExceededError
from app.db.connection import sqlite_session
from app.services.audio_extractor import (
    analyze_audio_prosody,
    analyze_audio_transients,
    extract_audio_16k_mono,
    inspect_audio_stream,
    AudioMetadata,
)
from app.services.anime_action_analyzer import (
    analyze_anime_visual_and_sakuga,
    analyze_anime_visual_events,
    analyze_sakuga_motion,
    compute_scene_action_weights,
    detect_op_ed_windows,
)
from app.services.frame_sampler import (
    SampledFrame,
    SampledSceneStrip,
    sample_analysis_frames,
    sample_shot_aware_strips,
)
from app.services.character_reid import CharacterReIDEngine, PersistentCharacter
from app.services.narrative_graph import NarrativeBeatNode, NarrativeEdge, NarrativeGraphEngine, build_narrative_node
from app.services.narrative_taxonomy import classify_text_signals, infer_interaction_mode
from app.services.scene_detector import detect_scenes_ffmpeg, DetectedScene
from app.services.speech_segmentation import assign_acoustic_speakers, segment_dialogue_turns
from app.services.subject_tracker import SubjectTracker
from app.services.transcription import (
    TranscriptionResult,
    WhisperTranscriber,
    resolve_transcription_language,
)
from app.services.visual_understanding import OllamaVisionAnalyzer, VisualObservation
from app.services.jobs import JobOrchestrator, is_job_paused, wait_if_paused
from app.services.storage import StorageService

logger = logging.getLogger("zezedit.analysis_pipeline")


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


@asynccontextmanager
async def _heartbeat_ticker(
    job_id: Optional[str],
    stage_name: str,
    orchestrator: Optional[JobOrchestrator],
    last_progress_check: Optional[Callable[[], float]] = None,
    max_inactive_seconds: float = 300.0,
    max_stage_seconds: float = 600.0,
):
    """Keep active worker heartbeat ticking periodically during heavy synchronous thread tasks.
    Halts heartbeats if worker thread makes zero progress for longer than max_inactive_seconds,
    preventing infinite heartbeats from masking a deadlocked worker thread.
    Paused time is excluded cleanly so multi-minute pauses never trip timeouts.
    """
    if not job_id or not orchestrator:
        yield
        return
    stop_event = asyncio.Event()
    start_mono = time.monotonic()
    paused_accum = 0.0
    last_tick_mono = start_mono

    async def _ticker():
        nonlocal paused_accum, last_tick_mono
        while not stop_event.is_set():
            try:
                await asyncio.sleep(4.0)
                if stop_event.is_set():
                    break
                now_m = time.monotonic()
                dt_m = max(0.0, now_m - last_tick_mono)
                last_tick_mono = now_m
                if is_job_paused(job_id, getattr(orchestrator, "db_path", None)):
                    paused_accum += dt_m
                    continue
                elapsed = max(0.0, (now_m - start_mono) - paused_accum)
                if last_progress_check is not None:
                    last_act = last_progress_check()
                    silence_from = last_act if last_act > 0.0 else start_mono
                    silence_dur = max(0.0, (now_m - silence_from) - paused_accum)
                    if silence_dur > max_inactive_seconds:
                        logger.warning(
                            "Worker progress inactive for %.1fs (>%.0fs limit) in stage '%s'; halting heartbeat ticker to allow watchdog detection.",
                            silence_dur,
                            max_inactive_seconds,
                            stage_name,
                        )
                        break
                else:
                    if elapsed > max_stage_seconds:
                        logger.warning(
                            "Stage '%s' exceeded max duration limit of %.0fs; halting heartbeat ticker to allow watchdog detection.",
                            stage_name,
                            max_stage_seconds,
                        )
                        break
                orchestrator.record_heartbeat(
                    job_id,
                    stage=stage_name,
                    stage_details={"last_heartbeat": _now_utc(), "stage": stage_name},
                )
            except Exception:
                pass

    task = asyncio.create_task(_ticker())
    try:
        yield
    finally:
        stop_event.set()
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass


def compute_source_signature(media_path: Path) -> str:
    """Compute lightweight, deterministic signature of source media file.

    Evaluates size + mtime + first 64KB sha256 checksum without reading full movie into memory.
    """
    if not media_path.exists():
        return "missing"
    try:
        st = media_path.stat()
        hasher = hashlib.sha256()
        with open(media_path, "rb") as f:
            chunk = f.read(65536)
            hasher.update(chunk)
        return f"{st.st_size}:{int(st.st_mtime)}:{hasher.hexdigest()[:16]}"
    except Exception as exc:
        logger.warning("Failed to compute signature for %s: %s", media_path, exc)
        return "unreadable"


class VideoAnalysisPipeline:
    """Coordinates modular video analysis stages with persistent job tracking and stage-aware caching."""

    def __init__(self, settings: Optional[Settings] = None, db_path: Optional[Path] = None) -> None:
        self.settings = settings or get_settings()
        layout = StorageLayout.from_root(self.settings.storage_root)
        self.storage_root = layout.root
        self.db_path = db_path or layout.db_file
        self.transcriber = WhisperTranscriber(
            model_size=getattr(self.settings, "whisper_model_size", "tiny"),
            device="cpu",
            compute_type="int8",
        )
        self.vision_analyzer = OllamaVisionAnalyzer()
        self.subject_tracker = SubjectTracker(ffmpeg_path=self.settings.ffmpeg_path)
        self.jobs = JobOrchestrator(self.settings, self.db_path)
        self.job_orchestrator = self.jobs

    def _clone_analysis_run(
        self,
        conn: sqlite3.Connection,
        source_run_id: str,
        target_asset_id: str,
        target_project_id: str,
        stored_file_id: Optional[str],
        source_signature: str,
        profile: str,
        config_dict: Dict[str, Any],
    ) -> str:
        """Clone all analysis data from an existing completed run into a new completed run record for a deduplicated asset."""
        now = _now_utc()
        target_run_id = f"run_{uuid.uuid4().hex[:12]}"

        # 1. Fetch source stage_details_json and add shared caching metadata
        src_run = conn.execute("SELECT stage_details_json FROM analysis_runs WHERE id = ?", (source_run_id,)).fetchone()
        src_stage: Dict[str, Any] = {}
        if src_run and src_run[0]:
            try:
                src_stage = json.loads(src_run[0])
            except Exception:
                src_stage = {}
        src_stage["cached_from_shared_media"] = True
        src_stage["shared_from_run_id"] = source_run_id
        src_stage["shared_stored_file_id"] = stored_file_id

        # 2. Insert target analysis_runs record
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, media_asset_id, project_id, status, profile, config_json,
                progress_pct, current_stage, error_message, started_at, completed_at,
                created_at, updated_at, job_id, source_signature, stage_details_json, checkpoint_data_json, stored_file_id
            ) VALUES (?, ?, ?, 'completed', ?, ?, 100.0, 'completed', NULL, ?, ?, ?, ?, NULL, ?, ?, NULL, ?)
            """,
            (
                target_run_id,
                target_asset_id,
                target_project_id,
                profile,
                json.dumps(config_dict),
                now,
                now,
                now,
                now,
                source_signature,
                json.dumps(src_stage),
                stored_file_id,
            ),
        )

        # 3. Clone audio_analysis
        src_aud = conn.execute("SELECT * FROM audio_analysis WHERE analysis_run_id = ?", (source_run_id,)).fetchone()
        if src_aud:
            aud_id = f"aud_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO audio_analysis (
                    id, analysis_run_id, media_asset_id, has_audio, sample_rate, channels,
                    codec_name, bit_rate, duration_seconds, speech_density, silence_intervals_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aud_id,
                    target_run_id,
                    target_asset_id,
                    src_aud[3],
                    src_aud[4],
                    src_aud[5],
                    src_aud[6],
                    src_aud[7],
                    src_aud[8],
                    src_aud[9],
                    src_aud[10],
                    now,
                ),
            )

        # 4. Clone video_scenes
        src_scenes = conn.execute("SELECT * FROM video_scenes WHERE analysis_run_id = ?", (source_run_id,)).fetchall()
        scene_id_map: Dict[int, str] = {}
        old_scene_id_to_new: Dict[str, str] = {}
        for sc in src_scenes:
            new_sc_id = f"scene_{uuid.uuid4().hex[:12]}"
            old_scene_id_to_new[str(sc[0])] = new_sc_id
            scene_id_map[sc[3]] = new_sc_id  # map scene_index -> new_sc_id
            conn.execute(
                """
                INSERT INTO video_scenes (
                    id, analysis_run_id, media_asset_id, scene_index, start_time,
                    end_time, representative_timestamp, thumbnail_path, change_score, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_sc_id,
                    target_run_id,
                    target_asset_id,
                    sc[3],
                    sc[4],
                    sc[5],
                    sc[6],
                    sc[7],
                    sc[8],
                    now,
                ),
            )

        # 5. Clone transcript_segments
        src_segs = conn.execute("SELECT * FROM transcript_segments WHERE analysis_run_id = ?", (source_run_id,)).fetchall()
        for seg in src_segs:
            new_seg_id = f"seg_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO transcript_segments (
                    id, analysis_run_id, media_asset_id, start_time, end_time,
                    text, language, confidence, words_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_seg_id,
                    target_run_id,
                    target_asset_id,
                    seg[3],
                    seg[4],
                    seg[5],
                    seg[6],
                    seg[7],
                    seg[8],
                    now,
                ),
            )

        # 6. Clone speech_turns
        src_turns = conn.execute("SELECT * FROM speech_turns WHERE analysis_run_id = ?", (source_run_id,)).fetchall()
        for turn in src_turns:
            new_turn_id = f"turn_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO speech_turns (
                    id, analysis_run_id, media_asset_id, start_time, end_time,
                    speaker_label, text, segment_ids_json, turn_type, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_turn_id,
                    target_run_id,
                    target_asset_id,
                    turn[3],
                    turn[4],
                    turn[5],
                    turn[6],
                    turn[7],
                    turn[8],
                    now,
                ),
            )

        # 7. Clone sampled_frames (remap scene_id to cloned scene)
        src_frames = conn.execute("SELECT * FROM sampled_frames WHERE analysis_run_id = ?", (source_run_id,)).fetchall()
        old_frame_id_to_new: Dict[str, str] = {}
        for fr in src_frames:
            new_fr_id = f"frame_{uuid.uuid4().hex[:12]}"
            old_frame_id_to_new[str(fr[0])] = new_fr_id
            remapped_scene_id = old_scene_id_to_new.get(str(fr[5]), fr[5]) if fr[5] is not None else None
            conn.execute(
                """
                INSERT INTO sampled_frames (
                    id, analysis_run_id, media_asset_id, timestamp, frame_path,
                    scene_id, width, height, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_fr_id,
                    target_run_id,
                    target_asset_id,
                    fr[3],
                    fr[4],
                    remapped_scene_id,
                    fr[6],
                    fr[7],
                    now,
                ),
            )

        # 8. Clone visual_observations (remap frame_id to cloned frame)
        src_obs = conn.execute("SELECT * FROM visual_observations WHERE analysis_run_id = ?", (source_run_id,)).fetchall()
        for ob in src_obs:
            new_ob_id = f"obs_{uuid.uuid4().hex[:12]}"
            remapped_frame_id = old_frame_id_to_new.get(str(ob[4]), ob[4]) if ob[4] is not None else None
            conn.execute(
                """
                INSERT INTO visual_observations (
                    id, analysis_run_id, media_asset_id, timestamp, frame_id,
                    category, description, provider_model, confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_ob_id,
                    target_run_id,
                    target_asset_id,
                    ob[3],
                    remapped_frame_id,
                    ob[5],
                    ob[6],
                    ob[7],
                    ob[8],
                    now,
                ),
            )

        # 9. Clone multimodal narrative tables (scene_narrative_metadata, narrative_characters, narrative_scene_edges)
        try:
            src_meta = conn.execute(
                "SELECT scene_id, scene_index, start_time, end_time, strip_path, motion_score, camera_shot, "
                "character_count, interaction_mode, character_ids_json, signals_json, prosody_json, summary_text "
                "FROM scene_narrative_metadata WHERE analysis_run_id = ?",
                (source_run_id,),
            ).fetchall()
            for mr in src_meta:
                remapped_sid = old_scene_id_to_new.get(str(mr[0]), scene_id_map.get(mr[1])) if mr[0] is not None else scene_id_map.get(mr[1])
                conn.execute(
                    """
                    INSERT INTO scene_narrative_metadata (
                        id, analysis_run_id, media_asset_id, scene_id, scene_index, start_time, end_time,
                        strip_path, motion_score, camera_shot, character_count, interaction_mode,
                        character_ids_json, signals_json, prosody_json, summary_text, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"smeta_{uuid.uuid4().hex[:12]}",
                        target_run_id,
                        target_asset_id,
                        remapped_sid,
                        mr[1], mr[2], mr[3], mr[4], mr[5], mr[6],
                        mr[7], mr[8], mr[9], mr[10], mr[11], mr[12],
                        now,
                    ),
                )
        except Exception as exc:
            logger.debug("Skipping scene_narrative_metadata clone: %s", exc)

        try:
            src_chars = conn.execute(
                "SELECT character_key, appearance_count, dominant_speaker, descriptor_json, "
                "thumbnail_path, first_seen_time, last_seen_time "
                "FROM narrative_characters WHERE analysis_run_id = ?",
                (source_run_id,),
            ).fetchall()
            for cr in src_chars:
                conn.execute(
                    """
                    INSERT INTO narrative_characters (
                        id, analysis_run_id, media_asset_id, character_key, appearance_count,
                        dominant_speaker, descriptor_json, thumbnail_path, first_seen_time, last_seen_time, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"nchar_{uuid.uuid4().hex[:12]}",
                        target_run_id,
                        target_asset_id,
                        cr[0], cr[1], cr[2], cr[3], cr[4], cr[5], cr[6],
                        now,
                    ),
                )
        except Exception as exc:
            logger.debug("Skipping narrative_characters clone: %s", exc)

        try:
            src_edges = conn.execute(
                "SELECT source_scene_index, target_scene_index, character_continuity, causal_topic_score, "
                "emotion_arc_score, total_coherence, is_coherent, relation_reason "
                "FROM narrative_scene_edges WHERE analysis_run_id = ?",
                (source_run_id,),
            ).fetchall()
            for er in src_edges:
                conn.execute(
                    """
                    INSERT INTO narrative_scene_edges (
                        id, analysis_run_id, media_asset_id, source_scene_index, target_scene_index,
                        character_continuity, causal_topic_score, emotion_arc_score, total_coherence,
                        is_coherent, relation_reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"nedge_{uuid.uuid4().hex[:12]}",
                        target_run_id,
                        target_asset_id,
                        er[0], er[1], er[2], er[3], er[4], er[5], er[6], er[7],
                        now,
                    ),
                )
        except Exception as exc:
            logger.debug("Skipping narrative_scene_edges clone: %s", exc)

        return target_run_id

    def create_analysis_run(
        self,
        media_asset_id: str,
        project_id: Optional[str] = None,
        profile: str = "balanced",
        config: Optional[Dict[str, Any]] = None,
        force_reanalysis: bool = False,
    ) -> str:
        """Create a pending analysis run record and persistent job or return an existing completed run."""
        now = _now_utc()
        config_dict = config or {}

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = None
            # Verify asset exists
            if project_id:
                asset_row = conn.execute(
                    """
                    SELECT id, project_id, storage_path, duration_seconds, availability_status, stored_file_id, sha256
                    FROM media_assets WHERE id = ? AND project_id = ?
                    """,
                    (media_asset_id, project_id),
                ).fetchone()
            else:
                asset_row = conn.execute(
                    """
                    SELECT id, project_id, storage_path, duration_seconds, availability_status, stored_file_id, sha256
                    FROM media_assets WHERE id = ?
                    """,
                    (media_asset_id,),
                ).fetchone()

            if not asset_row:
                err = f"Media asset '{media_asset_id}' not found" + (f" in project '{project_id}'." if project_id else ".")
                raise NotFoundError(err)

            eff_project_id = asset_row[1]
            media_path = Path(asset_row[2])
            avail_status = asset_row[4]
            stored_file_id = asset_row[5]
            sha256_hash = asset_row[6]

            # Enforce missing / inaccessible media protection (P1.7)
            if avail_status == "missing" or not media_path.exists():
                raise MediaFileMissingError(
                    f"Media asset '{media_asset_id}' source file is missing or inaccessible on disk.",
                    details={
                        "media_asset_id": media_asset_id,
                        "storage_path": str(media_path),
                        "availability_status": avail_status,
                    },
                )

            # Enforce storage quota check before initiating analysis (P1.9)
            storage_service = StorageService(self.settings)
            quota_ok, quota_reason = storage_service.check_quota_for_operation("temp", 50 * 1024 * 1024)
            if not quota_ok:
                raise StorageQuotaExceededError(
                    quota_reason or "Temporary storage quota exceeded for video analysis.",
                    details={"media_asset_id": media_asset_id},
                )

            source_sig = compute_source_signature(media_path)

            # Check for existing completed run if force_reanalysis is False (ZEZ-029 Stage-Aware Caching)
            if not force_reanalysis and source_sig != "missing":
                existing_run = conn.execute(
                    """
                    SELECT id, job_id FROM analysis_runs
                    WHERE media_asset_id = ? AND status = 'completed' AND source_signature = ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (media_asset_id, source_sig),
                ).fetchone()

                if existing_run:
                    # Verify that underlying artifacts exist in database
                    has_scenes = conn.execute(
                        "SELECT COUNT(*) FROM video_scenes WHERE analysis_run_id = ?",
                        (existing_run[0],),
                    ).fetchone()[0] > 0
                    has_audio = conn.execute(
                        "SELECT COUNT(*) FROM audio_analysis WHERE analysis_run_id = ?",
                        (existing_run[0],),
                    ).fetchone()[0] > 0

                    if has_scenes or has_audio:
                        logger.info(
                            "Found valid cached completed analysis run %s (sig=%s) for asset %s",
                            existing_run[0],
                            source_sig,
                            media_asset_id,
                        )
                        return existing_run[0]

            # Canonical Shared Media Deduplication Awareness (P1.8)
            if not force_reanalysis and (stored_file_id or sha256_hash):
                shared_candidate = None
                if stored_file_id:
                    shared_candidate = conn.execute(
                        """
                        SELECT a.id, a.media_asset_id, a.profile, a.source_signature
                        FROM analysis_runs a
                        JOIN media_assets m ON a.media_asset_id = m.id
                        WHERE m.stored_file_id = ? AND a.status = 'completed' AND a.media_asset_id != ?
                        ORDER BY a.created_at DESC LIMIT 1
                        """,
                        (stored_file_id, media_asset_id),
                    ).fetchone()

                if not shared_candidate and sha256_hash:
                    shared_candidate = conn.execute(
                        """
                        SELECT a.id, a.media_asset_id, a.profile, a.source_signature
                        FROM analysis_runs a
                        JOIN media_assets m ON a.media_asset_id = m.id
                        WHERE m.sha256 = ? AND a.status = 'completed' AND a.media_asset_id != ?
                        ORDER BY a.created_at DESC LIMIT 1
                        """,
                        (sha256_hash, media_asset_id),
                    ).fetchone()

                if shared_candidate:
                    source_run_id = shared_candidate[0]
                    target_run_id = self._clone_analysis_run(
                        conn=conn,
                        source_run_id=source_run_id,
                        target_asset_id=media_asset_id,
                        target_project_id=eff_project_id,
                        stored_file_id=stored_file_id,
                        source_signature=source_sig,
                        profile=profile or shared_candidate[2],
                        config_dict=config_dict,
                    )
                    logger.info(
                        "Reused canonical shared analysis run %s for asset %s (target run %s, stored_file_id: %s)",
                        source_run_id,
                        media_asset_id,
                        target_run_id,
                        stored_file_id,
                    )
                    return target_run_id

            # Check for existing active (running, pending, queued) run to prevent duplicate executions
            active_run = conn.execute(
                """
                SELECT id FROM analysis_runs
                WHERE media_asset_id = ? AND status IN ('running', 'pending', 'queued')
                ORDER BY created_at DESC LIMIT 1
                """,
                (media_asset_id,),
            ).fetchone()
            if active_run:
                logger.info(
                    "Reusing existing active analysis run %s for asset %s",
                    active_run[0],
                    media_asset_id,
                )
                return active_run[0]

            # Create persistent job in JobOrchestrator
            job_record = self.jobs.create_job(
                job_type="media_analysis",
                project_id=eff_project_id,
                priority=150,
                input_config={
                    "media_asset_id": media_asset_id,
                    "profile": profile,
                    "force_reanalysis": force_reanalysis,
                    "source_signature": source_sig,
                    "stored_file_id": stored_file_id,
                },
            )

            run_id = f"run_{uuid.uuid4().hex[:12]}"
            stage_details = {
                "stage": "queued",
                "stage_pct": 0.0,
                "overall_pct": 0.0,
                "completed_units": 0,
                "total_units": 100,
                "cached_stages": [],
                "warnings": [],
            }

            conn.execute(
                """
                INSERT INTO analysis_runs (
                    id, media_asset_id, project_id, status, profile, config_json,
                    progress_pct, current_stage, error_message, started_at, completed_at,
                    created_at, updated_at, job_id, source_signature, stage_details_json, checkpoint_data_json, stored_file_id
                ) VALUES (?, ?, ?, 'pending', ?, ?, 0.0, 'queued', NULL, NULL, NULL, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    run_id,
                    media_asset_id,
                    eff_project_id,
                    profile,
                    json.dumps(config_dict),
                    now,
                    now,
                    job_record.id,
                    source_sig,
                    json.dumps(stage_details),
                    stored_file_id,
                ),
            )

            # Update job input_config with the created run_id
            updated_input = dict(job_record.input_config)
            updated_input["run_id"] = run_id
            conn.execute(
                "UPDATE jobs SET input_config_json = ? WHERE id = ?",
                (json.dumps(updated_input), job_record.id),
            )

        logger.info(
            "Created analysis run %s and job %s for asset %s (profile: %s, sig: %s)",
            run_id,
            job_record.id,
            media_asset_id,
            profile,
            source_sig,
        )
        return run_id

    def update_run_progress(
        self,
        run_id: str,
        status: str,
        progress_pct: float,
        current_stage: str,
        stage_details: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
        job_id: Optional[str] = None,
    ) -> None:
        """Update progress on analysis_runs and mirror state to JobOrchestrator."""
        now = _now_utc()
        pct = round(max(0.0, min(100.0, progress_pct)), 1)
        details_json = json.dumps(stage_details or {})

        with sqlite_session(self.db_path) as conn:
            cur_run = conn.execute("SELECT job_id, status FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
            # If job_id not provided, resolve from analysis_runs
            if not job_id:
                job_id = cur_run[0] if cur_run and cur_run[0] else None
            cur_status = str(cur_run[1]) if cur_run and cur_run[1] else None
            if cur_status in ("cancelled", "paused") and status == "running":
                status = cur_status

            started_at = now if status == "running" and pct <= 5.0 else None
            completed_at = now if status in ("completed", "failed", "cancelled") else None

            if started_at:
                conn.execute(
                    """
                    UPDATE analysis_runs
                    SET status = ?, progress_pct = ?, current_stage = ?, stage_details_json = ?,
                        updated_at = ?, started_at = coalesce(started_at, ?)
                    WHERE id = ?
                    """,
                    (status, pct, current_stage, details_json, now, started_at, run_id),
                )
            elif completed_at:
                conn.execute(
                    """
                    UPDATE analysis_runs
                    SET status = ?, progress_pct = ?, current_stage = ?, stage_details_json = ?,
                        error_message = ?, updated_at = ?, completed_at = ?
                    WHERE id = ?
                    """,
                    (status, pct, current_stage, details_json, error_message, now, completed_at, run_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE analysis_runs
                    SET status = ?, progress_pct = ?, current_stage = ?, stage_details_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (status, pct, current_stage, details_json, now, run_id),
                )

        # Synchronize with JobOrchestrator if linked
        if job_id:
            try:
                job = self.jobs.get_job(job_id)
                current_job_status = job.status
                if status == "running":
                    if current_job_status == "queued":
                        self.jobs.transition_job_state(
                            job_id,
                            "running",
                            progress_pct=pct,
                            stage=current_stage,
                        )
                    elif current_job_status == "running":
                        self.jobs.transition_job_state(
                            job_id,
                            "running",
                            progress_pct=pct,
                            stage=current_stage,
                        )
                elif status in ("completed", "failed", "cancelled"):
                    if current_job_status in ("running", "queued", "cancelling"):
                        self.jobs.transition_job_state(
                            job_id,
                            status,
                            progress_pct=pct,
                            stage=current_stage,
                            error_message=error_message,
                        )

                # Persist checkpoint
                self.jobs.save_checkpoint(
                    job_id=job_id,
                    stage=current_stage,
                    completed_units=int(pct),
                    total_units=100,
                    checkpoint_payload=stage_details or {},
                )
            except Exception as j_exc:
                logger.warning("Could not synchronize job %s state: %s", job_id, j_exc)

    def is_cancelled(self, run_id: str, job_id: Optional[str] = None) -> bool:
        """Check whether the run or its linked job was cancelled."""
        with sqlite_session(self.db_path) as conn:
            row = conn.execute("SELECT status, job_id FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return True
            run_status, linked_job_id = row[0], row[1]
            if run_status == "cancelled":
                return True

            target_job_id = job_id or linked_job_id
            if target_job_id:
                j_row = conn.execute("SELECT status FROM jobs WHERE id = ?", (target_job_id,)).fetchone()
                if j_row and j_row[0] in ("cancelling", "cancelled"):
                    return True
        return False

    async def _wait_if_paused_or_cancelled(self, run_id: str, job_id: Optional[str] = None) -> bool:
        """Pause cooperatively until resumed; return True if cancelled/aborted."""
        if self.is_cancelled(run_id, job_id):
            return True
        target_job_id = job_id
        if not target_job_id:
            with sqlite_session(self.db_path) as conn:
                row = conn.execute("SELECT job_id FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
                if row and row[0]:
                    target_job_id = str(row[0])
        if target_job_id:
            res = await asyncio.to_thread(
                wait_if_paused,
                target_job_id,
                self.db_path,
                0.2,
                lambda: self.is_cancelled(run_id, target_job_id),
            )
            return res != "running" or self.is_cancelled(run_id, target_job_id)
        while True:
            if self.is_cancelled(run_id, job_id):
                return True
            with sqlite_session(self.db_path) as conn:
                r = conn.execute("SELECT status FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
            if not r or r[0] != "paused":
                return False
            await asyncio.sleep(0.2)

    async def execute_analysis(self, run_id: str, job_id: Optional[str] = None) -> Dict[str, Any]:
        """Execute all modular analysis stages sequentially across full video duration."""
        start_mono = time.monotonic()
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = None
            row = conn.execute(
                """
                SELECT a.id, a.media_asset_id, a.project_id, a.profile, a.config_json, a.status,
                       m.storage_path, m.duration_seconds, m.media_type, a.job_id, a.source_signature
                FROM analysis_runs a
                JOIN media_assets m ON a.media_asset_id = m.id
                WHERE a.id = ?
                """,
                (run_id,),
            ).fetchone()

        if not row:
            raise NotFoundError(f"Analysis run {run_id} not found.")

        (
            run_id,
            asset_id,
            project_id,
            profile,
            config_json_str,
            current_status,
            storage_path_str,
            duration,
            media_type,
            linked_job_id,
            persisted_sig,
        ) = row

        effective_job_id = job_id or linked_job_id
        media_path = Path(storage_path_str)
        duration = float(duration or 0.0)
        config_dict = json.loads(config_json_str or "{}")

        # If already completed, return immediately
        if current_status == "completed":
            return {"run_id": run_id, "status": "completed", "cached": True}

        # Stage 1: Validate Source
        stage_details: Dict[str, Any] = {
            "stage": "validating_source",
            "stage_status": "in_progress",
            "stage_pct": 100.0,
            "overall_pct": 5.0,
            "completed_units": 1,
            "total_units": 1,
            "units_label": "files",
            "elapsed_seconds": round(time.monotonic() - start_mono, 2),
            "last_heartbeat": _now_utc(),
            "operation_description": "Validating media source signature and integrity",
            "cached_stages": [],
            "warnings": [],
        }
        self.update_run_progress(
            run_id, "running", 5.0, "validating_source", stage_details=stage_details, job_id=effective_job_id
        )

        if not media_path.exists():
            err_msg = f"Media file not found at {media_path}"
            self.update_run_progress(
                run_id, "failed", 0.0, "failed", error_message=err_msg, job_id=effective_job_id
            )
            raise MediaFileMissingError(err_msg, details={"run_id": run_id, "media_path": str(media_path)})

        # Enforce storage quota before heavy temporary staging
        storage_service = StorageService(self.settings)
        quota_ok, quota_reason = storage_service.check_quota_for_operation("temp", 50 * 1024 * 1024)
        if not quota_ok:
            err_msg = quota_reason or "Temporary storage quota exceeded for video analysis."
            self.update_run_progress(
                run_id, "failed", 0.0, "failed", error_message=err_msg, job_id=effective_job_id
            )
            raise StorageQuotaExceededError(err_msg, details={"run_id": run_id})

        source_signature = compute_source_signature(media_path)
        if source_signature == "unreadable":
            err_msg = f"Media file is unreadable: {media_path}"
            self.update_run_progress(
                run_id, "failed", 0.0, "failed", error_message=err_msg, job_id=effective_job_id
            )
            raise ProcessingError(err_msg)

        job_temp_dir = self.storage_root / "temp" / "analysis" / run_id
        job_temp_dir.mkdir(parents=True, exist_ok=True)
        frames_dir = self.storage_root / "analysis" / asset_id / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        scenes_dir = self.storage_root / "analysis" / asset_id / "scenes"
        scenes_dir.mkdir(parents=True, exist_ok=True)

        try:
            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 5.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Stage 2: Extract & Verify Metadata
            stage_details["stage"] = "extracting_metadata"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 10.0
            stage_details["stage_pct"] = 100.0
            stage_details["completed_units"] = 1
            stage_details["total_units"] = 1
            stage_details["units_label"] = "streams"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = "Inspecting audio/video stream container with FFprobe"
            self.update_run_progress(
                run_id, "running", 10.0, "extracting_metadata", stage_details=stage_details, job_id=effective_job_id
            )

            audio_meta = await asyncio.to_thread(inspect_audio_stream, media_path)
            if not audio_meta.has_audio:
                stage_details["warnings"].append("Source video has no audio track. Speech transcription will be skipped.")

            # Update asset duration if probe discovered more accurate length
            if audio_meta.duration_seconds > 0 and abs(duration - audio_meta.duration_seconds) > 1.0:
                duration = audio_meta.duration_seconds
                with sqlite_session(self.db_path) as conn:
                    conn.execute(
                        "UPDATE media_assets SET duration_seconds = ? WHERE id = ?",
                        (duration, asset_id),
                    )

            if duration <= 0.0:
                # Video has zero or unreadable duration
                duration = max(duration, 1.0)

            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 10.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Stage 3: Extract Audio (FFmpeg 16kHz mono WAV)
            stage_details["stage"] = "extracting_audio"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 20.0
            stage_details["stage_pct"] = 100.0
            stage_details["completed_units"] = int(duration)
            stage_details["total_units"] = int(duration)
            stage_details["units_label"] = "seconds"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = f"Demuxing audio track to 16kHz mono WAV ({duration:.1f}s)"
            self.update_run_progress(
                run_id, "running", 20.0, "extracting_audio", stage_details=stage_details, job_id=effective_job_id
            )

            audio_path = job_temp_dir / "audio_16k.wav"
            t_audio_start = time.monotonic()
            _, audio_meta = await asyncio.to_thread(
                extract_audio_16k_mono,
                media_path,
                audio_path,
                max_duration_seconds=duration,
                return_metadata=True,
            )
            audio_demux_time = round(time.monotonic() - t_audio_start, 2)
            logger.info("Audio demux for %s took %.2fs (speech_density: %.2f)", media_path.name, audio_demux_time, audio_meta.speech_density)

            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 20.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Stage 4: Speech Transcription (Faster-Whisper CPU int8 with streaming progress)
            t_trans_start = time.monotonic()
            tot_dur = max(1.0, audio_meta.duration_seconds if audio_meta.duration_seconds > 0 else duration)

            stage_details["stage"] = "transcribing_speech"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 25.0
            stage_details["stage_pct"] = 0.0
            stage_details["completed_units"] = 0.0
            stage_details["total_units"] = round(tot_dur, 1)
            stage_details["units_label"] = "seconds"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = f"Transcribing speech: 0s / {int(tot_dur)}s (0%)"
            self.update_run_progress(
                run_id, "running", 25.0, "transcribing_speech", stage_details=stage_details, job_id=effective_job_id
            )

            last_cb_time = [0.0]

            def on_transcribe_progress(current_sec: float, total_sec: float, latest_text: str) -> None:
                now_mono = time.monotonic()
                # Rate limit intermediate updates to at most once every 1.0 second unless at end
                if (now_mono - last_cb_time[0] < 1.0) and current_sec < (total_sec - 1.0):
                    return
                last_cb_time[0] = now_mono

                if wait_if_paused(effective_job_id, self.db_path, stop_check=lambda: self.is_cancelled(run_id, effective_job_id)) != "running":
                    return
                last_cb_time[0] = time.monotonic()

                if self.is_cancelled(run_id, effective_job_id):
                    return

                tot = max(total_sec, 1.0)
                cur = min(current_sec, tot)
                st_pct = min(100.0, max(0.0, (cur / tot) * 100.0))
                # Map stage (0-100%) to overall progress (25% to 55%)
                overall = round(25.0 + 30.0 * (cur / tot), 1)
                elapsed = round(time.monotonic() - start_mono, 1)
                t_in_stage = max(0.1, time.monotonic() - t_trans_start)
                rate = cur / t_in_stage if t_in_stage > 0 else 1.0
                rem_audio = max(0.0, tot - cur)
                est_rem = round(rem_audio / rate, 1) if rate > 0 else 0.0

                prog_details = {
                    "stage": "transcribing_speech",
                    "stage_status": "in_progress",
                    "overall_pct": overall,
                    "stage_pct": round(st_pct, 1),
                    "completed_units": round(cur, 1),
                    "total_units": round(tot, 1),
                    "units_label": "seconds",
                    "elapsed_seconds": elapsed,
                    "estimated_remaining_seconds": est_rem,
                    "last_heartbeat": _now_utc(),
                    "operation_description": f"Transcribing speech: {int(cur)}s / {int(tot)}s ({st_pct:.0f}%)",
                    "latest_text": latest_text[:60] if latest_text else "",
                }
                self.update_run_progress(
                    run_id, "running", overall, "transcribing_speech", stage_details=prog_details, job_id=effective_job_id
                )

            if audio_meta.has_audio and audio_meta.duration_seconds > 0.1:
                async with _heartbeat_ticker(
                    effective_job_id,
                    "transcribing_speech",
                    self.job_orchestrator,
                    last_progress_check=lambda: last_cb_time[0],
                    max_inactive_seconds=600.0,
                    max_stage_seconds=7200.0,
                ):
                    # ZE-28.6: Probe spoken audio instead of blindly trusting noisy MKV/MP4 container language tags
                    probe_lang = resolve_transcription_language(
                        audio_meta.selected_language,
                        trust_container_tag=bool(getattr(self.settings, "whisper_trust_container_language", False)),
                    )
                    transcription = await asyncio.to_thread(
                        self.transcriber.transcribe,
                        audio_path,
                        language=probe_lang,
                        beam_size=int(getattr(self.settings, "whisper_beam_size", 2)),
                        vad_filter=bool(getattr(self.settings, "whisper_vad_filter", True)),
                        progress_callback=on_transcribe_progress,
                    )
            else:
                transcription = TranscriptionResult(
                    detected_language="none",
                    language_probability=1.0,
                    duration_seconds=duration,
                    segments=[],
                )
            transcribe_time = round(time.monotonic() - t_trans_start, 2)
            logger.info(
                "Transcription complete for %s in %.2fs: %d segments (lang: %s)",
                media_path.name,
                transcribe_time,
                len(transcription.segments),
                transcription.detected_language,
            )

            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 55.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Stage 5: Speech Turn & Dialogue Segmentation
            stage_details["stage"] = "segmenting_dialogue"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 60.0
            stage_details["stage_pct"] = 100.0
            stage_details["completed_units"] = len(transcription.segments)
            stage_details["total_units"] = len(transcription.segments)
            stage_details["units_label"] = "segments"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = f"Clustering {len(transcription.segments)} segments into conversational speech turns"
            self.update_run_progress(
                run_id, "running", 60.0, "segmenting_dialogue", stage_details=stage_details, job_id=effective_job_id
            )

            turns = segment_dialogue_turns(transcription.segments)
            if audio_meta.has_audio and audio_path.exists() and turns:
                try:
                    turns = await asyncio.to_thread(assign_acoustic_speakers, turns, audio_path)
                except Exception as exc:
                    logger.warning("Acoustic speaker clustering skipped: %s", exc)

            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 60.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Stage 6: Scene Boundary Cut Detection (FFmpeg / PySceneDetect)
            stage_details["stage"] = "detecting_scenes"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 70.0
            stage_details["stage_pct"] = 100.0
            stage_details["completed_units"] = int(duration)
            stage_details["total_units"] = int(duration)
            stage_details["units_label"] = "seconds"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = "Analyzing temporal scene transitions and cuts with FFmpeg"
            self.update_run_progress(
                run_id, "running", 70.0, "detecting_scenes", stage_details=stage_details, job_id=effective_job_id
            )

            t_scene_start = time.monotonic()
            scenes: List[DetectedScene] = []
            anime_visual = None
            sakuga_motion = None
            audio_transients = None
            if media_type == "video" and duration > 0.5:
                scene_timeout = max(600.0, float(duration) * 0.75)
                anime_fps = 4.0 if profile == "fast" else (5.0 if profile == "balanced" else 6.0)
                async with _heartbeat_ticker(
                    effective_job_id, "detecting_scenes", self.job_orchestrator, max_stage_seconds=scene_timeout
                ):
                    try:
                        anime_visual, sakuga_motion = await asyncio.to_thread(
                            analyze_anime_visual_and_sakuga,
                            media_path,
                            sample_fps=anime_fps,
                            run_optical_flow=(profile != "fast"),
                        )
                    except Exception as exc:
                        logger.warning("Single-pass anime+sakuga scan skipped for %s: %s", media_path.name, exc)

                    scenes = await asyncio.to_thread(
                        detect_scenes_ffmpeg,
                        media_path,
                        duration_seconds=duration,
                        thumbnails_dir=scenes_dir,
                        flash_timestamps=(anime_visual.flash_timestamps if anime_visual else None),
                        fade_cut_timestamps=(anime_visual.fade_cut_timestamps if anime_visual else None),
                        dissolve_timestamps=(anime_visual.dissolve_timestamps if anime_visual else None),
                    )
            else:
                single_scene = DetectedScene(0, 0.0, max(duration, 1.0), max(duration / 2.0, 0.5), 0.0)
                scenes = [single_scene]
            scene_detect_time = round(time.monotonic() - t_scene_start, 2)
            logger.info("Scene detection for %s in %.2fs: %d scenes detected", media_path.name, scene_detect_time, len(scenes))

            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 70.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Compute scene-aligned audio prosody & 50ms transient/sub-bass impacts when WAV audio is available
            prosody_by_scene: Dict[int, Dict[str, Any]] = {}
            if audio_meta.has_audio and audio_path.exists():
                seg_dicts = [
                    {"start_time": float(s.start_time), "end_time": float(s.end_time), "text": str(s.text)}
                    for s in transcription.segments
                ]
                scene_windows = [(float(s.start_time), float(s.end_time)) for s in scenes] if scenes else None
                try:
                    audio_meta.prosody_windows = await asyncio.to_thread(
                        analyze_audio_prosody,
                        audio_path,
                        windows=scene_windows,
                        transcript_segments=seg_dicts,
                    )
                    if scenes and len(audio_meta.prosody_windows) == len(scenes):
                        for sc_obj, pw in zip(scenes, audio_meta.prosody_windows):
                            prosody_by_scene[sc_obj.scene_index] = pw
                except Exception as exc:
                    logger.warning("Scene audio prosody computation failed: %s", exc)
                try:
                    audio_transients = await asyncio.to_thread(
                        analyze_audio_transients,
                        audio_path,
                        window_ms=50.0,
                    )
                except Exception as exc:
                    logger.warning("Audio 50ms transient detection skipped: %s", exc)
            stage_details["audio_prosody"] = audio_meta.prosody_windows[:120]

            # Detect structural OP/ED/credits windows before weighting scenes so story fights outrank openings
            op_ed_windows: List[Dict[str, Any]] = []
            try:
                op_ed_windows = await asyncio.to_thread(
                    detect_op_ed_windows,
                    duration,
                    visual_telemetry=anime_visual,
                    sakuga_telemetry=sakuga_motion,
                    transcript_segments=transcription.segments,
                    audio_prosody=audio_meta.prosody_windows,
                    video_path=(media_path if media_type == "video" else None),
                )
                if anime_visual is not None:
                    anime_visual.op_ed_windows = op_ed_windows
            except Exception as exc:
                logger.warning("OP/ED window detection skipped: %s", exc)

            # Fuse Phase 25 telemetry into compact JSON summary + per-scene action weights
            scene_action_weights = compute_scene_action_weights(
                scenes,
                visual_telemetry=anime_visual,
                sakuga_telemetry=sakuga_motion,
                audio_transients=audio_transients,
                op_ed_windows=op_ed_windows,
            )
            # Keep full-episode scene weights (sorted by scene index, capping only extreme >600-scene videos)
            if len(scene_action_weights) > 600:
                kept_weights = dict(
                    sorted(scene_action_weights.items(), key=lambda kv: kv[1], reverse=True)[:600]
                )
            else:
                kept_weights = scene_action_weights
            stage_details["anime_action_telemetry"] = {
                "flash_timestamps": (anime_visual.flash_timestamps[:300] if anime_visual else []),
                "fade_cut_timestamps": (anime_visual.fade_cut_timestamps[:200] if anime_visual else []),
                "dissolve_timestamps": (anime_visual.dissolve_timestamps[:200] if anime_visual else []),
                "op_ed_windows": op_ed_windows,
                "impact_markers_count": (len(anime_visual.impact_markers) if anime_visual else 0),
                "lighting_bursts": ([b.to_dict() for b in anime_visual.lighting_bursts[:100]] if anime_visual else []),
                "sakuga_windows": ([w.to_dict() for w in sakuga_motion.action_windows[:80]] if sakuga_motion else []),
                "optical_flow_refined": (sakuga_motion.optical_flow_windows_refined if sakuga_motion else 0),
                "audio_peak_timestamps": (audio_transients.peak_timestamps[:300] if audio_transients else []),
                "audio_impact_count": (len(audio_transients.impact_markers) if audio_transients else 0),
                "scene_action_weights": {str(k): v for k, v in kept_weights.items()},
            }

            # Stage 7: Visual Frame & Shot-Aware Contact Strip Sampling
            stage_details["stage"] = "sampling_frames"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 80.0
            stage_details["stage_pct"] = 100.0
            stage_details["completed_units"] = len(scenes)
            stage_details["total_units"] = len(scenes)
            stage_details["units_label"] = "scenes"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = f"Extracting shot-aware contact strips across {len(scenes)} scenes"
            self.update_run_progress(
                run_id, "running", 80.0, "sampling_frames", stage_details=stage_details, job_id=effective_job_id
            )

            t_sample_start = time.monotonic()
            sampled_frames: List[SampledFrame] = []
            scene_strips: List[SampledSceneStrip] = []
            if media_type == "video" and duration > 0.5:
                max_strips = 24 if profile == "fast" else (60 if profile == "balanced" else 120)
                sample_timeout = max(300.0, float(duration) * 0.5)
                promising_focus: List[float] = [float(t.start_time) for t in turns[:16]] if turns else []
                for pw in audio_meta.prosody_windows:
                    if pw.get("energy_level") in ("intense", "explosive") or pw.get("prosody_emotions", {}).get("surprise", 0.0) >= 0.5:
                        promising_focus.append(round((float(pw["start_time"]) + float(pw["end_time"])) * 0.5, 2))
                if anime_visual:
                    for m in sorted(anime_visual.impact_markers, key=lambda x: x.intensity, reverse=True)[:12]:
                        promising_focus.append(float(m.timestamp))
                if sakuga_motion:
                    for w in sorted(sakuga_motion.action_windows, key=lambda x: x.sakuga_motion_score, reverse=True)[:12]:
                        promising_focus.append(float(w.peak_timestamp))
                if audio_transients:
                    for m in sorted(audio_transients.impact_markers, key=lambda x: x.intensity, reverse=True)[:12]:
                        promising_focus.append(float(m.timestamp))
                async with _heartbeat_ticker(
                    effective_job_id, "sampling_frames", self.job_orchestrator, max_stage_seconds=sample_timeout
                ):
                    sampled_frames, scene_strips = await asyncio.to_thread(
                        sample_shot_aware_strips,
                        media_path,
                        frames_dir,
                        scenes,
                        duration_seconds=duration,
                        max_strips=max_strips,
                        focus_timestamps=promising_focus or None,
                        action_weights=scene_action_weights or None,
                    )
            sample_time = round(time.monotonic() - t_sample_start, 2)
            logger.info(
                "Sampled %d strips (%d frames) for %s in %.2fs",
                len(scene_strips),
                len(sampled_frames),
                media_path.name,
                sample_time,
            )

            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 80.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Stage 8: Visual Understanding and Subject Tracking (Shot-aware multi-frame coverage)
            strip_budget = 12 if profile == "fast" else (36 if profile == "balanced" else 72)
            if len(scene_strips) <= strip_budget:
                target_strips = list(scene_strips)
            else:
                stride = (len(scene_strips) - 1) / float(max(1, strip_budget - 1))
                chosen_indices = sorted(set(int(round(i * stride)) for i in range(strip_budget)))
                target_strips = [scene_strips[idx] for idx in chosen_indices]

            target_frames: List[SampledFrame] = [
                st.sampled_frames[len(st.sampled_frames) // 2]
                for st in target_strips
                if st.sampled_frames
            ]

            stage_details["stage"] = "analyzing_visuals"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 85.0
            stage_details["stage_pct"] = 0.0
            stage_details["completed_units"] = 0
            stage_details["total_units"] = len(target_strips)
            stage_details["units_label"] = "scenes"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = f"Analyzing multi-frame scene strips (0 / {len(target_strips)})"
            self.update_run_progress(
                run_id, "running", 85.0, "analyzing_visuals", stage_details=stage_details, job_id=effective_job_id
            )

            observations = []
            scene_narrative_records: List[Dict[str, Any]] = []
            # Precompute per-scene pure camera-pan flags & OP/ED membership from telemetry
            pan_suspect_by_scene: Dict[int, bool] = {}
            op_ed_kind_by_scene: Dict[int, Tuple[str, float]] = {}
            vis_flashes = anime_visual.flash_timestamps if anime_visual else []
            vis_bursts = anime_visual.lighting_bursts if anime_visual else []
            aud_peaks = audio_transients.peak_timestamps if audio_transients else []
            sak_windows = sakuga_motion.action_windows if sakuga_motion else []
            for sc in scenes:
                s0, s1 = float(sc.start_time), float(sc.end_time)
                sc_span = max(0.1, s1 - s0)
                has_flash = any(s0 <= float(ft) <= s1 for ft in vis_flashes)
                has_burst = any(float(b.end_time) >= s0 and float(b.start_time) <= s1 for b in vis_bursts)
                has_aud_hit = any(s0 <= float(at) <= s1 for at in aud_peaks)
                ov_wins = [w for w in sak_windows if float(w.end_time) >= s0 and float(w.start_time) <= s1]
                is_pure_pan = bool(
                    ov_wins
                    and not has_flash
                    and not has_burst
                    and not has_aud_hit
                    and all(
                        (getattr(w, "is_global_pan", False) or (w.flow_refined and w.directional_coherence >= 0.85 and w.camera_shake_score < 0.08))
                        for w in ov_wins
                    )
                )
                pan_suspect_by_scene[sc.scene_index] = is_pure_pan
                for ow in op_ed_windows:
                    o0 = float(ow.get("start_time", 0.0) or 0.0)
                    o1 = float(ow.get("end_time", 0.0) or 0.0)
                    ov = min(s1, o1) - max(s0, o0)
                    if ov > 0.0 and (ov / sc_span) >= 0.50:
                        op_ed_kind_by_scene[sc.scene_index] = (
                            str(ow.get("kind", "op")),
                            float(ow.get("confidence", 0.75)),
                        )
                        break

            if hasattr(self.vision_analyzer, "reset"):
                self.vision_analyzer.reset()

            for idx, strip in enumerate(target_strips):
                if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                    self.update_run_progress(run_id, "cancelled", 85.0, "cancelled", job_id=effective_job_id)
                    return {"status": "cancelled"}

                frame_pct = round(((idx + 1) / max(len(target_strips), 1)) * 100.0, 1)
                vis_overall = round(85.0 + 10.0 * ((idx + 1) / max(len(target_strips), 1)), 1)
                stage_details["stage_pct"] = frame_pct
                stage_details["overall_pct"] = vis_overall
                stage_details["completed_units"] = idx + 1
                stage_details["last_heartbeat"] = _now_utc()
                stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
                stage_details["operation_description"] = f"Analyzing scene strip {idx + 1} of {len(target_strips)} ({frame_pct:.0f}%)"
                self.update_run_progress(
                    run_id, "running", vis_overall, "analyzing_visuals", stage_details=stage_details, job_id=effective_job_id
                )

                sc_idx_key = strip.scene_index if strip.scene_index is not None else idx
                overlapping_txt = " ".join(
                    str(seg.text).strip()
                    for seg in transcription.segments
                    if float(seg.end_time) >= strip.start_time and float(seg.start_time) <= strip.end_time
                ).strip()
                if hasattr(self.vision_analyzer, "analyze_scene_strip") and strip.strip_path:
                    strip_obs = await self.vision_analyzer.analyze_scene_strip(
                        Path(strip.strip_path),
                        scene_start=strip.start_time,
                        scene_end=strip.end_time,
                        timestamps=strip.timestamps,
                        frame_id=None,
                        motion_score=strip.motion_score,
                        transcript_snippet=overlapping_txt,
                        camera_pan_suspect=pan_suspect_by_scene.get(sc_idx_key, False),
                    )
                elif strip.sampled_frames:
                    mid_fr = strip.sampled_frames[len(strip.sampled_frames) // 2]
                    strip_obs = await self.vision_analyzer.analyze_frame(
                        Path(mid_fr.frame_path),
                        timestamp=mid_fr.timestamp,
                        frame_id=None,
                    )
                else:
                    strip_obs = []
                observations.extend(strip_obs)

                merged_sig = strip_obs[0].taxonomy_signals if (strip_obs and getattr(strip_obs[0], "taxonomy_signals", None)) else classify_text_signals(overlapping_txt, evidence_source="transcript").to_dict()
                if isinstance(merged_sig, dict):
                    if sc_idx_key in op_ed_kind_by_scene:
                        ow_kind, ow_conf = op_ed_kind_by_scene[sc_idx_key]
                        merged_sig.setdefault("actions", {})["op_ed_credits"] = max(
                            float(merged_sig.get("actions", {}).get("op_ed_credits", 0.0)), round(ow_conf, 4)
                        )
                        merged_sig["is_op_ed"] = True
                        merged_sig["op_ed_kind"] = ow_kind
                    if pan_suspect_by_scene.get(sc_idx_key, False):
                        merged_sig["camera_pan_suspect"] = True
                pw_info = prosody_by_scene.get(strip.scene_index, {}) if strip.scene_index is not None else {}
                scene_narrative_records.append({
                    "scene_index": sc_idx_key,
                    "start_time": strip.start_time,
                    "end_time": strip.end_time,
                    "strip_path": strip.strip_path,
                    "motion_score": strip.motion_score,
                    "camera_shot": str(merged_sig.get("camera_shot", "medium")),
                    "character_count": int(merged_sig.get("character_count", 0) or 0),
                    "interaction_mode": str(merged_sig.get("interaction_mode", "scenery")),
                    "character_ids": list(merged_sig.get("character_ids", [])),
                    "signals": merged_sig,
                    "prosody": pw_info,
                    "summary_text": " ".join(o.description for o in strip_obs[:2])[:400],
                })

            # Generate lightweight local CV observations for frames NOT already covered inside analyzed target_strips
            target_frame_paths = {f.frame_path for st in target_strips for f in st.sampled_frames}
            for fr in sampled_frames:
                if fr.frame_path not in target_frame_paths:
                    obs_dets = self.subject_tracker.detect_subjects_in_frame(
                        fr.frame_path, fr.timestamp, fr.width, fr.height
                    )
                    sub_count = len([d for d in obs_dets if d.category in ("person", "face")])
                    desc = f"Visual keyframe at {fr.timestamp:.1f}s: {sub_count} subject(s) detected via local CV." if sub_count > 0 else f"Visual keyframe at {fr.timestamp:.1f}s: scenic/ambient shot."
                    observations.append(
                        VisualObservation(
                            timestamp=fr.timestamp,
                            frame_id=None,
                            category="subjects" if sub_count > 0 else "scene_setting",
                            description=desc,
                            provider_model="local_cv_detector",
                            confidence=0.80,
                            taxonomy_signals=classify_text_signals(desc, character_count=sub_count, evidence_source="local_cv_detector").to_dict(),
                        )
                    )

            # Cross-Scene Character Re-ID & Whisper Speaker-Face Linking (Task 4.3)
            persistent_chars: List[PersistentCharacter] = []
            scene_char_map: Dict[int, Dict[str, Any]] = {}
            if scene_strips:
                try:
                    reid_engine = CharacterReIDEngine()
                    persistent_chars, scene_char_map = await asyncio.to_thread(
                        reid_engine.analyze_scene_strips,
                        scene_strips,
                        turns,
                        (media_path if media_type == "video" else None),
                    )
                    for rec in scene_narrative_records:
                        sc_char = scene_char_map.get(rec["scene_index"])
                        if sc_char:
                            cids = list(sc_char.get("character_ids", []))
                            merged_count = max(int(rec.get("character_count", 0) or 0), int(sc_char.get("character_count", 0) or 0))
                            rec["character_ids"] = cids
                            rec["character_count"] = merged_count
                            rec["interaction_mode"] = infer_interaction_mode(merged_count)
                            if isinstance(rec.get("signals"), dict):
                                rec["signals"]["character_ids"] = cids
                                rec["signals"]["character_count"] = merged_count
                                rec["signals"]["interaction_mode"] = rec["interaction_mode"]
                                rec["signals"]["speaker_bindings"] = sc_char.get("speaker_bindings", {})
                except Exception as exc:
                    logger.warning("Cross-scene character Re-ID skipped: %s", exc)
            stage_details["characters"] = [c.to_dict() for c in persistent_chars[:60]]

            # Backfill scene_narrative_metadata for 100% of detected scenes beyond VLM strip_budget
            indexed_scene_indices = {int(rec["scene_index"]) for rec in scene_narrative_records}
            for sc in scenes:
                if sc.scene_index in indexed_scene_indices:
                    continue
                s0, s1 = float(sc.start_time), float(sc.end_time)
                overlapping_txt = " ".join(
                    str(seg.text).strip()
                    for seg in transcription.segments
                    if float(seg.end_time) >= s0 and float(seg.start_time) <= s1
                ).strip()
                sc_char = scene_char_map.get(sc.scene_index) or {}
                cids = list(sc_char.get("character_ids", []))
                c_cnt = int(sc_char.get("character_count", len(cids)) or len(cids))
                sig_obj = classify_text_signals(
                    overlapping_txt,
                    character_count=c_cnt,
                    character_ids=cids,
                    evidence_source="telemetry_backfill",
                )
                act_w = float(scene_action_weights.get(sc.scene_index, 0.0) or 0.0)
                is_pan = pan_suspect_by_scene.get(sc.scene_index, False)
                sc_flashes = sum(1 for ft in vis_flashes if s0 <= float(ft) <= s1)
                sc_auds = sum(1 for at in aud_peaks if s0 <= float(at) <= s1)
                if is_pan:
                    sig_obj.actions["camera_pan"] = max(sig_obj.actions.get("camera_pan", 0.0), 0.65)
                elif sc.scene_index not in op_ed_kind_by_scene and (act_w >= 0.45 or sc_flashes >= 2):
                    sig_obj.actions["physical_action_combat"] = max(
                        sig_obj.actions.get("physical_action_combat", 0.0), round(max(act_w, 0.55), 4)
                    )
                    sig_obj.genres["action"] = max(sig_obj.genres.get("action", 0.0), round(max(act_w, 0.50), 4))
                if getattr(sc, "boundary_type", "") in ("fade_to_black", "dissolve"):
                    sig_obj.actions["fade_transition"] = max(sig_obj.actions.get("fade_transition", 0.0), 0.70)
                if sc.scene_index in op_ed_kind_by_scene:
                    _, ow_conf = op_ed_kind_by_scene[sc.scene_index]
                    sig_obj.actions["op_ed_credits"] = max(sig_obj.actions.get("op_ed_credits", 0.0), round(ow_conf, 4))
                if sig_obj.actions:
                    sig_obj.primary_action = max(sig_obj.actions, key=sig_obj.actions.get)
                if sig_obj.genres:
                    sig_obj.primary_genre = max(sig_obj.genres, key=sig_obj.genres.get)
                sig_dict = sig_obj.to_dict()
                sig_dict["camera_pan_suspect"] = is_pan
                sig_dict["boundary_type"] = getattr(sc, "boundary_type", "hard_cut")
                if sc_char.get("speaker_bindings"):
                    sig_dict["speaker_bindings"] = sc_char.get("speaker_bindings", {})
                if sc.scene_index in op_ed_kind_by_scene:
                    ow_kind, _ = op_ed_kind_by_scene[sc.scene_index]
                    sig_dict["is_op_ed"] = True
                    sig_dict["op_ed_kind"] = ow_kind
                mot_val = round(max(float(sc.change_score or 0.0), act_w), 4)
                # ZE-30.5: Infer camera_shot heuristically instead of hardcoding 'medium' on 100% of backfilled scenes
                if is_pan or c_cnt >= 3 or (c_cnt == 0 and mot_val < 0.35):
                    inferred_shot = "wide"
                elif c_cnt == 1 and mot_val < 0.45:
                    inferred_shot = "medium_closeup"
                else:
                    inferred_shot = "medium"
                if overlapping_txt:
                    summary = overlapping_txt[:400]
                else:
                    tag = f" [{op_ed_kind_by_scene[sc.scene_index][0].upper()}]" if sc.scene_index in op_ed_kind_by_scene else ""
                    summary = f"Scene {sc.scene_index} ({s0:.1f}s-{s1:.1f}s): motion={mot_val:.2f}, flashes={sc_flashes}, audio_hits={sc_auds}{tag}"
                scene_narrative_records.append({
                    "scene_index": sc.scene_index,
                    "start_time": s0,
                    "end_time": s1,
                    "strip_path": "",
                    "motion_score": mot_val,
                    "camera_shot": inferred_shot,
                    "character_count": c_cnt,
                    "interaction_mode": infer_interaction_mode(c_cnt),
                    "character_ids": cids,
                    "signals": sig_dict,
                    "prosody": prosody_by_scene.get(sc.scene_index, {}),
                    "summary_text": summary,
                })
            scene_narrative_records.sort(key=lambda r: int(r["scene_index"]))
            stage_details["vlm_strip_coverage"] = f"{len(target_strips)}/{len(scene_strips)}"
            stage_details["narrative_scene_coverage"] = f"{len(scene_narrative_records)}/{len(scenes)}"

            # Narrative Scene-Beat Graph Construction (Task 4.4)
            narrative_edges: List[NarrativeEdge] = []
            if len(scene_narrative_records) >= 2:
                try:
                    graph_nodes: List[NarrativeBeatNode] = []
                    for rec in scene_narrative_records:
                        sc_idx_val = int(rec["scene_index"])
                        sc_turns = [
                            str(t.speaker_label)
                            for t in turns
                            if float(t.end_time) >= rec["start_time"] and float(t.start_time) <= rec["end_time"]
                        ]
                        sc_text = " ".join(
                            str(t.text).strip()
                            for t in turns
                            if float(t.end_time) >= rec["start_time"] and float(t.start_time) <= rec["end_time"]
                        )
                        combined_txt = f"{rec.get('summary_text', '')} {sc_text}".strip()
                        sig_map = rec.get("signals") if isinstance(rec.get("signals"), dict) else {}
                        graph_nodes.append(
                            build_narrative_node(
                                node_id=f"scene_{sc_idx_val}",
                                scene_index=sc_idx_val,
                                start_time=float(rec["start_time"]),
                                end_time=float(rec["end_time"]),
                                text=combined_txt,
                                character_ids=rec.get("character_ids", []),
                                speaker_labels=sc_turns,
                                camera_shot=str(rec.get("camera_shot", "medium")),
                                narrative_role_hint=str(sig_map.get("narrative_role_hint", "escalation")),
                                motion_score=float(rec.get("motion_score", 0.0)),
                                signals_dict=sig_map,
                                prosody_dict=rec.get("prosody") if isinstance(rec.get("prosody"), dict) else None,
                            )
                        )
                    narrative_edges = NarrativeGraphEngine().build_scene_graph(graph_nodes)
                except Exception as exc:
                    logger.warning("Narrative scene graph build skipped: %s", exc)
            stage_details["narrative_graph_edges"] = len(narrative_edges)

            # Compute honest multi-tier coverage metrics
            total_duration = round(duration, 2)
            scene_duration = round(min(duration, sum(s.end_time - s.start_time for s in scenes)), 2) if scenes else 0.0
            scene_cov_pct = round(min(100.0, (scene_duration / max(duration, 0.01)) * 100.0), 1) if duration > 0 else 100.0

            fps = 25.0
            total_decoded_frames = int(duration * fps) if duration > 0 else len(sampled_frames)

            sampled_frames_count = len(sampled_frames)
            
            # Count UNIQUE analyzed frames/strips inspected by deep vision model vs heuristic fallback
            actual_vision_model_frames = len({
                obs.frame_id or f"ts_{round(float(obs.timestamp), 2)}"
                for obs in observations
                if getattr(obs, "provider_model", "") not in ("heuristic_fallback", "local_cv_detector")
            })
            heuristic_fallback_frames = len({
                obs.frame_id or f"ts_{round(float(obs.timestamp), 2)}"
                for obs in observations
                if getattr(obs, "provider_model", "") == "heuristic_fallback"
            })
            is_fallback_mode = (actual_vision_model_frames == 0 and len(target_frames) > 0)

            vision_model_frames_count = len(target_strips) if target_strips else len(target_frames)
            cv_frames_count = max(0, len(sampled_frames) - len(target_frame_paths))

            inspected_scene_indices = {f.scene_index for f in target_frames if f.scene_index is not None}
            semantically_inspected_scenes = len(inspected_scene_indices)
            total_scenes_count = len(scenes)

            if scenes:
                semantic_visual_span = round(sum(s.end_time - s.start_time for s in scenes if s.scene_index in inspected_scene_indices), 2)
            else:
                semantic_visual_span = round(min(duration, vision_model_frames_count * 10.0), 2)
            semantic_cov_pct = round(min(100.0, (semantic_visual_span / max(duration, 0.01)) * 100.0), 1) if duration > 0 else 100.0

            sampling_density_fpm = round((sampled_frames_count / max(duration / 60.0, 0.01)), 2)
            unprocessed_intervals = [
                {"start": round(s.start_time, 2), "end": round(s.end_time, 2), "reason": "semantic_model_skipped"}
                for s in scenes if s.scene_index not in inspected_scene_indices
            ]

            aud_cov_pct = 100.0 if audio_meta.has_audio else 0.0

            if is_fallback_mode:
                lim_vision_line = "Local Ollama vision service was offline or unreachable; keyframes analyzed via deterministic CPU heuristics and OpenCV saliency."
                vision_model_name = "Deterministic Heuristics (OpenCV / CPU Fallback)"
            elif actual_vision_model_frames > 0:
                lim_vision_line = f"Deep semantic vision model (Ollama / Qwen3-VL) inspected {actual_vision_model_frames} sampled keyframes ({semantic_cov_pct}% semantic duration coverage)."
                vision_model_name = f"ollama/{getattr(self.vision_analyzer, 'model', 'qwen3-vl:4b-instruct')} (with local CV fallback)"
            else:
                lim_vision_line = "No semantic vision frames required; lightweight local CPU vision used."
                vision_model_name = "Deterministic Heuristics (OpenCV / CPU Fallback)"

            coverage_metrics = {
                "visual_coverage_pct": scene_cov_pct if scenes else semantic_cov_pct,
                "visual_span_seconds": scene_duration if scenes else semantic_visual_span,
                "audio_coverage_pct": aud_cov_pct,
                "audio_duration_seconds": round(audio_meta.duration_seconds, 2),
                "is_complete_timeline": bool((scene_cov_pct if scenes else semantic_cov_pct) >= 80.0 and (aud_cov_pct >= 80.0 or not audio_meta.has_audio)),
                "uncovered_intervals": [] if scene_cov_pct >= 85.0 else [{"start": round(scene_duration, 1), "end": round(duration, 1), "reason": "tail_boundary"}],
                "total_source_duration_seconds": total_duration,
                "scene_detection_coverage_pct": scene_cov_pct,
                "scene_detection_duration_seconds": scene_duration,
                "total_decoded_frames_approx": total_decoded_frames,
                "sampled_frames_count": sampled_frames_count,
                "vision_model_analyzed_frames_count": vision_model_frames_count,
                "deep_vision_model_analyzed_frames_count": actual_vision_model_frames,
                "heuristic_fallback_frames_count": heuristic_fallback_frames,
                "local_cv_analyzed_frames_count": cv_frames_count,
                "is_fallback_mode": is_fallback_mode,
                "semantically_inspected_scenes_count": semantically_inspected_scenes,
                "total_scenes_count": total_scenes_count,
                "semantic_visual_span_seconds": semantic_visual_span,
                "semantic_coverage_pct": semantic_cov_pct,
                "sampling_density_frames_per_minute": sampling_density_fpm,
                "semantic_unprocessed_intervals": unprocessed_intervals,
                "semantic_unprocessed_intervals_count": len(unprocessed_intervals),
                "analysis_limitations": [
                    f"Full timeline scanned by scene detection ({scene_cov_pct}% duration covered across {total_scenes_count} scenes).",
                    lim_vision_line,
                    f"Remaining {cv_frames_count} keyframes analyzed using local CPU computer vision (face/motion differencing).",
                    "Semantic sound-event classification is not installed (speech density & FFmpeg silence detection used).",
                ],
            }
            models_info = {
                "transcription": "faster-whisper-tiny-int8 (CPU)",
                "vision": vision_model_name,
                "subject_tracking": "OpenCV TrackerMIL + motion differencing + skin chrominance",
                "sound_event_classification": "Not Installed (Semantic sound-event models such as AudioSet/YAMNet are unavailable without dedicated weights; using FFmpeg silence detection and speech density)",
            }
            stage_details["coverage"] = coverage_metrics
            stage_details["models"] = models_info

            if await self._wait_if_paused_or_cancelled(run_id, effective_job_id):
                self.update_run_progress(run_id, "cancelled", 95.0, "cancelled", job_id=effective_job_id)
                return {"status": "cancelled"}

            # Stage 9: Persist to SQLite
            stage_details["stage"] = "persisting_results"
            stage_details["stage_status"] = "in_progress"
            stage_details["overall_pct"] = 95.0
            stage_details["stage_pct"] = 100.0
            stage_details["completed_units"] = 1
            stage_details["total_units"] = 1
            stage_details["units_label"] = "transactions"
            stage_details["elapsed_seconds"] = round(time.monotonic() - start_mono, 2)
            stage_details["last_heartbeat"] = _now_utc()
            stage_details["operation_description"] = "Saving transcripts, scenes, dialogue turns, and frames into persistent intelligence database"
            self.update_run_progress(
                run_id, "running", 95.0, "persisting_results", stage_details=stage_details, job_id=effective_job_id
            )

            now = _now_utc()
            with sqlite_session(self.db_path) as conn:
                # 0. Audio analysis metadata
                audio_id = f"aud_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO audio_analysis (
                        id, analysis_run_id, media_asset_id, has_audio, sample_rate,
                        channels, codec_name, bit_rate, duration_seconds, speech_density,
                        silence_intervals_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audio_id,
                        run_id,
                        asset_id,
                        1 if audio_meta.has_audio else 0,
                        audio_meta.sample_rate,
                        audio_meta.channels,
                        audio_meta.codec_name,
                        audio_meta.bit_rate,
                        audio_meta.duration_seconds,
                        audio_meta.speech_density,
                        json.dumps(audio_meta.silence_intervals),
                        now,
                    ),
                )

                # 1. Transcript segments
                for seg in transcription.segments:
                    seg_id = f"seg_{uuid.uuid4().hex[:12]}"
                    conn.execute(
                        """
                        INSERT INTO transcript_segments (
                            id, analysis_run_id, media_asset_id, start_time, end_time,
                            text, language, confidence, words_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            seg_id,
                            run_id,
                            asset_id,
                            seg.start_time,
                            seg.end_time,
                            seg.text,
                            seg.language,
                            seg.confidence,
                            json.dumps(seg.words),
                            now,
                        ),
                    )

                # 2. Speech turns
                for turn in turns:
                    turn_id = f"turn_{uuid.uuid4().hex[:12]}"
                    conn.execute(
                        """
                        INSERT INTO speech_turns (
                            id, analysis_run_id, media_asset_id, start_time, end_time,
                            speaker_label, text, segment_ids_json, turn_type, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            turn_id,
                            run_id,
                            asset_id,
                            turn.start_time,
                            turn.end_time,
                            turn.speaker_label,
                            turn.text,
                            json.dumps(turn.segment_indices),
                            turn.turn_type,
                            now,
                        ),
                    )

                # 3. Video scenes
                scene_id_map = {}
                for sc in scenes:
                    sc_id = f"scene_{uuid.uuid4().hex[:12]}"
                    scene_id_map[sc.scene_index] = sc_id
                    conn.execute(
                        """
                        INSERT INTO video_scenes (
                            id, analysis_run_id, media_asset_id, scene_index, start_time,
                            end_time, representative_timestamp, thumbnail_path, change_score, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            sc_id,
                            run_id,
                            asset_id,
                            sc.scene_index,
                            sc.start_time,
                            sc.end_time,
                            sc.representative_timestamp,
                            sc.thumbnail_path,
                            sc.change_score,
                            now,
                        ),
                    )

                # 4. Sampled frames
                for fr in sampled_frames:
                    fr_id = f"frame_{uuid.uuid4().hex[:12]}"
                    parent_sc_id = scene_id_map.get(fr.scene_index) if fr.scene_index is not None else None
                    conn.execute(
                        """
                        INSERT INTO sampled_frames (
                            id, analysis_run_id, media_asset_id, timestamp, frame_path,
                            scene_id, width, height, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            fr_id,
                            run_id,
                            asset_id,
                            fr.timestamp,
                            fr.frame_path,
                            parent_sc_id,
                            fr.width,
                            fr.height,
                            now,
                        ),
                    )

                # 5. Visual observations
                for obs in observations:
                    obs_id = f"obs_{uuid.uuid4().hex[:12]}"
                    conn.execute(
                        """
                        INSERT INTO visual_observations (
                            id, analysis_run_id, media_asset_id, timestamp, frame_id,
                            category, description, provider_model, confidence, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            obs_id,
                            run_id,
                            asset_id,
                            obs.timestamp,
                            obs.frame_id,
                            obs.category,
                            obs.description,
                            obs.provider_model,
                            obs.confidence,
                            now,
                        ),
                    )

                # 6. Scene narrative metadata (shot-aware strips, motion & prosody)
                has_nar_tbl = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='scene_narrative_metadata'"
                ).fetchone()
                if has_nar_tbl and scene_narrative_records:
                    for rec in scene_narrative_records:
                        conn.execute(
                            """
                            INSERT INTO scene_narrative_metadata (
                                id, analysis_run_id, media_asset_id, scene_id, scene_index,
                                start_time, end_time, strip_path, motion_score, camera_shot,
                                character_count, interaction_mode, character_ids_json,
                                signals_json, prosody_json, summary_text, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"snm_{uuid.uuid4().hex[:12]}",
                                run_id,
                                asset_id,
                                scene_id_map.get(rec["scene_index"]),
                                rec["scene_index"],
                                rec["start_time"],
                                rec["end_time"],
                                rec["strip_path"],
                                rec["motion_score"],
                                rec["camera_shot"],
                                rec["character_count"],
                                rec["interaction_mode"],
                                json.dumps(rec["character_ids"]),
                                json.dumps(rec["signals"]),
                                json.dumps(rec["prosody"]),
                                rec["summary_text"],
                                now,
                            ),
                        )

                # 7. Persistent Cross-Scene Narrative Characters
                has_char_tbl = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='narrative_characters'"
                ).fetchone()
                if has_char_tbl and persistent_chars:
                    for ch in persistent_chars:
                        conn.execute(
                            """
                            INSERT INTO narrative_characters (
                                id, analysis_run_id, media_asset_id, character_key,
                                appearance_count, dominant_speaker, descriptor_json,
                                thumbnail_path, first_seen_time, last_seen_time, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"nch_{uuid.uuid4().hex[:12]}",
                                run_id,
                                asset_id,
                                ch.character_key,
                                ch.appearance_count,
                                ch.dominant_speaker,
                                json.dumps({"scene_indices": ch.scene_indices, "speaker_votes": ch.speaker_votes}),
                                ch.thumbnail_path,
                                ch.first_seen_time,
                                ch.last_seen_time,
                                now,
                            ),
                        )

                # 8. Narrative Scene-Beat Continuity Edges
                has_edge_tbl = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='narrative_scene_edges'"
                ).fetchone()
                if has_edge_tbl and narrative_edges:
                    for edge in narrative_edges:
                        conn.execute(
                            """
                            INSERT INTO narrative_scene_edges (
                                id, analysis_run_id, media_asset_id, source_scene_index, target_scene_index,
                                character_continuity, causal_topic_score, emotion_arc_score,
                                total_coherence, is_coherent, relation_reason, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"nse_{uuid.uuid4().hex[:12]}",
                                run_id,
                                asset_id,
                                edge.source_scene_index,
                                edge.target_scene_index,
                                edge.character_continuity,
                                edge.causal_topic_score,
                                edge.emotion_arc_score,
                                edge.total_coherence,
                                1 if edge.is_coherent else 0,
                                edge.relation_reason,
                                now,
                            ),
                        )

                # Store signature on analysis_runs row
                conn.execute(
                    "UPDATE analysis_runs SET source_signature = ? WHERE id = ?",
                    (source_signature, run_id),
                )

            # Stage 10: Complete — preserve telemetry, prosody, characters & narrative graph edges
            total_elapsed = round(time.monotonic() - start_mono, 2)
            stage_details.update({
                "stage": "completed",
                "stage_status": "completed",
                "stage_pct": 100.0,
                "overall_pct": 100.0,
                "completed_units": 100,
                "total_units": 100,
                "units_label": "percent",
                "elapsed_seconds": total_elapsed,
                "estimated_remaining_seconds": 0.0,
                "last_heartbeat": _now_utc(),
                "operation_description": f"Video intelligence analysis complete in {total_elapsed:.1f}s",
                "segment_count": len(transcription.segments),
                "turn_count": len(turns),
                "scene_count": len(scenes),
                "frame_count": len(sampled_frames),
                "observation_count": len(observations),
                "speech_density": audio_meta.speech_density,
                "has_audio": audio_meta.has_audio,
                "timings": {
                    "audio_demux_s": audio_demux_time,
                    "transcribe_s": transcribe_time,
                    "scene_detect_s": scene_detect_time,
                    "frame_sample_s": sample_time,
                    "total_s": total_elapsed,
                },
                "cached_stages": stage_details.get("cached_stages", []),
                "warnings": stage_details.get("warnings", []),
                "coverage": stage_details.get("coverage", {}),
                "models": stage_details.get("models", {}),
            })

            self.update_run_progress(
                run_id,
                "completed",
                100.0,
                "completed",
                stage_details=stage_details,
                job_id=effective_job_id,
            )
            logger.info("Analysis run %s completed in %.2fs", run_id, total_elapsed)

            return {
                "run_id": run_id,
                "job_id": effective_job_id,
                "status": "completed",
                "segment_count": len(transcription.segments),
                "turn_count": len(turns),
                "scene_count": len(scenes),
                "frame_count": len(sampled_frames),
                "observation_count": len(observations),
                "speech_density": audio_meta.speech_density,
                "has_audio": audio_meta.has_audio,
                "total_elapsed_seconds": total_elapsed,
            }

        except Exception as exc:
            logger.error("Analysis execution failed on run %s: %s", run_id, exc, exc_info=True)
            self.update_run_progress(
                run_id, "failed", 0.0, "failed", error_message=str(exc), job_id=effective_job_id
            )
            raise ProcessingError(f"Analysis run {run_id} failed: {exc}") from exc
        finally:
            # Clean up temporary audio demux directory
            try:
                if job_temp_dir.exists():
                    shutil.rmtree(job_temp_dir, ignore_errors=True)
            except Exception:
                pass

    def get_run_telemetry(self, run_id: str) -> Dict[str, Any]:
        """Retrieve granular stage-level progress telemetry for a run and its linked job."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = None
            row = conn.execute(
                """
                SELECT id, media_asset_id, project_id, status, profile, progress_pct,
                       current_stage, error_message, started_at, completed_at,
                       job_id, source_signature, stage_details_json, checkpoint_data_json
                FROM analysis_runs WHERE id = ?
                """,
                (run_id,),
            ).fetchone()

            if not row:
                raise NotFoundError(f"Analysis run '{run_id}' not found.")

            try:
                stage_details = json.loads(row[12] or "{}")
            except Exception:
                stage_details = {}

            job_dict = None
            if row[10]:
                j_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (row[10],)).fetchone()
                if j_row:
                    job_dict = {
                        "id": j_row[0],
                        "status": j_row[3],
                        "priority": j_row[4],
                        "progress_pct": j_row[5],
                        "current_stage": j_row[6],
                        "error_message": j_row[11],
                    }

            return {
                "run_id": row[0],
                "job_id": row[10],
                "media_asset_id": row[1],
                "project_id": row[2],
                "status": row[3],
                "profile": row[4],
                "progress_pct": row[5],
                "current_stage": row[6] or "queued",
                "error_message": row[7],
                "started_at": row[8],
                "completed_at": row[9],
                "source_signature": row[11],
                "stage_details": stage_details,
                "job": job_dict,
            }

    def cancel_run(self, run_id: str) -> Dict[str, Any]:
        """Cancel an in-flight or queued analysis run and its linked background job."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = None
            row = conn.execute("SELECT id, job_id, status FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                raise NotFoundError(f"Analysis run '{run_id}' not found.")
            r_id, job_id, current_status = row[0], row[1], row[2]
            if current_status in ("completed", "failed"):
                raise ProcessingError(f"Cannot cancel run with terminal status '{current_status}'.")

            now = _now_utc()
            conn.execute(
                "UPDATE analysis_runs SET status = 'cancelled', current_stage = 'cancelled', updated_at = ? WHERE id = ?",
                (now, run_id),
            )

        if job_id:
            try:
                self.jobs.request_cancellation(job_id)
            except Exception as j_exc:
                logger.warning("Error cancelling job %s for run %s: %s", job_id, run_id, j_exc)

        logger.info("Cancelled analysis run %s (job %s)", run_id, job_id)
        return {"run_id": run_id, "job_id": job_id, "status": "cancelled"}

    def retry_run(self, run_id: str) -> Dict[str, Any]:
        """Retry a failed or interrupted analysis run."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = None
            row = conn.execute("SELECT id, job_id, status, media_asset_id, project_id FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                raise NotFoundError(f"Analysis run '{run_id}' not found.")
            r_id, job_id, current_status, asset_id, project_id = row[0], row[1], row[2], row[3], row[4]
            if current_status not in ("failed", "cancelled", "interrupted"):
                raise ProcessingError(f"Cannot retry run with active status '{current_status}'.")

            now = _now_utc()
            conn.execute(
                "UPDATE analysis_runs SET status = 'pending', progress_pct = 0.0, current_stage = 'queued_retry', error_message = NULL, updated_at = ? WHERE id = ?",
                (now, run_id),
            )

        if job_id:
            try:
                self.jobs.retry_job(job_id)
            except Exception as j_exc:
                logger.warning("Error retrying job %s: %s", job_id, j_exc)

        logger.info("Queued retry for analysis run %s (job %s)", run_id, job_id)
        return {"run_id": run_id, "job_id": job_id, "status": "pending"}

    def get_run_cache_info(self, run_id: str) -> Dict[str, Any]:
        """Retrieve cache validity and component count information for an analysis run."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = None
            row = conn.execute(
                "SELECT id, media_asset_id, status, source_signature FROM analysis_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if not row:
                raise NotFoundError(f"Analysis run '{run_id}' not found.")

            r_id, asset_id, status, persisted_sig = row
            asset_row = conn.execute("SELECT storage_path FROM media_assets WHERE id = ?", (asset_id,)).fetchone()
            current_sig = compute_source_signature(Path(asset_row[0])) if asset_row else "missing"

            audio_count = conn.execute("SELECT COUNT(*) FROM audio_analysis WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
            trans_count = conn.execute("SELECT COUNT(*) FROM transcript_segments WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
            scene_count = conn.execute("SELECT COUNT(*) FROM video_scenes WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
            frame_count = conn.execute("SELECT COUNT(*) FROM sampled_frames WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
            obs_count = conn.execute("SELECT COUNT(*) FROM visual_observations WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]

            is_valid = bool(status == "completed" and persisted_sig == current_sig and current_sig != "missing")
            return {
                "run_id": run_id,
                "media_asset_id": asset_id,
                "status": status,
                "persisted_signature": persisted_sig,
                "current_signature": current_sig,
                "is_cache_valid": is_valid,
                "records": {
                    "audio_analysis": audio_count,
                    "transcript_segments": trans_count,
                    "video_scenes": scene_count,
                    "sampled_frames": frame_count,
                    "visual_observations": obs_count,
                },
            }
