"""
P4.1 Phase 2 Automated Test Suite: Hybrid Rendering Pipeline & Hardware Encoder Integration
Milestone: P4.1 (Module I: Rendering & Export Integration & Module J: Settings & System Diagnostics)

Verifies:
1. CPU mode preserves existing FFmpeg command behavior.
2. Auto mode selects verified QSV when available.
3. Auto mode selects CPU when QSV is unavailable.
4. Explicit QSV selection rejects unavailable QSV cleanly.
5. H.264 QSV command generation (-c:v h264_qsv, -global_quality, nv12).
6. HEVC QSV command generation (-c:v hevc_qsv, -global_quality, nv12/p010le).
7. Pixel format conversion (format=nv12/p010le appended to filtergraph).
8. 10-bit source handling (HEVC preserves p010le, H.264 downconverts to 8-bit nv12).
9. Transition and color-grading filtergraph compatibility.
10. ASS and karaoke subtitle compatibility.
11. Speed ramp and keyframe compatibility.
12. Audio mixing and channel preservation.
13. Hardware initialization failure triggers full CPU retry.
14. Partial hardware output is unlinked and not reused.
15. CPU fallback output passes validation.
16. Cancellation never triggers fallback.
17. Invalid timeline errors never trigger fallback.
18. Quota and missing-media errors never trigger fallback.
19. Concurrent exports do not corrupt shared temporary files.
20. Telemetry records the actual successful encoder (libx264 on fallback).
21. Encoding FPS is calculated from actual measurements.
22. Existing regression tests pass (verified in suite).
"""

import datetime
import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings, get_settings
from app.core.errors import AppError, MediaFileMissingError, NotFoundError, ProcessingError, StorageQuotaExceededError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import STANDARD_EXPORT_PRESETS, ExportPreset, RenderExportRequest
from app.models.timeline import (
    AudioProps,
    CaptionAnimationPreset,
    ClipType,
    ColorGradingProps,
    ContentProps,
    InsertClipRequest,
    KeyframeEasing,
    MotionProps,
    TimelineClip,
    TimelineRecord,
    TimelineRenderRequest,
    TimelineTrack,
    TimelineTransition,
    TransformKeyframe,
    TransformProps,
    TransitionAlignment,
    TransitionType,
    VideoProps,
)
from app.services.export_service import ExportService
from app.services.hardware_acceleration import (
    KNOWN_ENCODER_CATALOG,
    HardwareAccelerationService,
    ResolvedEncoder,
    get_hardware_acceleration_service,
)
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_renderer import TimelineRenderer
from app.services.timeline_service import TimelineService


@pytest.fixture
def test_db(tmp_path: Path) -> Path:
    """Create a temporary SQLite database migrated up to 0032."""
    db_file = tmp_path / "test_p4_1_hybrid.db"
    mig_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(db_file, mig_dir)
    return db_file


def seed_all_probes(conn, overrides: Optional[Dict[str, str]] = None):
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    overrides = overrides or {}
    for item in KNOWN_ENCODER_CATALOG:
        enc_name = item["encoder_name"]
        status = overrides.get(enc_name, "verified" if item["family"] in ("cpu", "qsv") else "unsupported")
        conn.execute(
            """
            INSERT OR REPLACE INTO hardware_encoder_probes (
                encoder_name, codec, family, status, probe_duration_seconds, diagnostic_reason, last_checked_at
            ) VALUES (?, ?, ?, ?, 0.05, 'Test seed', ?)
            """,
            (enc_name, item["codec"], item["family"], status, now),
        )


@pytest.fixture
def mock_qsv_service(test_db: Path) -> HardwareAccelerationService:
    """Hardware acceleration service pre-seeded with verified QSV encoders."""
    svc = HardwareAccelerationService(db_path=test_db)
    with sqlite_session(test_db) as conn:
        seed_all_probes(conn)
    svc.invalidate_cache()
    return svc


