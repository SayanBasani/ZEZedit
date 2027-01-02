"""Regression tests for real-world audio & music hook bugs reported on 2027-01-01.

Verifies:
1. Music-only styles (e.g., beat_sync, aura_sigma_freeze, twixtor_scenic_aesthetic) fall back
   to preserving original video audio when NO music & NO voiceover are attached (never mute).
2. Short AI hooks (e.g., 3.2s peak [152.37, 155.60] on a 20s video) expand continuously from
   the hook start across target_duration_sec instead of looping a 3-second snippet repeatedly
   or truncating a montage down to 3.2s.
3. Short hook windows near the end of a track shift start earlier to stay continuous.
4. EditingPlanCompiler expands bgm_src_out up to the actual media file duration so BGM plays
   straight through (zero repetitive aloop when the full song file is long enough).
"""

from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.timeline import TrackSubtype
from app.services.editing_plan_compiler import (
    CreativeEditingPlan,
    EditingPlanCompiler,
    EditingPlanSegment,
)
from app.services.music_analyzer import MusicTrackAnalysis
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.services.viral_assets_service import _select_best_hook_window


def _make_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    return Settings(storage_root=str(storage_root)), layout.db_file


def test_short_ai_hook_expands_continuously_instead_of_looping():
    class _Hook:
        id = "hk_ai_short"
        start_time = 152.37
        end_time = 155.60  # 3.23s peak (exact case from live DB 2027-01-01)
        mood_tag = "action"
        source = "ai"
        is_pinned = False
        prompt_note = "drop"
        label = "Hook 1 (Drop Peak)"
        energy_score = 0.95

    analysis = MusicTrackAnalysis(
        id="ma_1",
        music_track_id="mus_1",
        media_asset_id="med_1",
        duration_seconds=200.0,
        bpm=128.0,
        recommendations={},
    )
    hs, he, *_ = _select_best_hook_window(
        hooks=[_Hook()],
        analysis=analysis,
        target_mood="action",
        target_duration_sec=20.0,
        rec_key="high",
        context_tokens=set(),
    )
    assert hs == pytest.approx(152.37, abs=0.02)
    assert he == pytest.approx(172.37, abs=0.02)
    assert (he - hs) >= 19.9

    # Hook near end of track shifts start earlier so duration stays full without wrapping
    class _LateHook(_Hook):
        start_time = 195.0
        end_time = 198.0

    hs2, he2, *_ = _select_best_hook_window(
        hooks=[_LateHook()],
        analysis=analysis,
        target_mood="action",
        target_duration_sec=20.0,
        rec_key="high",
        context_tokens=set(),
    )
    assert he2 == pytest.approx(200.0, abs=0.02)
    assert hs2 == pytest.approx(180.0, abs=0.02)
    assert (he2 - hs2) >= 19.9


@pytest.mark.parametrize("style_id", ["beat_sync", "aura_sigma_freeze", "twixtor_scenic_aesthetic"])
def test_music_only_style_without_music_preserves_original_audio(tmp_path: Path, style_id: str):
    settings, db_path = _make_env(tmp_path)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'AudioTest', 'p1', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, proxy_status, created_at, updated_at
            ) VALUES ('v1', 'p1', 'ep.mp4', 'media/p1/ep.mp4', 0, 'video', 1024, 60.0, 1280, 720, 24.0, 'h264', 'aac', 'available', 'extracted', 'none', ?, ?)
            """,
            (now, now),
        )
        conn.commit()

    reg = StyleRegistry()
    style_cfg = reg.resolve(StyleResolutionRequest(primary_style_id=style_id))
    assert style_cfg.preserve_original_audio is False  # confirm style defaults to music_only

    plan = CreativeEditingPlan(
        id=f"plan_{style_id}",
        project_id="p1",
        media_asset_id="v1",
        title=f"No Music {style_id}",
        style=style_cfg,
        segments=[EditingPlanSegment(source_media_id="v1", source_in=1.0, source_out=5.0, label="Clip 1", volume=1.0)],
        music_media_id=None,
        canvas_width=720,
        canvas_height=1280,
        fps=24,
        total_duration_seconds=4.0,
    )
    compiler = EditingPlanCompiler(settings=settings, db_path=db_path)
    _, tl = compiler.compile_to_timeline(plan, save_plan=False)

    src_audio_tracks = [t for t in tl.tracks if t.track_subtype == TrackSubtype.SOURCE_AUDIO]
    assert src_audio_tracks and len(src_audio_tracks[0].clips) == 1, f"{style_id} dropped original audio!"
    assert src_audio_tracks[0].clips[0].volume > 0.0


def test_compiler_plays_full_song_continuously_instead_of_repeating_short_hook(tmp_path: Path):
    settings, db_path = _make_env(tmp_path)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'SongCont', 'p1', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, proxy_status, created_at, updated_at
            ) VALUES
            ('v1', 'p1', 'ep.mp4', 'media/p1/ep.mp4', 0, 'video', 1024, 60.0, 1280, 720, 24.0, 'h264', 'aac', 'available', 'extracted', 'none', ?, ?),
            ('m1', 'p1', 'song.mp3', 'media/p1/song.mp3', 0, 'audio', 2048, 180.0, NULL, NULL, NULL, NULL, 'mp3', 'available', 'extracted', 'none', ?, ?)
            """,
            (now, now, now, now),
        )
        conn.commit()

    reg = StyleRegistry()
    style_cfg = reg.resolve(StyleResolutionRequest(primary_style_id="velocity_edit"))
    plan = CreativeEditingPlan(
        id="plan_cont",
        project_id="p1",
        media_asset_id="v1",
        title="Velocity Continuous Song",
        style=style_cfg,
        segments=[EditingPlanSegment(source_media_id="v1", source_in=0.0, source_out=16.0, label="Clip")],
        music_media_id="m1",
        music_start_time=152.37,
        music_end_time=155.60,  # Short 3.23s hook on a 180s song!
        music_volume=0.45,
        canvas_width=720,
        canvas_height=1280,
        fps=24,
        total_duration_seconds=16.0,
    )
    compiler = EditingPlanCompiler(settings=settings, db_path=db_path)
    _, tl = compiler.compile_to_timeline(plan, save_plan=False)
    bgm_tr = next(t for t in tl.tracks if t.track_subtype == TrackSubtype.BGM)
    clip = bgm_tr.clips[0]
    assert clip.duration == pytest.approx(16.0, abs=0.05)
    assert clip.source_in == pytest.approx(152.37, abs=0.05)
    assert clip.source_out == pytest.approx(168.37, abs=0.05)
