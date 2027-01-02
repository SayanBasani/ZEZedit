"""Modular 15-stage video rendering engine, export pipeline, and automatic Shorts generation service."""

import datetime
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.errors import AppError, MediaFileMissingError, NotFoundError, ProcessingError, StorageQuotaExceededError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.entities import JobRecord
from app.models.export import (
    STANDARD_EXPORT_PRESETS,
    AudioConfig,
    CaptionConfig,
    ExportBatchItem,
    ExportBatchRecord,
    ExportPreset,
    ExportRecord,
    MultiTargetExportRequest,
    RenderExportRequest,
    ValidationDetails,
)
from app.models.reframing import CropKeyframe
from app.services.audio_pipeline import AudioPipeline
from app.services.caption_engine import CaptionEngine
from app.services.hardware_acceleration import (
    ResolvedEncoder,
    build_color_metadata_args,
    build_hdr_to_bt709_filter,
    detect_filter_complex_script_flag,
    extract_video_color_meta,
    get_hardware_acceleration_service,
    master_audio_two_pass_lufs,
    render_worker_slot,
    sanitize_diagnostic_message,
)
from app.services.jobs import JobOrchestrator
from app.services.output_validator import OutputValidator
from app.services.reframing_renderer import build_crop_filter_expression
from app.services.reframing_service import ReframingService

logger = logging.getLogger("zezedit.export.service")

# Global thread-safe map of active render subprocesses for clean cancellation
_ACTIVE_RENDER_PROCESSES: Dict[str, subprocess.Popen] = {}
_ACTIVE_JOB_IDS: set = set()
_PROCESS_LOCK = threading.Lock()
# Bounded concurrency semaphore for parallel exports: maximum 2 concurrent FFmpeg rendering processes
_EXPORT_CONCURRENCY_SEMAPHORE = threading.Semaphore(2)


