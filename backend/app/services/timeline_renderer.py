"""Timeline Rendering Integration: Compiles multi-track timelines to FFmpeg filtergraphs using Milestone 8 Export Engine."""

from __future__ import annotations

import datetime
import json
import logging
import math
import sqlite3
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.errors import MediaFileMissingError, NotFoundError, ProcessingError, StorageQuotaExceededError, ValidationError
from app.core.logging import log_context, record_anomaly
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
    build_color_metadata_args,
    build_hdr_to_bt709_filter,
    detect_filter_complex_script_flag,
    extract_video_color_meta,
    get_hardware_acceleration_service,
    master_audio_two_pass_lufs,
    render_worker_slot,
    sanitize_diagnostic_message,
)
from app.services.jobs import (
    JobOrchestrator,
    register_active_subprocess,
    register_live_worker,
    unregister_active_subprocess,
    unregister_live_worker,
    wait_if_paused,
)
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
    """Generate recursive FFmpeg if expression mapping clip-relative source seconds (T-STARTT) to output seconds."""
    if not segs:
        return "(T-STARTT)"
    if len(segs) == 1:
        v = max(0.1, min(10.0, segs[0].speed))
        return f"(T-STARTT)/{v:.4f}"

    sorted_segs = sorted(segs, key=lambda s: s.start_offset)
    curr_out = 0.0
    expr_terms = []
    for i, s in enumerate(sorted_segs):
        s_len = max(0.01, s.end_offset - s.start_offset)
        v = max(0.1, min(10.0, s.speed))
        t_rel = f"((T-STARTT)-{s.start_offset:.3f})"
        if i == len(sorted_segs) - 1:
            term = f"{curr_out:.3f}+{t_rel}/{v:.4f}"
            for _ in range(len(sorted_segs) - 1):
                term += ")"
            expr_terms.append(term)
        else:
            next_out = curr_out + s_len / v
            expr_terms.append(f"if(lt((T-STARTT),{s.end_offset:.3f}),{curr_out:.3f}+{t_rel}/{v:.4f},")
            curr_out = next_out
    return "".join(expr_terms)