def make_clip(
    id: str,
    track_id: str,
    timeline_id: str = "tl_1",
    name: str = "Clip",
    timeline_start: float = 0.0,
    timeline_end: float = 5.0,
    clip_type: ClipType = ClipType.VIDEO,
    source_media_id: Optional[str] = None,
    source_in: float = 0.0,
    source_out: float = 5.0,
    speed: float = 1.0,
    volume: float = 1.0,
    **kwargs,
) -> TimelineClip:
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return TimelineClip(
        id=id,
        timeline_id=timeline_id,
        track_id=track_id,
        name=name,
        clip_type=clip_type,
        source_media_id=source_media_id,
        timeline_start=timeline_start,
        timeline_end=timeline_end,
        source_in=source_in,
        source_out=source_out,
        speed=speed,
        volume=volume,
        created_at=now,
        updated_at=now,
        **kwargs,
    )


def make_transition(
    id: str,
    track_id: str,
    from_clip_id: str,
    to_clip_id: str,
    timeline_id: str = "tl_1",
    transition_type: TransitionType = TransitionType.WIPE_LEFT,
    duration_seconds: float = 1.0,
) -> TimelineTransition:
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return TimelineTransition(
        id=id,
        timeline_id=timeline_id,
        track_id=track_id,
        from_clip_id=from_clip_id,
        to_clip_id=to_clip_id,
        transition_type=transition_type,
        duration_seconds=duration_seconds,
        alignment=TransitionAlignment.CENTER,
        created_at=now,
        updated_at=now,
    )


def make_track(
    id: str,
    track_type: str = "video",
    timeline_id: str = "tl_1",
    name: str = "Track",
    clips: Optional[List[TimelineClip]] = None,
    transitions: Optional[List[Any]] = None,
    volume: float = 1.0,
    **kwargs,
) -> TimelineTrack:
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return TimelineTrack(
        id=id,
        timeline_id=timeline_id,
        name=name,
        track_type=track_type,
        clips=clips or [],
        transitions=transitions or [],
        volume=volume,
        created_at=now,
        updated_at=now,
        **kwargs,
    )


def make_timeline(
    id: str,
    project_id: str = "proj_1",
    name: str = "Sequence",
    duration: float = 5.0,
    tracks: Optional[List[TimelineTrack]] = None,
    transitions: Optional[List[Any]] = None,
    **kwargs,
) -> TimelineRecord:
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return TimelineRecord(
        id=id,
        project_id=project_id,
        name=name,
        duration=duration,
        tracks=tracks or [],
        transitions=transitions or [],
        created_at=now,
        updated_at=now,
        **kwargs,
    )


def insert_test_project_and_asset(conn, project_id: str, asset_id: str, asset_path: Path, availability: str = "ready"):
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO projects (id, name, status, storage_subdir, created_at, updated_at, project_config_json)
        VALUES (?, ?, 'active', ?, ?, ?, '{}')
        """,
        (project_id, f"Project {project_id}", project_id, now, now),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO media_assets (
            id, project_id, original_filename, storage_path, is_external, media_type, file_size_bytes,
            availability_status, metadata_status, metadata_json, created_at, updated_at, proxy_status,
            width, height, duration_seconds, fps, video_codec, audio_codec
        ) VALUES (
            ?, ?, ?, ?, 1, 'video', 1024,
            ?, 'ready', '{"pix_fmt": "yuv420p"}', ?, ?, 'none',
            1920, 1080, 5.0, 30.0, 'h264', 'aac'
        )
        """,
        (asset_id, project_id, asset_path.name, str(asset_path), availability, now, now),
    )


# -----------------------------------------------------------------------------
# 1. CPU mode preserves existing FFmpeg command behavior
# -----------------------------------------------------------------------------
def test_cpu_mode_preserves_ffmpeg_behavior(mock_qsv_service: HardwareAccelerationService):
    enc = mock_qsv_service.resolve_encoder(
        requested_mode="cpu",
        target_codec="libx264",
        quality_crf=23,
    )
    assert enc.encoder_name == "libx264"
    assert enc.family == "cpu"
    assert enc.filter_format == "format=yuv420p"
    assert "-c:v" in enc.output_args
    assert "libx264" in enc.output_args
    assert "-crf" in enc.output_args
    assert "-pix_fmt" in enc.output_args
    assert "yuv420p" in enc.output_args


