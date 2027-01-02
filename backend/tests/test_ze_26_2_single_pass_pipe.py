"""ZE-26.2 Verification: Single-pass combined FFmpeg pipe matches standalone visual + sakuga scans."""

from __future__ import annotations

import subprocess
from pathlib import Path

from app.core.config import get_settings
from app.services.anime_action_analyzer import (
    analyze_anime_visual_and_sakuga,
    analyze_anime_visual_events,
    analyze_sakuga_motion,
)


def test_single_pass_visual_and_sakuga_matches_dual_pass(tmp_path: Path) -> None:
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    vid = tmp_path / "action_flash.mp4"
    # 4s clip: dark calm start -> white flash + bright high-motion pulse -> calm end
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f", "lavfi",
            "-i",
            (
                "color=c=black:s=160x90:r=10:d=1.2[c0];"
                "color=c=white:s=160x90:r=10:d=0.4[c1];"
                "testsrc2=s=160x90:r=10:d=1.4[c2];"
                "color=c=black:s=160x90:r=10:d=1.0[c3];"
                "[c0][c1][c2][c3]concat=n=4:v=1:a=0"
            ),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(vid),
        ],
        capture_output=True,
        check=True,
    )

    vis_solo = analyze_anime_visual_events(vid, sample_fps=5.0)
    sak_solo = analyze_sakuga_motion(vid, sample_fps=5.0, run_optical_flow=True)

    vis_single, sak_single = analyze_anime_visual_and_sakuga(vid, sample_fps=5.0, run_optical_flow=True)

    assert vis_single.frames_scanned == vis_solo.frames_scanned
    assert vis_single.flash_timestamps == vis_solo.flash_timestamps
    assert len(vis_single.impact_markers) == len(vis_solo.impact_markers)
    assert len(vis_single.lighting_bursts) == len(vis_solo.lighting_bursts)

    assert sak_single.frames_scanned == sak_solo.frames_scanned
    assert len(sak_single.action_windows) == len(sak_solo.action_windows)
    for w1, w2 in zip(sak_single.action_windows, sak_solo.action_windows):
        assert abs(w1.sakuga_motion_score - w2.sakuga_motion_score) <= 0.02
    assert sak_single.optical_flow_windows_refined == sak_solo.optical_flow_windows_refined
