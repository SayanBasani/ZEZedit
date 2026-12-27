"""Real FFmpeg & compiler tests for ZE-15.3 Canvas Layout & Branded Frame Engine."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import (
    ClipType,
    ColorGradingProps,
    TimelineClip,
    TimelineRecord,
    TimelineTrack,
    TimelineTransition,
    TrackSubtype,
    TrackType,
    TransformProps,
    TransitionType,
    VideoEffectProps,
    VideoProps,
)
from app.services.canvas_layouts import CANVAS_LAYOUT_IDS, resolve_layout_geometry
from app.services.editing_plan_compiler import (
    CreativeEditingPlan,
    EditingPlanCompiler,
    EditingPlanSegment,
)
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.services.timeline_renderer import TimelineRenderer


def _make_color_mp4(path: Path, ffmpeg_path: str, color: str, *, size: str = "640x360", duration: float = 2.0) -> None:
    cmd = [
        ffmpeg_path, "-y",
        "-f", "lavfi", "-i", f"color=c={color}:s={size}:r=24:d={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=220:duration={duration}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(path), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)


def _make_split_lr_mp4(path: Path, ffmpeg_path: str, *, duration: float = 2.0) -> None:
    """Create a 640x360 video with RED left half and BLUE right half to verify 90° CW rotation."""
    cmd = [
        ffmpeg_path, "-y",
        "-f", "lavfi", "-i", f"color=c=red:s=320x360:r=24:d={duration}",
        "-f", "lavfi", "-i", f"color=c=blue:s=320x360:r=24:d={duration}",
        "-filter_complex", "[0:v][1:v]hstack=inputs=2[v]",
        "-map", "[v]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(path), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)


def _extract_rgb_frame(path: Path, ffmpeg_path: str, w: int, h: int, at_sec: float = 0.4) -> np.ndarray:
    res = subprocess.run(
        [
            ffmpeg_path, "-v", "error",
            "-ss", f"{at_sec:.2f}",
            "-i", str(path),
            "-frames:v", "1",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    arr = np.frombuffer(res.stdout, dtype=np.uint8)
    assert arr.size == w * h * 3, f"Expected {w*h*3} bytes, got {arr.size}"
    return arr.reshape((h, w, 3))


def _render_timeline(
    tmp_path: Path,
    name: str,
    tracks: List[TimelineTrack],
    media_paths: Dict[str, Path],
    media_info: Dict[str, Dict],
    *,
    out_w: int = 360,
    out_h: int = 640,
    duration: float = 1.2,
    transitions: Optional[list] = None,
) -> Tuple[Path, str, np.ndarray]:
    settings = Settings(storage_root=str(tmp_path / f"st_{name}"))
    Path(settings.storage_root).mkdir(parents=True, exist_ok=True)
    renderer = TimelineRenderer(settings=settings, db_path=Path(settings.storage_root) / "unused.db")
    now = "2026-12-26T00:00:00+00:00"
    tl = TimelineRecord(
        id=f"tl_{name}",
        project_id="proj_lay",
        name=name,
        width=out_w,
        height=out_h,
        fps=24.0,
        duration=duration,
        tracks=tracks,
        transitions=transitions or [],
        created_at=now,
        updated_at=now,
    )
    out = tmp_path / f"out_{name}.mp4"
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": out_w, "target_height": out_h, "fps": 24.0}
    )
    cmd_out = renderer._compile_ffmpeg_command(
        timeline=tl,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=out,
        job_temp_dir=tmp_path / f"tmp_{name}",
        include_audio=False,
    )
    cmd = cmd_out[0] if isinstance(cmd_out, tuple) else cmd_out
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"FFmpeg failed for {name}:\nCMD: {' '.join(cmd)}\nSTDERR: {res.stderr[-1500:]}"
    probe = subprocess.run(
        [settings.ffprobe_path, "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "json", str(out)],
        capture_output=True, text=True, check=True,
    )
    vs = next(s for s in json.loads(probe.stdout)["streams"] if s["codec_type"] == "video")
    assert vs["width"] == out_w and vs["height"] == out_h
    frame = _extract_rgb_frame(out, settings.ffmpeg_path, out_w, out_h)
    return out, " ".join(cmd), frame


def test_resolve_layout_geometry_all_templates():
    for lid in CANVAS_LAYOUT_IDS:
        spec = resolve_layout_geometry(lid, 1080, 1920)
        assert spec.layout_id == lid
    assert resolve_layout_geometry("unknown_xyz", 1080, 1920).layout_id == "full_bleed"
    split = resolve_layout_geometry("split_50_50", 1080, 1920)
    assert split.main_crop_ref == "box:1080:960:0:0"
    assert split.secondary_crop_ref == "box:1080:960:0:960"
    rot = resolve_layout_geometry("rotate_90_scenic", 1080, 1920)
    assert rot.rotation_deg == 90.0
    sq = resolve_layout_geometry("square_1x1", 1080, 1080)
    assert (sq.recommended_width, sq.recommended_height) == (1080, 1080)


def test_branded_layouts_real_ffmpeg_and_pixels(tmp_path: Path):
    settings = Settings(storage_root=str(tmp_path / "st_src"))
    src_green = tmp_path / "green.mp4"
    src_red = tmp_path / "red.mp4"
    src_blue = tmp_path / "blue.mp4"
    src_lr = tmp_path / "lr.mp4"
    _make_color_mp4(src_green, settings.ffmpeg_path, "0x20d040")
    _make_color_mp4(src_red, settings.ffmpeg_path, "red")
    _make_color_mp4(src_blue, settings.ffmpeg_path, "blue")
    _make_split_lr_mp4(src_lr, settings.ffmpeg_path)
    now = "2026-12-26T00:00:00+00:00"

    def _single_track(clip_id: str, media_id: str, crop_ref: Optional[str], rot: float = 0.0, fx: Optional[VideoEffectProps] = None) -> List[TimelineTrack]:
        cl = TimelineClip(
            id=clip_id, timeline_id="tl", track_id="tr_v1", source_media_id=media_id,
            clip_type=ClipType.VIDEO, name=clip_id, timeline_start=0.0, timeline_end=1.2,
            duration=1.2, source_in=0.1, source_out=1.3,
            transform_props=TransformProps(crop_reference=crop_ref, rotation=rot),
            video_props=VideoProps(color_grading=ColorGradingProps(), effects=fx or VideoEffectProps()),
            created_at=now, updated_at=now,
        )
        return [TimelineTrack(id="tr_v1", timeline_id="tl", name="V1", track_type=TrackType.VIDEO, subtype=TrackSubtype.MAIN_VIDEO, track_order=0, clips=[cl], created_at=now, updated_at=now)]

    meta = {"width": 640, "height": 360, "has_audio": True}

    # 1. blur_stack + glow + shake combined
    _, cmd_bs, frame_bs = _render_timeline(
        tmp_path, "blur_stack",
        _single_track("c_bs", "m1", "blur_stack", fx=VideoEffectProps(glow_intensity=0.5, shake_intensity=0.4)),
        {"m1": src_green}, {"m1": meta},
    )
    assert "boxblur=luma_radius=18" in cmd_bs
    assert "blend=all_mode=screen" in cmd_bs
    # Top/bottom zones should be blurred green (NOT pure black)
    assert frame_bs[40:60, 180, 1].mean() > 90
    assert frame_bs[320, 180, 1].mean() > 140

    # 2. white_top_banner: top bar crisp white, center clip green
    _, cmd_wb, frame_wb = _render_timeline(
        tmp_path, "white_banner",
        _single_track("c_wb", "m1", "white_banner"),
        {"m1": src_green}, {"m1": meta},
    )
    assert "color=white:t=fill" in cmd_wb
    assert frame_wb[20:60, 100:260, :].mean() > 235
    assert frame_wb[360:400, 160:200, 1].mean() > 140

    # 3. meme_card: top border blurred green, card header dark plate, inner lower card green clip
    _, cmd_mc, frame_mc = _render_timeline(
        tmp_path, "meme_card",
        _single_track("c_mc", "m1", "meme_card"),
        {"m1": src_green}, {"m1": meta},
    )
    assert "0x0f1117@0.96" in cmd_mc
    assert frame_mc[30:50, 180, 1].mean() > 60          # blurred backdrop above card
    assert frame_mc[165:190, 180, :].mean() < 45         # dark card header plate
    assert frame_mc[330:380, 180, 1].mean() > 130        # uncropped green clip inside card

    # 4. split_50_50: top half red, bottom half blue
    top_cl = TimelineClip(
        id="c_top", timeline_id="tl", track_id="tr_v1", source_media_id="mr",
        clip_type=ClipType.VIDEO, name="Top", timeline_start=0.0, timeline_end=1.2,
        duration=1.2, source_in=0.1, source_out=1.3,
        transform_props=TransformProps(crop_reference="box:360:320:0:0"),
        created_at=now, updated_at=now,
    )
    bot_cl = TimelineClip(
        id="c_bot", timeline_id="tl", track_id="tr_v2", source_media_id="mb",
        clip_type=ClipType.VIDEO, name="Bot", timeline_start=0.0, timeline_end=1.2,
        duration=1.2, source_in=0.1, source_out=1.3,
        transform_props=TransformProps(crop_reference="box:360:320:0:320"),
        created_at=now, updated_at=now,
    )
    tracks_split = [
        TimelineTrack(id="tr_v1", timeline_id="tl", name="V1", track_type=TrackType.VIDEO, subtype=TrackSubtype.MAIN_VIDEO, track_order=0, clips=[top_cl], created_at=now, updated_at=now),
        TimelineTrack(id="tr_v2", timeline_id="tl", name="V2", track_type=TrackType.VIDEO, subtype=TrackSubtype.SECONDARY_VIDEO, track_order=1, clips=[bot_cl], created_at=now, updated_at=now),
    ]
    _, _, frame_sp = _render_timeline(
        tmp_path, "split50", tracks_split,
        {"mr": src_red, "mb": src_blue}, {"mr": meta, "mb": meta},
    )
    assert frame_sp[120, 180, 0] > 180 and frame_sp[120, 180, 2] < 50
    assert frame_sp[480, 180, 2] > 180 and frame_sp[480, 180, 0] < 50

    # 5. square_1x1 (360x360)
    _, _, frame_sq = _render_timeline(
        tmp_path, "square",
        _single_track("c_sq", "m1", None),
        {"m1": src_green}, {"m1": meta},
        out_w=360, out_h=360,
    )
    assert frame_sq[180, 180, 1] > 140

    # 6. split_50_50 with xfade transition on top B-roll track stays pinned in top half (0..320)
    top_a = TimelineClip(
        id="c_ta", timeline_id="tl", track_id="tr_v1", source_media_id="mr",
        clip_type=ClipType.VIDEO, name="TopA", timeline_start=0.0, timeline_end=0.7,
        duration=0.7, source_in=0.1, source_out=0.8,
        transform_props=TransformProps(crop_reference="box:360:320:0:0"),
        created_at=now, updated_at=now,
    )
    top_b = TimelineClip(
        id="c_tb", timeline_id="tl", track_id="tr_v1", source_media_id="mr",
        clip_type=ClipType.VIDEO, name="TopB", timeline_start=0.7, timeline_end=1.4,
        duration=0.7, source_in=0.8, source_out=1.5,
        transform_props=TransformProps(crop_reference="box:360:320:0:0"),
        created_at=now, updated_at=now,
    )
    bot_ab = TimelineClip(
        id="c_bab", timeline_id="tl", track_id="tr_v2", source_media_id="mb",
        clip_type=ClipType.VIDEO, name="BotAB", timeline_start=0.0, timeline_end=1.2,
        duration=1.2, source_in=0.1, source_out=1.3,
        transform_props=TransformProps(crop_reference="box:360:320:0:320"),
        created_at=now, updated_at=now,
    )
    tr_xf = TimelineTransition(
        id="xf_1", timeline_id="tl_split50_xf", track_id="tr_v1",
        from_clip_id="c_ta", to_clip_id="c_tb",
        transition_type=TransitionType.FADE, duration_seconds=0.2,
        created_at=now, updated_at=now,
    )
    tracks_split_xf = [
        TimelineTrack(id="tr_v1", timeline_id="tl", name="V1", track_type=TrackType.VIDEO, subtype=TrackSubtype.MAIN_VIDEO, track_order=0, clips=[top_a, top_b], created_at=now, updated_at=now),
        TimelineTrack(id="tr_v2", timeline_id="tl", name="V2", track_type=TrackType.VIDEO, subtype=TrackSubtype.SECONDARY_VIDEO, track_order=1, clips=[bot_ab], created_at=now, updated_at=now),
    ]
    _, cmd_spxf, frame_spxf = _render_timeline(
        tmp_path, "split50_xf", tracks_split_xf,
        {"mr": src_red, "mb": src_blue}, {"mr": meta, "mb": meta},
        transitions=[tr_xf],
    )
    assert "overlay=x=0:y=0:" in cmd_spxf
    assert frame_spxf[100, 180, 0] > 180 and frame_spxf[100, 180, 2] < 50
    assert frame_spxf[480, 180, 2] > 180 and frame_spxf[480, 180, 0] < 50

    # 7. rotate_90_scenic: left=red, right=blue -> rotated 90° CW -> top=red, bottom=blue
    _, cmd_rot, frame_rot = _render_timeline(
        tmp_path, "rot90",
        _single_track("c_rot", "mlr", None, rot=90.0),
        {"mlr": src_lr}, {"mlr": {"width": 640, "height": 360, "has_audio": False}},
    )
    assert "transpose=1" in cmd_rot
    assert frame_rot[120, 180, 0] > 180 and frame_rot[120, 180, 2] < 50
    assert frame_rot[500, 180, 2] > 180 and frame_rot[500, 180, 0] < 50


def test_editing_plan_compiler_wires_layout_templates(tmp_path: Path):
    storage_root = tmp_path / "comp_st"
    storage_root.mkdir(parents=True, exist_ok=True)
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings)

    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        import sqlite3
        now = "2026-12-26T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
                ("p1", "Layout Test Project", "", now, now, "p1"),
            )
            for mid in ("m_main", "m_pres"):
                mfile = storage_root / f"{mid}.mp4"
                mfile.write_bytes(b"\x00" * 256)
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, project_id, original_filename, storage_path, is_external, media_type,
                        file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                        availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                    ) VALUES (?, 'p1', ?, ?, 0, 'video', 256, 10.0, 1280, 720, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
                    """,
                    (mid, f"{mid}.mp4", str(mfile), now, now),
                )
            conn.commit()

        compiler = EditingPlanCompiler(settings=settings, db_path=db_path)
        style = StyleRegistry().resolve(StyleResolutionRequest(primary_style_id="moment_highlight"))

        # Test split_50_50 main + secondary auto-boxes
        plan_split = CreativeEditingPlan(
            project_id="p1",
            media_asset_id="m_main",
            title="Split Test",
            style=style,
            canvas_width=1080,
            canvas_height=1920,
            layout_template="split_50_50",
            segments=[
                EditingPlanSegment(source_media_id="m_main", source_in=0.0, source_out=3.0, label="B-Roll", track_slot="main"),
                EditingPlanSegment(source_media_id="m_pres", source_in=0.0, source_out=3.0, label="Host", track_slot="secondary"),
            ],
        )
        saved_split, tl_split = compiler.compile_to_timeline(plan_split, save_plan=True)
        main_tr = next(t for t in tl_split.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
        sec_tr = next(t for t in tl_split.tracks if t.track_subtype == TrackSubtype.SECONDARY_VIDEO)
        assert main_tr.clips[0].transform_props.crop_reference == "box:1080:960:0:0"
        assert sec_tr.clips[0].transform_props.crop_reference == "box:1080:960:0:960"
        assert compiler.get_plan(saved_split.id).layout_template == "split_50_50"

        # Test rotate_90_scenic rotation propagation
        plan_rot = CreativeEditingPlan(
            project_id="p1",
            media_asset_id="m_main",
            title="Rotate Test",
            style=style,
            canvas_width=1080,
            canvas_height=1920,
            layout_template="rotate_90_scenic",
            segments=[
                EditingPlanSegment(source_media_id="m_main", source_in=1.0, source_out=4.0, label="Scenic"),
            ],
        )
        _, tl_rot = compiler.compile_to_timeline(plan_rot, save_plan=True)
        rot_tr = next(t for t in tl_rot.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
        assert rot_tr.clips[0].transform_props.rotation == 90.0

        # Test blur_stack_vs crop_reference propagation
        plan_bs = CreativeEditingPlan(
            project_id="p1",
            media_asset_id="m_main",
            title="Blur Stack Test",
            style=style,
            canvas_width=1080,
            canvas_height=1920,
            layout_template="blur_stack_vs",
            segments=[
                EditingPlanSegment(source_media_id="m_main", source_in=0.5, source_out=2.5, label="VS Shot"),
            ],
        )
        _, tl_bs = compiler.compile_to_timeline(plan_bs, save_plan=True)
        bs_tr = next(t for t in tl_bs.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
        assert bs_tr.clips[0].transform_props.crop_reference == "blur_stack"