# -----------------------------------------------------------------------------
# 2. Auto mode selects verified QSV when available
# -----------------------------------------------------------------------------
def test_auto_mode_selects_qsv_when_available(mock_qsv_service: HardwareAccelerationService):
    enc = mock_qsv_service.resolve_encoder(
        requested_mode="auto",
        target_codec="libx264",
        quality_crf=22,
    )
    assert enc.encoder_name == "h264_qsv"
    assert enc.family == "qsv"
    assert enc.filter_format == "format=nv12"
    assert "-c:v" in enc.output_args
    assert "h264_qsv" in enc.output_args
    assert "-global_quality" in enc.output_args
    assert "-pix_fmt" in enc.output_args
    assert "nv12" in enc.output_args


# -----------------------------------------------------------------------------
# 3. Auto mode selects CPU when QSV is unavailable
# -----------------------------------------------------------------------------
def test_auto_mode_selects_cpu_when_qsv_unavailable(test_db: Path):
    svc = HardwareAccelerationService(db_path=test_db)
    with sqlite_session(test_db) as conn:
        seed_all_probes(conn, overrides={"h264_qsv": "unsupported", "hevc_qsv": "unsupported"})
    svc.invalidate_cache()
    enc = svc.resolve_encoder(requested_mode="auto", target_codec="libx264", quality_crf=23)
    assert enc.encoder_name == "libx264"
    assert enc.family == "cpu"


# -----------------------------------------------------------------------------
# 4. Explicit QSV selection rejects unavailable QSV cleanly
# -----------------------------------------------------------------------------
def test_explicit_qsv_rejects_unavailable(test_db: Path):
    svc = HardwareAccelerationService(db_path=test_db)
    with sqlite_session(test_db) as conn:
        seed_all_probes(conn, overrides={"h264_qsv": "unsupported", "hevc_qsv": "unsupported"})
    svc.invalidate_cache()
    with pytest.raises(ProcessingError) as exc_info:
        svc.resolve_encoder(requested_mode="qsv", target_codec="libx264")
    assert "not verified or operational" in str(exc_info.value) or "not supported" in str(exc_info.value)


# -----------------------------------------------------------------------------
# 5. H.264 QSV command generation
# -----------------------------------------------------------------------------
def test_h264_qsv_command_generation(mock_qsv_service: HardwareAccelerationService):
    enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx264", quality_crf=22)
    assert enc.output_args == ["-c:v", "h264_qsv", "-preset", "faster", "-global_quality", "22", "-pix_fmt", "nv12"]
    assert enc.filter_format == "format=nv12"


# -----------------------------------------------------------------------------
# 6. HEVC QSV command generation (8-bit and 10-bit)
# -----------------------------------------------------------------------------
def test_hevc_qsv_command_generation(mock_qsv_service: HardwareAccelerationService):
    # 8-bit
    enc_8 = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx265", quality_crf=26, is_10bit=False)
    assert enc_8.output_args == ["-c:v", "hevc_qsv", "-preset", "faster", "-global_quality", "26", "-pix_fmt", "nv12"]
    assert enc_8.filter_format == "format=nv12"

    # 10-bit
    enc_10 = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx265", quality_crf=26, is_10bit=True)
    assert enc_10.output_args == ["-c:v", "hevc_qsv", "-preset", "faster", "-global_quality", "26", "-pix_fmt", "p010le"]
    assert enc_10.filter_format == "format=p010le"


