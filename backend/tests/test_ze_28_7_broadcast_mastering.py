"""Tests for ZE-28.7: FFmpeg broadcast mastering, VFR/CFR, HDR/10-bit color, piecewise speed sync,
filter_complex script flag auto-selection, output validation gating, relative storage paths, and bounded workers.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import STANDARD_EXPORT_PRESETS, AudioConfig, ValidationDetails
from app.models.timeline import (
    ClipType,
    InsertClipRequest,
    SpeedSegment,
    TimelineRenderRequest,
    TrackType,
)
from app.services.audio_pipeline import AudioPipeline
from app.services.hardware_acceleration import (
    build_color_metadata_args,
    build_hdr_to_bt709_filter,
    detect_filter_complex_script_flag,
    extract_video_color_meta,
    master_audio_two_pass_lufs,
    measure_loudnorm_stats,
    render_worker_slot,
)
from app.services.media_probe import (
    detect_is_hdr,
    detect_is_vfr,
    infer_bit_depth,
    probe_media_file,
)
from app.services.timeline_renderer import (
    TimelineRenderer,
    _build_piecewise_speed_expr,
    _compile_piecewise_audio_speed,
)
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_service import TimelineService


def _make_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(layout.db_file, migrations_dir)
    settings = Settings(
        storage_root=storage_root,
        ffmpeg_path="ffmpeg",
        ffprobe_path="ffprobe",
        ffmpeg_threads=2,
    )
    return settings, layout


def _gen_synthetic_mp4(path: Path, *, duration: float = 2.0, freq: int = 440, volume: float = 0.08, hdr: bool = False) -> None:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=160x120:rate=24:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
    ]
    if hdr:
        cmd.extend([
            "-vf", "format=yuv420p10le",
            "-c:v", "libx265",
            "-x265-params", "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
        ])
    else:
        cmd.extend(["-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast"])
    cmd.extend([
        "-af", f"volume={volume}",
        "-c:a", "aac", "-ar", "48000", "-ac", "2",
        str(path),
    ])
    subprocess.run(cmd, check=True)


def test_ze28_7_media_probe_vfr_hdr_and_bit_depth(tmp_path: Path):
    """Verify VFR, HDR, and bit-depth detection helpers and real HDR10 probe output."""
    assert detect_is_vfr("24000/1001", "30/1") is True
    assert detect_is_vfr("30000/1001", "30000/1001") is False
    assert detect_is_vfr("24/1", "24000/1001") is False

    assert detect_is_hdr("smpte2084", "bt2020") is True
    assert detect_is_hdr("arib-std-b67", "bt2020") is True
    assert detect_is_hdr("bt709", "bt709") is False
    assert detect_is_hdr("bt709", "bt709", [{"side_data_type": "Mastering display metadata"}]) is True

    assert infer_bit_depth("yuv420p10le") == 10
    assert infer_bit_depth("p010le") == 10
    assert infer_bit_depth("yuv420p12le") == 12
    assert infer_bit_depth("yuv420p") == 8
    assert infer_bit_depth("yuv420p", "10") == 10

    hdr_clip = tmp_path / "hdr10.mp4"
    _gen_synthetic_mp4(hdr_clip, duration=0.8, hdr=True)
    probe = probe_media_file(hdr_clip)
    assert probe.is_hdr is True
    assert probe.bit_depth == 10
    assert probe.color_transfer == "smpte2084"
    assert probe.color_primaries == "bt2020"
    assert probe.is_vfr is False

    cm = extract_video_color_meta(probe.raw_metadata)
    assert cm["is_hdr"] is True
    assert cm["is_10bit"] is True
    assert cm["bit_depth"] == 10


def test_ze28_7_piecewise_speed_and_matching_atempo_compile_and_render(tmp_path: Path):
    """Verify piecewise setpts uses clip-relative (T-STARTT) and matching audio atempo syncs cleanly."""
    segs = [
        SpeedSegment(start_offset=0.0, end_offset=1.0, speed=0.5),
        SpeedSegment(start_offset=1.0, end_offset=2.0, speed=2.0),
    ]
    expr = _build_piecewise_speed_expr(segs)
    assert "T-STARTT" in expr
    assert "lt((T-STARTT),1.000)" in expr

    a_chains = _compile_piecewise_audio_speed(
        in_label="[0:a:0]",
        out_label="[a_out]",
        source_in=1.5,
        src_dur=2.0,
        segs=segs,
        max_out_dur=2.5,
        tag_prefix="t_pw",
        post_filters=",volume=0.8",
    )
    joined_a = ";".join(a_chains)
    assert "asplit=2" in joined_a
    assert "atempo=0.5000" in joined_a
    assert "atempo=2.0000" in joined_a
    assert "concat=n=2:v=0:a=1" in joined_a
    assert "atrim=duration=2.500" in joined_a

    # Live FFmpeg verification: clip trimmed starting at non-zero offset (source_in=1.0s)
    src = tmp_path / "ramp_src.mp4"
    out = tmp_path / "ramp_out.mp4"
    _gen_synthetic_mp4(src, duration=3.5, freq=520, volume=0.15)
    vf = f"trim=start=1.000:duration=2.000,setpts=PTS-STARTPTS,setpts='({expr})/TB',fps=24,trim=duration=2.500,setpts=PTS-STARTPTS,format=yuv420p"
    fc = f"[0:v]{vf}[vout];" + ";".join(
        _compile_piecewise_audio_speed("[0:a:0]", "[aout]", 1.0, 2.0, segs, 2.5, "livepw")
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-filter_complex", fc,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(out),
        ],
        check=True,
    )
    p = probe_media_file(out)
    assert p.duration_seconds is not None
    assert abs(p.duration_seconds - 2.5) < 0.2


def test_ze28_7_hdr_tonemap_two_pass_lufs_and_bt709_tags(tmp_path: Path):
    """Verify real HDR->BT.709 zscale+tonemap=hable, BT.709 stream metadata, and 2-pass -14 LUFS mastering."""
    assert "I=-14" in (AudioPipeline(AudioConfig(normalize_loudness=True)).build_audio_filters(duration=5.0, has_source_audio=True)[0] or "")

    src = tmp_path / "hdr_quiet.mp4"
    out = tmp_path / "sdr_mastered.mp4"
    # Very quiet input audio (-25 dB area) so 2-pass mastering definitely adjusts toward -14 LUFS
    _gen_synthetic_mp4(src, duration=1.5, freq=440, volume=0.05, hdr=True)

    probe_in = probe_media_file(src)
    hdr_vf = build_hdr_to_bt709_filter(
        {
            "color_transfer": probe_in.color_transfer,
            "color_primaries": probe_in.color_primaries,
            "color_space": probe_in.color_space,
            "color_range": probe_in.color_range,
        },
        output_pix_fmt="yuv420p",
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-vf", hdr_vf,
            "-c:v", "libx264", "-preset", "ultrafast",
            *build_color_metadata_args(),
            "-fps_mode", "cfr", "-r", "24",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            str(out),
        ],
        check=True,
    )

    p_out = probe_media_file(out)
    assert p_out.is_hdr is False
    assert p_out.color_space == "bt709"
    assert p_out.color_primaries == "bt709"
    assert p_out.color_transfer == "bt709"
    assert p_out.pix_fmt == "yuv420p"

    before_stats = measure_loudnorm_stats(out)
    assert before_stats is not None
    assert float(before_stats["input_i"]) < -18.0

    lufs_res = master_audio_two_pass_lufs(out, target_i=-14.0, target_tp=-1.5, target_lra=11.0)
    assert lufs_res["applied"] is True
    after_stats = measure_loudnorm_stats(out)
    assert after_stats is not None
    assert abs(float(after_stats["input_i"]) - (-14.0)) <= 1.2


def test_ze28_7_filter_complex_flag_auto_selection():
    """Verify FFmpeg >= 7 selects '-/filter_complex' and FFmpeg < 7 selects '-filter_complex_script'."""
    with patch("app.services.hardware_acceleration.subprocess.run") as mock_run:
        mock_run.return_value = SimpleNamespace(stdout="ffmpeg version 6.1.1-essentials\n", stderr="")
        assert detect_filter_complex_script_flag("fake_ff_6") == "-filter_complex_script"

        mock_run.return_value = SimpleNamespace(stdout="ffmpeg version 9.1-full_build\n", stderr="")
        assert detect_filter_complex_script_flag("fake_ff_9") == "-/filter_complex"

    # Real local binary check (FFmpeg 9.1 on this host)
    assert detect_filter_complex_script_flag("ffmpeg") == "-/filter_complex"


def test_ze28_7_bounded_render_worker_slot():
    """Verify shared render_worker_slot strictly caps concurrency at 2 workers."""
    active = 0
    max_seen = 0
    lock = threading.Lock()

    def _worker():
        nonlocal active, max_seen
        with render_worker_slot():
            with lock:
                active += 1
                max_seen = max(max_seen, active)
            time.sleep(0.12)
            with lock:
                active -= 1

    threads = [threading.Thread(target=_worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)
    assert max_seen <= 2


def test_ze28_7_timeline_relative_storage_path_and_invalid_output_gate(tmp_path: Path):
    """Verify submit_timeline_render resolves relative storage_path and gates completion on OutputValidator.is_valid."""
    settings, layout = _make_env(tmp_path)
    proj_id = "proj_ze287"
    media_id = "med_ze287"
    rel_path = "proj_ze287/rel_clip.mp4"
    phys_path = layout.media / rel_path
    phys_path.parent.mkdir(parents=True, exist_ok=True)
    _gen_synthetic_mp4(phys_path, duration=1.5, freq=440, volume=0.15)

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'ZE287', ?, '2026-01-01', '2026-01-01')",
            (proj_id, proj_id),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, created_at, updated_at
            ) VALUES (?, ?, 'rel_clip.mp4', ?, 0, 'video', ?, 1.5, 160, 120, 24.0, 'h264', 'aac',
                      'present', 'extracted', '{}', '2026-01-01', '2026-01-01')
            """,
            (media_id, proj_id, rel_path, phys_path.stat().st_size),
        )
        conn.commit()

    tl_svc = TimelineService(settings=settings, db_path=layout.db_file)
    cmd_svc = TimelineCommandService(settings=settings, db_path=layout.db_file)
    tl = tl_svc.get_or_create_default_timeline(proj_id)
    v_track = next(t for t in tl.tracks if t.track_type == TrackType.VIDEO)
    clip = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=v_track.id,
            clip_type=ClipType.VIDEO,
            source_media_id=media_id,
            name="Rel Clip",
            timeline_start=0.0,
            source_in=0.0,
            source_out=1.2,
            duration=1.2,
        ),
    )
    assert clip is not None

    renderer = TimelineRenderer(settings=settings, db_path=layout.db_file)
    # 1. Verify relative path resolves without MediaFileMissingError
    with patch("threading.Thread.start", return_value=None):
        submit_res = renderer.submit_timeline_render(
            proj_id,
            tl.id,
            TimelineRenderRequest(preset_id="shorts_reels_9_16"),
        )
    job_id = submit_res["job_id"]
    assert submit_res["status"] == "queued"

    # 2. Verify invalid OutputValidator result FAILS the job and does NOT publish an export
    bad_val = ValidationDetails(is_valid=False, errors=["Simulated corrupt stream"])
    with patch.object(renderer.validator, "validate_export", return_value=bad_val):
        renderer._execute_timeline_render(
            job_id,
            proj_id,
            tl.id,
            STANDARD_EXPORT_PRESETS["shorts_reels_9_16"],
            TimelineRenderRequest(preset_id="shorts_reels_9_16"),
        )

    job_after = renderer.jobs.get_job(job_id)
    assert job_after.status == "failed"
    assert "validation failed" in (job_after.error_message or "").lower()
    export_dir = layout.exports / proj_id
    published_mp4s = list(export_dir.glob("*.mp4")) if export_dir.exists() else []
    assert published_mp4s == []