def _compile_piecewise_audio_speed(
    in_label: str,
    out_label: str,
    source_in: float,
    src_dur: float,
    segs: List[SpeedSegment],
    max_out_dur: float,
    tag_prefix: str,
    post_filters: str = "",
    *,
    smooth_crossfade: bool = False,
    soften_slowmo_lowpass: bool = False,
    crossfade_sec: float = 0.020,
) -> List[str]:
    """Compile matching piecewise atempo filtergraph segments synchronized to video speed_segments.

    ZE-29.4: When ``smooth_crossfade=True``, overlaps adjacent segments using triangular
    ``acrossfade`` (padded slightly in source time so duration stays exact) to eliminate clicks,
    and when ``soften_slowmo_lowpass=True``, gently filters shrill ``atempo`` ringing on slow-mo
    segments (``speed < 0.72``).
    """
    sorted_segs = sorted(segs, key=lambda s: s.start_offset)
    valid_segs = [
        (max(0.0, float(s.start_offset)), min(src_dur, float(s.end_offset)), max(0.1, min(10.0, float(s.speed))))
        for s in sorted_segs
        if min(src_dur, float(s.end_offset)) - max(0.0, float(s.start_offset)) >= 0.02
    ]
    if not valid_segs:
        return [
            f"{in_label}atrim=start={source_in:.3f}:duration={src_dur:.3f},"
            f"asetpts=PTS-STARTPTS,atrim=duration={max_out_dur:.3f},asetpts=PTS-STARTPTS"
            f"{post_filters}{out_label}"
        ]
    if len(valid_segs) == 1:
        st, et, spd = valid_segs[0]
        at_f = _build_atempo_filter(spd)
        at_str = ("," + at_f) if at_f else ""
        lp_str = ",lowpass=f=4600" if (soften_slowmo_lowpass and spd < 0.72) else ""
        return [
            f"{in_label}atrim=start={source_in + st:.3f}:duration={max(0.02, et - st):.3f},"
            f"asetpts=PTS-STARTPTS{at_str}{lp_str},aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim=duration={max_out_dur:.3f},asetpts=PTS-STARTPTS{post_filters}{out_label}"
        ]

    k = len(valid_segs)
    split_labels = [f"[{tag_prefix}_sp{i}]" for i in range(k)]
    seg_out_labels = [f"[{tag_prefix}_sq{i}]" for i in range(k)]
    chains: List[str] = [
        f"{in_label}atrim=start={source_in:.3f}:duration={src_dur:.3f},"
        f"asetpts=PTS-STARTPTS,asplit={k}{''.join(split_labels)}"
    ]
    cf = max(0.008, min(0.035, float(crossfade_sec)))
    seg_out_durs: List[float] = []
    for i, (st, et, spd) in enumerate(valid_segs):
        pad_tail = (cf * spd) if (smooth_crossfade and i < k - 1) else 0.0
        et_padded = min(src_dur, et + pad_tail)
        at_f = _build_atempo_filter(spd)
        at_str = ("," + at_f) if at_f else ""
        lp_str = ",lowpass=f=4600,acompressor=threshold=0.25:ratio=2.5:attack=10:release=120" if (soften_slowmo_lowpass and spd < 0.72) else ""
        chains.append(
            f"{split_labels[i]}atrim=start={st:.3f}:end={et_padded:.3f},asetpts=PTS-STARTPTS"
            f"{at_str}{lp_str},aresample=48000,aformat=channel_layouts=stereo{seg_out_labels[i]}"
        )
        seg_out_durs.append(max(0.02, (et_padded - st) / max(0.1, spd)))

    if not smooth_crossfade or min(seg_out_durs) <= cf * 1.5:
        chains.append(
            f"{''.join(seg_out_labels)}concat=n={k}:v=0:a=1,"
            f"atrim=duration={max_out_dur:.3f},asetpts=PTS-STARTPTS{post_filters}{out_label}"
        )
        return chains

    # Pairwise triangular acrossfade chaining for click-free velocity ramps
    prev_lbl = seg_out_labels[0]
    for i in range(1, k):
        is_last = i == k - 1
        out_xf = f"[{tag_prefix}_xf{i}]" if not is_last else f"[{tag_prefix}_xf_final]"
        eff_cf = min(cf, seg_out_durs[i - 1] * 0.35, seg_out_durs[i] * 0.35)
        chains.append(
            f"{prev_lbl}{seg_out_labels[i]}acrossfade=d={eff_cf:.3f}:c1=tri:c2=tri{out_xf}"
        )
        prev_lbl = out_xf
    chains.append(
        f"{prev_lbl}afade=t=in:st=0:d=0.012,atrim=duration={max_out_dur:.3f},asetpts=PTS-STARTPTS{post_filters}{out_label}"
    )
    return chains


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

    def _resolve_primary_video_media_id(
        self,
        timeline: TimelineRecord,
        fallback_ids: set[str],
    ) -> Optional[str]:
        """Resolve the primary source video media_asset_id (never a BGM/SFX/sticker asset)."""
        try:
            with sqlite_session(self.db_path) as conn:
                row = conn.execute(
                    "SELECT media_asset_id FROM creative_editing_plans WHERE timeline_id = ? ORDER BY updated_at DESC LIMIT 1",
                    (timeline.id,),
                ).fetchone()
                if row and row[0]:
                    return str(row[0])
        except Exception:
            pass
        for tr in sorted(timeline.tracks, key=lambda t: t.track_order):
            for cl in sorted(tr.clips, key=lambda c: c.timeline_start):
                if cl.clip_type == ClipType.VIDEO and cl.source_media_id:
                    return cl.source_media_id
        return sorted(fallback_ids)[0] if fallback_ids else None

    def submit_timeline_render(
        self,
        project_id: str,
        timeline_id: str,
        request: TimelineRenderRequest,
        parent_job_id: Optional[str] = None,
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
                raw_p = row["storage_path"]
                p = Path(raw_p) if Path(raw_p).is_absolute() else (self.layout.media / raw_p)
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

        primary_media_id = self._resolve_primary_video_media_id(timeline, referenced_media_ids)

        job_rec = self.jobs.create_job(
            job_type="timeline_render",
            project_id=project_id,
            media_asset_id=primary_media_id,
            parent_job_id=parent_job_id,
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
        with log_context(job_id=job_id, stage="timeline_render"):
            self._execute_timeline_render_inner(job_id, project_id, timeline_id, preset, request)

    def _execute_timeline_render_inner(
        self,
        job_id: str,
        project_id: str,
        timeline_id: str,
        preset: ExportPreset,
        request: TimelineRenderRequest,
    ) -> None:
        logger.info("Starting timeline render job %s for timeline %s", job_id, timeline_id)
        job_temp_dir = self.layout.temp / f"tl_render_{job_id}"
        job_temp_dir.mkdir(parents=True, exist_ok=True)
        temp_out = job_temp_dir / "timeline_scratch.mp4"

        try:
            register_live_worker(job_id)
            if wait_if_paused(job_id, self.db_path) != "running":
                return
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
                            color_meta = extract_video_color_meta(meta)
                            media_info[m_id] = {
                                "path": p,
                                "width": int(row["width"] or 1920),
                                "height": int(row["height"] or 1080),
                                "audio_codec": row["audio_codec"],
                                **color_meta,
                            }

            # Resolve encoder selection via centralized service
            hw_svc = get_hardware_acceleration_service(self.db_path)
            is_10bit = any(bool(info.get("is_10bit")) or bool(info.get("is_hdr")) for info in media_info.values())
            target_codec = getattr(preset, "video_codec", "libx264")
            req_crf = request.crf or preset.crf
            requested_mode = getattr(request, "acceleration_mode", None)

            resolved_enc = hw_svc.resolve_encoder(
                requested_mode=requested_mode,
                target_codec=target_codec,
                quality_crf=req_crf,
                is_10bit=is_10bit,
            )

            # Build multi-input FFmpeg command with retry & fallback (bounded global render worker slot)
            attempt_enc = resolved_enc
            max_attempts = 2 if resolved_enc.family != "cpu" else 1
            render_success = False
            last_error = None
            t_render_start = None
            t_render_end = None
            cancelled_early = False

            with render_worker_slot():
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
                    temp_stem = job_temp_dir / "base_no_music.m4a"
                    if temp_stem.exists():
                        try:
                            temp_stem.unlink()
                        except Exception:
                            pass

                    cmd, total_duration = self._compile_ffmpeg_command(
                        timeline=timeline,
                        media_paths=media_paths,
                        media_info=media_info,
                        preset=preset,
                        output_path=temp_out,
                        job_temp_dir=job_temp_dir,
                        include_audio=request.include_audio,
                        resolved_encoder=attempt_enc,
                        base_stem_output_path=temp_stem,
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
                    register_active_subprocess(job_id, proc)

                    err_lines: List[str] = []
                    total_us = max(1.0, total_duration) * 1_000_000.0
                    cancelled_early = False
                    last_progress_push_mono = 0.0
                    last_pushed_pct = 30.0
                    try:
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
                                except Exception as exc:
                                    logger.debug("Cancellation poll check failed for %s: %s", job_id, exc)

                            now_mono_hb = time.monotonic()
                            if "out_time_us=" in line_str:
                                try:
                                    us_val = float(line_str.split("out_time_us=")[1])
                                    pct = round(min(92.0, max(30.0, 30.0 + (us_val / total_us) * 62.0)), 1)
                                    if (now_mono_hb - last_progress_push_mono) >= 2.0 or (pct - last_pushed_pct) >= 2.0:
                                        cur_j = self.jobs.get_job(job_id)
                                        if cur_j and cur_j.status in ("failed", "cancelled", "cancelling"):
                                            cancelled_early = True
                                            proc.kill()
                                            break
                                        self.jobs.transition_job_state(
                                            job_id,
                                            "running",
                                            progress_pct=pct,
                                            stage="rendering_timeline",
                                        )
                                        last_progress_push_mono = now_mono_hb
                                        last_pushed_pct = pct
                                except Exception as exc:
                                    logger.warning("Failed to update render heartbeat for %s: %s", job_id, exc)
                                    record_anomaly(
                                        "render_heartbeat_error",
                                        f"Failed to update render heartbeat for {job_id}: {exc}",
                                        job_id=job_id,
                                        stage="rendering_timeline",
                                    )
                            elif (now_mono_hb - last_progress_push_mono) >= 10.0 and proc.poll() is None:
                                # Keepalive heartbeat during heavy CPU filtergraph initialization/interpolation
                                try:
                                    cur_j = self.jobs.get_job(job_id)
                                    if cur_j and cur_j.status in ("failed", "cancelled", "cancelling"):
                                        cancelled_early = True
                                        proc.kill()
                                        break
                                    self.jobs.transition_job_state(
                                        job_id,
                                        "running",
                                        progress_pct=last_pushed_pct,
                                        stage="rendering_timeline",
                                    )
                                    last_progress_push_mono = now_mono_hb
                                except Exception as exc:
                                    logger.debug("Keepalive heartbeat skipped for %s: %s", job_id, exc)

                        proc.wait()
                        t_render_end = time.perf_counter()
                    finally:
                        unregister_active_subprocess(job_id, proc)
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
                        # Prefer actual FFmpeg error lines over input stream metadata dumps
                        _err_tokens = (
                            "matches no streams",
                            "invalid argument",
                            "error binding",
                            "option not found",
                            "unrecognized option",
                            "no such file",
                            "conversion failed",
                            "error initializing",
                            "error opening",
                            "failed to",
                            "error:",
                        )
                        focused_err = [ln for ln in err_lines[-30:] if any(tok in ln.lower() for tok in _err_tokens)]
                        tail_lines = focused_err[-6:] if focused_err else err_lines[-10:]
                        tail = "\n".join(tail_lines)
                        sanitized_tail = sanitize_diagnostic_message(tail, max_len=360, keep_tail=True)
                        last_error = f"FFmpeg timeline render exited with code {proc.returncode}: {sanitized_tail}"
                        record_anomaly(
                            "ffmpeg_render_error",
                            last_error,
                            level="ERROR",
                            job_id=job_id,
                            stage="rendering_timeline",
                            duration_ms=(time.perf_counter() - t_render_start) * 1000.0,
                        )
                        if attempt_enc.family == "cpu":
                            break

            if render_success and request.include_audio:
                # ZE-28.7: Lossless-video 2-pass linear -14 LUFS audio mastering pass
                self.jobs.transition_job_state(job_id, "running", progress_pct=93.0, stage="mastering_audio_lufs")
                lufs_info = master_audio_two_pass_lufs(
                    temp_out,
                    ffmpeg_bin=self.settings.ffmpeg_path or "ffmpeg",
                    target_i=-14.0,
                    target_tp=-1.5,
                    target_lra=11.0,
                    audio_codec=preset.audio_codec,
                    audio_bitrate=preset.audio_bitrate,
                    sample_rate=48000,
                    channels=2,
                )
                logger.info("Timeline render %s 2-pass LUFS mastering: %s", job_id, lufs_info)

            if not render_success:
                if temp_out.exists():
                    try:
                        temp_out.unlink()
                    except Exception:
                        pass
                raise ProcessingError(last_error or "Timeline output video was not generated or is empty.")

            # Validate output video (abort cleanly if job was already failed/cancelled externally)
            cur_job = self.jobs.get_job(job_id)
            if cur_job.status in ("failed", "cancelled", "completed"):
                logger.warning(
                    "Timeline render job %s reached validating_output while already in terminal state '%s'; aborting.",
                    job_id,
                    cur_job.status,
                )
                return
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

            # ZE-28.7: Strictly gate completion and publishing on OutputValidator.is_valid
            if not val_result.is_valid:
                err_summary = "; ".join(val_result.errors) or "Output validation failed"
                logger.error("Timeline output validation FAILED for job %s (%s): %s", job_id, export_id, err_summary)
                if temp_out.exists():
                    try:
                        temp_out.unlink(missing_ok=True)
                    except Exception:
                        pass
                val_dict_fail = val_result.model_dump()
                with sqlite_session(self.db_path) as conn_fail:
                    conn_fail.execute(
                        """
                        UPDATE exports
                        SET status = 'failed',
                            validation_status = 'invalid',
                            validation_details_json = ?,
                            error_message = ?,
                            completed_at = ?
                        WHERE id = ?
                        """,
                        (
                            json.dumps(val_dict_fail),
                            f"Timeline export validation failed: {err_summary}",
                            datetime.datetime.now(datetime.timezone.utc).isoformat(),
                            export_id,
                        ),
                    )
                    conn_fail.commit()
                raise ProcessingError(f"Timeline export validation failed: {err_summary}")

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

            # ZE-16.5: Persist immutable base_no_music audio stem for instant ZE-16.6 song swaps
            stem_dir = export_dir / "_stems"
            stem_dir.mkdir(parents=True, exist_ok=True)
            final_stem_path = stem_dir / f"{export_id}_base_no_music.m4a"
            stem_saved = False
            if temp_stem.exists() and temp_stem.stat().st_size >= 100:
                shutil.move(str(temp_stem), str(final_stem_path))
                stem_saved = True
            else:
                try:
                    ext_proc = subprocess.run(
                        [
                            self.settings.ffmpeg_path or "ffmpeg",
                            "-y",
                            "-i", str(final_path.resolve()),
                            "-vn",
                            "-c:a", "copy",
                            str(final_stem_path.resolve()),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    if ext_proc.returncode == 0 and final_stem_path.exists() and final_stem_path.stat().st_size >= 100:
                        stem_saved = True
                except Exception as stem_exc:
                    logger.warning("Could not extract base_no_music stem for %s: %s", export_id, stem_exc)

            # Build rich audio_config_json from linked CreativeEditingPlan + stem path
            audio_cfg: Dict[str, Any] = {
                "music_mode": "none",
                "has_base_no_music_stem": stem_saved,
                "base_no_music_stem_path": str(final_stem_path.resolve()) if stem_saved else None,
            }
            try:
                with sqlite_session(self.db_path) as conn_meta:
                    conn_meta.row_factory = sqlite3.Row
                    plan_row = conn_meta.execute(
                        """
                        SELECT plan_json, music_media_id, music_start_time, music_end_time
                        FROM creative_editing_plans
                        WHERE timeline_id = ?
                        ORDER BY updated_at DESC LIMIT 1
                        """,
                        (timeline_id,),
                    ).fetchone()
                    if plan_row:
                        p_data = json.loads(plan_row["plan_json"] or "{}")
                        m_media = plan_row["music_media_id"] or p_data.get("music_media_id")
                        m_track_id = p_data.get("music_track_id")
                        m_title = None
                        if m_track_id:
                            tr_row = conn_meta.execute("SELECT title FROM music_tracks WHERE id = ?", (m_track_id,)).fetchone()
                            if tr_row:
                                m_title = tr_row["title"]
                        elif m_media:
                            tr_row = conn_meta.execute(
                                "SELECT id, title FROM music_tracks WHERE media_asset_id = ? LIMIT 1",
                                (m_media,),
                            ).fetchone()
                            if tr_row:
                                m_track_id = tr_row["id"]
                                m_title = tr_row["title"]
                        eff_m_mode = p_data.get("music_mode") or ("specific" if m_media else "none")
                        audio_cfg.update(
                            {
                                "music_mode": eff_m_mode,
                                "music_track_id": m_track_id,
                                "music_media_id": m_media,
                                "music_title": m_title,
                                "music_start_time": plan_row["music_start_time"] if plan_row["music_start_time"] is not None else p_data.get("music_start_time"),
                                "music_end_time": plan_row["music_end_time"] if plan_row["music_end_time"] is not None else p_data.get("music_end_time"),
                                "music_volume": p_data.get("music_volume", 0.45),
                                "music_hook_id": p_data.get("music_hook_id"),
                                "music_hook_source": p_data.get("music_hook_source"),
                                "music_mood": p_data.get("music_mood"),
                                "music_match_reason": p_data.get("music_match_reason"),
                                "ducking_enabled": bool(any(bool(t.ducking_enabled) for t in timeline.tracks)),
                            }
                        )
                    else:
                        has_bgm_tr = any(
                            getattr(t.track_subtype, "value", t.track_subtype) == "bgm" and len(t.clips) > 0
                            for t in timeline.tracks
                        )
                        if has_bgm_tr:
                            audio_cfg["music_mode"] = "custom_timeline"
            except Exception as meta_exc:
                logger.debug("Could not enrich audio_config_json for %s: %s", export_id, meta_exc)
            audio_config_json = json.dumps(audio_cfg)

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
                            audio_config_json = ?,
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
                            audio_config_json,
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
                            '{}', ?, ?, ?, ?, ?, 'completed', ?,
                            ?, ?, ?,
                            ?, ?, ?, ?,
                            NULL, ?, ?
                        )
                        """,
                        (
                            export_id,
                            project_id,
                            self._resolve_primary_video_media_id(timeline, referenced_media_ids) or "timeline",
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
                            audio_config_json,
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
            try:
                cur_job = self.jobs.get_job(job_id)
                if cur_job.status not in ("failed", "cancelled", "completed", "paused"):
                    self.jobs.transition_job_state(job_id, "failed", error_message=str(exc))
            except Exception as inner_exc:
                logger.warning(
                    "Could not mark timeline render job %s as failed: %s",
                    job_id,
                    inner_exc,
                )
        finally:
            unregister_live_worker(job_id)
            import shutil
            if job_temp_dir.exists():
                shutil.rmtree(str(job_temp_dir), ignore_errors=True)

    def _compile_clip_fx_filters(
        self,
        cl: TimelineClip,
        *,
        out_w: Optional[int] = None,
        out_h: Optional[int] = None,
    ) -> List[str]:
        """Compile clip-level visual styling, color grading, viral VFX primitives, and in-clip fades."""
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

        c_dur = cl.duration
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

            # ZE-15.1: Directional whip-blur on cut entry/exit
            whip = float(getattr(eff, "whip_blur_intensity", 0.0) or 0.0)
            if whip > 0.01:
                wr = max(2.0, min(18.0, 4.0 + whip * 14.0))
                wd = min(float(getattr(eff, "whip_blur_duration_sec", 0.16) or 0.16), max(0.04, c_dur * 0.45))
                tail_start = max(0.0, c_dur - wd)
                filters.append(
                    f"boxblur=luma_radius={wr:.1f}:luma_power=2:enable='lt(t,{wd:.3f})+gt(t,{tail_start:.3f})'"
                )

            # ZE-15.1: RGB split / chromatic aberration (via gbrp for true channel shift)
            rgb_px = int(getattr(eff, "rgb_split_px", 0) or 0)
            if rgb_px > 0:
                rgb_dur = getattr(eff, "rgb_split_duration_sec", None)
                if rgb_dur is not None and rgb_dur > 0.01:
                    rd = min(float(rgb_dur), c_dur)
                    filters.append(
                        f"format=gbrp,rgbashift=rh={rgb_px}:bh=-{rgb_px}:edge=smear:enable='between(t,0,{rd:.3f})',format=yuv420p"
                    )
                else:
                    filters.append(
                        f"format=gbrp,rgbashift=rh={rgb_px}:bh=-{rgb_px}:edge=smear,format=yuv420p"
                    )

            # ZE-15.1: Beat-decay camera shake (exact output size preserved via overscan + clamped crop)
            shake = float(getattr(eff, "shake_intensity", 0.0) or 0.0)
            if shake > 0.01 and out_w and out_h:
                amp = max(2, min(48, int(round(shake * min(out_w, out_h) * 0.035))))
                sw = out_w + amp * 2
                sh_h = out_h + amp * 2
                sd = min(float(getattr(eff, "shake_duration_sec", 0.28) or 0.28), max(0.05, c_dur))
                decay = 5.5 / max(0.05, sd)
                filters.append(
                    f"scale={sw}:{sh_h},"
                    f"crop={out_w}:{out_h}:"
                    f"x='{amp}+sin(t*75)*{amp}*exp(-t*{decay:.2f})*lte(t,{sd:.3f})':"
                    f"y='{amp}+cos(t*97)*{amp}*exp(-t*{decay:.2f})*lte(t,{sd:.3f})'"
                )

            # ZE-15.1: 1-3 frame impact flash / invert right on cut entry
            flash_dur = float(getattr(eff, "impact_flash_duration_sec", 0.0) or 0.0)
            if flash_dur > 0.01:
                fd = min(flash_dur, max(0.03, c_dur))
                fmode = str(getattr(eff, "impact_flash_mode", "white") or "white")
                if fmode == "negate":
                    filters.append(f"negate=enable='between(t,0,{fd:.3f})'")
                elif fmode == "red":
                    filters.append(
                        f"colorbalance=rm=0.55:rh=0.65:gm=-0.35:bm=-0.35:enable='between(t,0,{fd:.3f})'"
                    )
                else:
                    filters.append(f"eq=brightness=0.72:contrast=1.35:enable='between(t,0,{fd:.3f})'")

            # ZE-15.1: Color -> B&W desaturated freeze drop ("Sigma Drop")
            bw_at = getattr(eff, "bw_freeze_at_sec", None)
            if bw_at is not None:
                bat = max(0.0, float(bw_at))
                filters.append(f"hue=s=0:enable='gte(t,{bat:.3f})'")
                filters.append(f"eq=contrast=1.32:brightness=-0.03:enable='gte(t,{bat:.3f})'")

            bw_hold = float(getattr(eff, "bw_freeze_hold_sec", 0.0) or 0.0)
            if bw_hold > 0.01:
                filters.append(f"tpad=stop_mode=clone:stop_duration={min(4.0, bw_hold):.3f}")

        # In-clip head/tail fades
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
        base_stem_output_path: Optional[Path] = None,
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
        image_clips: List[TimelineClip] = []
        text_clips: List[TimelineClip] = []
        audio_clips: List[TimelineClip] = []

        for tr in sorted(timeline.tracks, key=lambda t: t.track_order):
            if not tr.is_visible:
                continue
            for cl in tr.clips:
                if cl.clip_type in (ClipType.TEXT, ClipType.CAPTION):
                    text_clips.append(cl)
                elif cl.clip_type == ClipType.OVERLAY:
                    image_clips.append(cl)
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

        # Add inputs for referenced video/audio/image media files
        overlay_media_ids = {cl.source_media_id for cl in image_clips if cl.source_media_id}
        input_index_map: Dict[str, int] = {}
        for m_id, path in media_paths.items():
            input_index_map[m_id] = len(input_index_map) + 1
            if m_id in overlay_media_ids and path.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg"):
                cmd.extend(["-loop", "1", "-t", f"{total_duration:.3f}", "-i", str(path.resolve())])
            else:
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
                # Compute uniform chain pixel format so xfade never hits mixed 8-bit/10-bit inputs
                enc_is_10bit = bool(resolved_encoder and ("10" in resolved_encoder.pixel_fmt or "p010" in resolved_encoder.pixel_fmt))
                chain_has_10bit_or_hdr = any(
                    bool(extract_video_color_meta(media_info.get(ce.source_media_id, {})).get("is_10bit"))
                    or bool(extract_video_color_meta(media_info.get(ce.source_media_id, {})).get("is_hdr"))
                    for _, ce in chain
                )
                chain_pix_fmt = (
                    resolved_encoder.pixel_fmt
                    if (enc_is_10bit and resolved_encoder)
                    else ("yuv420p10le" if chain_has_10bit_or_hdr else "yuv420p")
                )
                prepared_clip_tags: List[str] = []
                # ZE-30.2: Count slow-mo clips across the full timeline to choose CPU-safe interpolation
                # Multi-cut montages (e.g. Twixtor 21 micro-cuts) use fast frame-blending instead of
                # running 21 parallel full-HD mci optical-flow graphs that stall CPU past watchdog limits.
                total_slowmo_clips = sum(
                    1
                    for _vc in video_clips
                    if getattr(getattr(getattr(_vc, "video_props", None), "effects", None), "smooth_slowmo", False)
                )
                prefer_fast_blend_interp = total_slowmo_clips > 4
                for _, clip_elem in chain:
                    in_idx = input_index_map[clip_elem.source_media_id]
                    c_dur = clip_elem.duration
                    meta = media_info.get(clip_elem.source_media_id, {})
                    src_w = meta.get("width") or canvas_w
                    src_h = meta.get("height") or canvas_h

                    # Aspect ratio crop geometry (or bounded layout box / branded frame templates)
                    tp = getattr(clip_elem, "transform_props", None)
                    crop_ref = getattr(tp, "crop_reference", None) if tp else None
                    rot_deg = float(getattr(tp, "rotation", 0.0) or 0.0) if tp else 0.0
                    transpose_str = ""
                    if abs(rot_deg - 90.0) < 1.0:
                        transpose_str = "transpose=1,"
                        src_w, src_h = src_h, src_w
                    elif abs(rot_deg + 90.0) < 1.0 or abs(rot_deg - 270.0) < 1.0:
                        transpose_str = "transpose=2,"
                        src_w, src_h = src_h, src_w

                    layout_mode_ref = crop_ref if crop_ref in ("blur_stack", "white_banner", "meme_card") else None
                    box_spec: Optional[Tuple[int, int, int, int]] = None
                    focus_spec: Optional[Tuple[float, float]] = None
                    focus_path: Optional[List[Tuple[float, float, float]]] = None
                    if isinstance(crop_ref, str) and crop_ref.startswith("box:"):
                        try:
                            parts = [int(p) for p in crop_ref[4:].split(":")]
                            if len(parts) == 4 and parts[0] >= 16 and parts[1] >= 16:
                                box_spec = (parts[0], parts[1], parts[2], parts[3])
                        except ValueError:
                            box_spec = None
                    elif isinstance(crop_ref, str) and crop_ref.startswith("focus:"):
                        try:
                            raw_focus = crop_ref[6:]
                            path_part = None
                            if ":path=" in raw_focus:
                                raw_focus, path_part = raw_focus.split(":path=", 1)
                            fparts = [float(p) for p in raw_focus.split(":")]
                            if len(fparts) == 2:
                                focus_spec = (
                                    max(0.0, min(1.0, fparts[0])),
                                    max(0.0, min(1.0, fparts[1])),
                                )
                            if path_part:
                                parsed_pts: List[Tuple[float, float, float]] = []
                                for chunk in path_part.split("|"):
                                    vals = [float(v) for v in chunk.split(",")]
                                    if len(vals) == 3:
                                        parsed_pts.append((max(0.0, vals[0]), max(0.0, min(1.0, vals[1])), max(0.0, min(1.0, vals[2]))))
                                if len(parsed_pts) >= 2:
                                    focus_path = sorted(parsed_pts, key=lambda p: p[0])
                        except ValueError:
                            focus_spec = None
                            focus_path = None

                    target_box_w = box_spec[0] if box_spec else canvas_w
                    target_box_h = box_spec[1] if box_spec else canvas_h
                    src_ratio = src_w / max(1, src_h)
                    tgt_ratio = target_box_w / max(1, target_box_h)
                    if layout_mode_ref is not None or abs(src_ratio - tgt_ratio) < 0.01:
                        crop_str = ""
                    elif src_ratio > tgt_ratio:
                        if focus_path:
                            fx_expr = f"{focus_path[-1][1]:.4f}"
                            for pi in range(len(focus_path) - 2, -1, -1):
                                t0_p, x0_p, _ = focus_path[pi]
                                t1_p, x1_p, _ = focus_path[pi + 1]
                                dt_p = max(0.01, t1_p - t0_p)
                                seg_e = f"({x0_p:.4f}+({x1_p - x0_p:.4f})*(t-{t0_p:.2f})/{dt_p:.2f})"
                                fx_expr = f"if(lt(t\\,{t1_p:.2f})\\,{seg_e}\\,{fx_expr})"
                            x_expr = f"max(0\\,min(iw-ow\\,iw*({fx_expr})-ow/2))"
                        else:
                            x_expr = (
                                f"max(0\\,min(iw-ow\\,iw*{focus_spec[0]:.4f}-ow/2))"
                                if focus_spec
                                else "(iw-ow)/2"
                            )
                        crop_str = f"crop=min(iw\\,max(2\\,trunc(ih*{tgt_ratio:.6f}/2)*2)):ih:{x_expr}:0,"
                    else:
                        if focus_path:
                            fy_expr = f"{focus_path[-1][2]:.4f}"
                            for pi in range(len(focus_path) - 2, -1, -1):
                                t0_p, _, y0_p = focus_path[pi]
                                t1_p, _, y1_p = focus_path[pi + 1]
                                dt_p = max(0.01, t1_p - t0_p)
                                seg_e = f"({y0_p:.4f}+({y1_p - y0_p:.4f})*(t-{t0_p:.2f})/{dt_p:.2f})"
                                fy_expr = f"if(lt(t\\,{t1_p:.2f})\\,{seg_e}\\,{fy_expr})"
                            y_expr = f"max(0\\,min(ih-oh\\,ih*({fy_expr})-oh/2))"
                        else:
                            y_expr = (
                                f"max(0\\,min(ih-oh\\,ih*{focus_spec[1]:.4f}-oh/2))"
                                if focus_spec
                                else "(ih-oh)/2"
                            )
                        crop_str = f"crop=iw:min(ih\\,max(2\\,trunc(iw/{tgt_ratio:.6f}/2)*2)):0:{y_expr},"

                    # Speed retiming & source duration
                    c_dur = clip_elem.duration
                    src_dur = (clip_elem.source_out - clip_elem.source_in) if (clip_elem.source_out > clip_elem.source_in) else (c_dur * clip_elem.speed)
                    src_dur = max(0.05, src_dur)

                    mp = getattr(clip_elem, "motion_props", None)
                    vp_el = getattr(clip_elem, "video_props", None)
                    eff_el = getattr(vp_el, "effects", None) if vp_el else None
                    has_slow_ramp = bool(
                        mp and mp.speed_segments and any(float(sp.speed) < 0.80 for sp in mp.speed_segments)
                    )
                    use_smooth_slowmo = bool(
                        eff_el
                        and getattr(eff_el, "smooth_slowmo", False)
                        and (clip_elem.speed < 0.85 or has_slow_ramp)
                        and src_dur <= 1.5
                        and not prefer_fast_blend_interp
                    )
                    use_blend_slowmo = bool(
                        eff_el
                        and getattr(eff_el, "smooth_slowmo", False)
                        and (
                            (has_slow_ramp and 1.5 < src_dur <= 3.2)
                            or (prefer_fast_blend_interp and (clip_elem.speed < 0.85 or has_slow_ramp) and src_dur <= 3.2)
                        )
                    )
                    if eff_el and getattr(eff_el, "smooth_slowmo", False) and not use_smooth_slowmo and not use_blend_slowmo and src_dur > 3.2:
                        logger.warning(
                            "Skipping CPU minterpolate on clip %s (src_dur=%.2fs > 3.2s cap); using frame-hold slow-mo.",
                            clip_elem.id,
                            src_dur,
                        )
                    interp_fps = min(60, int(round(fps * 2)))
                    if use_smooth_slowmo:
                        fps_stage = f"minterpolate=fps={interp_fps}:mi_mode=mci:mc_mode=aobmc:vsbmc=1"
                    elif use_blend_slowmo:
                        fps_stage = f"minterpolate=fps={interp_fps}:mi_mode=blend"
                    else:
                        fps_stage = f"fps={fps}"
                    if mp and mp.speed_segments:
                        pre_interp = f"{fps_stage}," if (use_smooth_slowmo or use_blend_slowmo) else ""
                        speed_pts_filter = f"setpts=PTS-STARTPTS,{pre_interp}setpts='({_build_piecewise_speed_expr(mp.speed_segments)})/TB',fps={fps},trim=duration={c_dur:.3f},setpts=PTS-STARTPTS"
                    elif abs(clip_elem.speed - 1.0) > 0.005:
                        if use_smooth_slowmo:
                            single_fps = f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=obmc:vsbmc=1"
                        elif use_blend_slowmo:
                            single_fps = f"minterpolate=fps={fps}:mi_mode=blend"
                        else:
                            single_fps = f"fps={fps}"
                        speed_pts_filter = f"setpts=(PTS-STARTPTS)/{clip_elem.speed:.4f},{single_fps}"
                    else:
                        speed_pts_filter = f"setpts=PTS-STARTPTS,fps={fps}"

                    # ZE-28.7: HDR -> BT.709 tone mapping & uniform 10-bit/8-bit chain precision
                    clip_color_meta = extract_video_color_meta(meta)
                    internal_pix_fmt = chain_pix_fmt
                    hdr_str = (
                        f",{build_hdr_to_bt709_filter(clip_color_meta, output_pix_fmt=internal_pix_fmt)}"
                        if clip_color_meta["is_hdr"]
                        else ""
                    )

                    # Optional static scale from transform_props if no keyframes
                    scale_mult = 1.0
                    if tp and abs(tp.scale - 1.0) > 0.01 and not (mp and mp.keyframes) and not box_spec:
                        scale_mult = tp.scale

                    eff_out_w = box_spec[0] if box_spec else canvas_w
                    eff_out_h = box_spec[1] if box_spec else canvas_h
                    fx_filters = self._compile_clip_fx_filters(clip_elem, out_w=eff_out_w, out_h=eff_out_h)
                    fx_str = ("," + ",".join(fx_filters)) if fx_filters else ""

                    glow_amt = float(getattr(eff_el, "glow_intensity", 0.0) or 0.0) if eff_el else 0.0
                    prep_idx = clip_prep_counter
                    prep_tag = f"[vprep_{prep_idx}]"
                    clip_prep_counter += 1
                    if box_spec:
                        bw, bh, _bx, _by = box_spec
                        scale_pad_chain = (
                            f"scale={bw}:{bh}:force_original_aspect_ratio=increase,"
                            f"crop={bw}:{bh},setsar=1,fps={fps},settb=AVTB,format={internal_pix_fmt}"
                        )
                    else:
                        tw = int(canvas_w * scale_mult)
                        th = int(canvas_h * scale_mult)
                        scale_pad_chain = (
                            f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
                            f"pad={canvas_w}:{canvas_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},settb=AVTB,format={internal_pix_fmt}"
                        )
                    if layout_mode_ref in ("blur_stack", "white_banner", "meme_card"):
                        # ZE-15.3: Multi-zone branded canvas templates (pure FFmpeg, CPU-safe)
                        pre_lay_tag = f"[vprelay_{prep_idx}]"
                        filter_chains.append(
                            f"[{in_idx}:v]trim=start={clip_elem.source_in:.3f}:duration={src_dur:.3f},"
                            f"{speed_pts_filter}{hdr_str},{transpose_str}setsar=1,format={internal_pix_fmt}{pre_lay_tag}"
                        )
                        l_bg = f"[lbg_{prep_idx}]"
                        l_fg = f"[lfg_{prep_idx}]"
                        l_bg_p = f"[lbgp_{prep_idx}]"
                        l_fg_p = f"[lfgp_{prep_idx}]"
                        if layout_mode_ref == "blur_stack":
                            post_node = f"[vpostlay_{prep_idx}]" if (fx_str or glow_amt > 0.01) else prep_tag
                            filter_chains.append(
                                f"{pre_lay_tag}split=2{l_bg}{l_fg};"
                                f"{l_bg}scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=increase,"
                                f"crop={canvas_w}:{canvas_h},boxblur=luma_radius=18:luma_power=2,eq=brightness=-0.12{l_bg_p};"
                                f"{l_fg}scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=decrease{l_fg_p};"
                                f"{l_bg_p}{l_fg_p}overlay=(W-w)/2:(H-h)/2,setsar=1,fps={fps},settb=AVTB,format={internal_pix_fmt}{post_node}"
                            )
                        elif layout_mode_ref == "white_banner":
                            banner_h = max(40, (int(canvas_h * 0.18) // 2) * 2)
                            fg_h = max(64, ((canvas_h - banner_h) // 2) * 2)
                            post_node = f"[vpostlay_{prep_idx}]" if (fx_str or glow_amt > 0.01) else prep_tag
                            filter_chains.append(
                                f"{pre_lay_tag}scale={canvas_w}:{fg_h}:force_original_aspect_ratio=decrease,"
                                f"pad={canvas_w}:{canvas_h}:(ow-iw)/2:{banner_h}+(oh-{banner_h}-ih)/2:color=black,"
                                f"drawbox=x=0:y=0:w={canvas_w}:h={banner_h}:color=white:t=fill,"
                                f"setsar=1,fps={fps},settb=AVTB,format={internal_pix_fmt}{post_node}"
                            )
                        else:  # meme_card
                            card_w = max(64, (int(canvas_w * 0.92) // 2) * 2)
                            card_h = max(80, (int(canvas_h * 0.56) // 2) * 2)
                            card_x = (canvas_w - card_w) // 2
                            card_y = (canvas_h - card_h) // 2
                            header_pad = max(32, int(card_h * 0.22))
                            clip_h = max(48, card_h - header_pad)
                            post_node = f"[vpostlay_{prep_idx}]" if (fx_str or glow_amt > 0.01) else prep_tag
                            filter_chains.append(
                                f"{pre_lay_tag}split=2{l_bg}{l_fg};"
                                f"{l_bg}scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=increase,"
                                f"crop={canvas_w}:{canvas_h},boxblur=luma_radius=16:luma_power=2,eq=brightness=-0.18,"
                                f"drawbox=x={card_x}:y={card_y}:w={card_w}:h={card_h}:color=0x0f1117@0.96:t=fill{l_bg_p};"
                                f"{l_fg}scale={card_w}:{clip_h}:force_original_aspect_ratio=decrease{l_fg_p};"
                                f"{l_bg_p}{l_fg_p}overlay={card_x}+({card_w}-w)/2:{card_y}+{header_pad}+({clip_h}-h)/2,"
                                f"setsar=1,fps={fps},settb=AVTB,format={internal_pix_fmt}{post_node}"
                            )
                        if fx_str or glow_amt > 0.01:
                            if glow_amt > 0.01:
                                pre_glow_tag = f"[vpreg_{prep_idx}]"
                                g_base = f"[gbase_{prep_idx}]"
                                g_blur = f"[gblur_{prep_idx}]"
                                g_blur_o = f"[gbluro_{prep_idx}]"
                                g_base_g = f"[gbaseg_{prep_idx}]"
                                sigma = max(4.0, min(28.0, 6.0 + glow_amt * 20.0))
                                opacity = max(0.10, min(0.75, 0.15 + glow_amt * 0.55))
                                fx_only = ",".join(fx_filters) if fx_filters else "null"
                                filter_chains.append(f"{post_node}{fx_only}{pre_glow_tag}")
                                filter_chains.append(
                                    f"{pre_glow_tag}split=2{g_base}{g_blur};"
                                    f"{g_blur}eq=contrast=1.35:brightness=-0.10,gblur=sigma={sigma:.1f},format=gbrp{g_blur_o};"
                                    f"{g_base}format=gbrp{g_base_g};"
                                    f"{g_base_g}{g_blur_o}blend=all_mode=screen:all_opacity={opacity:.2f},format={internal_pix_fmt}{prep_tag}"
                                )
                            else:
                                filter_chains.append(f"{post_node}{','.join(fx_filters)}{prep_tag}")
                    elif glow_amt > 0.01:
                        # ZE-15.1 / ZE-30.2: Crop/scale BEFORE minterpolate + 2x downsampled bloom glow for ~4-10x faster CPU renders
                        pre_glow_tag = f"[vpreg_{prep_idx}]"
                        g_base = f"[gbase_{prep_idx}]"
                        g_blur = f"[gblur_{prep_idx}]"
                        g_blur_o = f"[gbluro_{prep_idx}]"
                        g_base_g = f"[gbaseg_{prep_idx}]"
                        sigma = max(4.0, min(28.0, 6.0 + glow_amt * 20.0))
                        opacity = max(0.10, min(0.75, 0.15 + glow_amt * 0.55))
                        filter_chains.append(
                            f"[{in_idx}:v]trim=start={clip_elem.source_in:.3f}:duration={src_dur:.3f},"
                            f"setpts=PTS-STARTPTS{hdr_str},{transpose_str}{crop_str}"
                            f"{scale_pad_chain},{speed_pts_filter},format={internal_pix_fmt}{fx_str}{pre_glow_tag}"
                        )
                        half_sig = max(2.0, sigma * 0.5)
                        filter_chains.append(
                            f"{pre_glow_tag}split=2{g_base}{g_blur};"
                            f"{g_blur}scale=trunc(iw/4)*2:trunc(ih/4)*2,eq=contrast=1.35:brightness=-0.10,gblur=sigma={half_sig:.1f},scale={eff_out_w}:{eff_out_h},format=gbrp{g_blur_o};"
                            f"{g_base}format=gbrp{g_base_g};"
                            f"{g_base_g}{g_blur_o}blend=all_mode=screen:all_opacity={opacity:.2f},format={internal_pix_fmt}{prep_tag}"
                        )
                    else:
                        # ZE-30.2: Crop/scale BEFORE minterpolate so CPU optical flow never runs on discarded pixels
                        filter_chains.append(
                            f"[{in_idx}:v]trim=start={clip_elem.source_in:.3f}:duration={src_dur:.3f},"
                            f"setpts=PTS-STARTPTS{hdr_str},{transpose_str}{crop_str}"
                            f"{scale_pad_chain},{speed_pts_filter},format={internal_pix_fmt}{fx_str}{prep_tag}"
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
                        min_span = min(cum_dur, nxt_cl.duration)
                        t_dur = max(0.02, min(float(tr_obj.duration_seconds), max(0.02, min_span - 0.01)))
                        offset = max(0.0, cum_dur - t_dur)
                        cum_dur = offset + nxt_cl.duration
                        step_tag = f"[v_chain_{chain_counter}_step_{step_idx}]"
                        nxt_tag = prepared_clip_tags[step_idx + 1]

                        filter_chains.append(
                            f"{current_stream}{nxt_tag}xfade=transition={t_type}:duration={t_dur:.3f}:offset={offset:.3f},fps={fps},settb=AVTB,format={chain_pix_fmt}{step_tag}"
                        )
                        current_stream = step_tag
                        chain_clips.append(nxt_cl)

                    shift_tag = f"[v_shifted_{chain_counter}]"
                    chain_end = round(chain_start + cum_dur, 4)
                    filter_chains.append(
                        f"{current_stream}setpts=PTS-STARTPTS+({chain_start:.3f}/TB){shift_tag}"
                    )
                    next_v = f"[v_mix_{chain_counter}]"
                    ch_tp = getattr(first_clip, "transform_props", None)
                    ch_ref = getattr(ch_tp, "crop_reference", None) if ch_tp else None
                    ch_x, ch_y = "(W-w)/2", "(H-h)/2"
                    if isinstance(ch_ref, str) and ch_ref.startswith("box:"):
                        try:
                            bparts = [int(p) for p in ch_ref[4:].split(":")]
                            if len(bparts) == 4:
                                ch_x, ch_y = str(bparts[2]), str(bparts[3])
                        except ValueError:
                            pass
                    filter_chains.append(
                        f"{current_v}{shift_tag}overlay=x={ch_x}:y={ch_y}:enable='between(t,{chain_start:.3f},{chain_end:.3f})':eof_action=pass{next_v}"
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

        # Layer optional transparent PNG sticker/icon overlays (ZE-15.5)
        for ov_idx, ov_cl in enumerate(image_clips):
            if not ov_cl.source_media_id or ov_cl.source_media_id not in input_index_map:
                continue
            ov_in = input_index_map[ov_cl.source_media_id]
            ov_tp = getattr(ov_cl, "transform_props", None)
            ov_ref = getattr(ov_tp, "crop_reference", None) if ov_tp else None
            ov_w, ov_h, ov_x, ov_y = max(72, int(min(canvas_w, canvas_h) * 0.16)), max(72, int(min(canvas_w, canvas_h) * 0.16)), canvas_w - 140, 48
            if isinstance(ov_ref, str) and ov_ref.startswith("box:"):
                try:
                    parts = [int(p) for p in ov_ref[4:].split(":")]
                    if len(parts) == 4 and parts[0] >= 16 and parts[1] >= 16:
                        ov_w, ov_h, ov_x, ov_y = parts[0], parts[1], parts[2], parts[3]
                except ValueError:
                    pass
            ov_scaled = f"[stk_{ov_idx}]"
            ov_next = f"[v_stk_{ov_idx}]"
            ov_start = max(0.0, float(ov_cl.timeline_start))
            ov_end = max(ov_start + 0.05, float(ov_cl.timeline_end))
            filter_chains.append(
                f"[{ov_in}:v]format=rgba,scale={ov_w}:{ov_h}:force_original_aspect_ratio=decrease{ov_scaled}"
            )
            filter_chains.append(
                f"{current_v}{ov_scaled}overlay=x={ov_x}:y={ov_y}:enable='between(t,{ov_start:.3f},{ov_end:.3f})':format=auto:eof_action=pass{ov_next}"
            )
            current_v = ov_next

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
        bgm_track_ids = {
            tr.id
            for tr in timeline.tracks
            if str(getattr(tr.track_subtype, "value", tr.track_subtype) or "").lower() == "bgm"
        }
        voiceover_track_ids = {
            tr.id
            for tr in timeline.tracks
            if str(getattr(tr.track_subtype, "value", tr.track_subtype) or "").lower() == "voiceover"
        }
        sfx_track_ids = {
            tr.id
            for tr in timeline.tracks
            if str(getattr(tr.track_subtype, "value", tr.track_subtype) or "").lower() == "sfx"
        }
        source_audio_track_ids = {
            tr.id
            for tr in timeline.tracks
            if str(getattr(tr.track_subtype, "value", tr.track_subtype) or "").lower() == "source_audio"
        }
        emit_parallel_base_stem = False
        if has_audio:
            duck_tags: List[str] = []
            source_tags: List[str] = []
            other_tags: List[str] = []
            non_bgm_tag_set: set[str] = set()
            bgm_tag_set: set[str] = set()
            vo_tag_set: set[str] = set()
            sfx_tag_set: set[str] = set()
            src_audio_tag_set: set[str] = set()

            # Check if any video chains have transitions that should acrossfade their audio
            transition_clip_ids = {
                cl.id for chain_info in video_chains_rendered if chain_info.get("has_transitions") for cl in chain_info["clips"]
            }
            transition_linked_ids = {
                cl.linked_clip_id
                for chain_info in video_chains_rendered
                if chain_info.get("has_transitions")
                for cl in chain_info["clips"]
                if getattr(cl, "linked_clip_id", None)
            }
            transition_source_windows = {
                (cl.source_media_id, round(float(cl.source_in), 1))
                for chain_info in video_chains_rendered
                if chain_info.get("has_transitions")
                for cl in chain_info["clips"]
                if cl.source_media_id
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
                            cl_mp = getattr(cl, "motion_props", None)
                            if cl_mp and cl_mp.speed_segments:
                                filter_chains.extend(
                                    _compile_piecewise_audio_speed(
                                        in_label=f"[{in_idx}:a:{a_stream_idx}]",
                                        out_label=a_prep_tag,
                                        source_in=cl.source_in,
                                        src_dur=src_dur,
                                        segs=cl_mp.speed_segments,
                                        max_out_dur=c_dur,
                                        tag_prefix=f"achpw_{audio_chain_counter}_{len(valid_chain_audios)}",
                                        post_filters=f",volume={clip_vol:.3f}",
                                        smooth_crossfade=True,
                                        soften_slowmo_lowpass=True,
                                    )
                                )
                            else:
                                eff_speed = src_dur / max(0.01, c_dur)
                                atempo_f = _build_atempo_filter(eff_speed)
                                atempo_str = ("," + atempo_f) if atempo_f else ""
                                filter_chains.append(
                                    f"[{in_idx}:a:{a_stream_idx}]atrim=start={cl.source_in:.3f}:duration={src_dur:.3f},"
                                    f"asetpts=PTS-STARTPTS{atempo_str},atrim=duration={c_dur:.3f},asetpts=PTS-STARTPTS,"
                                    f"volume={clip_vol:.3f},aresample=48000,aformat=channel_layouts=stereo{a_prep_tag}"
                                )
                        valid_chain_audios.append((cl, a_prep_tag))

                if len(valid_chain_audios) >= 2:
                    current_a = valid_chain_audios[0][1]
                    cum_a_dur = float(valid_chain_audios[0][0].duration)
                    for a_idx in range(len(valid_chain_audios) - 1):
                        tr_obj = transitions[min(a_idx, len(transitions) - 1)]
                        nxt_a_cl = valid_chain_audios[a_idx + 1][0]
                        min_a_span = min(cum_a_dur, float(nxt_a_cl.duration))
                        t_dur = max(0.02, min(float(tr_obj.duration_seconds), max(0.02, min_a_span - 0.01)))
                        cum_a_dur = max(0.0, cum_a_dur - t_dur) + float(nxt_a_cl.duration)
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
                    non_bgm_tag_set.add(final_a_tag)
                    audio_chain_counter += 1
                elif len(valid_chain_audios) == 1:
                    cl, a_tag = valid_chain_audios[0]
                    delay_ms = int(cl.timeline_start * 1000)
                    delayed_tag = f"[achain_single_{audio_chain_counter}]"
                    filter_chains.append(f"{a_tag}adelay={delay_ms}|{delay_ms}{delayed_tag}")
                    other_tags.append(delayed_tag)
                    non_bgm_tag_set.add(delayed_tag)
                    audio_chain_counter += 1

            # 2. Process non-transitioned audio clips (BGM, sound effects, independent audio tracks, untransitioned video)
            for idx, cl in enumerate(audio_clips):
                if cl.id in transition_clip_ids or cl.id in transition_linked_ids:
                    continue  # Already handled in acrossfade chain above
                tr_chk = track_map.get(cl.track_id)
                tr_sub = getattr(tr_chk, "track_subtype", None) if tr_chk else None
                tr_sub_val = getattr(tr_sub, "value", tr_sub)
                if (
                    tr_sub_val == "source_audio"
                    and cl.source_media_id
                    and (cl.source_media_id, round(float(cl.source_in), 1)) in transition_source_windows
                ):
                    continue  # Source audio already included via video transition acrossfade chain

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
                has_explicit_src_win = cl.source_out > cl.source_in + 0.05
                src_dur = (cl.source_out - cl.source_in) if has_explicit_src_win else (c_dur * cl.speed)
                src_dur = max(0.05, src_dur)

                # ZE-28.4: Loop short BGM hooks seamlessly via aloop instead of stretching speed down or truncating to silence
                should_loop_bgm = (
                    cl.track_id in bgm_track_ids
                    and has_explicit_src_win
                    and (src_dur + 0.05 < c_dur)
                    and abs(float(cl.speed or 1.0) - 1.0) < 0.01
                )

                if should_loop_bgm:
                    eff_speed = 1.0
                    atempo_str = ""
                else:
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
                cl_mp = getattr(cl, "motion_props", None)
                if should_loop_bgm:
                    loop_count = max(1, int(math.ceil(c_dur / src_dur)) - 1)
                    loop_size_samples = max(1, int(math.ceil(src_dur * 48000.0)))
                    filter_chains.append(
                        f"[{in_idx}:a:{a_stream_idx}]atrim=start={cl.source_in:.3f}:duration={src_dur:.3f},"
                        f"asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                        f"aloop=loop={loop_count}:size={loop_size_samples},atrim=duration={c_dur:.3f},asetpts=PTS-STARTPTS"
                        f"{fade_str},volume={clip_vol:.3f}{pan_str},"
                        f"adelay={delay_ms}|{delay_ms}{a_tag}"
                    )
                elif cl_mp and cl_mp.speed_segments:
                    filter_chains.extend(
                        _compile_piecewise_audio_speed(
                            in_label=f"[{in_idx}:a:{a_stream_idx}]",
                            out_label=a_tag,
                            source_in=cl.source_in,
                            src_dur=src_dur,
                            segs=cl_mp.speed_segments,
                            max_out_dur=c_dur,
                            tag_prefix=f"aclpw_{idx}",
                            post_filters=f"{fade_str},volume={clip_vol:.3f}{pan_str},adelay={delay_ms}|{delay_ms}",
                            smooth_crossfade=True,
                            soften_slowmo_lowpass=True,
                        )
                    )
                else:
                    filter_chains.append(
                        f"[{in_idx}:a:{a_stream_idx}]atrim=start={cl.source_in:.3f}:duration={src_dur:.3f},asetpts=PTS-STARTPTS{atempo_str},"
                        f"atrim=duration={c_dur:.3f},asetpts=PTS-STARTPTS"
                        f"{fade_str},volume={clip_vol:.3f},aresample=48000,aformat=channel_layouts=stereo{pan_str},"
                        f"adelay={delay_ms}|{delay_ms}{a_tag}"
                    )

                if cl.track_id in bgm_track_ids:
                    bgm_tag_set.add(a_tag)
                else:
                    non_bgm_tag_set.add(a_tag)
                if cl.track_id in voiceover_track_ids:
                    vo_tag_set.add(a_tag)
                elif cl.track_id in sfx_track_ids:
                    sfx_tag_set.add(a_tag)
                elif cl.track_id in source_audio_track_ids:
                    src_audio_tag_set.add(a_tag)

                if ducking_track and cl.track_id == ducking_track.id:
                    duck_tags.append(a_tag)
                elif ducking_source_tr_id and cl.track_id == ducking_source_tr_id:
                    source_tags.append(a_tag)
                else:
                    other_tags.append(a_tag)

            all_active_tags = duck_tags + source_tags + other_tags
            # ZE-16.5: When BGM clips are active and base_stem_output_path is requested,
            # tap an isolated audio-only [a_base_no_music] stem in the same single FFmpeg pass!
            if base_stem_output_path is not None and bgm_tag_set and all_active_tags:
                emit_parallel_base_stem = True
                stem_tags: List[str] = []

                def _split_non_bgm(tag_list: List[str]) -> List[str]:
                    out_list: List[str] = []
                    for tg in tag_list:
                        if tg in non_bgm_tag_set:
                            m_tg = f"{tg[:-1]}_m]"
                            s_tg = f"{tg[:-1]}_s]"
                            filter_chains.append(f"{tg}asplit=2{m_tg}{s_tg}")
                            out_list.append(m_tg)
                            stem_tags.append(s_tg)
                            if tg in vo_tag_set:
                                vo_tag_set.add(m_tg)
                            if tg in sfx_tag_set:
                                sfx_tag_set.add(m_tg)
                            if tg in src_audio_tag_set:
                                src_audio_tag_set.add(m_tg)
                        else:
                            out_list.append(tg)
                    return out_list

                duck_tags = _split_non_bgm(duck_tags)
                source_tags = _split_non_bgm(source_tags)
                other_tags = _split_non_bgm(other_tags)
                all_active_tags = duck_tags + source_tags + other_tags

                if len(stem_tags) == 1:
                    filter_chains.append(f"{stem_tags[0]}loudnorm=I=-14:TP=-1.5:LRA=11[a_base_no_music]")
                elif len(stem_tags) > 1:
                    filter_chains.append(
                        f"{''.join(stem_tags)}amix=inputs={len(stem_tags)}:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a_base_no_music]"
                    )
                else:
                    null_stem_idx = len(input_index_map) + 1
                    cmd.extend(["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate=48000:d={total_duration:.3f}"])
                    filter_chains.append(
                        f"[{null_stem_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a_base_no_music]"
                    )
            # ZE-28.6: Multi-bus sidechain ducking — voiceover + dialogue key ducks BGM & SFX
            # (and voiceover ducks source_audio when music_mode='none' or no BGM is present).
            def _mix_or_single(tags: List[str], out_lbl: str) -> str:
                if len(tags) == 1:
                    return tags[0]
                filter_chains.append(f"{''.join(tags)}amix=inputs={len(tags)}:normalize=0{out_lbl}")
                return out_lbl

            if not all_active_tags:
                has_audio = False
            elif duck_tags and source_tags:
                # Combined key bus: explicit ducking source + any voiceover tags not already inside source_tags
                key_tags = list(source_tags)
                for tg in all_active_tags:
                    if tg in vo_tag_set and tg not in key_tags and tg not in duck_tags:
                        key_tags.append(tg)
                # Combined bed bus: explicit ducking track (e.g. BGM) + SFX when voiceover is active
                bed_tags = list(duck_tags)
                has_vo_key = any(tg in vo_tag_set for tg in key_tags)
                if has_vo_key:
                    for tg in list(other_tags):
                        if tg in sfx_tag_set and tg not in bed_tags:
                            bed_tags.append(tg)
                remaining_tags = [tg for tg in all_active_tags if tg not in bed_tags and tg not in key_tags]

                duck_in = _mix_or_single(bed_tags, "[a_duck_raw]")
                key_in = _mix_or_single(key_tags, "[a_src_raw]")
                filter_chains.append(f"{key_in}asplit=2[a_src_main][a_src_sidechain]")
                filter_chains.append(
                    f"{duck_in}[a_src_sidechain]sidechaincompress=threshold=0.06:ratio=4.5:attack=40:release=280[a_duck_proc]"
                )
                final_inputs = ["[a_duck_proc]", "[a_src_main]"] + remaining_tags
                filter_chains.append(
                    f"{''.join(final_inputs)}amix=inputs={len(final_inputs)}:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a_final]"
                )
            elif any(tg in vo_tag_set for tg in all_active_tags) and any(
                (tg in src_audio_tag_set or tg in sfx_tag_set or tg in bgm_tag_set) for tg in all_active_tags
            ):
                # No explicit ducking track configured (e.g. music_mode='none' + voiceover):
                # voiceover bus cleanly ducks source_audio, SFX, and any BGM!
                vo_key = [tg for tg in all_active_tags if tg in vo_tag_set]
                bed_tags = [
                    tg for tg in all_active_tags
                    if tg not in vo_key and (tg in src_audio_tag_set or tg in sfx_tag_set or tg in bgm_tag_set)
                ]
                remaining_tags = [tg for tg in all_active_tags if tg not in vo_key and tg not in bed_tags]
                key_in = _mix_or_single(vo_key, "[a_vo_key_raw]")
                bed_in = _mix_or_single(bed_tags, "[a_vo_bed_raw]")
                filter_chains.append(f"{key_in}asplit=2[a_vo_main][a_vo_sidechain]")
                filter_chains.append(
                    f"{bed_in}[a_vo_sidechain]sidechaincompress=threshold=0.06:ratio=4.0:attack=40:release=280[a_vo_bed_ducked]"
                )
                final_inputs = ["[a_vo_main]", "[a_vo_bed_ducked]"] + remaining_tags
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

        if len(filtergraph) > 6000:
            fc_script_path = Path(output_path).parent / f".fc_{uuid.uuid4().hex[:10]}.txt"
            fc_script_path.write_text(filtergraph, encoding="utf-8")
            fc_flag = detect_filter_complex_script_flag(self.settings.ffmpeg_path or "ffmpeg")
            cmd.extend([
                fc_flag, str(fc_script_path),
                "-map", "[v_final]",
                "-map", "[a_final]",
            ])
        else:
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

        cmd.extend(build_color_metadata_args())
        cmd.extend([
            "-fps_mode", "cfr",
            "-r", str(fps),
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

        if emit_parallel_base_stem and base_stem_output_path is not None:
            cmd.extend([
                "-map", "[a_base_no_music]",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", "48000",
                "-ac", "2",
                "-t", f"{total_duration:.3f}",
                "-threads", str(self.settings.ffmpeg_threads),
                str(base_stem_output_path.resolve()),
            ])

        return cmd, total_duration