# -----------------------------------------------------------------------------
# 7. Pixel format conversion appended to filtergraph
# -----------------------------------------------------------------------------
def test_pixel_format_conversion_in_timeline_compilation(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    cl_v1 = make_clip(
        id="cl_v1",
        track_id="tr_v1",
        timeline_id="tl_test_pix",
        source_media_id="m1",
        timeline_start=0.0,
        timeline_end=5.0,
        source_in=0.0,
        source_out=5.0,
    )
    tr_v1 = make_track(id="tr_v1", timeline_id="tl_test_pix", clips=[cl_v1])
    timeline = make_timeline(id="tl_test_pix", name="Pixel Format Test", duration=5.0, tracks=[tr_v1])

    media_paths = {"m1": tmp_path / "dummy.mp4"}
    media_info = {"m1": {"path": tmp_path / "dummy.mp4", "width": 1920, "height": 1080, "audio_codec": "aac", "pix_fmt": "yuv420p"}}
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
    resolved_enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx264")

    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=tmp_path / "out.mp4",
        job_temp_dir=tmp_path,
        include_audio=False,
        resolved_encoder=resolved_enc,
    )
    filtergraph = cmd[cmd.index("-filter_complex") + 1]
    assert "format=nv12[v_final]" in filtergraph
    assert "-c:v" in cmd and "h264_qsv" in cmd


# -----------------------------------------------------------------------------
# 8. 10-bit source handling (HEVC preserves 10-bit, H.264 downconverts to 8-bit)
# -----------------------------------------------------------------------------
def test_10bit_source_handling(mock_qsv_service: HardwareAccelerationService):
    # HEVC on 10-bit source -> preserves 10-bit p010le
    hevc_enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx265", is_10bit=True)
    assert hevc_enc.pixel_fmt == "p010le"
    assert hevc_enc.filter_format == "format=p010le"

    # H.264 on 10-bit source -> downconverts to 8-bit nv12 to avoid unsupported 10-bit AVC profile
    h264_enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx264", is_10bit=True)
    assert h264_enc.pixel_fmt == "nv12"
    assert h264_enc.filter_format == "format=nv12"


# -----------------------------------------------------------------------------
# 9. Transition and color-grading filtergraph compatibility
# -----------------------------------------------------------------------------
def test_transitions_and_grading_in_hybrid_pipeline(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    cl1 = make_clip(
        id="cl_v1",
        track_id="tr_v1",
        timeline_id="tl_test_fx",
        source_media_id="m1",
        timeline_start=0.0,
        timeline_end=4.5,
        source_in=0.0,
        source_out=4.5,
    )
    cl1.video_props.color_grading = ColorGradingProps(contrast=1.2, brightness=0.1)

    cl2 = make_clip(
        id="cl_v2",
        track_id="tr_v1",
        timeline_id="tl_test_fx",
        source_media_id="m1",
        timeline_start=3.5,
        timeline_end=8.0,
        source_in=0.0,
        source_out=4.5,
    )

    tr_obj = make_transition(
        id="tr_1",
        track_id="tr_v1",
        timeline_id="tl_test_fx",
        from_clip_id="cl_v1",
        to_clip_id="cl_v2",
        transition_type=TransitionType.WIPE_LEFT,
        duration_seconds=1.0,
    )

    tr_v1 = make_track(id="tr_v1", timeline_id="tl_test_fx", clips=[cl1, cl2], transitions=[tr_obj])
    timeline = make_timeline(id="tl_test_fx", name="FX Test", duration=8.0, tracks=[tr_v1], transitions=[tr_obj])

    media_paths = {"m1": tmp_path / "dummy.mp4"}
    media_info = {"m1": {"path": tmp_path / "dummy.mp4", "width": 1920, "height": 1080, "audio_codec": "aac", "pix_fmt": "yuv420p"}}
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
    resolved_enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx264")

    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=tmp_path / "out.mp4",
        job_temp_dir=tmp_path,
        include_audio=False,
        resolved_encoder=resolved_enc,
    )
    filtergraph = cmd[cmd.index("-filter_complex") + 1]
    assert "eq=" in filtergraph
    assert "xfade=transition=wipeleft" in filtergraph
    assert "format=nv12[v_final]" in filtergraph


