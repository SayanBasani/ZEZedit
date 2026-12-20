"""End-to-end validation test for MMNME v2 (Tasks 4.1-4.6): real MP4 + audio -> analysis -> Re-ID -> graph -> montage -> FFmpeg render."""

import asyncio
import math
import shutil
import sqlite3
import struct
import subprocess
import uuid
import wave
from pathlib import Path
from typing import Tuple

import cv2
import numpy as np
import pytest

from app.core.config import Settings, PROJECT_ROOT
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import RenderExportRequest
from app.services.analysis_pipeline import VideoAnalysisPipeline
from app.services.export_service import ExportService
from app.services.highlight_discovery import HighlightDiscoveryEngine
from app.services.speech_segmentation import NormalizedSegment
from app.services.transcription import TranscriptionResult


def _draw_actor(img: np.ndarray, cx: int, cy: int, torso_bgr: Tuple[int, int, int]) -> None:
    cv2.ellipse(img, (cx, cy), (22, 26), 0, 0, 360, (145, 168, 215), -1)
    cv2.circle(img, (cx - 7, cy - 4), 3, (35, 35, 45), -1)
    cv2.circle(img, (cx + 7, cy - 4), 3, (35, 35, 45), -1)
    cv2.line(img, (cx - 6, cy + 10), (cx + 6, cy + 10), (50, 50, 95), 2)
    cv2.rectangle(img, (cx - 32, cy + 28), (cx + 32, cy + 120), torso_bgr, -1)


def _create_multi_scene_movie(mp4_path: Path, ffmpeg_bin: str) -> None:
    raw_vid = mp4_path.parent / "raw_video.mp4"
    raw_wav = mp4_path.parent / "raw_audio.wav"
    fps = 10
    total_sec = 24
    writer = cv2.VideoWriter(str(raw_vid), cv2.VideoWriter_fourcc(*"mp4v"), float(fps), (420, 240))

    blue = (210, 80, 30)
    green = (40, 195, 55)
    red = (45, 45, 225)

    try:
        for f in range(total_sec * fps):
            t = f / float(fps)
            shift = (f % 6) * 2
            if t < 5.0:
                # Scene 0: Duo Alpha + Beta dramatic argument
                img = np.full((240, 420, 3), 24, dtype=np.uint8)
                _draw_actor(img, 120, 55 + shift, blue)
                _draw_actor(img, 300, 55, green)
            elif t < 9.0:
                # Scene 1: Silent dark corridor scenery (scene cut)
                img = np.full((240, 420, 3), 90, dtype=np.uint8)
                cv2.rectangle(img, (40, 30), (380, 210), (110, 110, 125), 3)
            elif t < 14.0:
                # Scene 2: Unrelated Comedy subplot (Gamma)
                img = np.full((240, 420, 3), 185, dtype=np.uint8)
                _draw_actor(img, 210, 58 + shift, red)
            elif t < 19.0:
                # Scene 3: Silent Solo Alpha walking (no dialogue!)
                img = np.full((240, 420, 3), 28, dtype=np.uint8)
                _draw_actor(img, 150 + (f % 10) * 6, 55, blue)
            else:
                # Scene 4: Non-contiguous Duo Alpha + Beta climax confrontation
                img = np.full((240, 420, 3), 22, dtype=np.uint8)
                _draw_actor(img, 125, 55 + shift, blue)
                _draw_actor(img, 295, 55, green)
            writer.write(img)
    finally:
        writer.release()

    # Build matching 16kHz WAV with intense audio during dramatic scenes 0 & 4, quiet during scenery 1 & silent 3
    sr = 16000
    samples: list[int] = []
    for i in range(total_sec * sr):
        t = i / float(sr)
        if t < 5.0 or t >= 19.0:
            amp, freq = 18000, 1200
        elif 9.0 <= t < 14.0:
            amp, freq = 9000, 520
        else:
            amp, freq = 200, 150
        samples.append(int(amp * math.sin(2 * math.pi * freq * t)))

    with wave.open(str(raw_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-i", str(raw_vid),
            "-i", str(raw_wav),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(mp4_path),
        ],
        check=True,
        capture_output=True,
    )


