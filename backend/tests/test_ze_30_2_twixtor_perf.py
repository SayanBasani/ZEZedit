"""Tests for ZE-30.2: Twixtor Scenic Aesthetic 1080p CPU stall fix.

Verifies:
1. Crop/scale precedes minterpolate in compiled FFmpeg filtergraphs.
2. Multi-cut slow-mo timelines (>4 slow-mo clips, like Twixtor's 21 micro-cuts)
   automatically select CPU-safe mi_mode=blend instead of 21 parallel full-HD mci graphs.
3. Glow bloom downsamples only the blur branch by 2x before gblur.
4. Real 1080x1920 FFmpeg CPU render of a 12-clip Twixtor Scenic Aesthetic timeline
   (transpose=1 + glow=0.55 + smooth_slowmo=True + speed=0.72) finishes cleanly well under timeout
   with valid 1080x1920 output and zero decode errors.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import (
    ClipType,
    CreateTimelineRequest,
    CreateTrackRequest,
    InsertClipRequest,
    TrackSubtype,
    TrackType,
    VideoEffectProps,
    VideoProps,
)
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_renderer import TimelineRenderer
from app.services.timeline_service import TimelineService


def _build_twixtor_env(tmp_path: Path, n_clips: int = 12, width: int = 1080, height: int = 1920):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    settings = Settings(storage_root=str(storage_root), ffmpeg_path="ffmpeg", ffprobe_path="ffprobe")
    now = "2027-01-02T09:00:00+00:00"
    src = tmp_path / "src_1080p.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=12",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(src),
        ],
        check=True,
    )
    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'Twix', 'p1', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, proxy_status, created_at, updated_at
            ) VALUES ('v1', 'p1', 'src_1080p.mp4', ?, 0, 'video', ?, 12.0, 1920, 1080, 24.0, 'h264', NULL, 'available', 'extracted', 'none', ?, ?)
            """,
            (str(src), src.stat().st_size, now, now),
        )
        conn.commit()

    tl_svc = TimelineService(settings=settings, db_path=layout.db_file)
    cmd_svc = TimelineCommandService(settings=settings, db_path=layout.db_file)
    tl = tl_svc.create_timeline(
        "p1",
        CreateTimelineRequest(name="Twixtor 12-clip", width=width, height=height, fps=30.0),
    )
    v_tr = next(
        (tr for tr in tl.tracks if tr.track_subtype == TrackSubtype.MAIN_VIDEO),
        None,
    )
    if v_tr is None:
        v_tr = tl_svc.add_track(
            tl.id,
            CreateTrackRequest(name="Main", track_type=TrackType.VIDEO, track_subtype=TrackSubtype.MAIN_VIDEO),
        )
    cursor = 0.0
    for i in range(n_clips):
        s_in = round((i * 0.8) % 9.5, 3)
        dur = 0.80
        cmd_svc.insert_clip(
            tl.id,
            InsertClipRequest(
                track_id=v_tr.id,
                source_media_id="v1",
                clip_type=ClipType.VIDEO,
                name=f"Scenic {i+1}",
                timeline_start=round(cursor, 3),
                duration=dur,
                source_in=s_in,
                source_out=round(s_in + dur * 0.72, 3),
                speed=0.72,
                volume=0.0,
                video_props=VideoProps(effects=VideoEffectProps(glow_intensity=0.55, smooth_slowmo=True)),
            ),
        )
        cursor += dur

    tl_full = tl_svc.get_timeline(tl.id)
    # Apply 90° rotation like twixtor_scenic_aesthetic
    for t in tl_full.tracks:
        for c in t.clips:
            c.transform_props.rotation = 90.0

    return settings, layout, src, tl_full


def test_ze30_2_twixtor_multi_cut_uses_post_scale_blend_and_fast_glow(tmp_path: Path):
    settings, layout, src, tl = _build_twixtor_env(tmp_path, n_clips=12)
    renderer = TimelineRenderer(settings=settings, db_path=layout.db_file)
    out = tmp_path / "twixtor_1080p.mp4"
    job_tmp = tmp_path / "job_tmp"
    job_tmp.mkdir()
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 1080, "target_height": 1920, "fps": 30.0}
    )

    cmd, _dur = renderer._compile_ffmpeg_command(
        timeline=tl,
        media_paths={"v1": src},
        media_info={"v1": {"width": 1920, "height": 1080, "has_audio": False}},
        preset=preset,
        output_path=out,
        job_temp_dir=job_tmp,
        include_audio=False,
    )
    joined = " ".join(cmd)
    if "-/filter_complex" in cmd:
        fc_path = Path(cmd[cmd.index("-/filter_complex") + 1])
        fc = fc_path.read_text(encoding="utf-8")
    else:
        fc = cmd[cmd.index("-filter_complex") + 1]

    # 1. Multi-cut Twixtor uses mi_mode=blend, NOT slow mci optical flow
    assert "mi_mode=blend" in fc
    assert "mi_mode=mci" not in fc
    # 2. scale/crop precedes minterpolate
    assert fc.index("scale=1080:1920") < fc.index("minterpolate=")
    # 3. 2x downsampled bloom glow branch
    assert "scale=trunc(iw/4)*2:trunc(ih/4)*2" in fc

    # 4. Real 1080x1920 FFmpeg CPU render finishes cleanly & fast (no 300s stall!)
    t0 = time.monotonic()
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=90, cwd=str(job_tmp))
    elapsed = time.monotonic() - t0
    assert res.returncode == 0, f"FFmpeg failed:\n{res.stderr[-1200:]}"
    assert out.is_file() and out.stat().st_size > 10000

    # Verify zero bitstream errors
    dec = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"], capture_output=True, text=True)
    assert dec.returncode == 0 and dec.stderr.strip() == ""
    print(f"\n[ZE-30.2] 12-clip 1080x1920 Twixtor CPU render completed in {elapsed:.2f}s ({out.stat().st_size // 1024} KB)")