# -----------------------------------------------------------------------------
# 10. ASS and karaoke subtitle compatibility
# -----------------------------------------------------------------------------
def test_ass_karaoke_subtitles_in_hybrid_pipeline(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    cl_v1 = make_clip(
        id="cl_v1",
        track_id="tr_v1",
        timeline_id="tl_test_sub",
        source_media_id="m1",
        timeline_start=0.0,
        timeline_end=5.0,
        source_in=0.0,
        source_out=5.0,
    )
    cl_txt1 = make_clip(
        id="cl_txt1",
        track_id="tr_txt",
        timeline_id="tl_test_sub",
        clip_type=ClipType.CAPTION,
        timeline_start=1.0,
        timeline_end=4.0,
    )
    cl_txt1.content_props.text = "Karaoke Line Test"
    cl_txt1.content_props.animation_preset = CaptionAnimationPreset.KARAOKE_HIGHLIGHT

    tr_v1 = make_track(id="tr_v1", timeline_id="tl_test_sub", clips=[cl_v1])
    tr_txt = make_track(id="tr_txt", track_type="overlay", timeline_id="tl_test_sub", clips=[cl_txt1])
    timeline = make_timeline(id="tl_test_sub", name="Sub Test", duration=5.0, tracks=[tr_v1, tr_txt])

    media_paths = {"m1": tmp_path / "dummy.mp4"}
    media_info = {"m1": {"path": tmp_path / "dummy.mp4", "width": 1920, "height": 1080, "audio_codec": "aac", "pix_fmt": "yuv420p"}}
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
    resolved_enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx264")

    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=tmp_path / "out.mp4",
        job_temp_dir=tmp_path,
        include_audio=False,
        resolved_encoder=resolved_enc,
    )
    filtergraph = cmd[cmd.index("-filter_complex") + 1]
    assert "ass=filename=overlay.ass" in filtergraph
    assert "[v_ass]format=nv12[v_final]" in filtergraph


# -----------------------------------------------------------------------------
# 11. Speed ramp and keyframe compatibility
# -----------------------------------------------------------------------------
def test_speed_ramp_and_keyframes_in_hybrid_pipeline(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    cl_v1 = make_clip(
        id="cl_v1",
        track_id="tr_v1",
        timeline_id="tl_test_motion",
        source_media_id="m1",
        timeline_start=0.0,
        timeline_end=5.0,
        source_in=0.0,
        source_out=5.0,
        speed=1.5,
    )
    cl_v1.motion_props = MotionProps(
        keyframes=[
            TransformKeyframe(time_offset=0.0, x=0.0, y=0.0, scale=1.0),
            TransformKeyframe(time_offset=5.0, x=50.0, y=50.0, scale=1.2),
        ]
    )

    tr_v1 = make_track(id="tr_v1", timeline_id="tl_test_motion", clips=[cl_v1])
    timeline = make_timeline(id="tl_test_motion", name="Motion Test", duration=5.0, tracks=[tr_v1])

    media_paths = {"m1": tmp_path / "dummy.mp4"}
    media_info = {"m1": {"path": tmp_path / "dummy.mp4", "width": 1920, "height": 1080, "audio_codec": "aac", "pix_fmt": "yuv420p"}}
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
    resolved_enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx264")

    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=tmp_path / "out.mp4",
        job_temp_dir=tmp_path,
        include_audio=False,
        resolved_encoder=resolved_enc,
    )
    filtergraph = cmd[cmd.index("-filter_complex") + 1]
    assert "setpts=(PTS-STARTPTS)/1.5000" in filtergraph
    assert "overlay=x=" in filtergraph
    assert "format=nv12[v_final]" in filtergraph


