"""ZEZ Voice Studio orchestration service (Phase 8)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import shutil
import threading
import uuid
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.hardware_capabilities import detect_host_hardware
from app.voice_studio.audio_prep import (
    extract_working_wav,
    inspect_source_audio,
    mix_and_normalize_audio,
    validate_and_export_audio_output,
)
from app.voice_studio.providers import (
    VoiceExecutionContext,
    VoiceProviderAdapter,
    build_default_voice_providers,
)
from app.voice_studio.schemas import (
    AudioInspectionResponse,
    VoiceJobCreateRequest,
    VoiceJobResponse,
    VoicePreflightRequest,
    VoicePreflightResponse,
    VoiceProfileCreateRequest,
    VoiceProfileResponse,
    VoiceProviderInfo,
)

logger = logging.getLogger("zezedit.voice_studio.service")


class VoiceStudioService:
    """Manages Voice Studio profiles, audio inspection, authorization, jobs, and asset registration."""

    def __init__(
        self,
        settings: Settings,
        db_path: Path,
        *,
        providers: Optional[Dict[str, VoiceProviderAdapter]] = None,
    ) -> None:
        self.settings = settings
        self.db_path = db_path
        self.providers = providers if providers is not None else build_default_voice_providers(settings)

    def list_providers(self) -> List[VoiceProviderInfo]:
        hw = detect_host_hardware()
        return [p.detect_capability(hw) for p in self.providers.values()]

    def _get_provider(self, provider_id: str) -> VoiceProviderAdapter:
        p = self.providers.get(provider_id)
        if not p:
            raise NotFoundError(f"Voice Studio provider '{provider_id}' not found.")
        return p

    def create_voice_profile(self, req: VoiceProfileCreateRequest) -> VoiceProfileResponse:
        if not req.owner_authorized or not req.authorization_note.strip():
            raise ValidationError(
                "Explicit voice-owner authorization and authorization_note are required to register a voice profile."
            )
        pid = f"vp_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            proj = conn.execute("SELECT id FROM projects WHERE id = ?", (req.project_id,)).fetchone()
            if not proj:
                raise NotFoundError(f"Project '{req.project_id}' not found.")
            conn.execute(
                """
                INSERT INTO voice_profiles (
                    id, project_id, name, speaker_label, owner_authorized, authorization_note, reference_asset_id, created_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    pid,
                    req.project_id,
                    req.name.strip(),
                    req.speaker_label,
                    req.authorization_note.strip(),
                    req.reference_asset_id,
                    now_iso,
                ),
            )
        return VoiceProfileResponse(
            id=pid,
            project_id=req.project_id,
            name=req.name.strip(),
            speaker_label=req.speaker_label,
            owner_authorized=True,
            authorization_note=req.authorization_note.strip(),
            reference_asset_id=req.reference_asset_id,
            created_at=now_iso,
        )

    def list_voice_profiles(self, *, project_id: Optional[str] = None) -> List[VoiceProfileResponse]:
        with sqlite_session(self.db_path) as conn:
            if project_id:
                rows = conn.execute(
                    "SELECT * FROM voice_profiles WHERE project_id = ? ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM voice_profiles ORDER BY created_at DESC").fetchall()
        return [
            VoiceProfileResponse(
                id=r["id"],
                project_id=r["project_id"],
                name=r["name"],
                speaker_label=r["speaker_label"],
                owner_authorized=bool(r["owner_authorized"]),
                authorization_note=r["authorization_note"],
                reference_asset_id=r["reference_asset_id"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def inspect_audio(self, *, project_id: str, source_asset_id: str) -> AudioInspectionResponse:
        _, info = inspect_source_audio(
            settings=self.settings,
            db_path=self.db_path,
            project_id=project_id,
            source_asset_id=source_asset_id,
        )
        return info

    def preflight(self, req: VoicePreflightRequest) -> VoicePreflightResponse:
        provider = self._get_provider(req.provider_id)
        hw = detect_host_hardware()
        prov_info = provider.detect_capability(hw)

        source_path, audio_info = inspect_source_audio(
            settings=self.settings,
            db_path=self.db_path,
            project_id=req.project_id,
            source_asset_id=req.source_asset_id,
        )
        audio_meta = audio_info.model_dump()
        src_mb = max(1.0, source_path.stat().st_size / (1024 * 1024))
        est_disk_mb = round(src_mb * 4.0 + 32.0, 2)
        free_disk_mb = round(shutil.disk_usage(self.settings.storage_root).free / (1024 * 1024), 2)
        plan = {
            "mode": req.mode,
            "speaker_label": req.selected_speaker_label,
            "preserve_background": req.preserve_background,
            "target_lufs": req.target_lufs,
        }

        if not audio_info.has_audio:
            return VoicePreflightResponse(
                eligible=False,
                provider_status=prov_info.availability_status,
                blocker_code="AUDIO_STREAM_MISSING",
                blocker_message="Selected source asset has no audio stream.",
                estimated_temp_disk_mb=est_disk_mb,
                free_disk_mb=free_disk_mb,
                audio_metadata=audio_meta,
                processing_plan=plan,
            )

        if free_disk_mb < est_disk_mb:
            return VoicePreflightResponse(
                eligible=False,
                provider_status=prov_info.availability_status,
                blocker_code="INSUFFICIENT_DISK_SPACE",
                blocker_message=f"Insufficient free disk space ({free_disk_mb:.1f} MB free, {est_disk_mb:.1f} MB required).",
                estimated_temp_disk_mb=est_disk_mb,
                free_disk_mb=free_disk_mb,
                audio_metadata=audio_meta,
                processing_plan=plan,
            )

        if req.mode != "extract_only":
            if not req.authorization_confirmed:
                return VoicePreflightResponse(
                    eligible=False,
                    provider_status=prov_info.availability_status,
                    blocker_code="VOICE_AUTHORIZATION_REQUIRED",
                    blocker_message="Explicit voice-owner authorization confirmation is required before voice transformation.",
                    estimated_temp_disk_mb=est_disk_mb,
                    free_disk_mb=free_disk_mb,
                    audio_metadata=audio_meta,
                    processing_plan=plan,
                )
            if req.voice_profile_id:
                with sqlite_session(self.db_path) as conn:
                    vp = conn.execute(
                        "SELECT owner_authorized FROM voice_profiles WHERE id = ? AND project_id = ?",
                        (req.voice_profile_id, req.project_id),
                    ).fetchone()
                if not vp or not vp["owner_authorized"]:
                    return VoicePreflightResponse(
                        eligible=False,
                        provider_status=prov_info.availability_status,
                        blocker_code="UNAUTHORIZED_VOICE_PROFILE",
                        blocker_message="Selected voice profile does not have valid owner authorization.",
                        estimated_temp_disk_mb=est_disk_mb,
                        free_disk_mb=free_disk_mb,
                        audio_metadata=audio_meta,
                        processing_plan=plan,
                    )

        if req.mode != "extract_only" and prov_info.availability_status != "available_verified":
            return VoicePreflightResponse(
                eligible=False,
                provider_status=prov_info.availability_status,
                blocker_code=prov_info.availability_status.upper(),
                blocker_message=prov_info.availability_reason,
                estimated_temp_disk_mb=est_disk_mb,
                free_disk_mb=free_disk_mb,
                audio_metadata=audio_meta,
                processing_plan=plan,
            )

        return VoicePreflightResponse(
            eligible=True,
            provider_status=prov_info.availability_status,
            estimated_temp_disk_mb=est_disk_mb,
            free_disk_mb=free_disk_mb,
            audio_metadata=audio_meta,
            processing_plan=plan,
        )

    def _row_to_job(self, row: Any) -> VoiceJobResponse:
        return VoiceJobResponse(
            id=row["id"],
            project_id=row["project_id"],
            source_asset_id=row["source_asset_id"],
            output_asset_id=row["output_asset_id"],
            output_export_id=row["output_export_id"],
            provider_id=row["provider_id"],
            model_id=row["model_id"],
            model_version=row["model_version"],
            mode=row["mode"],
            voice_profile_id=row["voice_profile_id"],
            selected_speaker_label=row["selected_speaker_label"],
            authorization_confirmed=bool(row["authorization_confirmed"]),
            authorization_statement=row["authorization_statement"],
            audio_metadata=json.loads(row["audio_metadata_json"] or "{}"),
            processing_plan=json.loads(row["processing_plan_json"] or "{}"),
            mix_config=json.loads(row["mix_config_json"] or "{}"),
            validation_report=json.loads(row["validation_report_json"] or "{}"),
            status=row["status"],
            progress_pct=float(row["progress_pct"] or 0.0),
            current_stage=row["current_stage"],
            idempotency_key=row["idempotency_key"],
            error_code=row["error_code"],
            error_message=row["error_message"],
            cancel_requested=bool(row["cancel_requested"]),
            created_at=row["created_at"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            updated_at=row["updated_at"],
        )

    def create_job(self, req: VoiceJobCreateRequest, *, run_async: bool = True) -> VoiceJobResponse:
        if req.idempotency_key:
            with sqlite_session(self.db_path) as conn:
                existing = conn.execute(
                    "SELECT * FROM voice_studio_jobs WHERE project_id = ? AND idempotency_key = ?",
                    (req.project_id, req.idempotency_key),
                ).fetchone()
                if existing:
                    return self._row_to_job(existing)

        pf = self.preflight(req)
        if not pf.eligible:
            raise ValidationError(pf.blocker_message or "Voice Studio preflight failed.")

        provider = self._get_provider(req.provider_id)
        job_id = f"vs_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        temp_key = f"voice_{job_id}"

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO voice_studio_jobs (
                    id, project_id, source_asset_id, provider_id, model_id, model_version,
                    mode, voice_profile_id, selected_speaker_label,
                    authorization_confirmed, authorization_statement,
                    audio_metadata_json, processing_plan_json, mix_config_json,
                    status, progress_pct, current_stage, idempotency_key,
                    temp_workspace_key, cancel_requested, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 0.0, 'queued', ?, ?, 0, ?, ?)
                """,
                (
                    job_id,
                    req.project_id,
                    req.source_asset_id,
                    provider.provider_id,
                    provider.model_id,
                    provider.model_version,
                    req.mode,
                    req.voice_profile_id,
                    req.selected_speaker_label,
                    1 if req.authorization_confirmed else 0,
                    req.authorization_statement.strip(),
                    json.dumps(pf.audio_metadata),
                    json.dumps(pf.processing_plan),
                    json.dumps(
                        {
                            "voice_gain": req.voice_gain,
                            "background_gain": req.background_gain,
                            "target_lufs": req.target_lufs,
                            "preserve_background": req.preserve_background,
                            "remux_to_video": req.remux_to_video,
                            "pitch_semitones": req.pitch_semitones,
                            "tone_preset": req.tone_preset,
                        }
                    ),
                    req.idempotency_key,
                    temp_key,
                    now_iso,
                    now_iso,
                ),
            )

        if run_async:
            t = threading.Thread(target=self.execute_job, args=(job_id,), daemon=True)
            t.start()
            job = self.get_job(job_id)
            assert job is not None
            return job
        return self.execute_job(job_id)

    def get_job(self, job_id: str) -> Optional[VoiceJobResponse]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute("SELECT * FROM voice_studio_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(self, *, project_id: Optional[str] = None, limit: int = 50) -> List[VoiceJobResponse]:
        with sqlite_session(self.db_path) as conn:
            if project_id:
                rows = conn.execute(
                    "SELECT * FROM voice_studio_jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
                    (project_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM voice_studio_jobs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def cancel_job(self, job_id: str) -> VoiceJobResponse:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            row = conn.execute("SELECT * FROM voice_studio_jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                raise NotFoundError(f"Voice Studio job '{job_id}' not found.")
            if row["status"] in ("completed", "failed", "cancelled"):
                raise ValidationError(f"Voice Studio job in status '{row['status']}' cannot be cancelled.")
            if row["status"] == "queued":
                conn.execute(
                    "UPDATE voice_studio_jobs SET status = 'cancelled', current_stage = 'cancelled', cancel_requested = 1, completed_at = ?, updated_at = ? WHERE id = ?",
                    (now_iso, now_iso, job_id),
                )
            else:
                conn.execute(
                    "UPDATE voice_studio_jobs SET cancel_requested = 1, updated_at = ? WHERE id = ?",
                    (now_iso, job_id),
                )
        provider = self.providers.get(row["provider_id"])
        if provider:
            provider.cancel(job_id)
        updated = self.get_job(job_id)
        assert updated is not None
        return updated

    def _is_cancelled(self, job_id: str) -> bool:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute("SELECT cancel_requested FROM voice_studio_jobs WHERE id = ?", (job_id,)).fetchone()
        return bool(row and row["cancel_requested"])

    def _update_stage(
        self,
        job_id: str,
        *,
        status: str,
        stage: str,
        progress_pct: float,
        started: bool = False,
        completed: bool = False,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE voice_studio_jobs
                SET status = ?,
                    current_stage = ?,
                    progress_pct = ?,
                    started_at = CASE WHEN ? THEN COALESCE(started_at, ?) ELSE started_at END,
                    completed_at = CASE WHEN ? THEN ? ELSE completed_at END,
                    error_code = ?,
                    error_message = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    stage,
                    progress_pct,
                    1 if started else 0,
                    now_iso,
                    1 if completed else 0,
                    now_iso,
                    error_code,
                    error_message,
                    now_iso,
                    job_id,
                ),
            )

    def execute_job(self, job_id: str) -> VoiceJobResponse:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute("SELECT * FROM voice_studio_jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise NotFoundError(f"Voice Studio job '{job_id}' not found.")
        if row["status"] == "cancelled":
            return self._row_to_job(row)

        layout = StorageLayout.from_root(self.settings.storage_root)
        layout.ensure_directories()
        temp_dir = layout.temp / (row["temp_workspace_key"] or f"voice_{job_id}")
        temp_dir.mkdir(parents=True, exist_ok=True)
        provider = self._get_provider(row["provider_id"])

        try:
            self._update_stage(job_id, status="extracting", stage="extracting_audio", progress_pct=15.0, started=True)
            source_path, audio_info = inspect_source_audio(
                settings=self.settings,
                db_path=self.db_path,
                project_id=row["project_id"],
                source_asset_id=row["source_asset_id"],
            )
            extracted_wav = extract_working_wav(
                source_path,
                temp_dir / "extracted.wav",
                max_seconds=5.0 if row["mode"] == "preview" else None,
            )
            if self._is_cancelled(job_id):
                self._update_stage(job_id, status="cancelled", stage="cancelled", progress_pct=15.0, completed=True)
                return self.get_job(job_id)  # type: ignore[return-value]

            self._update_stage(job_id, status="analyzing", stage="analyzing_audio", progress_pct=30.0)
            mix_cfg = json.loads(row["mix_config_json"] or "{}")

            if row["mode"] == "extract_only":
                converted_path = extracted_wav
                bg_path = None
            else:
                self._update_stage(job_id, status="separating", stage="separating_stems", progress_pct=45.0)
                ctx = VoiceExecutionContext(
                    job_id=job_id,
                    project_id=row["project_id"],
                    source_path=source_path,
                    extracted_wav_path=extracted_wav,
                    voice_stem_path=temp_dir / "voice_stem.wav",
                    background_stem_path=temp_dir / "bg_stem.wav",
                    converted_voice_path=temp_dir / "converted_voice.wav",
                    mixed_audio_path=temp_dir / "mixed.wav",
                    temp_dir=temp_dir,
                    mode=row["mode"],
                    selected_speaker_label=row["selected_speaker_label"],
                    voice_profile_id=row["voice_profile_id"],
                    audio_metadata=audio_info.model_dump(),
                )
                self._update_stage(job_id, status="converting", stage="converting_voice", progress_pct=60.0)
                converted_path = provider.process(
                    ctx,
                    lambda pct, stg: self._update_stage(job_id, status="converting", stage=stg, progress_pct=min(75.0, max(60.0, pct))),
                    lambda: self._is_cancelled(job_id),
                )
                bg_path = ctx.background_stem_path if (bool(mix_cfg.get("preserve_background", True)) and ctx.background_stem_path.exists()) else None

            if self._is_cancelled(job_id):
                self._update_stage(job_id, status="cancelled", stage="cancelled", progress_pct=75.0, completed=True)
                return self.get_job(job_id)  # type: ignore[return-value]

            self._update_stage(job_id, status="mixing", stage="mixing_and_normalizing", progress_pct=82.0)
            mixed_wav = mix_and_normalize_audio(
                converted_path,
                bg_path,
                temp_dir / "mixed_norm.wav",
                voice_gain=float(mix_cfg.get("voice_gain", 1.0)),
                background_gain=float(mix_cfg.get("background_gain", 1.0)),
                target_lufs=float(mix_cfg.get("target_lufs", -16.0)),
                pitch_semitones=float(mix_cfg.get("pitch_semitones", 0.0)),
                tone_preset=str(mix_cfg.get("tone_preset", "neutral")),
            )

            self._update_stage(job_id, status="validating", stage="validating_output", progress_pct=92.0)
            is_video = audio_info.media_type == "video"
            remux_video = bool(mix_cfg.get("remux_to_video", True)) and is_video
            ext = ".mp4" if remux_video else ".m4a"
            out_filename = f"voice_{job_id}{ext}"
            final_export_path = layout.exports / out_filename

            val_report = validate_and_export_audio_output(
                source_path=source_path,
                processed_audio_path=mixed_wav,
                final_output_path=final_export_path,
                is_video_source=is_video,
                remux_to_video=remux_video,
                expected_duration_sec=5.0 if row["mode"] == "preview" else audio_info.duration_seconds,
            )
            if not val_report.get("validated"):
                raise RuntimeError("Voice Studio output audio validation failed.")

            out_asset_id = f"med_vs_{uuid.uuid4().hex[:10]}"
            out_export_id = f"exp_vs_{uuid.uuid4().hex[:10]}"
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            out_bytes = final_export_path.read_bytes()
            sha256_hex = hashlib.sha256(out_bytes).hexdigest()
            rel_path = f"exports/{out_filename}"
            asset_type = "video" if remux_video else "audio"

            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, project_id, original_filename, storage_path, media_type,
                        file_size_bytes, sha256, metadata_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        out_asset_id,
                        row["project_id"],
                        out_filename,
                        rel_path,
                        asset_type,
                        len(out_bytes),
                        sha256_hex,
                        json.dumps({"transformed_voice_audio": row["mode"] != "extract_only", "source_asset_id": row["source_asset_id"]}),
                        now_iso,
                        now_iso,
                    ),
                )
                if remux_video:
                    conn.execute(
                        """
                        INSERT INTO exports (
                            id, project_id, media_asset_id, title, target_aspect_ratio,
                            status, output_filename, output_path, file_size_bytes, created_at, completed_at
                        ) VALUES (?, ?, ?, ?, '16:9', 'completed', ?, ?, ?, ?, ?)
                        """,
                        (
                            out_export_id,
                            row["project_id"],
                            out_asset_id,
                            f"Voice Studio ({row['mode']})",
                            out_filename,
                            rel_path,
                            len(out_bytes),
                            now_iso,
                            now_iso,
                        ),
                    )
                else:
                    out_export_id = None
                conn.execute(
                    """
                    UPDATE voice_studio_jobs
                    SET output_asset_id = ?,
                        output_export_id = ?,
                        validation_report_json = ?,
                        status = 'completed',
                        current_stage = 'completed',
                        progress_pct = 100.0,
                        completed_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (out_asset_id, out_export_id, json.dumps(val_report), now_iso, now_iso, job_id),
                )
        except Exception as exc:
            logger.warning("Voice Studio job %s failed: %s", job_id, exc)
            self._update_stage(
                job_id,
                status="failed",
                stage="failed",
                progress_pct=0.0,
                completed=True,
                error_code="VOICE_STUDIO_FAILED",
                error_message=str(exc)[:500],
            )
        finally:
            provider.cleanup(temp_dir)
            shutil.rmtree(temp_dir, ignore_errors=True)

        done = self.get_job(job_id)
        assert done is not None
        return done

    def recover_interrupted_jobs(self) -> int:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE voice_studio_jobs
                SET status = 'failed',
                    current_stage = 'interrupted',
                    error_code = 'INTERRUPTED_BY_RESTART',
                    error_message = 'Voice Studio job was interrupted by backend restart before completion.',
                    completed_at = ?,
                    updated_at = ?
                WHERE status IN ('extracting', 'analyzing', 'separating', 'converting', 'mixing', 'validating')
                """,
                (now_iso, now_iso),
            )
            return cur.rowcount
