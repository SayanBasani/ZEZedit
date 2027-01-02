"""Tests for ZE-29.4: Pro-Grade Velocity Edit Overhaul.

Verifies:
1. 7-segment cosine-eased speed curve centered on ``peak_offset_sec`` (shifts valley cleanly).
2. Tight slow-mo valley duration cap ``[0.35s, 0.75s]`` (proportional down to ``0.22s`` on short slots).
3. Exact beat-locked ``timeline_duration`` preservation & ``media_durations`` clamping with uniform scaling.
4. Source audio ducking (``0.08`` with music / ``0.18`` without), impact VFX flags, ``smooth_slowmo``,
   and ``velocity_profile`` metadata.
5. ``_compile_piecewise_audio_speed(..., smooth_crossfade=True, soften_slowmo_lowpass=True)`` emits
   triangular ``acrossfade``, ``lowpass=f=4600``, ``acompressor``, and ``afade=t=in``.
6. StyleRegistry ``velocity_edit`` uses tighter ``beat_max_sec == 3.0``.
7. Real FFmpeg 9.1 render test on a read-only ``Mashle S01E04`` slice (outputs solely to ``tmp_path``)
   verifying ``acrossfade`` + ``lowpass`` + ``minterpolate`` (both ``mci`` and ``blend``), AV sync drift,
   zero NaN / clipping, and CPU wall-clock timing.
8. End-to-end ``velocity_edit`` planner check on an isolated ``tmp_path`` DB with SFX layering.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.timeline import SpeedSegment
from app.services.advanced_visual_planner import apply_velocity_ramps_to_segments
from app.services.creative_style_planner import (
    CoreStylePlannerService,
    CreativeGenerateRequest,
)
from app.services.editing_plan_compiler import EditingPlanSegment
from app.services.media_probe import probe_media_file
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.services.timeline_renderer import (
    _build_piecewise_speed_expr,
    _compile_piecewise_audio_speed,
)

MASHLE_S01E04 = Path(
    r"D:\ZezEdit\storage\media\default_p\1ce7eb48_Mashle Magic And Muscles S01E04 {Hindi-English-Japanese} 1080p WEB-DL ESub [BollyFlix].mkv"
)
AMV_GODS_MP3 = Path(
    r"D:\ZezEdit\storage\media\proj_912ba7e7873d\mus_yt_6261242c_Best_Anime_Fights_2024_AMV_-_Gods.mp3"
)


def test_ze29_4_velocity_registry_tighter_beat_max():
    reg = StyleRegistry()
    cfg = reg.resolve(StyleResolutionRequest(primary_style_id="velocity_edit"))
    assert cfg.beat_max_sec == pytest.approx(3.0)
    assert cfg.transition_duration_sec <= 0.105
    assert cfg.audio_fade_sec >= 0.025


def test_ze29_4_eased_7_segment_curve_centers_on_peak_offset():
    early_seg = EditingPlanSegment(
        source_media_id="v1",
        source_in=10.0,
        source_out=12.0,
        metadata={"beat_locked": True, "slot_duration_sec": 2.0, "peak_offset_sec": 0.5, "on_drop": True},
    )
    late_seg = EditingPlanSegment(
        source_media_id="v1",
        source_in=10.0,
        source_out=12.0,
        metadata={"beat_locked": True, "slot_duration_sec": 2.0, "peak_offset_sec": 1.5, "on_drop": True},
    )
    r_early = apply_velocity_ramps_to_segments(
        [early_seg],
        slow_mo_intensity=0.8,
        speed_up_intensity=0.75,
        preserve_beat_duration=True,
        media_durations={"v1": 60.0},
        eased_curve=True,
        duck_source_audio_volume=0.08,
        apply_impact_vfx=True,
        enable_smooth_slowmo=True,
    )[0]
    r_late = apply_velocity_ramps_to_segments(
        [late_seg],
        slow_mo_intensity=0.8,
        speed_up_intensity=0.75,
        preserve_beat_duration=True,
        media_durations={"v1": 60.0},
        eased_curve=True,
        duck_source_audio_volume=0.18,
        apply_impact_vfx=True,
        enable_smooth_slowmo=True,
    )[0]

    assert len(r_early.speed_segments) == 7
    assert len(r_late.speed_segments) == 7

    early_prof = r_early.metadata["velocity_profile"]
    late_prof = r_late.metadata["velocity_profile"]
    assert early_prof["peak_center_frac"] < late_prof["peak_center_frac"]
    assert early_prof["eased_steps"] == 7

    # Slow-mo valley center actually shifts earlier vs later in source time
    v_early = min(r_early.speed_segments, key=lambda s: s.speed)
    v_late = min(r_late.speed_segments, key=lambda s: s.speed)
    assert (v_early.start_offset + v_early.end_offset) * 0.5 < (v_late.start_offset + v_late.end_offset) * 0.5

    # Exact beat-lock preserved
    assert abs(r_early.timeline_duration - 2.0) <= 0.025
    assert abs(r_late.timeline_duration - 2.0) <= 0.025

    # Audio ducking + impact VFX + smooth_slowmo metadata
    assert r_early.volume == pytest.approx(0.08)
    assert r_late.volume == pytest.approx(0.18)
    assert r_early.effects_override["impact_flash_duration_sec"] == pytest.approx(0.06)
    assert r_early.effects_override["impact_flash_mode"] == "white"
    assert r_early.effects_override["shake_intensity"] == pytest.approx(0.22)
    assert r_early.effects_override["shake_duration_sec"] == pytest.approx(0.18)
    assert r_early.effects_override["smooth_slowmo"] is True


def test_ze29_4_slow_valley_cap_and_media_duration_clamp():
    long_slot = EditingPlanSegment(
        source_media_id="v1",
        source_in=5.0,
        source_out=8.0,
        metadata={"beat_locked": True, "slot_duration_sec": 3.0, "on_drop": True},
    )
    short_slot = EditingPlanSegment(
        source_media_id="v1",
        source_in=5.0,
        source_out=6.0,
        metadata={"beat_locked": True, "slot_duration_sec": 0.9, "on_drop": True},
    )
    clamped_slot = EditingPlanSegment(
        source_media_id="v_short",
        source_in=1.0,
        source_out=3.0,
        metadata={"beat_locked": True, "slot_duration_sec": 2.2, "on_drop": False},
    )
    r_long, r_short, r_clamped = apply_velocity_ramps_to_segments(
        [long_slot, short_slot, clamped_slot],
        slow_mo_intensity=0.85,
        speed_up_intensity=0.8,
        preserve_beat_duration=True,
        media_durations={"v1": 60.0, "v_short": 2.8},
        eased_curve=True,
        enable_smooth_slowmo=True,
    )

    assert r_long.metadata["velocity_profile"]["slow_valley_tl_sec"] <= 0.78
    assert r_short.metadata["velocity_profile"]["slow_valley_tl_sec"] >= 0.20
    assert r_short.metadata["velocity_profile"]["slow_valley_tl_sec"] <= 0.78
    assert r_clamped.source_out <= 2.801
    assert abs(r_clamped.timeline_duration - 2.2) <= 0.05


def test_ze29_4_piecewise_audio_compile_crossfade_and_lowpass():
    segs = [
        SpeedSegment(start_offset=0.0, end_offset=0.45, speed=1.75),
        SpeedSegment(start_offset=0.45, end_offset=0.95, speed=0.49),
        SpeedSegment(start_offset=0.95, end_offset=1.40, speed=1.50),
    ]
    # Backwards-compatible default stays concat
    default_chains = ";".join(
        _compile_piecewise_audio_speed(
            in_label="[0:a:0]",
            out_label="[a_def]",
            source_in=0.0,
            src_dur=1.4,
            segs=segs,
            max_out_dur=1.55,
            tag_prefix="defpw",
        )
    )
    assert "concat=n=3:v=0:a=1" in default_chains
    assert "acrossfade=" not in default_chains

    # ZE-29.4 smooth mode uses triangular acrossfade + lowpass + compressor + fade-in
    smooth_chains = ";".join(
        _compile_piecewise_audio_speed(
            in_label="[0:a:0]",
            out_label="[a_sm]",
            source_in=0.0,
            src_dur=1.4,
            segs=segs,
            max_out_dur=1.55,
            tag_prefix="smpw",
            post_filters=",volume=0.080",
            smooth_crossfade=True,
            soften_slowmo_lowpass=True,
        )
    )
    assert "acrossfade=" in smooth_chains
    assert "c1=tri:c2=tri" in smooth_chains
    assert "lowpass=f=4600" in smooth_chains
    assert "acompressor=" in smooth_chains
    assert "afade=t=in:st=0:d=0.012" in smooth_chains


@pytest.mark.skipif(not MASHLE_S01E04.is_file(), reason="Real Mashle S01E04 MKV not available")
def test_ze29_4_real_mashle_velocity_ffmpeg_render_mci_blend_and_audio(tmp_path: Path):
    """Real FFmpeg 9.1 smoke & audio-quality check on Mashle S01E04 (read-only input, tmp_path output)."""
    # 1. Pre-slice small 3.5s 640x360 proxy from Mashle S01E04 action area (~400s) so CPU render test runs fast
    proxy = tmp_path / "mashle_action_proxy.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", "400", "-t", "3.5",
            "-i", str(MASHLE_S01E04),
            "-vf", "scale=640:360,fps=24,format=yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(proxy),
        ],
        check=True,
    )

    # 2. Build two ramped clips: clip A (<=1.5s -> mci:mc_mode=aobmc:vsbmc=1), clip B (1.8s -> blend)
    seg_a = EditingPlanSegment(
        source_media_id="p",
        source_in=0.2,
        source_out=1.5,
        metadata={"beat_locked": True, "slot_duration_sec": 1.3, "peak_offset_sec": 0.65, "on_drop": True},
    )
    seg_b = EditingPlanSegment(
        source_media_id="p",
        source_in=1.2,
        source_out=3.0,
        metadata={"beat_locked": True, "slot_duration_sec": 1.8, "peak_offset_sec": 0.9, "on_drop": False},
    )
    ramped_a, ramped_b = apply_velocity_ramps_to_segments(
        [seg_a, seg_b],
        slow_mo_intensity=0.8,
        speed_up_intensity=0.75,
        preserve_beat_duration=True,
        media_durations={"p": 3.5},
        eased_curve=True,
        duck_source_audio_volume=0.08 if AMV_GODS_MP3.is_file() else 0.18,
        apply_impact_vfx=True,
        enable_smooth_slowmo=True,
    )
    assert ramped_a.source_duration <= 1.5
    assert 1.5 < ramped_b.source_duration <= 3.2

    def _render_clip(seg: EditingPlanSegment, out_path: Path, interp_mode: str, tag: str) -> float:
        t0 = time.monotonic()
        v_expr = _build_piecewise_speed_expr(seg.speed_segments)
        vf = (
            f"[0:v]trim=start={seg.source_in:.3f}:duration={seg.source_duration:.3f},"
            f"setpts=PTS-STARTPTS,{interp_mode},"
            f"setpts='({v_expr})/TB',fps=24,trim=duration={seg.timeline_duration:.3f},"
            f"setpts=PTS-STARTPTS,format=yuv420p[vout]"
        )
        af_lines = _compile_piecewise_audio_speed(
            in_label="[0:a:0]",
            out_label="[aout]",
            source_in=seg.source_in,
            src_dur=seg.source_duration,
            segs=seg.speed_segments,
            max_out_dur=seg.timeline_duration,
            tag_prefix=tag,
            post_filters=f",volume={seg.volume:.3f}",
            smooth_crossfade=True,
            soften_slowmo_lowpass=True,
        )
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(proxy),
            "-filter_complex", vf + ";" + ";".join(af_lines),
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(out_path),
        ]
        subprocess.run(cmd, check=True)
        return time.monotonic() - t0

    out_mci = tmp_path / "vel_mci.mp4"
    out_blend = tmp_path / "vel_blend.mp4"
    dt_mci = _render_clip(ramped_a, out_mci, "minterpolate=fps=48:mi_mode=mci:mc_mode=aobmc:vsbmc=1", "mci")
    dt_blend = _render_clip(ramped_b, out_blend, "minterpolate=fps=48:mi_mode=blend", "bld")

    for label, path, expected_dur in [
        ("mci", out_mci, ramped_a.timeline_duration),
        ("blend", out_blend, ramped_b.timeline_duration),
    ]:
        probe = probe_media_file(path)
        assert probe.duration_seconds is not None
        assert abs(probe.duration_seconds - expected_dur) <= 0.15, f"{label} dur drift: {probe.duration_seconds} vs {expected_dur}"

        # Check stream-level A/V duration drift via ffprobe JSON
        raw = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
                text=True,
            )
        )
        v_st = next(s for s in raw["streams"] if s["codec_type"] == "video")
        a_st = next(s for s in raw["streams"] if s["codec_type"] == "audio")
        av_drift_ms = abs(float(v_st["duration"]) - float(a_st["duration"])) * 1000.0
        assert av_drift_ms <= 85.0, f"{label} A/V drift too high: {av_drift_ms:.1f} ms"

        # Decode PCM & verify finite, non-clipping audio (ducked under music level)
        pcm_bytes = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", "48000", "-"]
        )
        samples = np.frombuffer(pcm_bytes, dtype=np.float32)
        assert samples.size > 1000
        assert np.all(np.isfinite(samples))
        peak = float(np.max(np.abs(samples)))
        assert peak < 0.95, f"{label} audio clipped: peak={peak}"

    # Verify wall-clock timings are printed for honest reporting (pytest -s)
    print(f"\n[ZE-29.4] 640x360 Mashle proxy CPU render: mci={dt_mci:.2f}s (src={ramped_a.source_duration:.2f}s), blend={dt_blend:.2f}s (src={ramped_b.source_duration:.2f}s)")


def test_ze29_4_planner_velocity_edit_e2e_on_tmp_db(tmp_path: Path):
    """End-to-end CoreStylePlannerService velocity_edit test on isolated tmp_path DB."""
    from datetime import datetime, timezone

    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    settings = Settings(storage_root=storage_root, ffmpeg_path="ffmpeg", ffprobe_path="ffprobe")
    now = datetime.now(timezone.utc).isoformat()

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("proj_vel", "Vel Test", "proj_vel", now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, created_at, updated_at
            ) VALUES ('vid_vel', 'proj_vel', 'ep.mp4', 'media/proj_vel/ep.mp4', 0, 'video', 1024, 120.0, 1920, 1080, 24.0, 'h264', 'aac', 'available', 'ready', '{}', ?, ?)
            """,
            (now, now),
        )
        stage_details = {
            "anime_action_telemetry": {
                "op_ed_windows": [],
                "flash_timestamps": [11.4, 23.4, 35.4, 47.4, 59.4, 71.4],
                "audio_impact_timestamps": [11.4, 12.8, 23.4, 24.8, 35.4, 47.4, 59.4, 71.4],
                "scene_action_weights": {str(i): round(0.86 - i * 0.02, 2) for i in range(6)},
            }
        }
        conn.execute(
            "INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, progress_pct, stage_details_json, created_at, updated_at) VALUES ('run_vel', 'vid_vel', 'proj_vel', 'completed', 'balanced', 100.0, ?, ?, ?)",
            (json.dumps(stage_details), now, now),
        )
        for i in range(6):
            st = float(i * 12.0 + 10.0)
            et = st + 4.5
            conn.execute(
                "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES (?, 'run_vel', 'vid_vel', ?, ?, ?, ?, ?, ?)",
                (f"sc_v_{i}", i, st, et, st + 1.4, round(0.86 - i * 0.03, 2), now),
            )
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, 'run_vel', 'vid_vel', ?, ?, ?, ?, ?, 'medium', 2, 'action', '[]', '{}', '{}', ?, ?)
                """,
                (f"snm_v_{i}", f"sc_v_{i}", i, st, et, round(0.85 - i * 0.03, 2), f"Hero clash burst {i}", now),
            )
        conn.commit()

    planner = CoreStylePlannerService(settings=settings, db_path=layout.db_file)
    resp = planner.generate(
        CreativeGenerateRequest(
            project_id="proj_vel",
            media_asset_ids=["vid_vel"],
            primary_style_id="velocity_edit",
            target_duration_sec=8.0,
            slow_mo_intensity=0.8,
            speed_up_intensity=0.75,
            sfx_intensity=0.65,
            music_mode="none",
            create_timeline=False,
        )
    )

    assert len(resp.plan.segments) >= 2
    ramped_segs = [s for s in resp.plan.segments if len(s.speed_segments) == 7]
    assert len(ramped_segs) >= 1, f"Expected 7-segment eased velocity ramps; got {[len(s.speed_segments) for s in resp.plan.segments]}"
    for s in ramped_segs:
        # No music attached -> ducked to 0.18
        assert s.volume == pytest.approx(0.18)
        assert s.metadata.get("velocity_profile", {}).get("slow_valley_tl_sec", 99.0) <= 0.78
    # SFX auto-layered on ramp drops
    assert len(resp.plan.sfx_events) >= 1
