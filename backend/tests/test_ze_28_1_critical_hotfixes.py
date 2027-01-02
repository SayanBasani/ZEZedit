"""
ZE-28.1 Regression Suite: Critical Data-Loss & Desync Hotfixes
Verifies:
1. analysis_pipeline.py imports (Callable, sqlite3), telemetry persistence via update(), & _clone_analysis_run FK remapping + narrative tables.
2. api/v1/voice_studio.py Dict/Any type hints resolve cleanly.
3. caption_engine.py ASS v4+ karaoke PrimaryColour/SecondaryColour polarity + font_weight obedience.
4. music_analyzer.py major_minor_balance preservation with mood hints + normalized drop comparison.
5. creative_style_planner.py hook window preservation, language forwarding, and diversity rebuild preserving VFX/ramps/transitions.
6. editing_plan_compiler.py xfade transition overlap time mapping on overlays/SFX/total_dur.
7. export_song_swap_service.py single-pass music loudnorm + alimiter (no double loudnorm on base stem).
"""

import inspect
import json
import sqlite3
import typing
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.migrator import run_migrations
from app.models.export import CaptionConfig
from app.models.timeline import (
    CaptionAnimationPreset,
    ClipType,
    ContentProps,
    TimelineClip,
    TrackType,
)
from app.services.analysis_pipeline import VideoAnalysisPipeline, _heartbeat_ticker
from app.services.caption_engine import CaptionEngine, hex_to_ass_color
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.editing_plan_compiler import (
    CreativeEditingPlan,
    EditingPlanCompiler,
    EditingPlanSfxEvent,
    EditingPlanSegment,
    EditingPlanTextOverlay,
)
from app.services.music_analyzer import BeatDropEvent, MusicAnalyzerService, analyze_pcm_signal
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.api.v1 import voice_studio as voice_studio_api


def _setup_db(tmp_path: Path) -> tuple[Settings, StorageLayout]:
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(layout.db_file, migrations_dir, layout.backups)
    settings = Settings(app_name="ZezEditZE28_1", environment="testing", storage_root=storage_root)
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('proj_28', 'ZE28 Project', 'proj_28', datetime('now'), datetime('now'))"
        )
        conn.execute(
            "INSERT OR IGNORE INTO media_assets "
            "(id, project_id, original_filename, storage_path, media_type, duration_seconds, availability_status, created_at, updated_at) "
            "VALUES ('med_src', 'proj_28', 'src.mp4', ?, 'video', 60.0, 'available', datetime('now'), datetime('now'))",
            (str(layout.media / "src.mp4"),),
        )
        conn.execute(
            "INSERT OR IGNORE INTO media_assets "
            "(id, project_id, original_filename, storage_path, media_type, duration_seconds, availability_status, created_at, updated_at) "
            "VALUES ('med_dup', 'proj_28', 'dup.mp4', ?, 'video', 60.0, 'available', datetime('now'), datetime('now'))",
            (str(layout.media / "dup.mp4"),),
        )
        conn.execute(
            "INSERT OR IGNORE INTO media_assets "
            "(id, project_id, original_filename, storage_path, media_type, duration_seconds, availability_status, created_at, updated_at) "
            "VALUES ('med_sfx', 'proj_28', 'hit.wav', ?, 'audio', 1.0, 'available', datetime('now'), datetime('now'))",
            (str(layout.media / "hit.wav"),),
        )
    return settings, layout


def test_ze28_1_type_hints_and_imports_resolve():
    hints_hb = typing.get_type_hints(_heartbeat_ticker)
    assert "last_progress_check" in hints_hb
    hints_clone = typing.get_type_hints(VideoAnalysisPipeline._clone_analysis_run)
    assert "conn" in hints_clone
    hints_3d = typing.get_type_hints(voice_studio_api.render_avatar_3d)
    assert "payload" in hints_3d