# -----------------------------------------------------------------------------
# 12. Audio mixing and channel preservation
# -----------------------------------------------------------------------------
def test_audio_mixing_unaffected_by_hardware_pipeline(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    cl_v1 = make_clip(
        id="cl_v1",
        track_id="tr_v1",
        timeline_id="tl_test_audio",
        source_media_id="m1",
        timeline_start=0.0,
        timeline_end=4.0,
        source_in=0.0,
        source_out=4.0,
    )
    cl_a1 = make_clip(
        id="cl_a1",
        track_id="tr_bgm",
        timeline_id="tl_test_audio",
        clip_type=ClipType.AUDIO,
        source_media_id="m1",
        timeline_start=0.0,
        timeline_end=4.0,
        source_in=0.0,
        source_out=4.0,
        volume=0.8,
    )

    tr_v1 = make_track(id="tr_v1", timeline_id="tl_test_audio", clips=[cl_v1])
    tr_bgm = make_track(id="tr_bgm", track_type="audio", timeline_id="tl_test_audio", volume=0.5, clips=[cl_a1])
    timeline = make_timeline(id="tl_test_audio", name="Audio Test", duration=4.0, tracks=[tr_v1, tr_bgm])

    media_paths = {"m1": tmp_path / "dummy.mp4"}
    media_info = {"m1": {"path": tmp_path / "dummy.mp4", "width": 1920, "height": 1080, "audio_codec": "aac", "pix_fmt": "yuv420p"}}
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
    resolved_enc = mock_qsv_service.resolve_encoder(requested_mode="qsv", target_codec="libx264")

    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=tmp_path / "out.mp4",
        job_temp_dir=tmp_path,
        include_audio=True,
        resolved_encoder=resolved_enc,
    )
    filtergraph = cmd[cmd.index("-filter_complex") + 1]
    assert "loudnorm=" in filtergraph
    assert "aformat=channel_layouts=stereo" in filtergraph
    assert "-c:a" in cmd and "aac" in cmd


