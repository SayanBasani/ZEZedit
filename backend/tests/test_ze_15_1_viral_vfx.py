"""Real FFmpeg E2E tests for ZE-15.1 Viral VFX Primitives Library."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from app.core.config import Settings
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import (
    ClipType,
    ColorGradingProps,
    TimelineClip,
    TimelineRecord,
    TimelineTrack,
    TrackSubtype,
    TrackType,
    VideoEffectProps,
    VideoProps,
)
from app.services.timeline_renderer import TimelineRenderer


def _make_source_mp4(path: Path, ffmpeg_path: str, duration: float = 3.0) -> None:
    cmd = [
        ffmpeg_path, "-y",
        "-f", "lavfi", "-i", f"testsrc2=duration={duration}:size=640x360:rate=24",
        "-f", "lavfi", "-i", f"sine=frequency=220:duration={duration}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(path), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)


def _make_timeline(media_id: str, effects: VideoEffectProps, *, speed: float = 1.0, src_dur: float = 1.5) -> TimelineRecord:
    now = "2026-12-26T00:00:00+00:00"
    clip_dur = round(src_dur / max(0.1, speed), 3)
    clip = TimelineClip(
        id="cl_vfx_1",
        timeline_id="tl_vfx",
        track_id="tr_v1",
        source_media_id=media_id,
        clip_type=ClipType.VIDEO,
        name="VFX Test Clip",
        timeline_start=0.0,
        timeline_end=clip_dur,
        duration=clip_dur,
        source_in=0.2,
        source_out=0.2 + src_dur,
        speed=speed,
        video_props=VideoProps(
            color_grading=ColorGradingProps(contrast=1.15, saturation=1.20),
            effects=effects,
        ),
        created_at=now,
        updated_at=now,
    )
    track = TimelineTrack(
        id="tr_v1",
        timeline_id="tl_vfx",
        name="Main Video",
        track_type=TrackType.VIDEO,
        subtype=TrackSubtype.MAIN_VIDEO,
        track_order=0,
        clips=[clip],
        created_at=now,
        updated_at=now,
    )
    return TimelineRecord(
        id="tl_vfx",
        project_id="proj_vfx",
        name="VFX Test",
        width=720,
        height=1280,
        fps=24.0,
        duration=clip_dur + float(effects.bw_freeze_hold_sec or 0.0),
        tracks=[track],
        created_at=now,
        updated_at=now,
    )


def _render_and_probe(tmp_path: Path, name: str, effects: VideoEffectProps, *, speed: float = 1.0, src_dur: float = 1.2) -> dict:
    settings = Settings(storage_root=str(tmp_path / f"st_{name}"))
    Path(settings.storage_root).mkdir(parents=True, exist_ok=True)
    src = tmp_path / f"src_{name}.mp4"
    _make_source_mp4(src, settings.ffmpeg_path, duration=max(2.5, src_dur + 0.5))

    renderer = TimelineRenderer(settings=settings, db_path=Path(settings.storage_root) / "unused.db")
    tl = _make_timeline("med_1", effects, speed=speed, src_dur=src_dur)
    out = tmp_path / f"out_{name}.mp4"
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 360, "target_height": 640, "fps": 24.0}
    )

    cmd_out = renderer._compile_ffmpeg_command(
        timeline=tl,
        media_paths={"med_1": src},
        media_info={"med_1": {"width": 640, "height": 360, "audio_streams": 1, "has_audio": True}},
        preset=preset,
        output_path=out,
        job_temp_dir=tmp_path / f"tmp_{name}",
        include_audio=True,
    )
    cmd = cmd_out[0] if isinstance(cmd_out, tuple) else cmd_out
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"FFmpeg failed for {name}:\nCMD: {' '.join(cmd)}\nSTDERR: {res.stderr[-1200:]}"
    assert out.exists() and out.stat().st_size > 5000, f"Output missing/too small for {name}"

    probe = subprocess.run(
        [settings.ffprobe_path, "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height", "-of", "json", str(out)],
        capture_output=True, text=True, check=True,
    )
    pdata = json.loads(probe.stdout)
    v_stream = next(s for s in pdata["streams"] if s["codec_type"] == "video")
    assert v_stream["width"] == 360 and v_stream["height"] == 640
    return {"cmd": " ".join(cmd), "duration": float(pdata["format"]["duration"]), "size": out.stat().st_size}


def test_viral_vfx_shake_flash_rgb_whip_glow_bw_freeze(tmp_path: Path):
    # Combined stack: shake + negate flash + RGB split + whip blur + highlight glow + B&W freeze + tail clone
    fx = VideoEffectProps(
        shake_intensity=0.75,
        shake_duration_sec=0.35,
        impact_flash_duration_sec=0.12,
        impact_flash_mode="negate",
        rgb_split_px=6,
        rgb_split_duration_sec=0.5,
        whip_blur_intensity=0.6,
        whip_blur_duration_sec=0.14,
        glow_intensity=0.65,
        bw_freeze_at_sec=0.65,
        bw_freeze_hold_sec=0.5,
    )
    info = _render_and_probe(tmp_path, "combo", fx, src_dur=1.2)
    assert "rgbashift=" in info["cmd"]
    assert "negate=" in info["cmd"]
    assert "gblur=" in info["cmd"]
    assert "blend=all_mode=screen" in info["cmd"]
    assert "hue=s=0:enable=" in info["cmd"]
    assert "tpad=stop_mode=clone" in info["cmd"]
    assert info["duration"] >= 1.55


def test_viral_vfx_white_and_red_flash_modes(tmp_path: Path):
    white_info = _render_and_probe(
        tmp_path,
        "white",
        VideoEffectProps(impact_flash_duration_sec=0.10, impact_flash_mode="white"),
    )
    assert "eq=brightness=0.72:contrast=1.35:enable=" in white_info["cmd"]

    red_info = _render_and_probe(
        tmp_path,
        "red",
        VideoEffectProps(impact_flash_duration_sec=0.10, impact_flash_mode="red"),
    )
    assert "colorbalance=rm=0.55" in red_info["cmd"]


def test_smooth_slowmo_cpu_gate(tmp_path: Path):
    # Short window (<=2.0s) with slow speed (<0.85) enables minterpolate
    short_info = _render_and_probe(
        tmp_path,
        "slow_short",
        VideoEffectProps(smooth_slowmo=True),
        speed=0.5,
        src_dur=0.6,
    )
    assert "minterpolate=" in short_info["cmd"]

    # Long window (>2.0s) skips minterpolate cleanly to protect CPU
    long_info = _render_and_probe(
        tmp_path,
        "slow_long",
        VideoEffectProps(smooth_slowmo=True),
        speed=0.5,
        src_dur=2.4,
    )
    assert "minterpolate=" not in long_info["cmd"]