def test_ze28_1_analysis_telemetry_preserved_and_clone_remaps_fks(tmp_path: Path):
    settings, layout = _setup_db(tmp_path)
    src = inspect.getsource(VideoAnalysisPipeline.execute_analysis)
    assert "stage_details.update({" in src
    assert "stage_details = {\n                \"stage\": \"completed\"" not in src

    pipeline = VideoAnalysisPipeline(settings=settings, db_path=layout.db_file)
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, progress_pct, current_stage, stage_details_json, created_at, updated_at) "
            "VALUES ('run_src', 'proj_28', 'med_src', 'completed', 100.0, 'completed', ?, datetime('now'), datetime('now'))",
            (json.dumps({"anime_action_telemetry": {"flash_timestamps": [1.5, 3.2]}}),),
        )
        conn.execute(
            "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, created_at) "
            "VALUES ('sc_old_0', 'run_src', 'med_src', 0, 0.0, 5.0, 2.5, datetime('now'))"
        )
        conn.execute(
            "INSERT INTO sampled_frames (id, analysis_run_id, media_asset_id, timestamp, frame_path, scene_id, width, height, created_at) "
            "VALUES ('fr_old_0', 'run_src', 'med_src', 2.5, 'f.jpg', 'sc_old_0', 320, 180, datetime('now'))"
        )
        conn.execute(
            "INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, frame_id, category, description, provider_model, confidence, created_at) "
            "VALUES ('ob_old_0', 'run_src', 'med_src', 2.5, 'fr_old_0', 'action', 'slash', 'qwen', 0.9, datetime('now'))"
        )
        conn.execute(
            "INSERT INTO scene_narrative_metadata (id, analysis_run_id, media_asset_id, scene_id, scene_index, start_time, end_time, created_at) "
            "VALUES ('nm_old_0', 'run_src', 'med_src', 'sc_old_0', 0, 0.0, 5.0, datetime('now'))"
        )
        conn.execute(
            "INSERT INTO narrative_characters (id, analysis_run_id, media_asset_id, character_key, created_at) "
            "VALUES ('nc_old_0', 'run_src', 'med_src', 'hero_1', datetime('now'))"
        )
        conn.execute(
            "INSERT INTO narrative_scene_edges (id, analysis_run_id, media_asset_id, source_scene_index, target_scene_index, created_at) "
            "VALUES ('ne_old_0', 'run_src', 'med_src', 0, 1, datetime('now'))"
        )

        new_run_id = pipeline._clone_analysis_run(
            conn, "run_src", "med_dup", "proj_28", None, "sig_1", "balanced", {}
        )
        new_sc_id = conn.execute("SELECT id FROM video_scenes WHERE analysis_run_id = ?", (new_run_id,)).fetchone()[0]
        fr_row = conn.execute("SELECT id, scene_id FROM sampled_frames WHERE analysis_run_id = ?", (new_run_id,)).fetchone()
        ob_frame = conn.execute("SELECT frame_id FROM visual_observations WHERE analysis_run_id = ?", (new_run_id,)).fetchone()[0]
        nm_scene = conn.execute("SELECT scene_id FROM scene_narrative_metadata WHERE analysis_run_id = ?", (new_run_id,)).fetchone()[0]
        nc_cnt = conn.execute("SELECT COUNT(*) FROM narrative_characters WHERE analysis_run_id = ?", (new_run_id,)).fetchone()[0]
        ne_cnt = conn.execute("SELECT COUNT(*) FROM narrative_scene_edges WHERE analysis_run_id = ?", (new_run_id,)).fetchone()[0]

    assert new_sc_id != "sc_old_0"
    assert fr_row[1] == new_sc_id
    assert ob_frame == fr_row[0]
    assert nm_scene == new_sc_id
    assert nc_cnt == 1
    assert ne_cnt == 1


def test_ze28_1_caption_karaoke_colors_and_font_weight(tmp_path: Path):
    cfg = CaptionConfig(
        mode="karaoke_highlight",
        text_color="#FFFFFF",
        highlight_color="#FFD700",
    )
    eng = CaptionEngine(cfg)
    out1 = tmp_path / "k1.ass"
    res1 = eng.generate_ass_file(
        [
            {
                "start_time": 0.0,
                "end_time": 2.0,
                "text": "Hello world",
                "words": [
                    {"word": "Hello", "start": 0.0, "end": 0.8},
                    {"word": "world", "start": 0.8, "end": 1.6},
                ],
            }
        ],
        clip_start_time=0.0,
        clip_end_time=2.0,
        output_file_path=out1,
    )
    txt1 = res1.read_text(encoding="utf-8")
    pri = hex_to_ass_color("#FFFFFF", alpha=0)
    hi = hex_to_ass_color("#FFD700", alpha=0)
    # PrimaryColour must be highlight, SecondaryColour must be base text for ASS \k
    assert f",{hi},{pri}," in txt1

    out2 = tmp_path / "k2.ass"
    clip = TimelineClip(
        id="c1",
        timeline_id="tl_1",
        track_id="t1",
        clip_type=ClipType.CAPTION,
        name="cap",
        timeline_start=0.0,
        timeline_end=2.0,
        duration=2.0,
        source_in=0.0,
        created_at="2026-12-28T00:00:00Z",
        updated_at="2026-12-28T00:00:00Z",
        content_props=ContentProps(
            text="Hello world",
            color="#FFFFFF",
            highlight_color="#00FF00",
            font_weight="regular",
            animation_preset=CaptionAnimationPreset.KARAOKE_HIGHLIGHT,
            words=[
                {"word": "Hello", "start": 0.0, "end": 0.8},
                {"word": "world", "start": 0.8, "end": 1.6},
            ],
        ),
    )
    res2 = eng.generate_ass_file_from_timeline_clips([clip], out2)
    txt2 = res2.read_text(encoding="utf-8")
    hi2 = hex_to_ass_color("#00FF00", alpha=0)
    assert f",{hi2},{pri}," in txt2
    # Regular weight must emit Bold=0 instead of hardcoded -1
    assert ",0,0,0,0,100,100," in txt2