class ExportService:
    """Coordinates validation, reframing, captioning, audio filtering, FFmpeg execution, and output validation."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.jobs = JobOrchestrator(self.settings, self.db_path)
        self.reframing_service = ReframingService(self.settings, self.db_path)
        self.validator = OutputValidator(
            ffprobe_path=self.settings.ffprobe_path,
            ffmpeg_path=self.settings.ffmpeg_path,
        )

    # -------------------------------------------------------------------------
    # Public API: Submission & Querying
    # -------------------------------------------------------------------------

    @staticmethod
    def _normalize_montage_segments(raw_items: Any) -> List[Dict[str, Any]]:
        if not isinstance(raw_items, list) or len(raw_items) < 2:
            return []
        parsed: List[Dict[str, Any]] = []
        for s in raw_items:
            if float(s.get("end_time", 0.0)) > float(s.get("start_time", 0.0)):
                parsed.append({
                    "start_time": float(s["start_time"]),
                    "end_time": float(s["end_time"]),
                    "role": str(s.get("role", "beat")),
                    "transition_type": str(s.get("transition_type", "hard_cut")),
                    "transition_duration": float(s.get("transition_duration", 0.025) or 0.025),
                })
        return parsed if len(parsed) >= 2 else []

    @staticmethod
    def _compute_montage_overlaps(montage_segments: List[Dict[str, Any]]) -> Tuple[bool, List[float]]:
        if len(montage_segments) < 2:
            return False, []
        use_xfade = any(
            seg.get("transition_type") == "dissolve" and float(seg.get("transition_duration", 0.0)) >= 0.05
            for seg in montage_segments[:-1]
        )
        overlaps: List[float] = []
        for idx_m in range(len(montage_segments) - 1):
            d_cur = montage_segments[idx_m]["end_time"] - montage_segments[idx_m]["start_time"]
            d_nxt = montage_segments[idx_m + 1]["end_time"] - montage_segments[idx_m + 1]["start_time"]
            safe_max = max(0.02, min(d_cur, d_nxt) * 0.18)
            if use_xfade:
                req_d = float(montage_segments[idx_m].get("transition_duration", 0.04) or 0.04)
                ov = round(min(safe_max, max(0.02, req_d if montage_segments[idx_m].get("transition_type") == "dissolve" else 0.025)), 3)
            else:
                ov = 0.0
            overlaps.append(ov)
        return use_xfade, overlaps

    def get_presets(self) -> List[ExportPreset]:
        """Return available standard export presets."""
        return list(STANDARD_EXPORT_PRESETS.values())

    def submit_export_job(
        self,
        project_id: str,
        request: RenderExportRequest,
        auto_dispatch: bool = True,
    ) -> Dict[str, Any]:
        """Validate request and enqueue a background render job."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            # 1. Validate project
            proj = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not proj:
                raise NotFoundError(f"Project '{project_id}' does not exist.")

            # 2. Validate candidate
            cand = conn.execute(
                "SELECT * FROM shorts_candidates WHERE id = ? AND project_id = ?",
                (request.candidate_id, project_id),
            ).fetchone()
            if not cand:
                raise NotFoundError(f"Shorts candidate '{request.candidate_id}' not found in project '{project_id}'.")

            # 3. P1.7 Missing Media pre-flight check
            asset = conn.execute(
                "SELECT * FROM media_assets WHERE id = ? AND project_id = ?",
                (cand["media_asset_id"], project_id),
            ).fetchone()
            if not asset:
                raise NotFoundError(f"Media asset '{cand['media_asset_id']}' not found in project '{project_id}'.")
            if asset["availability_status"] == "missing":
                raise MediaFileMissingError(
                    f"Media asset '{asset['id']}' is marked as missing. Relink the physical source file before rendering.",
                    details={"media_asset_id": asset["id"], "file_path": asset["storage_path"]},
                )
            if asset["is_external"]:
                media_path = Path(asset["storage_path"])
            else:
                media_path = self.layout.media / asset["storage_path"]
            if not media_path.exists():
                raise MediaFileMissingError(
                    f"Physical media file does not exist on disk: {media_path}",
                    details={"media_asset_id": asset["id"], "file_path": str(media_path)},
                )

            # Check for candidate clip edits (trims, aspect ratio override, framing adjustments)
            clip_edit_row = conn.execute(
                """
                SELECT * FROM candidate_clip_edits
                WHERE candidate_id = ?
                """,
                (request.candidate_id,),
            ).fetchone()

            # Check for multi-segment montage cut list & artistic style in ai_explanation_json
            montage_segments: List[Dict[str, Any]] = []
            cand_artistic_style = "natural"
            try:
                ai_expl = json.loads(cand["ai_explanation_json"] or "{}") if "ai_explanation_json" in cand.keys() and cand["ai_explanation_json"] else {}
                if isinstance(ai_expl, dict) and ai_expl.get("artistic_style"):
                    cand_artistic_style = str(ai_expl["artistic_style"])
                raw_msegs = ai_expl.get("montage_segments", []) if isinstance(ai_expl, dict) else []
                montage_segments = self._normalize_montage_segments(raw_msegs)
            except Exception:
                montage_segments = []

            # Resolve effective interval
            if clip_edit_row and clip_edit_row["edited_start_time"] is not None and clip_edit_row["edited_end_time"] is not None:
                start_t = float(clip_edit_row["edited_start_time"])
                end_t = float(clip_edit_row["edited_end_time"])
                montage_segments = []
            else:
                start_t = float(cand["start_time"])
                end_t = float(cand["end_time"])

            if len(montage_segments) >= 2:
                _, m_overlaps = self._compute_montage_overlaps(montage_segments)
                duration = round(sum(s["end_time"] - s["start_time"] for s in montage_segments) - sum(m_overlaps), 3)
            else:
                duration = round(end_t - start_t, 3)
            if duration < 1.0:
                raise ValidationError(f"Invalid candidate duration: {duration}s. Minimum export duration is 1.0s.")

            # Resolve preset (from request or clip_edit aspect_ratio)
            effective_preset_id = request.preset_id
            if clip_edit_row and clip_edit_row["aspect_ratio"]:
                aspect = clip_edit_row["aspect_ratio"]
                ratio_map = {
                    "9:16": "shorts_reels_9_16",
                    "16:9": "landscape_16_9",
                    "1:1": "square_1_1",
                    "4:5": "portrait_4_5",
                    "4:3": "standard_4_3",
                    "3:4": "tall_3_4",
                }
                if aspect in ratio_map and (not request.preset_id or request.preset_id == "shorts_reels_9_16"):
                    effective_preset_id = ratio_map[aspect]

            preset = STANDARD_EXPORT_PRESETS.get(effective_preset_id)
            if not preset:
                preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]

            # Check for existing queued/rendering export for this candidate to prevent duplicate jobs
            existing_active = conn.execute(
                """
                SELECT id, render_job_id, output_filename FROM exports
                WHERE candidate_id = ? AND project_id = ? AND status IN ('rendering', 'queued')
                ORDER BY created_at DESC LIMIT 1
                """,
                (request.candidate_id, project_id),
            ).fetchone()
            if existing_active:
                logger.info(
                    "Reusing active export job %s (export %s) for candidate %s",
                    existing_active["render_job_id"],
                    existing_active["id"],
                    request.candidate_id,
                )
                return {
                    "export_id": existing_active["id"],
                    "job_id": existing_active["render_job_id"],
                    "status": "queued",
                    "output_filename": existing_active["output_filename"],
                }

            # Pre-flight quota check on generated video storage (P1.9)
            from app.services.storage import StorageService
            storage_svc = StorageService(self.settings)
            allowed, quota_err = storage_svc.check_quota_for_operation("generated_video", incoming_bytes=10 * 1024 * 1024)
            if not allowed and quota_err:
                raise StorageQuotaExceededError(
                    quota_err,
                    details={"category": "generated_video", "required_bytes": 10 * 1024 * 1024},
                )

            export_id = f"exp_{uuid.uuid4().hex[:12]}"
            title = request.title or cand["title"] or cand["suggested_title"] or f"Short_{cand['id'][:8]}"
            clean_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', title)[:40]
            output_filename = f"{clean_title}_{preset.target_aspect_ratio.replace(':', 'x')}_{export_id[-6:]}.mp4"

            # Create persistent job
            input_cfg = {
                "export_id": export_id,
                "project_id": project_id,
                "candidate_id": request.candidate_id,
                "media_asset_id": cand["media_asset_id"],
                "preset_id": preset.preset_id,
                "reframing_plan_id": request.reframing_plan_id or (clip_edit_row["reframing_plan_id"] if clip_edit_row else None),
                "framing_revision_id": request.framing_revision_id,
                "title": title,
                "output_filename": output_filename,
                "caption_config": request.caption_config.model_dump() if request.caption_config else CaptionConfig().model_dump(),
                "audio_config": request.audio_config.model_dump() if request.audio_config else AudioConfig().model_dump(),
                "crf": request.crf or preset.crf,
                "is_preview": request.is_preview,
                "clip_start_time": start_t,
                "clip_end_time": end_t,
                "montage_segments": montage_segments,
                "artistic_style": request.artistic_style or cand_artistic_style,
                "acceleration_mode": request.acceleration_mode,
            }

            job = self.jobs.create_job(
                job_type="export_render",
                project_id=project_id,
                priority=120 if request.is_preview else 100,
                input_config=input_cfg,
                media_asset_id=cand["media_asset_id"],
                auto_dispatch=auto_dispatch,
            )

            # Insert initial export record
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO exports (
                    id, project_id, candidate_id, media_asset_id, reframing_plan_id,
                    framing_revision_id, render_job_id, title, export_preset,
                    target_aspect_ratio, target_width, target_height, video_codec,
                    audio_codec, pixel_fmt, fps, crf, video_bitrate, audio_bitrate,
                    caption_config_json, audio_config_json, output_path, output_filename,
                    file_size_bytes, duration_seconds, status, validation_status,
                    validation_details_json, error_message, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, 0, ?, 'queued', 'unvalidated', '{}', NULL, ?, NULL)
                """,
                (
                    export_id,
                    project_id,
                    request.candidate_id,
                    cand["media_asset_id"],
                    request.reframing_plan_id,
                    request.framing_revision_id,
                    job.id,
                    title,
                    preset.preset_id,
                    preset.target_aspect_ratio,
                    preset.target_width if not request.is_preview else int(preset.target_width * 480 / preset.target_height),
                    preset.target_height if not request.is_preview else 480,
                    preset.video_codec,
                    preset.audio_codec,
                    preset.pixel_fmt,
                    preset.fps,
                    input_cfg["crf"],
                    preset.video_bitrate,
                    preset.audio_bitrate,
                    json.dumps(input_cfg["caption_config"]),
                    json.dumps(input_cfg["audio_config"]),
                    output_filename,
                    duration,
                    now,
                ),
            )

        logger.info("Enqueued export render job: export_id=%s, job_id=%s, candidate=%s", export_id, job.id, request.candidate_id)
        return {
            "export_id": export_id,
            "job_id": job.id,
            "status": "queued",
            "output_filename": output_filename,
        }

    def list_exports(
        self,
        project_id: str,
        candidate_id: Optional[str] = None,
        media_asset_id: Optional[str] = None,
        timeline_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        search: Optional[str] = None,
        status: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        sort_by: str = "newest",
        limit: int = 50,
        offset: int = 0,
    ) -> List[ExportRecord]:
        """List exports for a project with optional candidate, asset, timeline, batch, search, status, and sorting filtering."""
        query = "SELECT * FROM exports WHERE project_id = ? AND status != 'deleted'"
        params: list = [project_id]
        if candidate_id:
            query += " AND candidate_id = ?"
            params.append(candidate_id)
        if media_asset_id:
            query += " AND media_asset_id = ?"
            params.append(media_asset_id)
        if timeline_id:
            query += " AND timeline_id = ?"
            params.append(timeline_id)
        if batch_id:
            query += " AND batch_id = ?"
            params.append(batch_id)
        if status and status != "all":
            query += " AND status = ?"
            params.append(status)
        if aspect_ratio and aspect_ratio != "all":
            query += " AND target_aspect_ratio = ?"
            params.append(aspect_ratio)
        if search:
            query += " AND (title LIKE ? OR output_filename LIKE ?)"
            params.extend([f"%{search}%", f"%{search}%"])

        order_clause = "created_at DESC"
        if sort_by == "oldest":
            order_clause = "created_at ASC"
        elif sort_by == "duration_desc":
            order_clause = "duration_seconds DESC"
        elif sort_by == "duration_asc":
            order_clause = "duration_seconds ASC"
        elif sort_by == "title":
            order_clause = "title ASC"

        query += f" ORDER BY {order_clause} LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_export_record(r) for r in rows]

    def count_exports(
        self,
        project_id: str,
        candidate_id: Optional[str] = None,
        media_asset_id: Optional[str] = None,
        timeline_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        search: Optional[str] = None,
        status: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
    ) -> int:
        """Count total exports matching filters for scalable pagination."""
        query = "SELECT COUNT(*) FROM exports WHERE project_id = ? AND status != 'deleted'"
        params: list = [project_id]
        if candidate_id:
            query += " AND candidate_id = ?"
            params.append(candidate_id)
        if media_asset_id:
            query += " AND media_asset_id = ?"
            params.append(media_asset_id)
        if timeline_id:
            query += " AND timeline_id = ?"
            params.append(timeline_id)
        if batch_id:
            query += " AND batch_id = ?"
            params.append(batch_id)
        if status and status != "all":
            query += " AND status = ?"
            params.append(status)
        if aspect_ratio and aspect_ratio != "all":
            query += " AND target_aspect_ratio = ?"
            params.append(aspect_ratio)
        if search:
            query += " AND (title LIKE ? OR output_filename LIKE ?)"
            params.extend([f"%{search}%", f"%{search}%"])

        with sqlite_session(self.db_path) as conn:
            return conn.execute(query, params).fetchone()[0]

    def get_export(self, project_id: str, export_id: str) -> ExportRecord:
        """Fetch a specific export record."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM exports WHERE id = ? AND project_id = ?",
                (export_id, project_id),
            ).fetchone()
            if not row:
                raise NotFoundError(f"Export '{export_id}' not found in project '{project_id}'.")
            return self._row_to_export_record(row)

    def delete_export(self, project_id: str, export_id: str) -> dict:
        """Delete an export record and its generated output video file safely.
        If publication history references this export, unlinks the local file and soft-deletes
        the export record so publication history is safely preserved without cascade deletion.
        """
        export = self.get_export(project_id, export_id)

        # 1. Guard against deleting actively rendering exports
        if export.status in ("queued", "rendering"):
            raise AppError(
                code="ACTIVE_OPERATION_IN_PROGRESS",
                message=f"Cannot delete export '{export_id}': video render is currently {export.status}.",
                status_code=409,
            )

        with sqlite_session(self.db_path) as conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]

            # 2. Guard against active social publish jobs
            if "social_publish_jobs" in tables:
                active_job = conn.execute(
                    "SELECT id, platform, status FROM social_publish_jobs WHERE export_id = ? AND status IN ('queued', 'validating', 'uploading', 'processing', 'publishing')",
                    (export_id,),
                ).fetchone()
                if active_job:
                    raise AppError(
                        code="ACTIVE_PUBLISHING_IN_PROGRESS",
                        message=f"Cannot delete export '{export_id}': active social publishing job '{active_job['id']}' ({active_job['platform']}) is {active_job['status']}.",
                        status_code=409,
                    )

            # 3. Check for publication history
            has_pub_history = False
            if "social_publications" in tables:
                pub_count = conn.execute(
                    "SELECT COUNT(*) FROM social_publications WHERE export_id = ?",
                    (export_id,),
                ).fetchone()
                if pub_count and pub_count[0] > 0:
                    has_pub_history = True

            if not has_pub_history and "social_publish_jobs" in tables:
                job_count = conn.execute(
                    "SELECT COUNT(*) FROM social_publish_jobs WHERE export_id = ?",
                    (export_id,),
                ).fetchone()
                if job_count and job_count[0] > 0:
                    has_pub_history = True

            # 4. Safely unlink the local output video file from disk
            file_removed = False
            if export.output_path:
                p = Path(export.output_path)
                try:
                    resolved = p.resolve()
                    storage_root = self.settings.storage_root.resolve()
                    if resolved.is_relative_to(storage_root) and p.exists():
                        p.unlink(missing_ok=True)
                        file_removed = True
                    elif not resolved.is_relative_to(storage_root):
                        logger.warning("Refusing to delete export file outside storage root: %s", p)
                except Exception as exc:
                    logger.warning("Could not delete export file %s: %s", p, exc)

            # 4b. Clean up immutable base_no_music stem file if stored inside storage_root
            stem_raw = (export.audio_config or {}).get("base_no_music_stem_path") if isinstance(export.audio_config, dict) else None
            if stem_raw:
                try:
                    sp = Path(str(stem_raw)).resolve()
                    storage_root = self.settings.storage_root.resolve()
                    if sp.is_relative_to(storage_root) and sp.is_file():
                        sp.unlink(missing_ok=True)
                except Exception as exc:
                    logger.debug("Could not remove base_no_music stem for %s: %s", export_id, exc)

            # 5. Database removal / retention
            if has_pub_history:
                # Soft-delete the export record to preserve social publication history
                conn.execute(
                    "UPDATE exports SET status = 'deleted', output_path = NULL, file_size_bytes = 0 WHERE id = ? AND project_id = ?",
                    (export_id, project_id),
                )
            else:
                # Hard delete if no publication history
                conn.execute("DELETE FROM exports WHERE id = ? AND project_id = ?", (export_id, project_id))

        return {
            "export_id": export_id,
            "deleted": True,
            "retained_for_history": has_pub_history,
            "file_removed": file_removed,
        }

    def preview_bulk_delete_exports(self, project_id: str, export_ids: List[str]) -> Dict[str, Any]:
        """Inspect and preview the impact of deleting one or more exports."""
        selected_exports: List[Dict[str, Any]] = []
        active_skipped: List[Dict[str, Any]] = []
        published_notes: List[str] = []
        total_bytes = 0
        published_count = 0
        warnings: List[str] = []

        with sqlite_session(self.db_path) as conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]

            for exp_id in export_ids:
                row = conn.execute(
                    "SELECT id, project_id, title, status, output_path, output_filename, file_size_bytes, duration_seconds FROM exports WHERE id = ? AND project_id = ?",
                    (exp_id, project_id),
                ).fetchone()
                if not row:
                    warnings.append(f"Export '{exp_id}' not found in project '{project_id}'.")
                    continue

                item = dict(row)
                selected_exports.append(item)

                # Check rendering state
                if item["status"] in ("queued", "rendering"):
                    active_skipped.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": f"Video is currently {item['status']}",
                    })
                    continue

                # Check social publishing state
                is_publishing = False
                if "social_publish_jobs" in tables:
                    pub_job = conn.execute(
                        "SELECT id, platform, status FROM social_publish_jobs WHERE export_id = ? AND status IN ('queued', 'validating', 'uploading', 'processing', 'publishing')",
                        (exp_id,),
                    ).fetchone()
                    if pub_job:
                        is_publishing = True
                        active_skipped.append({
                            "id": exp_id,
                            "title": item["title"],
                            "reason": f"Active social publishing to {pub_job['platform']} ({pub_job['status']})",
                        })
                        continue

                # Check publication history
                is_published = False
                if "social_publications" in tables:
                    pubs = conn.execute(
                        "SELECT platform, status, post_url FROM social_publications WHERE export_id = ?",
                        (exp_id,),
                    ).fetchall()
                    if pubs:
                        is_published = True
                        published_count += 1
                        for p in pubs:
                            published_notes.append(
                                f"'{item['title']}' was published to {p['platform']} ({p['status']}). Deleting local file will NOT delete the remote video."
                            )

                if not is_published and "social_publish_jobs" in tables:
                    jobs = conn.execute(
                        "SELECT platform, status FROM social_publish_jobs WHERE export_id = ? AND status = 'published'",
                        (exp_id,),
                    ).fetchall()
                    if jobs:
                        published_count += 1

                total_bytes += item.get("file_size_bytes") or 0

        eligible_count = len(selected_exports) - len(active_skipped)
        if published_count > 0:
            warnings.append(
                f"{published_count} export(s) have existing social publications. Deleting local exports will NOT affect remote posts on YouTube, Instagram, or Facebook."
            )
        if active_skipped:
            warnings.append(
                f"{len(active_skipped)} export(s) are currently rendering or publishing and will be SKIPPED."
            )

        return {
            "selected_exports": selected_exports,
            "total_selected": len(selected_exports),
            "eligible_count": eligible_count,
            "active_skipped": active_skipped,
            "published_count": published_count,
            "published_notes": published_notes,
            "total_bytes_to_reclaim": total_bytes,
            "can_safely_delete": eligible_count > 0,
            "warnings": warnings,
        }

    def bulk_delete_exports(self, project_id: str, export_ids: List[str]) -> Dict[str, Any]:
        """Delete multiple export records and their output video files safely."""
        if len(export_ids) > 200:
            raise AppError(
                code="BATCH_SIZE_EXCEEDED",
                message="Cannot delete more than 200 exports in a single bulk operation.",
                status_code=400,
            )

        deleted: List[str] = []
        failed: List[str] = []
        skipped_active: List[str] = []
        failures: List[Dict[str, Any]] = []
        files_removed = 0

        for exp_id in export_ids:
            try:
                res = self.delete_export(project_id, exp_id)
                deleted.append(exp_id)
                if res.get("file_removed"):
                    files_removed += 1
            except AppError as exc:
                if exc.code in ("ACTIVE_OPERATION_IN_PROGRESS", "ACTIVE_PUBLISHING_IN_PROGRESS"):
                    skipped_active.append(exp_id)
                else:
                    failed.append(exp_id)
                    failures.append({"export_id": exp_id, "error_code": exc.code, "message": str(exc)})
            except Exception as exc:
                logger.warning("Failed to delete export %s: %s", exp_id, exc)
                failed.append(exp_id)
                failures.append({"export_id": exp_id, "error_code": "EXPORT_DELETE_FAILED", "message": str(exc)})

        return {
            "deleted_export_ids": deleted,
            "failed_export_ids": failed,
            "skipped_active_export_ids": skipped_active,
            "failures": failures,
            "files_removed_count": files_removed,
            "total_deleted": len(deleted),
            "total_skipped": len(skipped_active),
        }

    def get_bulk_download_info(self, project_id: str, export_ids: List[str]) -> Dict[str, Any]:
        """Inspect selected exports to verify availability, file presence, and size before download."""
        ready_items: List[Dict[str, Any]] = []
        unavailable_items: List[Dict[str, Any]] = []
        total_bytes = 0
        warnings: List[str] = []

        storage_root = self.settings.storage_root.resolve()

        with sqlite_session(self.db_path) as conn:
            for exp_id in export_ids:
                row = conn.execute(
                    "SELECT id, title, status, output_path, output_filename, file_size_bytes FROM exports WHERE id = ? AND project_id = ?",
                    (exp_id, project_id),
                ).fetchone()
                if not row:
                    unavailable_items.append({"id": exp_id, "title": "Unknown", "reason": "Export not found"})
                    continue

                item = dict(row)
                if item["status"] != "completed":
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": f"Video is not completed ({item['status']})",
                    })
                    continue

                if not item["output_path"]:
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": "No output video file recorded",
                    })
                    continue

                file_path = Path(item["output_path"]).resolve()
                if not file_path.exists() or not file_path.is_file():
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": "Physical video file is missing from disk",
                    })
                    continue

                if not file_path.is_relative_to(storage_root):
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": "Security violation: file path is outside storage root",
                    })
                    continue

                actual_size = file_path.stat().st_size
                total_bytes += actual_size
                ready_items.append({
                    "id": exp_id,
                    "title": item["title"],
                    "filename": item["output_filename"] or file_path.name,
                    "size_bytes": actual_size,
                })

        if unavailable_items:
            warnings.append(
                f"{len(unavailable_items)} of {len(export_ids)} selected videos are unavailable and will be skipped."
            )

        return {
            "total_requested": len(export_ids),
            "ready_count": len(ready_items),
            "unavailable_count": len(unavailable_items),
            "ready_items": ready_items,
            "unavailable_items": unavailable_items,
            "total_bytes": total_bytes,
            "can_download": len(ready_items) > 0,
            "warnings": warnings,
        }

    def create_exports_zip(self, project_id: str, export_ids: List[str]) -> tuple[Path, str]:
        """Package specified completed export video files into a temporary ZIP archive safely."""
        import zipfile
        import json
        import re
        import uuid
        import shutil
        from datetime import datetime, timezone

        if not export_ids:
            raise ValidationError("No export IDs provided for bulk download.")

        layout = StorageLayout.from_root(self.settings.storage_root)
        zip_temp_dir = layout.temp / "zip_downloads"
        zip_temp_dir.mkdir(parents=True, exist_ok=True)

        # 1. Prune stale ZIP archives older than 1 hour
        now_ts = time.time()
        for old_zip in zip_temp_dir.glob("*.zip"):
            try:
                if now_ts - old_zip.stat().st_mtime > 3600:
                    old_zip.unlink(missing_ok=True)
            except Exception:
                pass

        # 2. Inspect available files and check disk space
        download_info = self.get_bulk_download_info(project_id, export_ids)
        if download_info["ready_count"] == 0:
            raise ValidationError(
                "None of the selected video exports are completed and ready for download.",
                details={"unavailable": download_info["unavailable_items"]},
            )

        total_bytes = download_info["total_bytes"]
        free_bytes = shutil.disk_usage(zip_temp_dir).free
        if free_bytes < total_bytes * 1.2:
            raise StorageQuotaExceededError(
                f"Insufficient disk space in temporary storage. Required: {total_bytes * 1.2 / (1024*1024):.1f} MB, Available: {free_bytes / (1024*1024):.1f} MB"
            )

        archive_name = f"zezedit_project_{project_id[:8]}_exports_{uuid.uuid4().hex[:6]}.zip"
        zip_path = zip_temp_dir / archive_name

        storage_root = self.settings.storage_root.resolve()
        included_files = []
        skipped_files = []
        used_arcnames: set = set()

        with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for exp_id in export_ids:
                try:
                    exp = self.get_export(project_id, exp_id)
                    if exp.status != "completed" or not exp.output_path:
                        skipped_files.append({"id": exp_id, "reason": f"Export status is {exp.status}"})
                        continue
                    file_path = Path(exp.output_path).resolve()
                    if not file_path.exists() or not file_path.is_file():
                        skipped_files.append({"id": exp_id, "reason": f"File missing at {file_path}"})
                        continue
                    if not file_path.is_relative_to(storage_root):
                        skipped_files.append({"id": exp_id, "reason": "File outside storage root"})
                        continue

                    # Safe relative filename with collision prevention
                    clean_title = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', exp.title or 'short').strip('_')
                    base_arcname = f"{clean_title}_{exp.id[:6]}.mp4"
                    arcname = base_arcname
                    counter = 1
                    while arcname in used_arcnames:
                        arcname = f"{clean_title}_{exp.id[:6]}_{counter}.mp4"
                        counter += 1
                    used_arcnames.add(arcname)

                    zf.write(file_path, arcname=arcname)
                    included_files.append({
                        "id": exp.id,
                        "title": exp.title,
                        "arcname": arcname,
                        "aspect_ratio": exp.target_aspect_ratio,
                        "duration_seconds": exp.duration_seconds,
                        "size_bytes": exp.file_size_bytes,
                    })
                except Exception as exc:
                    skipped_files.append({"id": exp_id, "reason": str(exc)})

            manifest = {
                "project_id": project_id,
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "total_requested": len(export_ids),
                "total_included": len(included_files),
                "total_skipped": len(skipped_files),
                "included_videos": included_files,
                "skipped": skipped_files,
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))

        return zip_path, archive_name

    def get_cross_project_bulk_download_info(self, export_ids: List[str]) -> Dict[str, Any]:
        """Inspect selected exports across any projects to verify availability, file presence, and size before download."""
        ready_items: List[Dict[str, Any]] = []
        unavailable_items: List[Dict[str, Any]] = []
        total_bytes = 0
        warnings: List[str] = []

        storage_root = self.settings.storage_root.resolve()

        with sqlite_session(self.db_path) as conn:
            for exp_id in export_ids:
                row = conn.execute(
                    "SELECT id, project_id, title, status, output_path, output_filename, file_size_bytes FROM exports WHERE id = ?",
                    (exp_id,),
                ).fetchone()
                if not row:
                    unavailable_items.append({"id": exp_id, "title": "Unknown", "reason": "Export not found"})
                    continue

                item = dict(row)
                if item["status"] != "completed":
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": f"Video is not completed ({item['status']})",
                    })
                    continue

                if not item["output_path"]:
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": "No output video file recorded",
                    })
                    continue

                file_path = Path(item["output_path"]).resolve()
                if not file_path.exists() or not file_path.is_file():
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": "Physical video file is missing from disk",
                    })
                    continue

                if not file_path.is_relative_to(storage_root):
                    unavailable_items.append({
                        "id": exp_id,
                        "title": item["title"],
                        "reason": "Security violation: file path is outside storage root",
                    })
                    continue

                actual_size = file_path.stat().st_size
                total_bytes += actual_size
                ready_items.append({
                    "id": exp_id,
                    "title": item["title"],
                    "filename": item["output_filename"] or file_path.name,
                    "size_bytes": actual_size,
                    "project_id": item["project_id"],
                })

        if unavailable_items:
            warnings.append(
                f"{len(unavailable_items)} of {len(export_ids)} selected videos are unavailable and will be skipped."
            )

        return {
            "total_requested": len(export_ids),
            "ready_count": len(ready_items),
            "unavailable_count": len(unavailable_items),
            "ready_items": ready_items,
            "unavailable_items": unavailable_items,
            "total_bytes": total_bytes,
            "can_download": len(ready_items) > 0,
            "warnings": warnings,
        }

    def create_cross_project_exports_zip(self, export_ids: List[str]) -> tuple[Path, str]:
        """Package specified completed export video files from any project into a temporary ZIP archive safely."""
        import zipfile
        import json
        import re
        import uuid
        import shutil
        import time
        from datetime import datetime, timezone

        if not export_ids:
            raise ValidationError("No export IDs provided for bulk download.")

        layout = StorageLayout.from_root(self.settings.storage_root)
        zip_temp_dir = layout.temp / "zip_downloads"
        zip_temp_dir.mkdir(parents=True, exist_ok=True)

        now_ts = time.time()
        for old_zip in zip_temp_dir.glob("*.zip"):
            try:
                if now_ts - old_zip.stat().st_mtime > 3600:
                    old_zip.unlink(missing_ok=True)
            except Exception:
                pass

        download_info = self.get_cross_project_bulk_download_info(export_ids)
        if download_info["ready_count"] == 0:
            raise ValidationError(
                "None of the selected video exports are completed and ready for download.",
                details={"unavailable": download_info["unavailable_items"]},
            )

        total_bytes = download_info["total_bytes"]
        free_bytes = shutil.disk_usage(zip_temp_dir).free
        if free_bytes < total_bytes * 1.2:
            raise StorageQuotaExceededError(
                f"Insufficient disk space in temporary storage. Required: {total_bytes * 1.2 / (1024*1024):.1f} MB, Available: {free_bytes / (1024*1024):.1f} MB"
            )

        archive_name = f"zezedit_bulk_exports_{uuid.uuid4().hex[:8]}.zip"
        zip_path = zip_temp_dir / archive_name

        storage_root = self.settings.storage_root.resolve()
        included_files = []
        skipped_files = []
        used_arcnames: set = set()

        with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            with sqlite_session(self.db_path) as conn:
                for exp_id in export_ids:
                    row = conn.execute(
                        "SELECT id, project_id, title, status, output_path, output_filename, file_size_bytes FROM exports WHERE id = ?",
                        (exp_id,),
                    ).fetchone()
                    if not row:
                        skipped_files.append({"id": exp_id, "reason": "Export record not found"})
                        continue
                    exp = dict(row)
                    if exp["status"] != "completed" or not exp["output_path"]:
                        skipped_files.append({"id": exp_id, "reason": f"Export status is {exp['status']}"})
                        continue
                    file_path = Path(exp["output_path"]).resolve()
                    if not file_path.exists() or not file_path.is_file():
                        skipped_files.append({"id": exp_id, "reason": f"File missing at {file_path}"})
                        continue
                    if not file_path.is_relative_to(storage_root):
                        skipped_files.append({"id": exp_id, "reason": "Security violation: file path is outside storage root"})
                        continue

                    clean_title = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', exp.get("title") or 'short').strip('_')
                    base_arcname = f"{clean_title}_{exp['id'][:6]}.mp4"
                    arcname = base_arcname
                    counter = 1
                    while arcname in used_arcnames:
                        arcname = f"{clean_title}_{exp['id'][:6]}_{counter}.mp4"
                        counter += 1
                    used_arcnames.add(arcname)

                    zf.write(file_path, arcname=arcname)
                    included_files.append({
                        "id": exp["id"],
                        "project_id": exp.get("project_id"),
                        "title": exp.get("title"),
                        "arcname": arcname,
                        "size_bytes": file_path.stat().st_size,
                    })

            manifest = {
                "archive_type": "cross_project_bulk_export_download",
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "total_requested": len(export_ids),
                "total_included": len(included_files),
                "total_skipped": len(skipped_files),
                "included_videos": included_files,
                "skipped": skipped_files,
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))

        return zip_path, archive_name


    def cancel_export_render(self, project_id: str, export_id: str) -> Dict[str, Any]:
        """Cancel an ongoing render job and terminate the FFmpeg process."""
        export = self.get_export(project_id, export_id)
        if not export.render_job_id:
            return {"status": export.status, "cancelled": False}

        job_id = export.render_job_id

        # Terminate active process
        with _PROCESS_LOCK:
            proc = _ACTIVE_RENDER_PROCESSES.get(job_id)
            if proc:
                logger.info("Terminating FFmpeg render process (PID %d) for job %s", proc.pid, job_id)
                try:
                    proc.kill()
                except Exception as exc:
                    logger.warning("Failed to kill FFmpeg process: %s", exc)

        self.jobs.request_cancellation(job_id)

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE exports SET status = 'cancelled', error_message = 'Cancelled by user', completed_at = datetime('now') WHERE id = ?",
                (export_id,),
            )

        return {"export_id": export_id, "job_id": job_id, "status": "cancelled"}

    # -------------------------------------------------------------------------
    # Multi-Target Export Batching (P2.7)
    # -------------------------------------------------------------------------

    def submit_multi_target_batch(
        self,
        project_id: str,
        request: MultiTargetExportRequest,
        auto_dispatch: bool = True,
    ) -> ExportBatchRecord:
        """Submit a multi-target batch export for a candidate or timeline across multiple aspect ratios."""
        if not request.candidate_id and not request.timeline_id:
            raise ValidationError("Either candidate_id or timeline_id must be provided for multi-target batch export.")

        if not request.target_aspect_ratios:
            raise ValidationError("At least one target aspect ratio must be requested.")

        ratio_to_preset = {
            "9:16": "shorts_reels_9_16",
            "16:9": "landscape_16_9",
            "1:1": "square_1_1",
            "4:5": "portrait_4_5",
            "4:3": "standard_4_3",
            "3:4": "tall_3_4",
        }

        resolved_presets: List[ExportPreset] = []
        for target in request.target_aspect_ratios:
            preset_id = ratio_to_preset.get(target, target)
            preset = STANDARD_EXPORT_PRESETS.get(preset_id)
            if not preset:
                raise ValidationError(f"Unsupported export target/preset: '{target}'. Supported: 9:16, 16:9, 1:1, 4:5.")
            if preset not in resolved_presets:
                resolved_presets.append(preset)

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            # 1. Project validation
            proj = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not proj:
                raise NotFoundError(f"Project '{project_id}' does not exist.")

            # 2. Source validation
            source_revision = 1
            media_asset_id = None
            base_title = request.title or "Batch Export"

            if request.candidate_id:
                cand = conn.execute(
                    "SELECT * FROM shorts_candidates WHERE id = ? AND project_id = ?",
                    (request.candidate_id, project_id),
                ).fetchone()
                if not cand:
                    raise NotFoundError(f"Shorts candidate '{request.candidate_id}' not found in project '{project_id}'.")
                media_asset_id = cand["media_asset_id"]
                base_title = request.title or cand["title"] or cand["suggested_title"] or f"Short_{cand['id'][:8]}"

                # P1.7 Missing media check
                asset = conn.execute(
                    "SELECT * FROM media_assets WHERE id = ? AND project_id = ?",
                    (media_asset_id, project_id),
                ).fetchone()
                if not asset:
                    raise NotFoundError(f"Media asset '{media_asset_id}' not found.")
                if asset["availability_status"] == "missing":
                    raise MediaFileMissingError(
                        f"Media asset '{asset['id']}' is marked as missing. Relink the physical source file.",
                        details={"media_asset_id": asset["id"], "file_path": asset["storage_path"]},
                    )
                src_path = Path(asset["storage_path"]) if asset["is_external"] else self.layout.media / asset["storage_path"]
                if not src_path.exists():
                    raise MediaFileMissingError(
                        f"Physical media file does not exist on disk: {src_path}",
                        details={"media_asset_id": asset["id"], "file_path": str(src_path)},
                    )

            elif request.timeline_id:
                from app.services.timeline_service import TimelineService
                tl_service = TimelineService(self.settings, self.db_path)
                timeline = tl_service.get_timeline(request.timeline_id)
                if timeline.duration <= 0.1:
                    raise ValidationError("Timeline is empty or has zero duration.")
                base_title = request.title or f"{timeline.name} Batch"
                source_revision = getattr(timeline, "revision", 1) or 1

                # Check all referenced media
                referenced_media_ids = set()
                for tr in timeline.tracks:
                    for cl in tr.clips:
                        if cl.source_media_id:
                            referenced_media_ids.add(cl.source_media_id)

                for m_id in referenced_media_ids:
                    row = conn.execute("SELECT storage_path, availability_status FROM media_assets WHERE id = ?", (m_id,)).fetchone()
                    if not row:
                        raise NotFoundError(f"Referenced media asset '{m_id}' not found.")
                    if row["availability_status"] == "missing":
                        raise MediaFileMissingError(f"Media asset '{m_id}' is marked missing. Relink file.")
                    raw_p = row["storage_path"]
                    p = Path(raw_p) if Path(raw_p).is_absolute() else (self.layout.media / raw_p)
                    if not p.exists():
                        raise MediaFileMissingError(f"Source media file not found on disk: {p}")
                media_asset_id = list(referenced_media_ids)[0] if referenced_media_ids else "timeline"

            # 3. P1.9 Quota check for total batch
            from app.services.storage import StorageService
            storage_svc = StorageService(self.settings)
            incoming_est = len(resolved_presets) * 12 * 1024 * 1024
            allowed, quota_err = storage_svc.check_quota_for_operation("generated_video", incoming_bytes=incoming_est)
            if not allowed and quota_err:
                raise StorageQuotaExceededError(
                    quota_err,
                    details={"category": "generated_video", "required_bytes": incoming_est},
                )

            batch_id = f"expbatch_{uuid.uuid4().hex[:12]}"
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            targets_list = [p.target_aspect_ratio for p in resolved_presets]

            conn.execute(
                """
                INSERT INTO export_batches (
                    id, project_id, timeline_id, candidate_id, source_revision,
                    title, requested_targets_json, total_targets, completed_targets,
                    failed_targets, status, progress_pct, error_message, created_at,
                    updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'queued', 0.0, NULL, ?, ?, NULL)
                """,
                (
                    batch_id,
                    project_id,
                    request.timeline_id,
                    request.candidate_id,
                    source_revision,
                    base_title,
                    json.dumps(targets_list),
                    len(resolved_presets),
                    now_iso,
                    now_iso,
                ),
            )

            batch_items: List[ExportBatchItem] = []
            clean_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', base_title)[:30]

            for preset in resolved_presets:
                exp_id = f"exp_{uuid.uuid4().hex[:12]}"
                ratio_suffix = preset.target_aspect_ratio.replace(":", "x")
                out_filename = f"{clean_title.lower()}_{ratio_suffix}_{exp_id[-6:]}.mp4"

                # Create job
                if request.candidate_id:
                    input_cfg = {
                        "export_id": exp_id,
                        "batch_id": batch_id,
                        "project_id": project_id,
                        "candidate_id": request.candidate_id,
                        "media_asset_id": media_asset_id,
                        "preset_id": preset.preset_id,
                        "title": f"{base_title} ({preset.target_aspect_ratio})",
                        "output_filename": out_filename,
                        "caption_config": request.caption_config.model_dump() if request.caption_config else CaptionConfig().model_dump(),
                        "audio_config": request.audio_config.model_dump() if request.audio_config else AudioConfig().model_dump(),
                        "crf": request.crf or preset.crf,
                        "is_preview": request.is_preview,
                        "acceleration_mode": request.acceleration_mode,
                    }
                    job = self.jobs.create_job(
                        job_type="export_render",
                        project_id=project_id,
                        priority=100,
                        input_config=input_cfg,
                        media_asset_id=media_asset_id,
                        auto_dispatch=False,
                    )
                else:
                    input_cfg = {
                        "export_id": exp_id,
                        "batch_id": batch_id,
                        "timeline_id": request.timeline_id,
                        "preset_id": preset.preset_id,
                        "title": f"{base_title} ({preset.target_aspect_ratio})",
                        "crf": request.crf or preset.crf,
                        "include_audio": True,
                        "acceleration_mode": request.acceleration_mode,
                    }
                    job = self.jobs.create_job(
                        job_type="timeline_render",
                        project_id=project_id,
                        priority=100,
                        input_config=input_cfg,
                        auto_dispatch=False,
                    )

                conn.execute(
                    """
                    INSERT INTO exports (
                        id, project_id, candidate_id, media_asset_id, timeline_id,
                        batch_id, render_job_id, title, export_preset, target_aspect_ratio,
                        target_width, target_height, video_codec, audio_codec, pixel_fmt,
                        fps, crf, video_bitrate, audio_bitrate, caption_config_json,
                        audio_config_json, output_path, output_filename, file_size_bytes,
                        duration_seconds, status, validation_status, validation_details_json,
                        stream_topology_json, error_message, created_at, completed_at
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, NULL, ?, 0, 0, 'queued', 'unvalidated', '{}',
                        NULL, NULL, ?, NULL
                    )
                    """,
                    (
                        exp_id,
                        project_id,
                        request.candidate_id,
                        media_asset_id,
                        request.timeline_id,
                        batch_id,
                        job.id,
                        f"{base_title} ({preset.target_aspect_ratio})",
                        preset.preset_id,
                        preset.target_aspect_ratio,
                        preset.target_width if not request.is_preview else int(preset.target_width * 480 / preset.target_height),
                        preset.target_height if not request.is_preview else 480,
                        preset.video_codec,
                        preset.audio_codec,
                        preset.pixel_fmt,
                        preset.fps,
                        request.crf or preset.crf,
                        preset.video_bitrate,
                        preset.audio_bitrate,
                        json.dumps(request.caption_config.model_dump() if request.caption_config else {}),
                        json.dumps(request.audio_config.model_dump() if request.audio_config else {}),
                        out_filename,
                        now_iso,
                    ),
                )
                batch_items.append(
                    ExportBatchItem(
                        export_id=exp_id,
                        target_aspect_ratio=preset.target_aspect_ratio,
                        preset_id=preset.preset_id,
                        status="queued",
                        progress_pct=0.0,
                        output_filename=out_filename,
                    )
                )

        if auto_dispatch:
            batch_thread = threading.Thread(
                target=self._execute_multi_target_batch,
                args=(batch_id,),
                daemon=True,
                name=f"export_batch_{batch_id}",
            )
            batch_thread.start()

        return ExportBatchRecord(
            id=batch_id,
            project_id=project_id,
            timeline_id=request.timeline_id,
            candidate_id=request.candidate_id,
            source_revision=source_revision,
            title=base_title,
            requested_targets=targets_list,
            total_targets=len(resolved_presets),
            completed_targets=0,
            failed_targets=0,
            status="queued",
            progress_pct=0.0,
            created_at=now_iso,
            updated_at=now_iso,
            items=batch_items,
        )

    def _execute_multi_target_batch(self, batch_id: str) -> None:
        """Background worker executing batch export items with bounded concurrency."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            batch = conn.execute("SELECT * FROM export_batches WHERE id = ?", (batch_id,)).fetchone()
            if not batch:
                logger.error("Export batch %s not found for execution", batch_id)
                return
            conn.execute(
                "UPDATE export_batches SET status = 'rendering', updated_at = datetime('now') WHERE id = ?",
                (batch_id,),
            )

        logger.info("Starting execution of export batch %s", batch_id)

        def _render_item(exp_id: str, job_id: str, is_timeline: bool, project_id: str, timeline_id: Optional[str], preset: ExportPreset) -> None:
            # Concurrency is enforced once inside execute_render_job / _execute_timeline_render via render_worker_slot()
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                b_cur = conn.execute("SELECT status FROM export_batches WHERE id = ?", (batch_id,)).fetchone()
                if b_cur and b_cur["status"] in ("cancelling", "cancelled"):
                    logger.info("Skipping export %s as batch %s is cancelled", exp_id, batch_id)
                    return

            try:
                if is_timeline:
                    from app.models.timeline import TimelineRenderRequest
                    tl_req = TimelineRenderRequest(preset_id=preset.preset_id)
                    from app.services.timeline_renderer import TimelineRenderer
                    tl_renderer = TimelineRenderer(self.settings, self.db_path)
                    tl_renderer._execute_timeline_render(job_id, project_id, timeline_id, preset, tl_req)
                else:
                    self.execute_render_job(job_id)
            except Exception as item_err:
                logger.error("Batch item %s (job %s) failed: %s", exp_id, job_id, item_err)
            finally:
                self._sync_batch_progress(batch_id)

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM exports WHERE batch_id = ? AND status != 'completed'", (batch_id,)).fetchall()

        threads: List[threading.Thread] = []
        for r in rows:
            is_tl = bool(r["timeline_id"])
            preset = STANDARD_EXPORT_PRESETS.get(r["export_preset"], STANDARD_EXPORT_PRESETS["shorts_reels_9_16"])
            t = threading.Thread(
                target=_render_item,
                args=(r["id"], r["render_job_id"], is_tl, r["project_id"], r["timeline_id"], preset),
                daemon=True,
                name=f"batch_item_{r['id']}",
            )
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        self._sync_batch_progress(batch_id)
        logger.info("Export batch %s execution finished", batch_id)

    def _sync_batch_progress(self, batch_id: str) -> None:
        """Recalculate and update batch progress and aggregate state."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            items = conn.execute("SELECT status, render_job_id FROM exports WHERE batch_id = ?", (batch_id,)).fetchall()
            if not items:
                return

            completed = sum(1 for it in items if it["status"] == "completed")
            failed = sum(1 for it in items if it["status"] == "failed")
            cancelled = sum(1 for it in items if it["status"] == "cancelled")
            total = len(items)

            total_pct = 0.0
            for it in items:
                if it["status"] == "completed":
                    total_pct += 100.0
                elif it["status"] in ("failed", "cancelled"):
                    total_pct += 100.0
                elif it["render_job_id"]:
                    try:
                        j = self.jobs.get_job(it["render_job_id"])
                        total_pct += (j.progress_pct or 0.0)
                    except Exception:
                        pass

            avg_progress = round(total_pct / max(1, total), 1)
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

            if completed == total:
                agg_status = "completed"
                completed_at = now_iso
            elif (completed + failed + cancelled) >= total:
                if completed > 0 and failed > 0:
                    agg_status = "partial"
                elif failed > 0 and completed == 0:
                    agg_status = "failed"
                elif cancelled > 0:
                    agg_status = "cancelled"
                else:
                    agg_status = "completed"
                completed_at = now_iso
            else:
                agg_status = "rendering"
                completed_at = None

            conn.execute(
                """
                UPDATE export_batches
                SET completed_targets = ?, failed_targets = ?, progress_pct = ?, status = ?, completed_at = coalesce(completed_at, ?), updated_at = ?
                WHERE id = ?
                """,
                (completed, failed, avg_progress, agg_status, completed_at, now_iso, batch_id),
            )

    def get_export_batch(self, project_id: str, batch_id: str) -> ExportBatchRecord:
        """Fetch status and item details for a specific export batch."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            b = conn.execute(
                "SELECT * FROM export_batches WHERE id = ? AND project_id = ?",
                (batch_id, project_id),
            ).fetchone()
            if not b:
                raise NotFoundError(f"Export batch '{batch_id}' not found in project '{project_id}'.")

            exp_rows = conn.execute(
                "SELECT * FROM exports WHERE batch_id = ? ORDER BY created_at ASC",
                (batch_id,),
            ).fetchall()

            items: List[ExportBatchItem] = []
            for r in exp_rows:
                pct = 0.0
                if r["status"] == "completed":
                    pct = 100.0
                elif r["render_job_id"]:
                    try:
                        j = self.jobs.get_job(r["render_job_id"])
                        pct = j.progress_pct or 0.0
                    except Exception:
                        pass
                items.append(
                    ExportBatchItem(
                        export_id=r["id"],
                        target_aspect_ratio=r["target_aspect_ratio"],
                        preset_id=r["export_preset"],
                        status=r["status"],
                        progress_pct=pct,
                        output_filename=r["output_filename"],
                        file_size_bytes=r["file_size_bytes"] or 0,
                        validation_status=r["validation_status"],
                        error_message=r["error_message"],
                    )
                )

            return ExportBatchRecord(
                id=b["id"],
                project_id=b["project_id"],
                timeline_id=b["timeline_id"],
                candidate_id=b["candidate_id"],
                source_revision=b["source_revision"],
                title=b["title"],
                requested_targets=json.loads(b["requested_targets_json"] or "[]"),
                total_targets=b["total_targets"],
                completed_targets=b["completed_targets"],
                failed_targets=b["failed_targets"],
                status=b["status"],
                progress_pct=b["progress_pct"],
                error_message=b["error_message"],
                created_at=b["created_at"],
                updated_at=b["updated_at"],
                completed_at=b["completed_at"],
                items=items,
            )

    def list_export_batches(
        self,
        project_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> List[ExportBatchRecord]:
        """List export batches for a project."""
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id FROM export_batches WHERE project_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (project_id, limit, offset),
            ).fetchall()
        return [self.get_export_batch(project_id, r["id"]) for r in rows]

    def cancel_export_batch(self, project_id: str, batch_id: str) -> Dict[str, Any]:
        """Cancel all in-flight rendering jobs for an export batch."""
        batch = self.get_export_batch(project_id, batch_id)
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE export_batches SET status = 'cancelled', updated_at = datetime('now') WHERE id = ?",
                (batch_id,),
            )
            exp_rows = conn.execute("SELECT id FROM exports WHERE batch_id = ?", (batch_id,)).fetchall()

        for r in exp_rows:
            try:
                self.cancel_export_render(project_id, r["id"])
            except Exception:
                pass

        self._sync_batch_progress(batch_id)
        return {"batch_id": batch_id, "status": "cancelled"}

    def retry_export_batch(
        self,
        project_id: str,
        batch_id: str,
        auto_dispatch: bool = True,
    ) -> ExportBatchRecord:
        """Retry only the failed items inside an export batch."""
        batch = self.get_export_batch(project_id, batch_id)
        failed_items = [it for it in batch.items if it.status == "failed"]
        if not failed_items:
            return batch

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            for it in failed_items:
                conn.execute(
                    "UPDATE exports SET status = 'queued', error_message = NULL WHERE id = ?",
                    (it.export_id,),
                )
                exp_row = conn.execute("SELECT render_job_id FROM exports WHERE id = ?", (it.export_id,)).fetchone()
                if exp_row and exp_row["render_job_id"]:
                    conn.execute(
                        "UPDATE jobs SET status = 'queued', error_message = NULL, progress_pct = 0.0 WHERE id = ?",
                        (exp_row["render_job_id"],),
                    )
            conn.execute(
                "UPDATE export_batches SET status = 'queued', failed_targets = 0, updated_at = datetime('now') WHERE id = ?",
                (batch_id,),
            )

        if auto_dispatch:
            batch_thread = threading.Thread(
                target=self._execute_multi_target_batch,
                args=(batch_id,),
                daemon=True,
                name=f"export_batch_retry_{batch_id}",
            )
            batch_thread.start()

        return self.get_export_batch(project_id, batch_id)

    # -------------------------------------------------------------------------
    # Core 15-Stage Execution Pipeline
    # -------------------------------------------------------------------------

    def execute_render_job(self, job_id: str) -> Dict[str, Any]:
        """Execute the 15-stage export render synchronously, reporting progress to JobOrchestrator."""
        with _PROCESS_LOCK:
            is_active = job_id in _ACTIVE_JOB_IDS
        if is_active:
            logger.info("Job %s is already actively being rendered by another worker; waiting for completion.", job_id)
            for _ in range(240):
                time.sleep(0.5)
                cur_job = self.jobs.get_job(job_id)
                if cur_job.status in ("completed", "failed", "cancelled"):
                    break
            final_job = self.jobs.get_job(job_id)
            if final_job.status == "completed":
                res = {"status": "completed"}
                if hasattr(final_job, "result_metadata") and isinstance(final_job.result_metadata, dict):
                    res.update(final_job.result_metadata)
                if "output_path" not in res:
                    with sqlite_session(self.db_path) as conn:
                        conn.row_factory = sqlite3.Row
                        exp_row = conn.execute("SELECT * FROM exports WHERE render_job_id = ?", (job_id,)).fetchone()
                        if exp_row and exp_row["output_path"]:
                            res["output_path"] = exp_row["output_path"]
                            res["export_id"] = exp_row["id"]
                return res
            return {"status": final_job.status}

        with _PROCESS_LOCK:
            _ACTIVE_JOB_IDS.add(job_id)

        job = self.jobs.get_job(job_id)
        if job.status == "completed":
            with _PROCESS_LOCK:
                _ACTIVE_JOB_IDS.discard(job_id)
            res = {"status": "completed"}
            if hasattr(job, "result_metadata") and isinstance(job.result_metadata, dict):
                res.update(job.result_metadata)
            if "output_path" not in res:
                with sqlite_session(self.db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    exp_row = conn.execute("SELECT * FROM exports WHERE render_job_id = ?", (job_id,)).fetchone()
                    if exp_row and exp_row["output_path"]:
                        res["output_path"] = exp_row["output_path"]
                        res["export_id"] = exp_row["id"]
            return res
        if job.status in ("failed", "cancelled"):
            with _PROCESS_LOCK:
                _ACTIVE_JOB_IDS.discard(job_id)
            return {"status": job.status}

        cfg = job.input_config
        export_id = cfg["export_id"]
        project_id = cfg["project_id"]
        candidate_id = cfg["candidate_id"]
        media_asset_id = cfg["media_asset_id"]
        preset_id = cfg.get("preset_id", "shorts_reels_9_16")
        is_preview = cfg.get("is_preview", False)

        caption_cfg = CaptionConfig(**cfg.get("caption_config", {}))
        audio_cfg = AudioConfig(**cfg.get("audio_config", {}))
        preset = STANDARD_EXPORT_PRESETS.get(preset_id, STANDARD_EXPORT_PRESETS["shorts_reels_9_16"])

        target_w = preset.target_width if not is_preview else int(preset.target_width * 480 / preset.target_height)
        target_h = preset.target_height if not is_preview else 480
        # Ensure even dimensions
        target_w = (target_w // 2) * 2
        target_h = (target_h // 2) * 2

        crf = cfg.get("crf", preset.crf)

        # Stage 1: Validate export request
        self.jobs.transition_job_state(job_id, "running", progress_pct=5.0, stage="validating_request")

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("UPDATE exports SET status = 'rendering' WHERE id = ?", (export_id,))

            # Stage 2: Load candidate
            cand = conn.execute(
                "SELECT * FROM shorts_candidates WHERE id = ? AND project_id = ?",
                (candidate_id, project_id),
            ).fetchone()
            if not cand:
                raise NotFoundError(f"Candidate '{candidate_id}' not found.")

            # Check if explicit interval configured in job, or check clip edits
            clip_edit_row = conn.execute(
                "SELECT * FROM candidate_clip_edits WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()

            montage_segments: List[Dict[str, Any]] = self._normalize_montage_segments(cfg.get("montage_segments"))
            if not montage_segments and not (clip_edit_row and clip_edit_row["edited_start_time"] is not None):
                try:
                    ai_expl = json.loads(cand["ai_explanation_json"] or "{}") if "ai_explanation_json" in cand.keys() and cand["ai_explanation_json"] else {}
                    montage_segments = self._normalize_montage_segments(ai_expl.get("montage_segments", []) if isinstance(ai_expl, dict) else [])
                except Exception:
                    montage_segments = []

            if cfg.get("clip_start_time") is not None and cfg.get("clip_end_time") is not None:
                clip_start = float(cfg["clip_start_time"])
                clip_end = float(cfg["clip_end_time"])
            elif clip_edit_row and clip_edit_row["edited_start_time"] is not None and clip_edit_row["edited_end_time"] is not None:
                clip_start = float(clip_edit_row["edited_start_time"])
                clip_end = float(clip_edit_row["edited_end_time"])
                montage_segments = []
            else:
                clip_start = float(cand["start_time"])
                clip_end = float(cand["end_time"])

            is_montage = len(montage_segments) >= 2
            use_xfade_dissolve = False
            montage_overlaps: List[float] = []
            if is_montage:
                use_xfade_dissolve, montage_overlaps = self._compute_montage_overlaps(montage_segments)
                duration = max(0.5, round(sum(s["end_time"] - s["start_time"] for s in montage_segments) - sum(montage_overlaps), 3))
            else:
                duration = max(0.5, round(clip_end - clip_start, 3))

            # Stage 3: Resolve original media
            asset = conn.execute(
                "SELECT * FROM media_assets WHERE id = ? AND project_id = ?",
                (media_asset_id, project_id),
            ).fetchone()
            if not asset:
                raise NotFoundError(f"Media asset '{media_asset_id}' not found.")

            if asset["is_external"]:
                media_path = Path(asset["storage_path"])
            else:
                media_path = self.layout.media / asset["storage_path"]

            if asset["availability_status"] == "missing" or not media_path.exists():
                raise MediaFileMissingError(f"Source media file not found on disk: {media_path}")

            source_w, source_h = self._probe_video_dimensions(
                media_path,
                int(asset["width"] or 1920),
                int(asset["height"] or 1080),
            )
            has_audio = self._check_media_has_audio(media_path)
            meta = json.loads(asset["metadata_json"] or "{}") if "metadata_json" in asset.keys() and asset["metadata_json"] else {}
            source_color_meta = extract_video_color_meta(meta)
            is_10bit = bool(source_color_meta["is_10bit"] or source_color_meta["is_hdr"])

            # Stage 4 & 5: Load or resolve reframing instructions
            self.jobs.transition_job_state(job_id, "running", progress_pct=15.0, stage="resolving_framing")

            keyframes = self._resolve_keyframes(
                conn=conn,
                project_id=project_id,
                media_asset_id=media_asset_id,
                candidate_id=candidate_id,
                plan_id=cfg.get("reframing_plan_id"),
                revision_id=cfg.get("framing_revision_id"),
                target_aspect=preset.target_aspect_ratio,
                start_time=clip_start,
                end_time=clip_end,
                source_w=source_w,
                source_h=source_h,
                clip_edit=dict(clip_edit_row) if clip_edit_row else None,
                job_id=job_id,
                montage_segments=montage_segments if is_montage else None,
            )

            # Stage 6: Validate source interval
            if clip_start < 0 or clip_end <= clip_start:
                raise ValidationError(f"Invalid clip bounds: [{clip_start}, {clip_end}]")

            # Load transcript segments for captions
            transcript_rows = conn.execute(
                """
                SELECT * FROM transcript_segments
                WHERE media_asset_id = ? AND start_time < ? AND end_time > ?
                ORDER BY start_time ASC
                """,
                (media_asset_id, clip_end, clip_start),
            ).fetchall()
            segments = [dict(r) for r in transcript_rows]

            # Overlay any non-destructive transcript corrections (ZEZ-025)
            corr_rows = conn.execute(
                """
                SELECT segment_id, corrected_text FROM transcript_corrections
                WHERE media_asset_id = ?
                """,
                (media_asset_id,),
            ).fetchall()
            corr_map = {c["segment_id"]: c["corrected_text"] for c in corr_rows if c["segment_id"]}
            for s in segments:
                if s["id"] in corr_map:
                    s["text"] = corr_map[s["id"]]

        # Resolve hardware acceleration encoder
        hw_svc = get_hardware_acceleration_service(self.db_path)
        target_codec = getattr(preset, "video_codec", "libx264")
        requested_mode = cfg.get("acceleration_mode")
        resolved_enc = hw_svc.resolve_encoder(
            requested_mode=requested_mode,
            target_codec=target_codec,
            quality_crf=crf,
            is_10bit=is_10bit,
            is_preview=is_preview,
        )

        # Stage 7: Prepare temporary workspace
        job_temp_dir = self.layout.temp / f"job_{job_id}"
        job_temp_dir.mkdir(parents=True, exist_ok=True)
        temp_rendered_mp4 = job_temp_dir / "render_scratch.mp4"

        attempt_enc = resolved_enc
        max_attempts = 2 if resolved_enc.family != "cpu" else 1
        render_success = False
        last_error = None
        t_render_start = None
        t_render_end = None
        cancelled_early = False

        try:
            with render_worker_slot():
                for attempt in range(max_attempts):
                    if attempt > 0:
                        logger.warning("Hardware render failed with encoder '%s'. Initiating whole-export CPU fallback...", resolved_enc.encoder_name)
                        self.jobs.transition_job_state(job_id, "running", progress_pct=25.0, stage="hardware_fallback_cpu")
                        if temp_rendered_mp4.exists():
                            try:
                                temp_rendered_mp4.unlink(missing_ok=True)
                            except Exception:
                                pass
                        attempt_enc = hw_svc.resolve_cpu_fallback(
                            resolved_enc,
                            quality_crf=crf,
                            is_preview=is_preview,
                            fallback_reason=last_error,
                        )

                    # Stage 8 & 9: Build video filtergraph (Dynamic Crop + Scaling + Pixel Format)
                    self.jobs.transition_job_state(job_id, "running", progress_pct=25.0 if attempt == 0 else 30.0, stage="compiling_filtergraph")

                    caption_start = 0.0 if is_montage else clip_start
                    caption_end = duration if is_montage else clip_end
                    caption_segments = segments

                    if is_montage:
                        # Remap transcript segments and word timings onto stitched montage timeline
                        remapped_segments: List[Dict[str, Any]] = []
                        timeline_offset = 0.0
                        for idx_m, seg in enumerate(montage_segments):
                            ms = seg["start_time"]
                            me = seg["end_time"]
                            seg_dur = me - ms
                            for tr in segments:
                                ts0 = float(tr.get("start_time", 0.0))
                                te0 = float(tr.get("end_time", 0.0))
                                if te0 <= ms or ts0 >= me:
                                    continue
                                new_tr = dict(tr)
                                clipped_s = max(ms, ts0)
                                clipped_e = min(me, te0)
                                new_tr["start_time"] = round(timeline_offset + (clipped_s - ms), 3)
                                new_tr["end_time"] = round(timeline_offset + (clipped_e - ms), 3)
                                if tr.get("words_json"):
                                    try:
                                        wlist = json.loads(tr["words_json"]) if isinstance(tr["words_json"], str) else list(tr["words_json"])
                                        new_words = []
                                        for w in wlist:
                                            ws = float(w.get("start", w.get("start_time", 0.0)))
                                            we = float(w.get("end", w.get("end_time", 0.0)))
                                            if we > ms and ws < me:
                                                nw = dict(w)
                                                nw_s = round(timeline_offset + (max(ms, ws) - ms), 3)
                                                nw_e = round(timeline_offset + (min(me, we) - ms), 3)
                                                if "start" in nw:
                                                    nw["start"] = nw_s
                                                if "start_time" in nw:
                                                    nw["start_time"] = nw_s
                                                if "end" in nw:
                                                    nw["end"] = nw_e
                                                if "end_time" in nw:
                                                    nw["end_time"] = nw_e
                                                new_words.append(nw)
                                        new_tr["words_json"] = json.dumps(new_words)
                                    except Exception:
                                        pass
                                remapped_segments.append(new_tr)
                            ov = montage_overlaps[idx_m] if idx_m < len(montage_overlaps) else 0.0
                            timeline_offset += max(0.0, seg_dur - ov)
                        caption_segments = remapped_segments

                    crop_filter, cw, ch = build_crop_filter_expression(
                        keyframes=keyframes,
                        start_time=clip_start,
                        end_time=clip_end,
                        source_w=source_w,
                        source_h=source_h,
                        output_w=target_w,
                        output_h=target_h,
                    )

                    vf_filters = [crop_filter]
                    if source_color_meta.get("is_hdr"):
                        hdr_out_fmt = (
                            attempt_enc.pixel_fmt
                            if ("10" in attempt_enc.pixel_fmt or "p010" in attempt_enc.pixel_fmt)
                            else ("yuv420p10le" if is_10bit else "yuv420p")
                        )
                        vf_filters.insert(0, build_hdr_to_bt709_filter(source_color_meta, output_pix_fmt=hdr_out_fmt))
                    from app.models.export import ARTISTIC_STYLE_PRESETS
                    style_key = str(cfg.get("artistic_style") or "natural").lower().strip()
                    style_preset = ARTISTIC_STYLE_PRESETS.get(style_key, ARTISTIC_STYLE_PRESETS["natural"])
                    style_vf = str(style_preset.get("video_filter") or "").strip()
                    style_fade_sec = float(style_preset.get("audio_fade_sec", 0.025))
                    if style_vf:
                        vf_filters.append(style_vf)

                    # Stage 10: Generate and attach captions if requested
                    ass_generated = False
                    if caption_cfg.mode != "none":
                        caption_engine = CaptionEngine(caption_cfg)
                        ass_path = job_temp_dir / "captions.ass"
                        generated_ass = caption_engine.generate_ass_file(
                            transcript_segments=caption_segments,
                            clip_start_time=caption_start,
                            clip_end_time=caption_end,
                            output_file_path=ass_path,
                            canvas_width=target_w,
                            canvas_height=target_h,
                        )
                        if generated_ass and generated_ass.exists():
                            ass_generated = True
                            # Use relative filename inside job_temp_dir to completely avoid Windows path escaping issues
                            vf_filters.append("ass=filename=captions.ass")

                    # Match resolved hardware or software pixel format
                    if attempt_enc.filter_format:
                        vf_filters.append(attempt_enc.filter_format)

                    vf_str = ",".join(vf_filters)

                    # Stage 11: Apply audio processing filters
                    self.jobs.transition_job_state(job_id, "running", progress_pct=45.0, stage="processing_audio")
                    audio_pipe = AudioPipeline(audio_cfg)
                    af_str, extra_audio_args = audio_pipe.build_audio_filters(
                        duration=duration,
                        has_source_audio=has_audio,
                    )

                    # Stage 12: Encode video and audio with real-time FFmpeg progress
                    self.jobs.transition_job_state(job_id, "running", progress_pct=50.0, stage="rendering_video")

                    if is_montage:
                        # Multi-segment FFmpeg stitching with per-cut dynamic subject framing + xfade/acrossfade transitions
                        fc_parts: List[str] = []
                        v_labels: List[str] = []
                        a_labels: List[str] = []
                        seg_durs: List[float] = []
                        default_cx = keyframes[0].crop_x if keyframes else max(0, (source_w - cw) // 2)
                        default_cy = keyframes[0].crop_y if keyframes else 0

                        for idx_m, seg in enumerate(montage_segments):
                            ms = seg["start_time"]
                            me = seg["end_time"]
                            seg_dur = max(0.2, me - ms)
                            seg_durs.append(seg_dur)
                            mid_t = (ms + me) * 0.5
                            if keyframes:
                                nearest_kf = min(keyframes, key=lambda kf: abs(kf.timestamp - mid_t))
                                seg_cx, seg_cy = nearest_kf.crop_x, nearest_kf.crop_y
                            else:
                                seg_cx, seg_cy = default_cx, default_cy
                            eff_cw = max(2, (min(cw, source_w) // 2) * 2)
                            eff_ch = max(2, (min(ch, source_h) // 2) * 2)
                            seg_cx = max(0, min(source_w - eff_cw, (seg_cx // 2) * 2))
                            seg_cy = max(0, min(source_h - eff_ch, (seg_cy // 2) * 2))
                            seg_crop = f"crop={eff_cw}:{eff_ch}:{seg_cx}:{seg_cy},scale={target_w}:{target_h},setsar=1"
                            seg_hdr = (
                                f",{build_hdr_to_bt709_filter(source_color_meta, output_pix_fmt='yuv420p10le' if is_10bit else 'yuv420p')}"
                                if source_color_meta.get("is_hdr")
                                else ""
                            )
                            seg_pix = (
                                attempt_enc.pixel_fmt
                                if ("10" in attempt_enc.pixel_fmt or "p010" in attempt_enc.pixel_fmt)
                                else ("yuv420p10le" if is_10bit else "yuv420p")
                            )
                            fc_parts.append(
                                f"[0:v]trim=start={ms:.3f}:end={me:.3f},setpts=PTS-STARTPTS{seg_hdr},"
                                f"{seg_crop},fps={preset.fps},settb=AVTB,format={seg_pix}[v{idx_m}]"
                            )
                            v_labels.append(f"[v{idx_m}]")
                            if has_audio:
                                if use_xfade_dissolve:
                                    fc_parts.append(f"[0:a]atrim=start={ms:.3f}:end={me:.3f},asetpts=PTS-STARTPTS[a{idx_m}]")
                                else:
                                    req_fade = float(seg.get("transition_duration", style_fade_sec) or style_fade_sec)
                                    fade_d = min(max(style_fade_sec, req_fade), seg_dur * 0.15)
                                    fade_out_st = max(0.0, seg_dur - fade_d)
                                    fc_parts.append(
                                        f"[0:a]atrim=start={ms:.3f}:end={me:.3f},asetpts=PTS-STARTPTS,"
                                        f"afade=t=in:st=0:d={fade_d:.3f},afade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f}[a{idx_m}]"
                                    )
                                a_labels.append(f"[a{idx_m}]")

                        n_segs = len(montage_segments)
                        v_post: List[str] = []
                        if style_vf:
                            v_post.append(style_vf)
                        if ass_generated:
                            v_post.append("ass=filename=captions.ass")
                        if attempt_enc.filter_format:
                            v_post.append(attempt_enc.filter_format)

                        if use_xfade_dissolve:
                            cur_v = v_labels[0]
                            acc_t = seg_durs[0]
                            for idx_m in range(1, n_segs):
                                ov = montage_overlaps[idx_m - 1]
                                offset = max(0.05, round(acc_t - ov, 3))
                                nxt_v = "[vcat]" if (idx_m == n_segs - 1 and v_post) else ("[vout]" if idx_m == n_segs - 1 else f"[vx{idx_m}]")
                                fc_parts.append(f"{cur_v}{v_labels[idx_m]}xfade=transition=fade:duration={ov:.3f}:offset={offset:.3f}{nxt_v}")
                                cur_v = nxt_v
                                acc_t = offset + seg_durs[idx_m]
                            if v_post:
                                fc_parts.append(f"[vcat]{','.join(v_post)}[vout]")
                        elif v_post:
                            fc_parts.append(f"{''.join(v_labels)}concat=n={n_segs}:v=1:a=0[vcat]")
                            fc_parts.append(f"[vcat]{','.join(v_post)}[vout]")
                        else:
                            fc_parts.append(f"{''.join(v_labels)}concat=n={n_segs}:v=1:a=0[vout]")

                        cmd = [
                            self.settings.ffmpeg_path or "ffmpeg",
                            "-y",
                            "-i", str(media_path.resolve()),
                        ]
                        if has_audio:
                            if use_xfade_dissolve:
                                cur_a = a_labels[0]
                                for idx_m in range(1, n_segs):
                                    ov = montage_overlaps[idx_m - 1]
                                    nxt_a = "[acat]" if (idx_m == n_segs - 1 and af_str) else ("[aout]" if idx_m == n_segs - 1 else f"[ax{idx_m}]")
                                    fc_parts.append(f"{cur_a}{a_labels[idx_m]}acrossfade=d={ov:.3f}:c1=tri:c2=tri{nxt_a}")
                                    cur_a = nxt_a
                                if af_str:
                                    fc_parts.append(f"[acat]{af_str}[aout]")
                            else:
                                if af_str:
                                    fc_parts.append(f"{''.join(a_labels)}concat=n={n_segs}:v=0:a=1[acat]")
                                    fc_parts.append(f"[acat]{af_str}[aout]")
                                else:
                                    fc_parts.append(f"{''.join(a_labels)}concat=n={n_segs}:v=0:a=1[aout]")
                            fc_graph = ";".join(fc_parts)
                            if len(fc_graph) > 6000:
                                fc_script_path = job_temp_dir / f".fc_exp_{uuid.uuid4().hex[:10]}.txt"
                                fc_script_path.write_text(fc_graph, encoding="utf-8")
                                fc_flag = detect_filter_complex_script_flag(self.settings.ffmpeg_path or "ffmpeg")
                                cmd.extend([fc_flag, str(fc_script_path), "-map", "[vout]", "-map", "[aout]"])
                            else:
                                cmd.extend(["-filter_complex", fc_graph, "-map", "[vout]", "-map", "[aout]"])
                        else:
                            fc_graph = ";".join(fc_parts)
                            if len(fc_graph) > 6000:
                                fc_script_path = job_temp_dir / f".fc_exp_{uuid.uuid4().hex[:10]}.txt"
                                fc_script_path.write_text(fc_graph, encoding="utf-8")
                                fc_flag = detect_filter_complex_script_flag(self.settings.ffmpeg_path or "ffmpeg")
                                fc_args = [fc_flag, str(fc_script_path)]
                            else:
                                fc_args = ["-filter_complex", fc_graph]
                            if extra_audio_args:
                                cmd.extend(extra_audio_args)
                                cmd.extend(fc_args + ["-map", "[vout]", "-map", "1:a:0", "-shortest"])
                            else:
                                cmd.extend(fc_args + ["-map", "[vout]"])
                        cmd.extend(attempt_enc.output_args)
                    else:
                        cmd = [
                            self.settings.ffmpeg_path or "ffmpeg",
                            "-y",
                            "-ss", f"{clip_start:.3f}",
                            "-t", f"{duration:.3f}",
                            "-i", str(media_path.resolve()),
                        ]
                        if extra_audio_args:
                            cmd.extend(extra_audio_args)
                            cmd.extend(["-map", "0:v:0", "-map", "1:a:0", "-shortest"])

                        cmd.extend(["-vf", vf_str])
                        cmd.extend(attempt_enc.output_args)

                        if af_str:
                            cmd.extend(["-af", af_str])

                    cmd.extend(build_color_metadata_args())
                    cmd.extend([
                        "-fps_mode", "cfr",
                        "-r", str(preset.fps),
                        "-c:a", preset.audio_codec,
                        "-b:a", preset.audio_bitrate,
                        "-ar", str(audio_cfg.sample_rate),
                        "-ac", str(audio_cfg.channels),
                        "-movflags", "+faststart",
                        "-threads", str(self.settings.ffmpeg_threads),
                        "-progress", "pipe:1",
                        "-nostats",
                        str(temp_rendered_mp4.resolve()),
                    ])

                    logger.info("Executing export render cmd (attempt %d, encoder %s) in %s: %s", attempt, attempt_enc.encoder_name, job_temp_dir, " ".join(cmd[:15]))

                    t_render_start = time.perf_counter()
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(job_temp_dir),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                    )

                    with _PROCESS_LOCK:
                        _ACTIVE_RENDER_PROCESSES[job_id] = proc

                    self.jobs.transition_job_state(job_id, "running", worker_pid=proc.pid, stage="rendering_video")

                    output_lines: List[str] = []
                    cancelled_early = False
                    last_render_hb = time.monotonic()
                    if proc.stdout:
                        for line in proc.stdout:
                            line_str = line.strip()
                            output_lines.append(line_str)
                            if len(output_lines) > 50:
                                output_lines.pop(0)

                            now_hb = time.monotonic()
                            if now_hb - last_render_hb >= 5.0:
                                last_render_hb = now_hb
                                try:
                                    self.jobs.record_heartbeat(job_id)
                                except Exception:
                                    pass

                            # Periodic cancellation check
                            if line_str.startswith("out_time_us=") or len(output_lines) % 10 == 0:
                                try:
                                    job_cur = self.jobs.get_job(job_id)
                                    if job_cur.status in ("cancelling", "cancelled"):
                                        cancelled_early = True
                                        proc.kill()
                                        break
                                except Exception:
                                    pass

                            if line_str.startswith("out_time_us="):
                                try:
                                    us = int(line_str.split("=")[1])
                                    curr_sec = us / 1_000_000.0
                                    pct = min(92.0, 50.0 + (curr_sec / max(0.1, duration)) * 42.0)
                                    self.jobs.transition_job_state(
                                        job_id, "running", progress_pct=round(pct, 1), stage="rendering_video"
                                    )
                                except AppError:
                                    # State transition rejected (e.g. status was transitioned to cancelling/cancelled)
                                    cancelled_early = True
                                    proc.kill()
                                    break
                                except Exception:
                                    pass

                    proc.wait()
                    t_render_end = time.perf_counter()

                    with _PROCESS_LOCK:
                        _ACTIVE_RENDER_PROCESSES.pop(job_id, None)

                    # Check if cancellation was requested or process was killed
                    job_check = self.jobs.get_job(job_id)
                    if cancelled_early or job_check.status in {"cancelling", "cancelled"}:
                        if temp_rendered_mp4.exists():
                            try:
                                temp_rendered_mp4.unlink(missing_ok=True)
                            except Exception:
                                pass
                        if job_check.status == "cancelling":
                            try:
                                self.jobs.transition_job_state(job_id, "cancelled", stage="cancelled")
                            except Exception:
                                pass
                        with sqlite_session(self.db_path) as conn:
                            conn.execute(
                                "UPDATE exports SET status = 'cancelled', error_message = 'Cancelled by user', completed_at = datetime('now') WHERE id = ?",
                                (export_id,),
                            )
                        return {"status": "cancelled"}

                    if proc.returncode == 0 and temp_rendered_mp4.exists() and temp_rendered_mp4.stat().st_size >= 100:
                        render_success = True
                        break
                    else:
                        tail = "\n".join(output_lines[-20:]) if output_lines else f"FFmpeg exited with code {proc.returncode}"
                        sanitized_tail = sanitize_diagnostic_message(tail)
                        last_error = f"Render failed (code {proc.returncode}): {sanitized_tail}"
                        if attempt_enc.family == "cpu":
                            break

            if not render_success:
                if temp_rendered_mp4.exists():
                    try:
                        temp_rendered_mp4.unlink(missing_ok=True)
                    except Exception:
                        pass
                raise ProcessingError(last_error or "FFmpeg reported success but output file was not created or is empty.")

            if render_success and has_audio and audio_cfg.normalize_loudness:
                # ZE-28.7: Lossless-video 2-pass linear -14 LUFS broadcast mastering
                self.jobs.transition_job_state(job_id, "running", progress_pct=93.0, stage="mastering_audio_lufs")
                lufs_info = master_audio_two_pass_lufs(
                    temp_rendered_mp4,
                    ffmpeg_bin=self.settings.ffmpeg_path or "ffmpeg",
                    target_i=-14.0,
                    target_tp=-1.5,
                    target_lra=11.0,
                    audio_codec=preset.audio_codec,
                    audio_bitrate=preset.audio_bitrate,
                    sample_rate=audio_cfg.sample_rate,
                    channels=audio_cfg.channels,
                )
                logger.info("Export render %s 2-pass LUFS mastering: %s", job_id, lufs_info)

            # Stage 13: Validate output
            self.jobs.transition_job_state(job_id, "running", progress_pct=94.0, stage="validating_output")
            val_details = self.validator.validate_export(
                file_path=temp_rendered_mp4,
                expected_duration=duration,
                expected_width=target_w,
                expected_height=target_h,
                expected_video_codec=attempt_enc.encoder_name,
                expected_audio_codec=preset.audio_codec if has_audio else None,
            )

            if not val_details.is_valid:
                err_summary = "; ".join(val_details.errors)
                logger.error("Output validation failed for %s: %s", temp_rendered_mp4.name, err_summary)
                raise ProcessingError(f"Export validation failed: {err_summary}")

            # Stage 14 & 15: Publish completed export and persist metadata
            self.jobs.transition_job_state(job_id, "running", progress_pct=98.0, stage="publishing_export")

            final_dir = (self.layout.exports / project_id).resolve()
            final_dir.mkdir(parents=True, exist_ok=True)
            final_output_path = final_dir / cfg["output_filename"]

            # Overwrite protection: if file exists, add timestamp suffix
            if final_output_path.exists():
                stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%H%M%S")
                final_output_path = final_dir / f"{final_output_path.stem}_{stamp}.mp4"

            final_output_path.parent.mkdir(parents=True, exist_ok=True)
            if not temp_rendered_mp4.exists():
                if final_output_path.exists():
                    logger.info("Export file %s already published", final_output_path)
                else:
                    raise ProcessingError(f"Temporary render file not found: {temp_rendered_mp4}")
            else:
                # Safe move with transient file-lock retry on Windows
                for attempt in range(5):
                    try:
                        shutil.move(str(temp_rendered_mp4), str(final_output_path))
                        break
                    except (PermissionError, FileNotFoundError):
                        if attempt == 4:
                            raise
                        time.sleep(0.2)
            final_size = final_output_path.stat().st_size

            # Calculate actual encoding FPS from duration and measured render time
            elapsed_render = max(0.0001, (t_render_end or time.perf_counter()) - (t_render_start or time.perf_counter()))
            total_frames = val_details.duration * (preset.fps or 30.0)
            encode_fps = round(total_frames / elapsed_render, 2) if elapsed_render > 0.0001 else None

            # Prepare validation details payload with fallback diagnostics if occurred
            val_dict = val_details.model_dump()
            if attempt_enc.is_fallback:
                val_dict["fallback"] = {
                    "occurred": True,
                    "hardware_encoder": resolved_enc.encoder_name,
                    "fallback_encoder": attempt_enc.encoder_name,
                    "reason": attempt_enc.fallback_reason,
                }
            val_json = json.dumps(val_dict)
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            req_mode_recorded = resolved_enc.requested_mode or resolved_enc.encoder_name

            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    UPDATE exports
                    SET status = 'completed',
                        output_path = ?,
                        output_filename = ?,
                        file_size_bytes = ?,
                        duration_seconds = ?,
                        target_width = ?,
                        target_height = ?,
                        validation_status = 'valid',
                        validation_details_json = ?,
                        stream_topology_json = ?,
                        encoder_requested = ?,
                        encoder_used = ?,
                        encode_fps = ?,
                        acceleration_mode = ?,
                        error_message = NULL,
                        completed_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(final_output_path),
                        final_output_path.name,
                        final_size,
                        val_details.duration,
                        val_details.width,
                        val_details.height,
                        val_json,
                        json.dumps(val_details.stream_topology or {}),
                        resolved_enc.encoder_name,
                        attempt_enc.encoder_name,
                        encode_fps,
                        req_mode_recorded,
                        now_iso,
                        export_id,
                    ),
                )

            self.jobs.transition_job_state(
                job_id,
                "completed",
                progress_pct=100.0,
                stage="completed",
                result_metadata={
                    "export_id": export_id,
                    "output_path": str(final_output_path),
                    "file_size_bytes": final_size,
                    "duration": val_details.duration,
                    "width": val_details.width,
                    "height": val_details.height,
                    "encoder_used": attempt_enc.encoder_name,
                    "acceleration_mode": req_mode_recorded,
                    "encode_fps": encode_fps,
                },
            )

            logger.info("Export completed successfully: %s (%dx%d, %d bytes, encoder=%s, fps=%s)", final_output_path.name, val_details.width, val_details.height, final_size, attempt_enc.encoder_name, encode_fps)
            return {
                "export_id": export_id,
                "job_id": job_id,
                "output_path": str(final_output_path),
                "duration": val_details.duration,
                "width": val_details.width,
                "height": val_details.height,
                "file_size_bytes": final_size,
                "encoder_used": attempt_enc.encoder_name,
                "acceleration_mode": req_mode_recorded,
                "encode_fps": encode_fps,
                "status": "completed",
            }

        except Exception as exc:
            logger.error("Export render job %s failed: %s", job_id, exc)
            job_cur = None
            try:
                job_cur = self.jobs.get_job(job_id)
            except Exception:
                pass
            is_cancel = (job_cur and job_cur.status in {"cancelling", "cancelled"}) or "cancelling" in str(exc).lower()
            status_to_set = "cancelled" if is_cancel else "failed"
            err_msg = "Cancelled by user" if is_cancel else str(exc)
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    "UPDATE exports SET status = ?, error_message = ?, completed_at = datetime('now') WHERE id = ?",
                    (status_to_set, err_msg, export_id),
                )
            if is_cancel:
                try:
                    self.jobs.transition_job_state(job_id, "cancelled", stage="cancelled")
                except Exception:
                    pass
                return {"status": "cancelled"}
            else:
                try:
                    if job_cur and job_cur.status not in {"completed", "failed", "cancelled"}:
                        self.jobs.transition_job_state(
                            job_id, "failed", error_message=str(exc), stage="failed"
                        )
                except Exception as j_exc:
                    logger.warning("Could not transition job %s to failed: %s", job_id, j_exc)
                raise
        finally:
            with _PROCESS_LOCK:
                _ACTIVE_JOB_IDS.discard(job_id)
            # Clean up scratch files
            if job_temp_dir.exists():
                shutil.rmtree(job_temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # Helper: Resolve Keyframes
    # -------------------------------------------------------------------------

    def _probe_video_dimensions(self, media_path: Path, fallback_w: int, fallback_h: int) -> Tuple[int, int]:
        """Probe actual source video stream dimensions to prevent crop bounds mismatches."""
        cmd = [
            self.settings.ffprobe_path or "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=p=0:s=x",
            str(media_path),
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
            raw = res.stdout.strip().splitlines()[0].strip() if res.stdout and res.stdout.strip() else ""
            if "x" in raw:
                w_str, h_str = raw.split("x", 1)
                pw, ph = int(w_str), int(h_str)
                if pw >= 16 and ph >= 16:
                    return pw, ph
        except Exception:
            pass
        return fallback_w, fallback_h

    def _check_media_has_audio(self, media_path: Path) -> bool:
        """Check if source media container actually contains an audio stream."""
        cmd = [
            self.settings.ffprobe_path or "ffprobe",
            "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_name",
            "-of", "csv=p=0",
            str(media_path),
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
            return bool(res.stdout.strip())
        except Exception:
            return False

    def _resolve_keyframes(
        self,
        conn: sqlite3.Connection,
        project_id: str,
        media_asset_id: str,
        candidate_id: str,
        plan_id: Optional[str],
        revision_id: Optional[str],
        target_aspect: str,
        start_time: float,
        end_time: float,
        source_w: int,
        source_h: int,
        clip_edit: Optional[Dict[str, Any]] = None,
        job_id: Optional[str] = None,
        montage_segments: Optional[List[Dict[str, Any]]] = None,
    ) -> List[CropKeyframe]:
        """Load keyframes from specified revision or plan, or compute fallback centered/manual keyframes."""
        keyframes: List[CropKeyframe] = []

        if job_id:
            self.jobs.record_heartbeat(job_id)

        # If specific revision ID requested
        if revision_id:
            rev_row = conn.execute(
                "SELECT effective_keyframes_json FROM reframing_revisions WHERE id = ?",
                (revision_id,),
            ).fetchone()
            if rev_row and rev_row["effective_keyframes_json"]:
                raw = json.loads(rev_row["effective_keyframes_json"])
                for item in raw:
                    keyframes.append(CropKeyframe(**item))
                if keyframes:
                    return keyframes

        # If plan ID or candidate plan exists
        plan_query = (
            "SELECT * FROM reframing_plans WHERE id = ?"
            if plan_id
            else "SELECT * FROM reframing_plans WHERE candidate_id = ? AND target_aspect_ratio = ? ORDER BY created_at DESC LIMIT 1"
        )
        plan_params = (plan_id,) if plan_id else (candidate_id, target_aspect)
        plan_row = conn.execute(plan_query, plan_params).fetchone()

        if plan_row and plan_row["keyframes_json"]:
            raw = json.loads(plan_row["keyframes_json"])
            for item in raw:
                keyframes.append(CropKeyframe(**item))
            if keyframes:
                return keyframes

        # If manual framing mode was configured in clip_edit
        from app.services.framing_engine import FramingEngine
        engine = FramingEngine(target_aspect_ratio=target_aspect)
        cw, ch = engine.calculate_crop_dimensions(source_w, source_h)

        # If framing mode is manual in clip_edit, compute manual crop keyframes
        if clip_edit and clip_edit.get("framing_mode") == "manual":
            zoom = max(0.5, min(3.0, float(clip_edit.get("manual_crop_zoom") or 1.0)))
            if zoom != 1.0:
                cw = int(cw / zoom)
                ch = int(ch / zoom)
                cw = min(source_w, max(64, (cw // 2) * 2))
                ch = min(source_h, max(64, (ch // 2) * 2))

            crop_x_pct = float(clip_edit.get("manual_crop_x_pct", 50.0)) / 100.0
            crop_y_pct = float(clip_edit.get("manual_crop_y_pct", 50.0)) / 100.0
            cx = int(round(crop_x_pct * max(0, source_w - cw)))
            cy = int(round(crop_y_pct * max(0, source_h - ch)))
            cx = (max(0, min(source_w - cw, cx)) // 2) * 2
            cy = (max(0, min(source_h - ch, cy)) // 2) * 2
        else:
            # Dynamic subject tracking via ReframingService
            desired_strategy = "auto"
            pinned_sub = None
            if clip_edit:
                desired_strategy = clip_edit.get("framing_mode") or "auto"
                pinned_sub = clip_edit.get("tracked_subject_id")

            default_cx = (max(0, (source_w - cw) // 2) // 2) * 2
            default_cy = (max(0, (source_h - ch) // 2) // 2) * 2

            # Task 5.3: For non-contiguous montages, track ONLY active montage segments (never the multi-minute outer span)
            if montage_segments and len(montage_segments) >= 2:
                seg_keyframes: List[CropKeyframe] = []
                for seg in montage_segments:
                    ms = float(seg["start_time"])
                    me = float(seg["end_time"])
                    if me <= ms:
                        continue
                    if job_id:
                        self.jobs.record_heartbeat(job_id)
                    seg_kfs: List[CropKeyframe] = []
                    try:
                        seg_plan = self.reframing_service.analyze_and_create_plan(
                            project_id=project_id,
                            media_asset_id=media_asset_id,
                            candidate_id=None,
                            target_aspect_ratio=target_aspect,
                            framing_strategy=desired_strategy,
                            start_time=ms,
                            end_time=me,
                            pinned_subject_id=pinned_sub,
                        )
                        if seg_plan and seg_plan.keyframes:
                            seg_kfs = list(seg_plan.keyframes)
                    except Exception as seg_exc:
                        logger.info("Segment reframing bypassed for [%.2f, %.2f] (%s); using centered crop", ms, me, seg_exc)
                    if not seg_kfs:
                        mid_t = round((ms + me) * 0.5, 3)
                        seg_kfs = [
                            CropKeyframe(timestamp=round(ms, 3), crop_x=default_cx, crop_y=default_cy, crop_w=cw, crop_h=ch),
                            CropKeyframe(timestamp=mid_t, crop_x=default_cx, crop_y=default_cy, crop_w=cw, crop_h=ch),
                            CropKeyframe(timestamp=round(me, 3), crop_x=default_cx, crop_y=default_cy, crop_w=cw, crop_h=ch),
                        ]
                    seg_keyframes.extend(seg_kfs)
                    if job_id:
                        self.jobs.record_heartbeat(job_id)
                if seg_keyframes:
                    return seg_keyframes

            try:
                if job_id:
                    self.jobs.record_heartbeat(job_id)
                new_plan = self.reframing_service.analyze_and_create_plan(
                    project_id=project_id,
                    media_asset_id=media_asset_id,
                    candidate_id=candidate_id,
                    target_aspect_ratio=target_aspect,
                    framing_strategy=desired_strategy,
                    start_time=start_time,
                    end_time=end_time,
                    pinned_subject_id=pinned_sub,
                )
                if job_id:
                    self.jobs.record_heartbeat(job_id)
                if new_plan and new_plan.keyframes:
                    return new_plan.keyframes
            except Exception as plan_exc:
                logger.info("Dynamic reframing plan generation bypassed (%s); applying centered keyframes", plan_exc)

            cx = default_cx
            cy = default_cy

        steps = max(3, int((end_time - start_time) * 4))
        dt = (end_time - start_time) / steps
        for i in range(steps + 1):
            t = start_time + (i * dt)
            keyframes.append(
                CropKeyframe(
                    timestamp=round(t, 3),
                    crop_x=cx,
                    crop_y=cy,
                    crop_w=cw,
                    crop_h=ch,
                )
            )

        return keyframes

    def _row_to_export_record(self, row: sqlite3.Row) -> ExportRecord:
        return ExportRecord(
            id=row["id"],
            project_id=row["project_id"],
            candidate_id=row["candidate_id"],
            media_asset_id=row["media_asset_id"],
            reframing_plan_id=row["reframing_plan_id"],
            framing_revision_id=row["framing_revision_id"],
            render_job_id=row["render_job_id"],
            title=row["title"],
            export_preset=row["export_preset"],
            target_aspect_ratio=row["target_aspect_ratio"],
            target_width=row["target_width"],
            target_height=row["target_height"],
            video_codec=row["video_codec"],
            audio_codec=row["audio_codec"],
            pixel_fmt=row["pixel_fmt"],
            fps=row["fps"],
            crf=row["crf"],
            video_bitrate=row["video_bitrate"],
            audio_bitrate=row["audio_bitrate"],
            caption_config=json.loads(row["caption_config_json"] or "{}"),
            audio_config=json.loads(row["audio_config_json"] or "{}"),
            output_path=row["output_path"],
            output_filename=row["output_filename"],
            file_size_bytes=row["file_size_bytes"],
            duration_seconds=row["duration_seconds"],
            status=row["status"],
            validation_status=row["validation_status"],
            validation_details=json.loads(row["validation_details_json"] or "{}"),
            error_message=row["error_message"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
            timeline_id=row["timeline_id"] if "timeline_id" in row.keys() else None,
            batch_id=row["batch_id"] if "batch_id" in row.keys() else None,
            stream_topology=json.loads(row["stream_topology_json"]) if "stream_topology_json" in row.keys() and row["stream_topology_json"] else None,
            encoder_requested=row["encoder_requested"] if "encoder_requested" in row.keys() else None,
            encoder_used=row["encoder_used"] if "encoder_used" in row.keys() else None,
            encode_fps=row["encode_fps"] if "encode_fps" in row.keys() else None,
            acceleration_mode=row["acceleration_mode"] if "acceleration_mode" in row.keys() else None,
        )
