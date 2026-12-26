"""Timeline Rendering Integration: Compiles multi-track timelines to FFmpeg filtergraphs using Milestone 8 Export Engine."""

from __future__ import annotations

import datetime
import json
import logging
import sqlite3
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.errors import MediaFileMissingError, NotFoundError, ProcessingError, StorageQuotaExceededError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.export import STANDARD_EXPORT_PRESETS, ExportPreset
from app.models.timeline import (
    ClipType,
    KeyframeEasing,
    SpeedSegment,
    TimelineClip,
    TimelineRecord,
    TimelineRenderRequest,
    TransformKeyframe,
)
from app.services.hardware_acceleration import (
    ResolvedEncoder,
    get_hardware_acceleration_service,
    sanitize_diagnostic_message,
)
from app.services.jobs import JobOrchestrator
from app.services.output_validator import OutputValidator
from app.services.timeline_service import TimelineService

logger = logging.getLogger("zezedit.timeline.renderer")

# Register active render subprocesses for timeline renders
_ACTIVE_TIMELINE_RENDERS: Dict[str, subprocess.Popen] = {}
_TL_LOCK = threading.Lock()


def _build_atempo_filter(speed: float) -> str:
    """Build a chained atempo filter string for speeds outside [0.5, 2.0]."""
    if abs(speed - 1.0) < 0.005:
        return ""
    speed = max(0.1, min(10.0, speed))
    filters = []
    while speed > 2.0:
        filters.append("atempo=2.0")
        speed /= 2.0
    while speed < 0.5:
        filters.append("atempo=0.5")
        speed /= 0.5
    filters.append(f"atempo={speed:.4f}")
    return ",".join(filters)


def _build_piecewise_speed_expr(segs: List[SpeedSegment]) -> str:
    """Generate recursive FFmpeg if expression mapping source PTS to continuous output PTS."""
    if not segs:
        return "T"
    if len(segs) == 1:
        v = max(0.1, min(10.0, segs[0].speed))
        return f"T/{v:.4f}"

    sorted_segs = sorted(segs, key=lambda s: s.start_offset)
    curr_out = 0.0
    expr_terms = []
    for i, s in enumerate(sorted_segs):
        s_len = max(0.01, s.end_offset - s.start_offset)
        v = max(0.1, min(10.0, s.speed))
        if i == len(sorted_segs) - 1:
            term = f"{curr_out:.3f}+(T-{s.start_offset:.3f})/{v:.4f}"
            for _ in range(len(sorted_segs) - 1):
                term += ")"
            expr_terms.append(term)
        else:
            next_out = curr_out + s_len / v
            expr_terms.append(f"if(lt(T,{s.end_offset:.3f}),{curr_out:.3f}+(T-{s.start_offset:.3f})/{v:.4f},")
            curr_out = next_out
    return "".join(expr_terms)


def _build_keyframe_expr(kfs: List[TransformKeyframe], prop: str, base_expr: str = "(W-w)/2", t_var: str = "t") -> str:
    """Generate recursive FFmpeg if expression evaluating keyframed spatial transform over time."""
    if not kfs:
        return base_expr
    if len(kfs) == 1:
        val = getattr(kfs[0], prop, 0.0)
        return f"{base_expr}+{val:.2f}" if abs(val) > 0.01 else base_expr

    sorted_kfs = sorted(kfs, key=lambda k: k.time_offset)
    curr_expr = ""
    for i in range(len(sorted_kfs) - 1):
        ka = sorted_kfs[i]
        kb = sorted_kfs[i + 1]
        va = getattr(ka, prop, 0.0)
        vb = getattr(kb, prop, 0.0)
        span = max(0.001, kb.time_offset - ka.time_offset)
        diff = vb - va
        p_str = f"({t_var}-{ka.time_offset:.3f})/{span:.3f}"
        if ka.easing == KeyframeEasing.EASE_IN:
            tau_str = f"pow({p_str},2)"
        elif ka.easing == KeyframeEasing.EASE_OUT:
            tau_str = f"(1-pow(1-{p_str},2))"
        elif ka.easing == KeyframeEasing.EASE_IN_OUT:
            tau_str = f"(0.5*(1-cos(3.14159*{p_str})))"
        else:
            tau_str = p_str

        interp = f"{va:.2f}+{diff:.2f}*{tau_str}" if abs(diff) > 0.001 else f"{va:.2f}"
        curr_expr += f"if(lt({t_var},{kb.time_offset:.3f}),{interp},"

    last_val = getattr(sorted_kfs[-1], prop, 0.0)
    curr_expr += f"{last_val:.2f}"
    for _ in range(len(sorted_kfs) - 1):
        curr_expr += ")"

    first_val = getattr(sorted_kfs[0], prop, 0.0)
    full_expr = f"if(lt({t_var},{sorted_kfs[0].time_offset:.3f}),{first_val:.2f},{curr_expr})"
    return f"{base_expr}+({full_expr})"