def test_ze28_1_music_analyzer_drop_comparator_and_major_minor_key():
    import numpy as np

    sr = 22050
    t = np.linspace(0, 4.0, sr * 4, endpoint=False, dtype=np.float32)
    sig = 0.2 * np.sin(2 * np.pi * 220.0 * t)
    res = analyze_pcm_signal(sig, sample_rate=sr)
    assert "major_minor_balance" in res
    src = inspect.getsource(MusicAnalyzerService.analyze_track)
    assert "major_minor_balance=" in src
    src_pcm = inspect.getsource(analyze_pcm_signal)
    assert "if norm_jump > drops[-1].strength:" in src_pcm


def test_ze28_1_planner_preserves_hook_window_and_language_and_effects():
    req = CreativeGenerateRequest(
        project_id="proj_28",
        media_asset_ids=["med_src"],
        primary_style_id="action_music_sync",
        language="hi",
    )
    assert req.language == "hi"
    src = inspect.getsource(CoreStylePlannerService.generate)
    assert "music_start_time=m_start" in src
    assert "music_end_time=m_end" in src
    assert "language=eff_script_lang" in src
    assert "r_seg.effects_override = dict(tmpl.effects_override)" in src
    assert "r_seg.speed_segments = [sp.model_copy() for sp in tmpl.speed_segments]" in src


def test_ze28_1_compiler_maps_overlay_and_sfx_onto_overlapped_time(tmp_path: Path):
    settings, layout = _setup_db(tmp_path)
    compiler = EditingPlanCompiler(settings=settings, db_path=layout.db_file)
    style_cfg = StyleRegistry().resolve(StyleResolutionRequest(primary_style_id="cinematic_mood"))
    plan = CreativeEditingPlan(
        project_id="proj_28",
        media_asset_id="med_src",
        title="Overlap Sync Test",
        style=style_cfg,
        segments=[
            EditingPlanSegment(source_media_id="med_src", source_in=0.0, source_out=4.0),
            EditingPlanSegment(
                source_media_id="med_src",
                source_in=10.0,
                source_out=14.0,
                transition_in="fade",
                transition_duration_sec=0.5,
            ),
        ],
        sfx_events=[
            EditingPlanSfxEvent(media_asset_id="med_sfx", timeline_start=5.0, duration=0.5, label="boom")
        ],
        text_overlays=[
            EditingPlanTextOverlay(text="MID", timeline_start=5.0, duration=1.0)
        ],
        total_duration_seconds=8.0,
    )
    compiled_plan, timeline = compiler.compile_to_timeline(plan, save_plan=False)
    # 4.0 + 4.0 - 0.5 xfade overlap = 7.5s effective duration
    assert abs(compiled_plan.total_duration_seconds - 7.5) < 0.05
    sfx_clip = next(c for tr in timeline.tracks for c in tr.clips if c.name == "boom")
    ov_clip = next(c for tr in timeline.tracks for c in tr.clips if "MID" in (c.name or "") or (getattr(c.content_props, "text", "") == "MID"))
    assert abs(sfx_clip.timeline_start - 4.5) < 0.05
    assert abs(ov_clip.timeline_start - 4.5) < 0.05


def test_ze28_1_song_swap_avoids_double_loudnorm():
    from app.services.export_song_swap_service import ExportSongSwapService

    src = inspect.getsource(ExportSongSwapService.swap_song)
    assert "alimiter=limit=0.84:level=disabled[a_out]" in src
    assert "amix=inputs=2:normalize=0,loudnorm=" not in src