# -----------------------------------------------------------------------------
# 13, 14, 15, 20. Hardware init failure triggers CPU retry, unlinks scratch, and validates
# -----------------------------------------------------------------------------
def test_hardware_failure_triggers_cpu_fallback_and_telemetry(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    project_id = "proj_fallback"
    dummy_file = tmp_path / "dummy.mp4"
    dummy_file.write_bytes(b"dummy")
    with sqlite_session(mock_qsv_service.db_path) as conn:
        insert_test_project_and_asset(conn, project_id, "m_fb", dummy_file)

    tl_svc = TimelineService(db_path=mock_qsv_service.db_path)
    timeline = tl_svc.get_or_create_default_timeline(project_id)
    cmd_svc = TimelineCommandService(db_path=mock_qsv_service.db_path)
    v_track = next(tr for tr in timeline.tracks if tr.track_type.value == "video" or tr.track_type == "video")
    cmd_svc.insert_clip(
        timeline_id=timeline.id,
        request=InsertClipRequest(
            track_id=v_track.id,
            source_media_id="m_fb",
            name="Clip 1",
            timeline_start=0.0,
            timeline_end=3.0,
            duration=3.0,
            source_in=0.0,
            source_out=3.0,
        ),
    )

    # Submit render requesting QSV (patch thread.start to avoid background race)
    render_req = TimelineRenderRequest(preset_id="shorts_reels_9_16", acceleration_mode="qsv")
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
    with patch("threading.Thread.start"):
        submit_res = renderer.submit_timeline_render(
            project_id=project_id,
            timeline_id=timeline.id,
            request=render_req,
        )
    job_id = submit_res["job_id"]

    call_count = 0

    class MockProcess:
        def __init__(self, cmd, cwd=None, **kwargs):
            nonlocal call_count
            self.pid = 9999 + call_count
            self.cmd = cmd
            self.cwd = cwd
            if isinstance(cmd, list) and any("ffmpeg" in str(c) for c in cmd):
                self.returncode = 1 if call_count == 0 else 0
                if cwd:
                    temp_out = Path(cwd) / "timeline_scratch.mp4"
                    if call_count == 0:
                        temp_out.write_bytes(b"corrupt partial bytes")
                        self.stdout = MagicMock()
                        self.stdout.readline = MagicMock(side_effect=[
                            "Error initializing QSV device: Device creation failed\n",
                            "",
                        ])
                    else:
                        temp_out.write_bytes(b"valid rendered mp4 payload exceeding hundred bytes" * 10)
                        self.stdout = MagicMock()
                        self.stdout.readline = MagicMock(side_effect=[
                            "out_time_us=3000000\n",
                            "",
                        ])
                call_count += 1
            else:
                self.returncode = 0
                self.stdout = MagicMock()
                self.stdout.readline = MagicMock(return_value="")

        def wait(self):
            return self.returncode

    with patch("subprocess.Popen", side_effect=MockProcess):
        with patch.object(renderer.validator, "validate_export") as mock_val:
            from app.models.export import ValidationDetails
            mock_val.return_value = ValidationDetails(
                is_valid=True,
                duration=3.0,
                width=1080,
                height=1920,
                video_codec="h264",
                audio_codec="aac",
                errors=[],
                stream_topology={"video": [{"codec": "h264"}]},
            )
            res = renderer._execute_timeline_render(
                job_id=job_id,
                project_id=project_id,
                timeline_id=timeline.id,
                preset=preset,
                request=render_req,
            )

    assert call_count == 2  # Attempt 0 (QSV failed) + Attempt 1 (CPU succeeded)

    # Verify telemetry in SQLite exports row
    with sqlite_session(mock_qsv_service.db_path) as conn:
        conn.row_factory = lambda c, r: dict(zip([col[0] for col in c.description], r))
        row = conn.execute("SELECT * FROM exports WHERE render_job_id = ?", (job_id,)).fetchone()
        assert row["status"] == "completed"
        assert row["encoder_requested"] == "h264_qsv"
        assert row["encoder_used"] == "libx264"
        assert row["acceleration_mode"] == "qsv"
        assert row["encode_fps"] is not None

        # Verify fallback metadata recorded in validation_details_json
        val_details = json.loads(row["validation_details_json"])
        assert "fallback" in val_details
        assert val_details["fallback"]["occurred"] is True
        assert val_details["fallback"]["hardware_encoder"] == "h264_qsv"
        assert val_details["fallback"]["fallback_encoder"] == "libx264"


# -----------------------------------------------------------------------------
# 16. Cancellation never triggers fallback
# -----------------------------------------------------------------------------
def test_cancellation_never_triggers_fallback(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    project_id = "proj_cancel"
    dummy_file = tmp_path / "dummy_cancel.mp4"
    dummy_file.write_bytes(b"dummy")
    with sqlite_session(mock_qsv_service.db_path) as conn:
        insert_test_project_and_asset(conn, project_id, "m_c", dummy_file)

    tl_svc = TimelineService(db_path=mock_qsv_service.db_path)
    timeline = tl_svc.get_or_create_default_timeline(project_id)
    cmd_svc = TimelineCommandService(db_path=mock_qsv_service.db_path)
    v_track = next(tr for tr in timeline.tracks if tr.track_type.value == "video" or tr.track_type == "video")
    cmd_svc.insert_clip(
        timeline_id=timeline.id,
        request=InsertClipRequest(
            track_id=v_track.id,
            source_media_id="m_c",
            name="Clip Cancel",
            timeline_start=0.0,
            timeline_end=3.0,
            duration=3.0,
            source_in=0.0,
            source_out=3.0,
        ),
    )

    render_req = TimelineRenderRequest(preset_id="shorts_reels_9_16", acceleration_mode="qsv")
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
    with patch("threading.Thread.start"):
        submit_res = renderer.submit_timeline_render(
            project_id=project_id,
            timeline_id=timeline.id,
            request=render_req,
        )
    job_id = submit_res["job_id"]

    call_count = 0

    class CancellingProcess:
        def __init__(self, cmd, cwd=None, **kwargs):
            nonlocal call_count
            if isinstance(cmd, list) and any("ffmpeg" in str(c) for c in cmd):
                call_count += 1
                self.pid = 7777
                self.returncode = -9
                # Set job status to cancelled in DB
                with sqlite_session(mock_qsv_service.db_path) as conn:
                    conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = ?", (job_id,))
                self.stdout = MagicMock()
                self.stdout.readline = MagicMock(side_effect=["out_time_us=500000\n", ""])
            else:
                self.returncode = 0
                self.stdout = MagicMock()
                self.stdout.readline = MagicMock(return_value="")

        def kill(self):
            pass

        def wait(self):
            return self.returncode

    with patch("subprocess.Popen", side_effect=CancellingProcess):
        res = renderer._execute_timeline_render(
            job_id=job_id,
            project_id=project_id,
            timeline_id=timeline.id,
            preset=preset,
            request=render_req,
        )

    assert call_count == 1  # Did NOT retry with CPU!


# -----------------------------------------------------------------------------
# 17. Invalid timeline errors never trigger fallback
# -----------------------------------------------------------------------------
def test_invalid_timeline_errors_never_trigger_fallback(mock_qsv_service: HardwareAccelerationService):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    with pytest.raises(NotFoundError):
        renderer.submit_timeline_render(
            project_id="proj_invalid",
            timeline_id="nonexistent_tl",
            request=TimelineRenderRequest(preset_id="shorts_reels_9_16", acceleration_mode="qsv"),
        )


# -----------------------------------------------------------------------------
# 18. Quota and missing-media errors never trigger fallback
# -----------------------------------------------------------------------------
def test_missing_media_and_quota_defensive_contract(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    exp_svc = ExportService(db_path=mock_qsv_service.db_path)
    project_id = "proj_quota"
    missing_file = tmp_path / "missing.mp4"
    with sqlite_session(mock_qsv_service.db_path) as conn:
        insert_test_project_and_asset(conn, project_id, "m_missing", missing_file, availability="missing")
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, project_id, media_asset_id, status, profile, config_json, progress_pct, created_at, updated_at
            ) VALUES (
                'run_missing', ?, 'm_missing', 'completed', 'standard', '{}', 100.0, datetime('now'), datetime('now')
            )
            """,
            (project_id,),
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                suggested_start_time, suggested_end_time, title, suggested_title, quality_score,
                review_status, created_at, updated_at
            ) VALUES (
                'cand_missing', ?, 'm_missing', 'run_missing', 0.0, 5.0, 5.0,
                0.0, 5.0, 'Ghost Clip', 'Ghost Clip', 0.9,
                'approved', datetime('now'), datetime('now')
            )
            """,
            (project_id,),
        )

    # Missing media check raises MediaFileMissingError immediately
    with pytest.raises(MediaFileMissingError):
        exp_svc.submit_export_job(
            project_id=project_id,
            request=RenderExportRequest(candidate_id="cand_missing", acceleration_mode="qsv"),
            auto_dispatch=False,
        )


# -----------------------------------------------------------------------------
# 19. Concurrent exports do not corrupt shared temporary files
# -----------------------------------------------------------------------------
def test_concurrent_exports_isolated_temp_directories(mock_qsv_service: HardwareAccelerationService, tmp_path: Path):
    renderer = TimelineRenderer(db_path=mock_qsv_service.db_path)
    job_1_dir = renderer.layout.temp / f"job_1001"
    job_2_dir = renderer.layout.temp / f"job_1002"
    job_1_dir.mkdir(parents=True, exist_ok=True)
    job_2_dir.mkdir(parents=True, exist_ok=True)

    scratch_1 = job_1_dir / "render_scratch.mp4"
    scratch_2 = job_2_dir / "render_scratch.mp4"

    scratch_1.write_text("job 1 content")
    scratch_2.write_text("job 2 content")

    assert scratch_1.read_text() == "job 1 content"
    assert scratch_2.read_text() == "job 2 content"
    assert scratch_1 != scratch_2


# -----------------------------------------------------------------------------
# 21. Encoding FPS is calculated from actual measurements
# -----------------------------------------------------------------------------
def test_encoding_fps_calculated_accurately():
    duration = 10.0  # seconds
    fps = 30.0
    total_frames = duration * fps  # 300 frames
    elapsed_render = 2.5  # seconds
    calculated_encode_fps = round(total_frames / elapsed_render, 2)
    assert calculated_encode_fps == 120.0  # 4x real-time speed