def test_full_mmnme_v2_pipeline_analysis_to_montage_export(tmp_path: Path, monkeypatch) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("ffmpeg/ffprobe not available")

    settings = Settings(storage_root=tmp_path, environment="test")
    layout = StorageLayout.from_root(tmp_path)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)

    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    media_rel = "e2e_movie.mp4"
    media_full = layout.media / media_rel
    _create_multi_scene_movie(media_full, ffmpeg_bin)
    media_storage_str = str(media_full)

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'E2E MMNME', 'e2e_sub', datetime('now'), datetime('now'))",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec, created_at, updated_at
            ) VALUES (?, ?, 'e2e_movie.mp4', ?, 0, ?, 24.0, 420, 240, 10.0, 'h264', 'aac', datetime('now'), datetime('now'))
            """,
            (asset_id, proj_id, media_storage_str, media_full.stat().st_size),
        )

    pipeline = VideoAnalysisPipeline(settings=settings, db_path=layout.db_file)
    pipeline.vision_analyzer._disabled = True  # Fast CPU deterministic strip fallback

    # Inject deterministic transcript segments aligned to Scenes 0, 2, 4 (leaving Scenes 1 & 3 silent)
    fake_tx = TranscriptionResult(
        detected_language="en",
        language_probability=0.98,
        duration_seconds=24.0,
        segments=[
            NormalizedSegment(0.4, 4.4, "Why did you steal the vault security ledger?!", "en", 0.95, [{"word": "Why", "start": 0.4, "end": 0.7}, {"word": "ledger?!", "start": 3.8, "end": 4.3}]),
            NormalizedSegment(9.5, 13.3, "Haha those comedy pancakes look hilarious today!", "en", 0.95, [{"word": "Haha", "start": 9.5, "end": 9.9}, {"word": "today!", "start": 12.8, "end": 13.2}]),
            NormalizedSegment(19.4, 23.4, "Because the security ledger proved your betrayal!", "en", 0.95, [{"word": "Because", "start": 19.4, "end": 19.9}, {"word": "betrayal!", "start": 22.8, "end": 23.3}]),
        ],
    )
    monkeypatch.setattr(pipeline.transcriber, "transcribe", lambda *a, **kw: fake_tx)

    run_id = pipeline.create_analysis_run(asset_id, project_id=proj_id, profile="balanced", force_reanalysis=True)
    run_res = asyncio.run(pipeline.execute_analysis(run_id))
    assert run_res["status"] == "completed"

    with sqlite3.connect(layout.db_file) as conn:
        snm_cnt = conn.execute("SELECT COUNT(*) FROM scene_narrative_metadata WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
        char_cnt = conn.execute("SELECT COUNT(*) FROM narrative_characters WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
        edge_cnt = conn.execute("SELECT COUNT(*) FROM narrative_scene_edges WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
    assert snm_cnt >= 3
    assert char_cnt >= 2
    assert edge_cnt >= 2

    # Discover coherent dramatic montage Shorts
    hd = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)
    cands = hd.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        creative_direction="dramatic",
        edit_mode="montage",
        story_mode="storyline",
        min_duration=6.0,
        max_duration=18.0,
        target_clip_count=2,
        use_ai_explanations=False,
    )
    assert len(cands) >= 1
    top = cands[0]
    assert top["edit_mode"] == "montage"
    assert top["ai_explanation"]["coherence_score"] >= 0.42
    # Must NOT include the unrelated comedy Scene 2 [9..14s] inside the dramatic vault thread!
    for seg in top["montage_segments"]:
        assert not (9.2 <= seg["start_time"] and seg["end_time"] <= 13.8), f"Unrelated comedy segment leaked into dramatic montage: {seg}"

    # Render real MP4 montage export with FFmpeg
    exp_svc = ExportService(settings=settings, db_path=layout.db_file)
    sub_exp = exp_svc.submit_export_job(
        project_id=proj_id,
        request=RenderExportRequest(
            candidate_id=top["id"],
            preset_id="shorts_reels_9_16",
            creative_direction="dramatic",
            include_captions=True,
        ),
        auto_dispatch=False,
    )
    render_res = exp_svc.execute_render_job(sub_exp["job_id"])
    assert render_res["status"] == "completed", f"Render failed: {render_res}"
    out_mp4 = Path(render_res["output_path"])
    assert out_mp4.exists() and out_mp4.stat().st_size > 2000

    probe = subprocess.run(
        [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(out_mp4)],
        capture_output=True, text=True, check=True,
    )
    assert float(probe.stdout.strip()) >= 5.0