class TimelineRenderer:
    """Translates a multi-track timeline into an FFmpeg execution graph and renders finished video."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.jobs = JobOrchestrator(self.settings, self.db_path)
        self.timeline_service = TimelineService(self.settings, self.db_path)
        self.validator = OutputValidator(
            ffprobe_path=self.settings.ffprobe_path,
            ffmpeg_path=self.settings.ffmpeg_path,
        )

    def submit_timeline_render(
        self,
        project_id: str,
        timeline_id: str,
        request: TimelineRenderRequest,
    ) -> Dict[str, Any]:
        """Validate timeline and enqueue an asynchronous rendering job."""
        timeline = self.timeline_service.get_timeline(timeline_id)
        if timeline.duration <= 0.1:
            raise ValidationError("Timeline is empty or has zero duration.")

        # P1.7 Missing Media pre-flight validation
        referenced_media_ids = set()
        for tr in timeline.tracks:
            for cl in tr.clips:
                if cl.source_media_id:
                    referenced_media_ids.add(cl.source_media_id)

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            for m_id in referenced_media_ids:
                row = conn.execute("SELECT storage_path, availability_status FROM media_assets WHERE id = ?", (m_id,)).fetchone()
                if not row:
                    raise NotFoundError(f"Referenced media asset '{m_id}' not found.")
                if row["availability_status"] == "missing":
                    raise MediaFileMissingError(
                        f"Media asset '{m_id}' is marked missing. Relink the physical file before exporting.",
                        details={"media_asset_id": m_id},
                    )
                p = Path(row["storage_path"])
                if not p.exists():
                    raise MediaFileMissingError(
                        f"Source media file for asset '{m_id}' not found on disk: {p}",
                        details={"media_asset_id": m_id, "file_path": str(p)},
                    )

        # P1.9 Storage Quota pre-flight check
        from app.services.storage import StorageService
        storage_svc = StorageService(self.settings)
        allowed, quota_err = storage_svc.check_quota_for_operation("generated_video", incoming_bytes=10 * 1024 * 1024)
        if not allowed and quota_err:
            raise StorageQuotaExceededError(
                quota_err,
                details={"category": "generated_video", "required_bytes": 10 * 1024 * 1024},
            )

        preset = STANDARD_EXPORT_PRESETS.get(request.preset_id)
        if not preset:
            preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]

        job_rec = self.jobs.create_job(
            job_type="timeline_render",
            project_id=project_id,
            media_asset_id=next(iter(referenced_media_ids), None),
            input_config={
                "timeline_id": timeline_id,
                "preset_id": preset.preset_id,
                "title": request.title or f"{timeline.name} Render",
                "crf": request.crf or preset.crf,
                "include_audio": request.include_audio,
                "acceleration_mode": request.acceleration_mode,
            },
        )
        job_id = job_rec.id

        worker = threading.Thread(
            target=self._execute_timeline_render,
            args=(job_id, project_id, timeline_id, preset, request),
            daemon=True,
            name=f"timeline_render_{job_id}",
        )
        worker.start()

        return {
            "job_id": job_id,
            "timeline_id": timeline_id,
            "status": "queued",
            "message": f"Timeline render enqueued using preset '{preset.name}'.",
        }

    def _execute_timeline_render(
        self,
        job_id: str,
        project_id: str,
        timeline_id: str,
        preset: ExportPreset,
        request: TimelineRenderRequest,
    ) -> None:
        """Background thread executing filtergraph compilation and FFmpeg render."""
        logger.info("Starting timeline render job %s for timeline %s", job_id, timeline_id)
        job_temp_dir = self.layout.temp / f"tl_render_{job_id}"
        job_temp_dir.mkdir(parents=True, exist_ok=True)
        temp_out = job_temp_dir / "timeline_scratch.mp4"

        try:
            self.jobs.transition_job_state(job_id, "running", progress_pct=5.0, stage="inspecting_timeline")
            timeline = self.timeline_service.get_timeline(timeline_id)

            # Identify all media assets referenced in clips
            referenced_media_ids = set()
            for tr in timeline.tracks:
                for cl in tr.clips:
                    if cl.source_media_id:
                        referenced_media_ids.add(cl.source_media_id)

            media_paths: Dict[str, Path] = {}
            media_info: Dict[str, Dict[str, Any]] = {}
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                for m_id in referenced_media_ids:
                    row = conn.execute("SELECT storage_path, width, height, audio_codec, metadata_json FROM media_assets WHERE id = ?", (m_id,)).fetchone()
                    if row:
                        raw_p = row["storage_path"]
                        p = Path(raw_p) if Path(raw_p).is_absolute() else (self.layout.media / raw_p)
                        if p.exists():
                            media_paths[m_id] = p
                            meta = json.loads(row["metadata_json"] or "{}")
                            media_info[m_id] = {
                                "path": p,
                                "width": int(row["width"] or 1920),
                                "height": int(row["height"] or 1080),
                                "audio_codec": row["audio_codec"],
                                "pix_fmt": meta.get("pix_fmt", ""),
                            }

            # Resolve encoder selection via centralized service
            hw_svc = get_hardware_acceleration_service(self.db_path)
            is_10bit = any("10" in str(info.get("pix_fmt", "")) or "p010" in str(info.get("pix_fmt", "")) for info in media_info.values())
            target_codec = getattr(preset, "video_codec", "libx264")
            req_crf = request.crf or preset.crf
            requested_mode = getattr(request, "acceleration_mode", None)

            resolved_enc = hw_svc.resolve_encoder(
                requested_mode=requested_mode,
                target_codec=target_codec,
                quality_crf=req_crf,
                is_10bit=is_10bit,
            )

            # Build multi-input FFmpeg command with retry & fallback
            attempt_enc = resolved_enc
            max_attempts = 2 if resolved_enc.family != "cpu" else 1
            render_success = False
            last_error = None
            t_render_start = None
            t_render_end = None
            cancelled_early = False

            for attempt in range(max_attempts):
                if attempt > 0:
                    logger.warning("Hardware render failed with encoder '%s'. Initiating whole-export CPU fallback...", resolved_enc.encoder_name)
                    self.jobs.transition_job_state(job_id, "running", progress_pct=25.0, stage="hardware_fallback_cpu")
                    if temp_out.exists():
                        try:
                            temp_out.unlink()
                        except Exception:
                            pass
                    attempt_enc = hw_svc.resolve_cpu_fallback(
                        resolved_enc,
                        quality_crf=req_crf,
                        fallback_reason=last_error,
                    )

                self.jobs.transition_job_state(job_id, "running", progress_pct=15.0 if attempt == 0 else 28.0, stage="compiling_filtergraph")

                cmd, total_duration = self._compile_ffmpeg_command(
                    timeline=timeline,
                    media_paths=media_paths,
                    media_info=media_info,
                    preset=preset,
                    output_path=temp_out,
                    job_temp_dir=job_temp_dir,
                    include_audio=request.include_audio,
                    resolved_encoder=attempt_enc,
                )

                self.jobs.transition_job_state(job_id, "running", progress_pct=30.0, stage="rendering_timeline")
                logger.info("Executing timeline render (attempt %d, encoder %s): %s", attempt, attempt_enc.encoder_name, " ".join(cmd[:15]))

                t_render_start = time.perf_counter()
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(job_temp_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )

                with _TL_LOCK:
                    _ACTIVE_TIMELINE_RENDERS[job_id] = proc

                err_lines: List[str] = []
                total_us = max(1.0, total_duration) * 1_000_000.0
                cancelled_early = False
                for line in iter(proc.stdout.readline, ""):
                    line_str = line.strip()
                    err_lines.append(line_str)
                    if len(err_lines) > 50:
                        err_lines.pop(0)

                    # Periodic cancellation check
                    if "out_time_us=" in line_str or len(err_lines) % 15 == 0:
                        try:
                            job_cur = self.jobs.get_job(job_id)
                            if job_cur and job_cur.status in ("cancelling", "cancelled"):
                                cancelled_early = True
                                proc.kill()
                                break
                        except Exception:
                            pass

                    if "out_time_us=" in line_str:
                        try:
                            us_val = float(line_str.split("out_time_us=")[1])
                            pct = min(92.0, max(30.0, 30.0 + (us_val / total_us) * 62.0))
                            self.jobs.update_job_progress(job_id, round(pct, 1), stage="rendering_timeline")
                        except Exception:
                            pass

                proc.wait()
                t_render_end = time.perf_counter()

                with _TL_LOCK:
                    _ACTIVE_TIMELINE_RENDERS.pop(job_id, None)

                if cancelled_early:
                    if temp_out.exists():
                        try:
                            temp_out.unlink()
                        except Exception:
                            pass
                    return {"status": "cancelled"}

                if proc.returncode == 0 and temp_out.exists() and temp_out.stat().st_size >= 100:
                    render_success = True
                    break
                else:
                    tail = "\n".join(err_lines[-15:])
                    sanitized_tail = sanitize_diagnostic_message(tail)
                    last_error = f"FFmpeg timeline render exited with code {proc.returncode}: {sanitized_tail}"
                    if attempt_enc.family == "cpu":
                        break

            if not render_success:
                if temp_out.exists():
                    try:
                        temp_out.unlink()
                    except Exception:
                        pass
                raise ProcessingError(last_error or "Timeline output video was not generated or is empty.")

            # Validate output video
            self.jobs.transition_job_state(job_id, "running", progress_pct=95.0, stage="validating_output")
            val_result = self.validator.validate_export(
                file_path=temp_out,
                expected_duration=total_duration,
                expected_width=preset.target_width,
                expected_height=preset.target_height,
                expected_video_codec=attempt_enc.encoder_name,
                expected_audio_codec=preset.audio_codec,
            )

            # Check if export_id / batch_id pre-configured in job
            job_rec = self.jobs.get_job(job_id)
            cfg = getattr(job_rec, "input_config", {}) or {}
            export_id = cfg.get("export_id") or f"exp_{uuid.uuid4().hex[:12]}"
            batch_id = cfg.get("batch_id")

            # Publish to storage/exports/{project_id}/
            export_dir = self.layout.exports / project_id
            export_dir.mkdir(parents=True, exist_ok=True)
            import re
            clean_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', timeline.name)[:30]
            aspect_suffix = preset.target_aspect_ratio.replace(":", "x")
            final_filename = f"{clean_title.lower()}_{aspect_suffix}_{export_id[-6:]}.mp4"
            final_path = export_dir / final_filename

            import shutil
            shutil.move(str(temp_out), str(final_path))

            # Export synchronized .srt and .vtt subtitle sidecars if timeline contains caption or text clips
            caption_clips = [
                cl for tr in timeline.tracks if tr.is_visible for cl in tr.clips if cl.clip_type in (ClipType.TEXT, ClipType.CAPTION)
            ]
            if caption_clips:
                from app.services.caption_engine import CaptionEngine
                c_eng = CaptionEngine()
                final_path.with_suffix(".srt").write_text(c_eng.generate_srt_from_timeline_clips(caption_clips), encoding="utf-8")
                final_path.with_suffix(".vtt").write_text(c_eng.generate_webvtt_from_timeline_clips(caption_clips, word_level=True), encoding="utf-8")
                logger.info("Published synchronized SRT & WebVTT sidecars alongside %s", final_filename)

            # Calculate actual encoding FPS from duration and measured render time
            elapsed_render = max(0.0001, (t_render_end or time.perf_counter()) - (t_render_start or time.perf_counter()))
            total_frames = val_result.duration * (preset.fps or 30.0)
            encode_fps = round(total_frames / elapsed_render, 2) if elapsed_render > 0.0001 else None

            # Prepare validation details payload with fallback diagnostics if occurred
            val_dict = val_result.model_dump()
            if attempt_enc.is_fallback:
                val_dict["fallback"] = {
                    "occurred": True,
                    "hardware_encoder": resolved_enc.encoder_name,
                    "fallback_encoder": attempt_enc.encoder_name,
                    "reason": attempt_enc.fallback_reason,
                }
            val_json = json.dumps(val_dict)
            topology_json = json.dumps(val_result.stream_topology or {})
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            req_mode_recorded = resolved_enc.requested_mode or resolved_enc.encoder_name

            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                existing = conn.execute("SELECT id FROM exports WHERE id = ?", (export_id,)).fetchone()
                if existing:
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
                            validation_status = ?,
                            validation_details_json = ?,
                            stream_topology_json = ?,
                            encoder_requested = ?,
                            encoder_used = ?,
                            encode_fps = ?,
                            acceleration_mode = ?,
                            completed_at = ?,
                            error_message = NULL
                        WHERE id = ?
                        """,
                        (
                            str(final_path.resolve()),
                            final_filename,
                            final_path.stat().st_size,
                            val_result.duration,
                            val_result.width,
                            val_result.height,
                            "valid" if val_result.is_valid else "invalid",
                            val_json,
                            topology_json,
                            resolved_enc.encoder_name,
                            attempt_enc.encoder_name,
                            encode_fps,
                            req_mode_recorded,
                            now,
                            export_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO exports (
                            id, project_id, candidate_id, media_asset_id, timeline_id, reframing_plan_id,
                            framing_revision_id, render_job_id, title, export_preset,
                            target_aspect_ratio, target_width, target_height, video_codec,
                            audio_codec, pixel_fmt, fps, crf, video_bitrate, audio_bitrate,
                            caption_config_json, audio_config_json, output_path, output_filename,
                            file_size_bytes, duration_seconds, status, validation_status,
                            validation_details_json, stream_topology_json, batch_id,
                            encoder_requested, encoder_used, encode_fps, acceleration_mode,
                            error_message, created_at, completed_at
                        ) VALUES (
                            ?, ?, NULL, ?, ?, NULL, NULL, ?, ?, ?,
                            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                            '{}', '{}', ?, ?, ?, ?, 'completed', ?,
                            ?, ?, ?,
                            ?, ?, ?, ?,
                            NULL, ?, ?
                        )
                        """,
                        (
                            export_id,
                            project_id,
                            list(referenced_media_ids)[0] if referenced_media_ids else "timeline",
                            timeline_id,
                            job_id,
                            cfg.get("title") or f"{timeline.name} Export",
                            preset.preset_id,
                            preset.target_aspect_ratio,
                            preset.target_width,
                            preset.target_height,
                            preset.video_codec,
                            preset.audio_codec,
                            attempt_enc.pixel_fmt,
                            preset.fps,
                            request.crf or preset.crf,
                            preset.video_bitrate,
                            preset.audio_bitrate,
                            str(final_path.resolve()),
                            final_filename,
                            final_path.stat().st_size,
                            val_result.duration,
                            "valid" if val_result.is_valid else "invalid",
                            val_json,
                            topology_json,
                            batch_id,
                            resolved_enc.encoder_name,
                            attempt_enc.encoder_name,
                            encode_fps,
                            req_mode_recorded,
                            now,
                            now,
                        ),
                    )
                conn.commit()

            self.jobs.transition_job_state(
                job_id,
                "completed",
                progress_pct=100.0,
                stage="completed",
                result_metadata={
                    "export_id": export_id,
                    "output_path": str(final_path.resolve()),
                    "duration": total_duration,
                    "validation": val_result.model_dump(),
                },
            )
            logger.info("Timeline render job %s finished successfully: %s", job_id, final_path)

        except Exception as exc:
            logger.error("Timeline render job %s failed: %s", job_id, exc)
            self.jobs.transition_job_state(job_id, "failed", error_message=str(exc))
        finally:
            import shutil
            if job_temp_dir.exists():
                shutil.rmtree(str(job_temp_dir), ignore_errors=True)

    def _compile_clip_fx_filters(self, cl: TimelineClip) -> List[str]:
        """Compile clip-level visual styling, color grading, and in-clip fades."""
        filters: List[str] = []
        vp = getattr(cl, "video_props", None)
        if not vp:
            return filters

        cg = getattr(vp, "color_grading", None)
        if cg:
            eq_parts = []
            if abs(cg.contrast - 1.0) > 0.001:
                eq_parts.append(f"contrast={cg.contrast:.3f}")
            if abs(cg.brightness) > 0.001:
                eq_parts.append(f"brightness={cg.brightness:.3f}")
            if abs(cg.saturation - 1.0) > 0.001:
                eq_parts.append(f"saturation={cg.saturation:.3f}")
            if abs(cg.gamma - 1.0) > 0.001:
                eq_parts.append(f"gamma={cg.gamma:.3f}")
            if eq_parts:
                filters.append(f"eq={':'.join(eq_parts)}")

            temp = cg.temperature
            tint = cg.tint
            if abs(temp) > 0.001 or abs(tint) > 0.001:
                rs = 0.08 * temp + 0.04 * tint
                bs = -0.08 * temp + 0.04 * tint
                gs = -0.08 * tint
                rm = 0.06 * temp + 0.03 * tint
                bm = -0.06 * temp + 0.03 * tint
                gm = -0.06 * tint
                rh = 0.04 * temp + 0.02 * tint
                bh = -0.04 * temp + 0.02 * tint
                gh = -0.04 * tint
                filters.append(
                    f"colorbalance=rs={rs:.3f}:gs={gs:.3f}:bs={bs:.3f}:"
                    f"rm={rm:.3f}:gm={gm:.3f}:bm={bm:.3f}:"
                    f"rh={rh:.3f}:gh={gh:.3f}:bh={bh:.3f}"
                )

        eff = getattr(vp, "effects", None)
        if eff:
            if eff.is_grayscale:
                filters.append("hue=s=0")
            if eff.blur > 0.01:
                r = min(20.0, eff.blur)
                filters.append(f"boxblur=luma_radius={r:.1f}:luma_power=1")
            if eff.sharpen > 0.01:
                sh = min(2.0, eff.sharpen)
                filters.append(f"unsharp=luma_msize_x=5:luma_msize_y=5:luma_amount={sh:.2f}")
            if eff.vignette > 0.01:
                ang = min(1.0, eff.vignette) * 3.14159 / 3.0
                filters.append(f"vignette=angle={ang:.3f}")

        # In-clip head/tail fades
        c_dur = cl.duration
        fade_in = getattr(vp, "fade_in", 0.0) or 0.0
        fade_out = getattr(vp, "fade_out", 0.0) or 0.0
        if fade_in > 0.01:
            f_in_dur = min(fade_in, c_dur)
            filters.append(f"fade=t=in:st=0:d={f_in_dur:.3f}")
        if fade_out > 0.01:
            f_out_dur = min(fade_out, c_dur)
            filters.append(f"fade=t=out:st={(c_dur - f_out_dur):.3f}:d={f_out_dur:.3f}")

        return filters

    def _compile_ffmpeg_command(
        self,
        timeline: TimelineRecord,
        media_paths: Dict[str, Path],
        media_info: Optional[Dict[str, Dict[str, Any]]] = None,
        preset: ExportPreset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"],
        output_path: Path = Path("output.mp4"),
        job_temp_dir: Path = Path("temp"),
        include_audio: bool = True,
        resolved_encoder: Optional[ResolvedEncoder] = None,
    ) -> Tuple[List[str], float]:
        """Assemble an FFmpeg command that layers video, transitions, effects, text overlays, and audio tracks."""
        # Calculate sequence duration from active clips and transition overlaps
        max_clip_end = 0.0
        for tr in timeline.tracks:
            if not tr.is_visible:
                continue
            for cl in tr.clips:
                if cl.timeline_end > max_clip_end:
                    max_clip_end = cl.timeline_end

        total_transition_overlap = sum(t.duration_seconds for t in (timeline.transitions or []))
        calc_duration = max(1.0, max_clip_end - total_transition_overlap)
        total_duration = calc_duration if (timeline.duration <= 0.0 or len(timeline.transitions or []) > 0) else max(1.0, timeline.duration)
        canvas_w = preset.target_width
        canvas_h = preset.target_height
        fps = preset.fps
        media_info = media_info or {}

        # Build list of active clips
        video_clips: List[TimelineClip] = []
        text_clips: List[TimelineClip] = []
        audio_clips: List[TimelineClip] = []

        for tr in sorted(timeline.tracks, key=lambda t: t.track_order):
            if not tr.is_visible:
                continue
            for cl in tr.clips:
                if cl.clip_type in (ClipType.TEXT, ClipType.CAPTION):
                    text_clips.append(cl)
                elif cl.clip_type == ClipType.AUDIO:
                    audio_clips.append(cl)
                elif cl.clip_type == ClipType.VIDEO:
                    video_clips.append(cl)
                    audio_clips.append(cl)

        # Base background generator: color black canvas of duration
        cmd = [
            self.settings.ffmpeg_path or "ffmpeg",
            "-y",
            "-f", "lavfi",
            "-i", f"color=c=black:s={canvas_w}x{canvas_h}:r={fps}:d={total_duration:.3f}",
        ]

        # Add inputs for referenced video/audio media files
        input_index_map: Dict[str, int] = {}
        for m_id, path in media_paths.items():
            input_index_map[m_id] = len(input_index_map) + 1
            cmd.extend(["-i", str(path.resolve())])

        # Filtergraph construction
        filter_chains: List[str] = []
        current_v = "[0:v]"

        # Transition map: (from_clip_id, to_clip_id) -> TimelineTransition
        transitions_map = {
            (t.from_clip_id, t.to_clip_id): t for t in getattr(timeline, "transitions", [])
        }

        # Partition video clips by track and build transition chains
        video_clips_by_track: Dict[str, List[TimelineClip]] = {}
        for cl in video_clips:
            if cl.source_media_id and cl.source_media_id in input_index_map:
                video_clips_by_track.setdefault(cl.track_id, []).append(cl)

        # Track which video clips participate in xfade chains so their audio can be crossfaded synchronously
        video_chains_rendered: List[Dict[str, Any]] = []

        chain_counter = 0
        clip_prep_counter = 0

        for track_id, tr_clips in video_clips_by_track.items():
            sorted_clips = sorted(tr_clips, key=lambda c: c.timeline_start)
            visited_clip_ids = set()

            for i, cl in enumerate(sorted_clips):
                if cl.id in visited_clip_ids:
                    continue

                # Build chain starting at cl
                chain: List[Tuple[Optional[Any], TimelineClip]] = [(None, cl)]
                visited_clip_ids.add(cl.id)
                curr = cl

                while True:
                    next_pair = None
                    for cand in sorted_clips:
                        if cand.id not in visited_clip_ids and (curr.id, cand.id) in transitions_map:
                            next_pair = (transitions_map[(curr.id, cand.id)], cand)
                            break
                    if next_pair:
                        tr_obj, nxt_cl = next_pair
                        chain.append((tr_obj, nxt_cl))
                        visited_clip_ids.add(nxt_cl.id)
                        curr = nxt_cl
                    else:
                        break

                # Now compile this chain into filtergraph
                first_clip = chain[0][1]
                chain_start = first_clip.timeline_start

                # Prepare each clip stream: trim, crop, scale, fps, format, FX
                prepared_clip_tags: List[str] = []
                for _, clip_elem in chain:
                    in_idx = input_index_map[clip_elem.source_media_id]
                    c_dur = clip_elem.duration
                    meta = media_info.get(clip_elem.source_media_id, {})
                    src_w = meta.get("width") or canvas_w
                    src_h = meta.get("height") or canvas_h

                    # Aspect ratio crop geometry (or bounded layout box for Split-Screen / PiP)
                    tp = getattr(clip_elem, "transform_props", None)
                    crop_ref = getattr(tp, "crop_reference", None) if tp else None
                    box_spec: Optional[Tuple[int, int, int, int]] = None
                    if isinstance(crop_ref, str) and crop_ref.startswith("box:"):
                        try:
                            parts = [int(p) for p in crop_ref[4:].split(":")]
                            if len(parts) == 4 and parts[0] >= 16 and parts[1] >= 16:
                                box_spec = (parts[0], parts[1], parts[2], parts[3])
                        except ValueError:
                            box_spec = None

                    target_box_w = box_spec[0] if box_spec else canvas_w
                    target_box_h = box_spec[1] if box_spec else canvas_h
                    src_ratio = src_w / max(1, src_h)
                    tgt_ratio = target_box_w / max(1, target_box_h)
                    if abs(src_ratio - tgt_ratio) < 0.01:
                        crop_str = ""
                    elif src_ratio > tgt_ratio:
                        ch = (src_h // 2) * 2
                        cw = int(ch * tgt_ratio // 2) * 2
                        cw = min(src_w, max(2, cw))
                        cx = max(0, (src_w - cw) // 2)
                        crop_str = f"crop={cw}:{ch}:{cx}:0,"
                    else:
                        cw = (src_w // 2) * 2
                        ch = int(cw / tgt_ratio // 2) * 2
                        ch = min(src_h, max(2, ch))
                        cy = max(0, (src_h - ch) // 2)
                        crop_str = f"crop={cw}:{ch}:0:{cy},"

                    # Speed retiming & source duration
                    c_dur = clip_elem.duration
                    src_dur = (clip_elem.source_out - clip_elem.source_in) if (clip_elem.source_out > clip_elem.source_in) else (c_dur * clip_elem.speed)
                    src_dur = max(0.05, src_dur)

                    mp = getattr(clip_elem, "motion_props", None)
                    if mp and mp.speed_segments:
                        speed_pts_filter = f"setpts='({_build_piecewise_speed_expr(mp.speed_segments)})/TB',fps={fps}"
                    elif abs(clip_elem.speed - 1.0) > 0.005:
                        speed_pts_filter = f"setpts=(PTS-STARTPTS)/{clip_elem.speed:.4f},fps={fps}"
                    else:
                        speed_pts_filter = f"setpts=PTS-STARTPTS,fps={fps}"

                    # Optional static scale from transform_props if no keyframes
                    scale_mult = 1.0
                    if tp and abs(tp.scale - 1.0) > 0.01 and not (mp and mp.keyframes) and not box_spec:
                        scale_mult = tp.scale

                    fx_filters = self._compile_clip_fx_filters(clip_elem)
                    fx_str = ("," + ",".join(fx_filters)) if fx_filters else ""

                    prep_tag = f"[vprep_{clip_prep_counter}]"
                    clip_prep_counter += 1
                    if box_spec:
                        bw, bh, _bx, _by = box_spec
                        scale_pad_chain = (
                            f"scale={bw}:{bh}:force_original_aspect_ratio=increase,"
                            f"crop={bw}:{bh},setsar=1,fps={fps},format=yuv420p"
                        )
                    else:
                        tw = int(canvas_w * scale_mult)
                        th = int(canvas_h * scale_mult)
                        scale_pad_chain = (
                            f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
                            f"pad={canvas_w}:{canvas_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p"
                        )
                    filter_chains.append(
                        f"[{in_idx}:v]trim=start={clip_elem.source_in:.3f}:duration={src_dur:.3f},"
                        f"{speed_pts_filter},{crop_str}"
                        f"{scale_pad_chain}{fx_str}{prep_tag}"
                    )
                    prepared_clip_tags.append(prep_tag)

                # Now if single clip chain (no transitions)
                if len(chain) == 1:
                    c_dur = first_clip.duration
                    shift_tag = f"[v_shifted_{chain_counter}]"
                    filter_chains.append(
                        f"{prepared_clip_tags[0]}setpts=PTS-STARTPTS+({chain_start:.3f}/TB){shift_tag}"
                    )
                    next_v = f"[v_mix_{chain_counter}]"

                    # Evaluate dynamic x and y overlay expressions if keyframes exist
                    fc_mp = getattr(first_clip, "motion_props", None)
                    fc_tp = getattr(first_clip, "transform_props", None)
                    fc_ref = getattr(fc_tp, "crop_reference", None) if fc_tp else None
                    fc_box = None
                    if isinstance(fc_ref, str) and fc_ref.startswith("box:"):
                        try:
                            bparts = [int(p) for p in fc_ref[4:].split(":")]
                            if len(bparts) == 4:
                                fc_box = bparts
                        except ValueError:
                            fc_box = None

                    if fc_box is not None:
                        base_x = str(fc_box[2])
                        base_y = str(fc_box[3])
                    else:
                        base_x = f"(W-w)/2+{fc_tp.x:.2f}" if (fc_tp and abs(fc_tp.x) > 0.01) else "(W-w)/2"
                        base_y = f"(H-h)/2+{fc_tp.y:.2f}" if (fc_tp and abs(fc_tp.y) > 0.01) else "(H-h)/2"

                    if fc_mp and fc_mp.keyframes:
                        t_var = f"(t-{chain_start:.3f})"
                        x_expr = _build_keyframe_expr(fc_mp.keyframes, "x", base_expr="(W-w)/2", t_var=t_var)
                        y_expr = _build_keyframe_expr(fc_mp.keyframes, "y", base_expr="(H-h)/2", t_var=t_var)
                    else:
                        x_expr = base_x
                        y_expr = base_y

                    filter_chains.append(
                        f"{current_v}{shift_tag}overlay=x='{x_expr}':y='{y_expr}':eval=frame:enable='between(t,{chain_start:.3f},{first_clip.timeline_end:.3f})':eof_action=pass{next_v}"
                    )
                    current_v = next_v
                    video_chains_rendered.append({
                        "chain_id": chain_counter,
                        "chain_start": chain_start,
                        "clips": [first_clip],
                        "has_transitions": False,
                    })
                    chain_counter += 1
                else:
                    # Multi-clip chain with xfade
                    cum_dur = first_clip.duration
                    current_stream = prepared_clip_tags[0]
                    chain_clips = [first_clip]

                    for step_idx, (tr_obj, nxt_cl) in enumerate(chain[1:]):
                        t_type = tr_obj.transition_type.value if hasattr(tr_obj.transition_type, "value") else str(tr_obj.transition_type)
                        t_dur = min(float(tr_obj.duration_seconds), min(cum_dur, nxt_cl.duration))
                        offset = max(0.0, cum_dur - t_dur)
                        cum_dur = offset + nxt_cl.duration
                        step_tag = f"[v_chain_{chain_counter}_step_{step_idx}]"
                        nxt_tag = prepared_clip_tags[step_idx + 1]

                        filter_chains.append(
                            f"{current_stream}{nxt_tag}xfade=transition={t_type}:duration={t_dur:.3f}:offset={offset:.3f},format=yuv420p{step_tag}"
                        )
                        current_stream = step_tag
                        chain_clips.append(nxt_cl)

                    shift_tag = f"[v_shifted_{chain_counter}]"
                    chain_end = round(chain_start + cum_dur, 4)
                    filter_chains.append(
                        f"{current_stream}setpts=PTS-STARTPTS+({chain_start:.3f}/TB){shift_tag}"
                    )
                    next_v = f"[v_mix_{chain_counter}]"
                    filter_chains.append(
                        f"{current_v}{shift_tag}overlay=x=(W-w)/2:y=(H-h)/2:enable='between(t,{chain_start:.3f},{chain_end:.3f})':eof_action=pass{next_v}"
                    )
                    current_v = next_v
                    video_chains_rendered.append({
                        "chain_id": chain_counter,
                        "chain_start": chain_start,
                        "chain_end": chain_end,
                        "clips": chain_clips,
                        "transitions": [item[0] for item in chain[1:]],
                        "has_transitions": True,
                    })
                    chain_counter += 1

        # Layer text and dynamic karaoke caption overlays via ASS subtitle file (libass is rock solid on Windows)
        if text_clips:
            from app.services.caption_engine import CaptionEngine
            c_engine = CaptionEngine()
            ass_path = job_temp_dir / "overlay.ass"
            c_engine.generate_ass_file_from_timeline_clips(
                clips=text_clips,
                output_file_path=ass_path,
                canvas_width=canvas_w,
                canvas_height=canvas_h,
            )
            filter_chains.append(f"{current_v}ass=filename=overlay.ass[v_ass]")
            current_v = "[v_ass]"

        # Final video output tag (matches resolved hardware or software pixel format)
        filter_format = resolved_encoder.filter_format if resolved_encoder else "format=yuv420p"
        filter_chains.append(f"{current_v}{filter_format}[v_final]")

        # Audio handling: multi-track mixing, solo/mute matrix, ducking, fades, and stereo alignment
        track_map: Dict[str, TimelineTrack] = {tr.id: tr for tr in timeline.tracks}
        any_solo = any(bool(tr.is_solo) for tr in timeline.tracks)
        ducking_track = next((tr for tr in timeline.tracks if bool(tr.ducking_enabled) and tr.ducking_source_track_id), None)
        ducking_source_tr_id = ducking_track.ducking_source_track_id if ducking_track else None

        has_audio = include_audio and any(cl.source_media_id in input_index_map for cl in audio_clips)
        if has_audio:
            duck_tags: List[str] = []
            source_tags: List[str] = []
            other_tags: List[str] = []

            # Check if any video chains have transitions that should acrossfade their audio
            transition_clip_ids = {
                cl.id for chain_info in video_chains_rendered if chain_info.get("has_transitions") for cl in chain_info["clips"]
            }

            # 1. Process transition chain audio streams with acrossfade
            audio_chain_counter = 0
            for chain_info in video_chains_rendered:
                if not chain_info.get("has_transitions"):
                    continue

                chain_clips = chain_info["clips"]
                transitions = chain_info["transitions"]
                chain_start = chain_info["chain_start"]

                # Extract audio from participating clips (generate silent stem if one clip in xfade chain lacks audio)
                def _clip_has_audio(m_info_dict: Dict[str, Any]) -> bool:
                    if m_info_dict.get("has_audio") is False:
                        return False
                    if "audio_codec" in m_info_dict and not m_info_dict.get("audio_codec"):
                        return False
                    return True

                any_chain_audio = any(
                    cl.source_media_id in input_index_map and _clip_has_audio(media_info.get(cl.source_media_id, {}))
                    for cl in chain_clips
                )
                valid_chain_audios = []
                if any_chain_audio:
                    for cl in chain_clips:
                        if not cl.source_media_id or cl.source_media_id not in input_index_map:
                            continue
                        m_info = media_info.get(cl.source_media_id, {})
                        tr = track_map.get(cl.track_id)
                        tr_vol = float(tr.volume) if tr else 1.0
                        clip_vol = float(cl.volume) * tr_vol
                        c_dur = cl.duration
                        src_dur = (cl.source_out - cl.source_in) if (cl.source_out > cl.source_in) else (c_dur * cl.speed)
                        src_dur = max(0.05, src_dur)

                        a_prep_tag = f"[achain_prep_{audio_chain_counter}_{len(valid_chain_audios)}]"
                        if not _clip_has_audio(m_info):
                            filter_chains.append(
                                f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=duration={c_dur:.3f},asetpts=PTS-STARTPTS{a_prep_tag}"
                            )
                        else:
                            in_idx = input_index_map[cl.source_media_id]
                            a_stream_idx = getattr(cl, "audio_stream_index", 0) or 0
                            eff_speed = src_dur / max(0.01, c_dur)
                            atempo_f = _build_atempo_filter(eff_speed)
                            atempo_str = ("," + atempo_f) if atempo_f else ""
                            filter_chains.append(
                                f"[{in_idx}:a:{a_stream_idx}]atrim=start={cl.source_in:.3f}:duration={src_dur:.3f},"
                                f"asetpts=PTS-STARTPTS{atempo_str},volume={clip_vol:.3f},aresample=48000,aformat=channel_layouts=stereo{a_prep_tag}"
                            )
                        valid_chain_audios.append((cl, a_prep_tag))

                if len(valid_chain_audios) >= 2:
                    current_a = valid_chain_audios[0][1]
                    for a_idx in range(len(valid_chain_audios) - 1):
                        tr_obj = transitions[min(a_idx, len(transitions) - 1)]
                        t_dur = float(tr_obj.duration_seconds)
                        next_a = valid_chain_audios[a_idx + 1][1]
                        step_a_tag = f"[achain_step_{audio_chain_counter}_{a_idx}]"
                        filter_chains.append(
                            f"{current_a}{next_a}acrossfade=d={t_dur:.3f}:c1=tri:c2=tri{step_a_tag}"
                        )
                        current_a = step_a_tag

                    delay_ms = int(chain_start * 1000)
                    final_a_tag = f"[achain_out_{audio_chain_counter}]"
                    filter_chains.append(
                        f"{current_a}adelay={delay_ms}|{delay_ms}{final_a_tag}"
                    )
                    other_tags.append(final_a_tag)
                    audio_chain_counter += 1
                elif len(valid_chain_audios) == 1:
                    cl, a_tag = valid_chain_audios[0]
                    delay_ms = int(cl.timeline_start * 1000)
                    delayed_tag = f"[achain_single_{audio_chain_counter}]"
                    filter_chains.append(f"{a_tag}adelay={delay_ms}|{delay_ms}{delayed_tag}")
                    other_tags.append(delayed_tag)
                    audio_chain_counter += 1

            # 2. Process non-transitioned audio clips (BGM, sound effects, independent audio tracks, untransitioned video)
            for idx, cl in enumerate(audio_clips):
                if cl.id in transition_clip_ids:
                    continue  # Already handled in acrossfade chain above

                if not cl.source_media_id or cl.source_media_id not in input_index_map:
                    continue

                m_info = media_info.get(cl.source_media_id, {})
                if m_info.get("has_audio") is False or ("audio_codec" in m_info and not m_info.get("audio_codec")):
                    continue

                in_idx = input_index_map[cl.source_media_id]
                tr = track_map.get(cl.track_id)
                tr_vol = float(tr.volume) if tr else 1.0
                tr_pan = float(tr.pan) if tr else 0.0

                # Compute effective volume according to solo / mute matrix:
                # Solo has absolute precedence over mute (DAW standard).
                if any_solo:
                    effective_track_vol = tr_vol if (tr and bool(tr.is_solo)) else 0.0
                else:
                    effective_track_vol = 0.0 if (tr and bool(tr.is_muted)) else tr_vol

                clip_vol = float(cl.volume) * effective_track_vol
                if clip_vol <= 0.0001:
                    continue

                c_dur = cl.duration
                src_dur = (cl.source_out - cl.source_in) if (cl.source_out > cl.source_in) else (c_dur * cl.speed)
                src_dur = max(0.05, src_dur)

                eff_speed = src_dur / max(0.01, c_dur)
                atempo_f = _build_atempo_filter(eff_speed)
                atempo_str = ("," + atempo_f) if atempo_f else ""

                a_stream_idx = getattr(cl, "audio_stream_index", 0) or 0
                delay_ms = int(cl.timeline_start * 1000)

                fade_filters = []
                f_in = float(cl.audio_props.fade_in) if cl.audio_props and cl.audio_props.fade_in else 0.0
                f_out = float(cl.audio_props.fade_out) if cl.audio_props and cl.audio_props.fade_out else 0.0
                if f_in > 0.0:
                    f_in_dur = min(f_in, c_dur)
                    fade_filters.append(f"afade=t=in:st=0:d={f_in_dur:.3f}")
                if f_out > 0.0:
                    f_out_dur = min(f_out, c_dur)
                    fade_filters.append(f"afade=t=out:st={(c_dur - f_out_dur):.3f}:d={f_out_dur:.3f}")

                fade_str = ("," + ",".join(fade_filters)) if fade_filters else ""

                pan_str = ""
                if abs(tr_pan) > 0.01:
                    if tr_pan < 0:
                        left_gain = 1.0
                        right_gain = max(0.0, 1.0 + tr_pan)
                    else:
                        left_gain = max(0.0, 1.0 - tr_pan)
                        right_gain = 1.0
                    pan_str = f",pan=stereo|c0={left_gain:.2f}*c0|c1={right_gain:.2f}*c1"

                a_tag = f"[aclip_{idx}]"
                filter_chains.append(
                    f"[{in_idx}:a:{a_stream_idx}]atrim=start={cl.source_in:.3f}:duration={src_dur:.3f},asetpts=PTS-STARTPTS{atempo_str}"
                    f"{fade_str},volume={clip_vol:.3f},aresample=48000,aformat=channel_layouts=stereo{pan_str},"
                    f"adelay={delay_ms}|{delay_ms}{a_tag}"
                )

                if ducking_track and cl.track_id == ducking_track.id:
                    duck_tags.append(a_tag)
                elif ducking_source_tr_id and cl.track_id == ducking_source_tr_id:
                    source_tags.append(a_tag)
                else:
                    other_tags.append(a_tag)

            all_active_tags = duck_tags + source_tags + other_tags
            if not all_active_tags:
                has_audio = False
            elif duck_tags and source_tags:
                if len(duck_tags) > 1:
                    filter_chains.append(f"{''.join(duck_tags)}amix=inputs={len(duck_tags)}:normalize=0[a_duck_raw]")
                    duck_in = "[a_duck_raw]"
                else:
                    duck_in = duck_tags[0]

                if len(source_tags) > 1:
                    filter_chains.append(f"{''.join(source_tags)}amix=inputs={len(source_tags)}:normalize=0[a_src_raw]")
                    src_in = "[a_src_raw]"
                else:
                    src_in = source_tags[0]

                filter_chains.append(f"{src_in}asplit=2[a_src_main][a_src_sidechain]")
                filter_chains.append(
                    f"{duck_in}[a_src_sidechain]sidechaincompress=threshold=0.08:ratio=4:attack=50:release=300[a_duck_proc]"
                )
                final_inputs = ["[a_duck_proc]", "[a_src_main]"] + other_tags
                filter_chains.append(
                    f"{''.join(final_inputs)}amix=inputs={len(final_inputs)}:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a_final]"
                )
            else:
                if len(all_active_tags) == 1:
                    filter_chains.append(f"{all_active_tags[0]}loudnorm=I=-14:TP=-1.5:LRA=11[a_final]")
                else:
                    filter_chains.append(
                        f"{''.join(all_active_tags)}amix=inputs={len(all_active_tags)}:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a_final]"
                    )

        if not has_audio:
            cmd.extend(["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate=48000:d={total_duration:.3f}"])
            filter_chains.append(f"[{len(input_index_map) + 1}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a_final]")

        filtergraph = ";".join(filter_chains)

        cmd.extend([
            "-filter_complex", filtergraph,
            "-map", "[v_final]",
            "-map", "[a_final]",
        ])

        if resolved_encoder:
            cmd.extend(resolved_encoder.output_args)
        else:
            cmd.extend([
                "-c:v", preset.video_codec,
                "-preset", "faster",
                "-crf", str(preset.crf),
                "-pix_fmt", preset.pixel_fmt,
            ])

        cmd.extend([
            "-c:a", preset.audio_codec,
            "-b:a", preset.audio_bitrate,
            "-ar", "48000",
            "-ac", "2",
            "-t", f"{total_duration:.3f}",
            "-movflags", "+faststart",
            "-threads", str(self.settings.ffmpeg_threads),
            "-progress", "pipe:1",
            "-nostats",
            str(output_path.resolve()),
        ])

        return cmd, total_duration
