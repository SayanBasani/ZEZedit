"""ZE-28.5 Verification: Non-Repeating Micro-Cuts, Beat-Locked Speed Integration,
Media-Duration Clamping, Recommended Duration Defaults, Stratified >200-Scene Pool Balance
& Rich Fallback Signal Synthesis.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
from pathlib import Path

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.advanced_visual_planner import apply_velocity_ramps_to_segments
from app.services.beat_sync_planner import (
    BeatSyncClipInput,
    match_clips_to_music_sections,
    solve_beat_locked_source_duration,
)
from app.services.content_style_planner import (
    plan_comedy_meme,
    plan_sports_or_gaming,
    plan_transcript_or_educational,
)
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.editing_plan_compiler import EditingPlanSegment
from app.services.music_analyzer import BeatDropEvent, MusicSection, MusicTrackAnalysis
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.services.universal_moment_index import MomentIndexEntry
from app.services.viral_style_planner import _build_micro_segments, _expand_micro_candidates


def _setup_env(tmp_path: Path) -> tuple[Settings, Path]:
    storage = tmp_path / "storage"
    settings = Settings(storage_root=storage)
    layout = StorageLayout.from_root(storage)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parents[1] / "migrations", layout.backups)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p_285', 'ZE-28.5', 'p_285', ?, ?)",
            (now, now),
        )
        conn.commit()
    return settings, layout.db_file


def _make_music_analysis(bpm: float = 100.0, duration: float = 12.0) -> MusicTrackAnalysis:
    step = 60.0 / bpm
    beats = [round(i * step, 3) for i in range(int(duration / step) + 1) if i * step <= duration]
    return MusicTrackAnalysis(
        id="ma_285",
        music_track_id="mt_285",
        media_asset_id="aud_285",
        duration_seconds=duration,
        bpm=bpm,
        beats=beats,
        downbeats=beats[::4],
        drops=[BeatDropEvent(timestamp=beats[4], strength=0.95, pre_drop_energy=0.25, post_drop_energy=0.95)],
        energy_curve=[0.85] * max(1, int(duration * 2)),
        sections=[
            MusicSection(label="drop", start_time=0.0, end_time=duration, duration=duration, avg_energy=0.85, peak_energy=0.95)
        ],
    )


def test_non_repeating_micro_cuts_carve_fresh_peak_subwindows():
    # 10 beat slots over 2 long clips (each 10s with multiple impact peaks) -> ZERO repeated slices!
    analysis = _make_music_analysis(bpm=100.0, duration=8.0)  # 0.6s beat spacing
    clips = [
        BeatSyncClipInput(
            source_media_id="v1",
            source_in=0.0,
            source_out=10.0,
            label="Fight A",
            motion_score=0.92,
            peak_offsets_sec=[1.2, 4.0, 6.8, 8.9],
        ),
        BeatSyncClipInput(
            source_media_id="v1",
            source_in=12.0,
            source_out=22.0,
            label="Fight B",
            motion_score=0.88,
            peak_offsets_sec=[0.8, 3.5, 6.2, 9.0],
        ),
    ]
    _ms, _me, segs = match_clips_to_music_sections(
        clips,
        analysis,
        music_start_time=0.0,
        music_end_time=6.0,
        target_duration_sec=6.0,
        style_energy="explosive",
        beat_sensitivity=0.95,
        cut_density="micro",
    )
    assert len(segs) >= 8
    # Verify NO segment fell back to repeating and NO two segments overlap on the same asset
    assert all(not s.metadata.get("reused_fallback", False) for s in segs)
    ordered = sorted((s.source_in, s.source_out) for s in segs)
    for (a0, a1), (b0, b1) in zip(ordered, ordered[1:]):
        assert b0 >= a1 - 0.03, f"Found overlapping micro-cut slices: ({a0}, {a1}) vs ({b0}, {b1})"


def test_beat_locked_speed_solver_for_constant_velocity_and_sports_slowmo():
    # 1. Pure formula check
    assert abs(solve_beat_locked_source_duration(1.0, speed=0.72) - 0.72) < 1e-3
    assert abs(
        solve_beat_locked_source_duration(1.0, speed_fractions=[(0.0, 0.5, 2.0), (0.5, 1.0, 0.5)]) - 0.8
    ) < 1e-3
    assert abs(
        solve_beat_locked_source_duration(
            1.0, speed_fractions=[(0.0, 0.5, 2.0), (0.5, 1.0, 0.5)], timeline_integral=True
        )
        - 1.25
    ) < 1e-3

    # 2. match_clips_to_music_sections with twixtor 0.72x slow-mo stays beat-locked
    analysis = _make_music_analysis(bpm=100.0, duration=8.0)
    clips = [
        BeatSyncClipInput(source_media_id="v1", source_in=0.0, source_out=6.0, motion_score=0.8),
        BeatSyncClipInput(source_media_id="v1", source_in=8.0, source_out=14.0, motion_score=0.75),
    ]
    _ms, _me, tw_segs = match_clips_to_music_sections(
        clips,
        analysis,
        music_start_time=0.0,
        music_end_time=4.8,
        target_duration_sec=4.8,
        cut_density="micro",
        target_speed=0.72,
    )
    assert len(tw_segs) >= 6
    for s in tw_segs:
        slot_dur = s.metadata["slot_duration_sec"]
        assert abs(s.speed - 0.72) < 0.01
        assert abs(s.timeline_duration - slot_dur) <= 0.02

    # 3. velocity_edit ramps preserve exact beat-locked timeline duration
    vel_input = [
        EditingPlanSegment(
            source_media_id="v1",
            source_in=2.0,
            source_out=3.2,
            metadata={"beat_locked": True, "slot_duration_sec": 1.2, "on_drop": True},
        )
    ]
    ramped = apply_velocity_ramps_to_segments(
        vel_input,
        slow_mo_intensity=0.8,
        speed_up_intensity=0.7,
        preserve_beat_duration=True,
        media_durations={"v1": 20.0},
    )
    assert len(ramped[0].speed_segments) == 7
    assert abs(ramped[0].timeline_duration - 1.2) <= 0.025

    # 4. sports_highlight slow-mo replay on peak stays exact on beat slot
    reg = StyleRegistry()
    sp_style = reg.resolve(StyleResolutionRequest(primary_style_id="sports_highlight"))
    pool = [
        MomentIndexEntry(
            id=f"sp_{i}",
            media_asset_id="v_sp",
            analysis_run_id="r1",
            scene_index=i,
            start_time=float(i * 6.0),
            end_time=float(i * 6.0 + 4.5),
            duration=4.5,
            motion_score=0.9 - i * 0.05,
            camera_shot="wide",
            character_count=2,
            interaction_mode="action",
            actions={"sports_play": 0.9},
        )
        for i in range(4)
    ]
    sp_music = _make_music_analysis(bpm=60.0, duration=10.0)  # 1.0s beats so src_d >= 0.8s
    _ms, _me, sp_segs = plan_sports_or_gaming(
        pool,
        sp_style,
        sp_music,
        is_gaming=False,
        slow_mo_on_peak=True,
        target_duration_sec=6.0,
        music_start_time=0.0,
        music_end_time=6.0,
        cut_density="high",
    )
    ramped_sp = [s for s in sp_segs if s.speed_segments]
    assert len(ramped_sp) == 1
    assert abs(ramped_sp[0].timeline_duration - ramped_sp[0].metadata["slot_duration_sec"]) <= 0.03


def test_twixtor_without_music_prevents_duration_overrun_and_non_overlapping_expand():
    ranked = [
        MomentIndexEntry(
            id="tw_1",
            media_asset_id="v_tw",
            analysis_run_id="r1",
            scene_index=0,
            start_time=0.0,
            end_time=8.0,
            duration=8.0,
            motion_score=0.7,
            camera_shot="wide",
            character_count=0,
            interaction_mode="scenery",
            flash_timestamps=[2.0, 5.5],
        )
    ]
    wins = _expand_micro_candidates(ranked, target_duration_sec=3.0, clip_len_sec=0.58)
    assert len(wins) >= 4
    spans = sorted((w[1], w[2]) for w in wins)
    for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
        assert b0 >= a1 - 0.04, f"Overlapping _expand_micro_candidates windows: {(a0, a1)} vs {(b0, b1)}"

    _ms, _me, segs = _build_micro_segments(
        ranked,
        media_paths={},
        ffmpeg_path="ffmpeg",
        music_analysis=None,
        music_start_time=None,
        music_end_time=None,
        target_duration_sec=3.0,
        clip_len_sec=0.58,
        beat_sensitivity=0.8,
        label_prefix="Scenic",
        base_vfx={"glow_intensity": 0.55, "smooth_slowmo": True},
        flash_every=0,
        speed=0.72,
    )
    assert len(segs) >= 4
    for s in segs:
        assert abs(s.speed - 0.72) < 0.01
        # Must NOT overrun +38.9% (0.58 / 0.72 = 0.806s) — should stay ~0.58s!
        assert abs(s.timeline_duration - 0.58) <= 0.04


def test_content_planners_clamp_media_duration_and_merge_adjacent_transcript(tmp_path: Path):
    settings, db_path = _setup_env(tmp_path)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, proxy_status, created_at, updated_at
            ) VALUES ('v_short', 'p_285', 'short.mp4', 'short.mp4', 0, 'video', 1000, 5.0, 640, 360, 24.0, 'h264', 'aac', 'available', 'extracted', 'none', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('r_s', 'p_285', 'v_short', 'completed', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, speaker_label, text, segment_ids_json, turn_type, created_at)
            VALUES
            ('t1', 'r_s', 'v_short', 0.5, 2.0, 'S1', 'Wait bro that was hilarious!', '[]', 'statement', ?),
            ('t2', 'r_s', 'v_short', 2.08, 4.95, 'S1', 'Seriously no way it ended like that.', '[]', 'statement', ?)
            """,
            (now, now),
        )
        conn.commit()

    reg = StyleRegistry()
    comedy_segs = plan_comedy_meme(
        db_path,
        ["v_short"],
        [],
        reg.resolve(StyleResolutionRequest(primary_style_id="comedy_meme")),
        preserve_setup_sec=1.0,
        target_duration_sec=10.0,
    )
    assert comedy_segs
    assert all(s.source_out <= 5.001 for s in comedy_segs), f"Overshot 5.0s media duration: {comedy_segs}"

    tr_segs = plan_transcript_or_educational(
        db_path,
        ["v_short"],
        [],
        reg.resolve(StyleResolutionRequest(primary_style_id="transcript_based")),
        is_educational=False,
        target_duration_sec=10.0,
    )
    # Adjacent 0.08s gap merges into a single smooth segment without jagged micro-jump
    assert len(tr_segs) == 1
    assert tr_segs[0].source_out <= 5.001


def test_recommended_duration_stratified_pool_balance_and_fallback_signals(tmp_path: Path):
    settings, db_path = _setup_env(tmp_path)
    planner = CoreStylePlannerService(settings=settings, db_path=db_path)

    # 1. Stratified pool balancing across >240 scenes (250 high-action + 60 dialogue + 60 sad/scenic)
    large_pool: list[MomentIndexEntry] = []
    for i in range(250):
        large_pool.append(
            MomentIndexEntry(
                id=f"act_{i}", media_asset_id="v_ep", analysis_run_id="r", scene_index=i,
                start_time=float(i * 2), end_time=float(i * 2 + 1.8), duration=1.8,
                motion_score=0.95, camera_shot="wide", character_count=0,
                interaction_mode="action", actions={"physical_action_combat": 0.9},
                relevance_score=0.95,
            )
        )
    for i in range(60):
        large_pool.append(
            MomentIndexEntry(
                id=f"dlg_{i}", media_asset_id="v_ep", analysis_run_id="r", scene_index=250 + i,
                start_time=float((250 + i) * 2), end_time=float((250 + i) * 2 + 1.8), duration=1.8,
                motion_score=0.12, camera_shot="medium", character_count=2,
                interaction_mode="dialogue", relevance_score=0.15,
            )
        )
    for i in range(60):
        large_pool.append(
            MomentIndexEntry(
                id=f"emo_{i}", media_asset_id="v_ep", analysis_run_id="r", scene_index=310 + i,
                start_time=float((310 + i) * 2), end_time=float((310 + i) * 2 + 1.8), duration=1.8,
                motion_score=0.20, camera_shot="close", character_count=1,
                interaction_mode="scenery", emotions={"sadness": 0.85, "nostalgia": 0.7},
                relevance_score=0.20,
            )
        )
    balanced = planner._balance_moment_pool(large_pool, max_pool=240)
    assert len(balanced) == 240
    assert sum(1 for m in balanced if m.id.startswith("act_")) >= 60
    assert sum(1 for m in balanced if m.id.startswith("dlg_")) >= 50
    assert sum(1 for m in balanced if m.id.startswith("emo_")) >= 50

    # 2. Fallback video_scenes signal synthesis + StyleDefaults.recommended_duration_sec honored when unset
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, proxy_status, created_at, updated_at
            ) VALUES ('v_fb', 'p_285', 'ep.mp4', 'ep.mp4', 0, 'video', 1000, 60.0, 640, 360, 24.0, 'h264', 'aac', 'available', 'extracted', 'none', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, stage_details_json, created_at, updated_at) VALUES ('r_fb', 'p_285', 'v_fb', 'completed', ?, ?, ?)",
            (
                json.dumps({"audio_prosody": [{"start_time": 0.0, "end_time": 4.0, "energy": 0.82}]}),
                now,
                now,
            ),
        )
        for idx in range(25):
            st = float(idx * 2.2)
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, 'r_fb', 'v_fb', ?, ?, ?, ?, ?, ?)
                """,
                (f"vsc_{idx}", idx, st, st + 2.0, st + 1.0, 0.72 if idx % 2 == 0 else 0.22, now),
            )
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, confidence, words_json, created_at)
            VALUES ('ts_fb', 'r_fb', 'v_fb', 2.2, 4.0, 'I promise I will never give up!', 'en', 0.9, '[]', ?)
            """,
            (now,),
        )
        conn.commit()

    fb_pool = planner._load_moment_pool(["v_fb"])
    assert len(fb_pool) == 25
    assert any(m.actions.get("physical_action_combat", 0.0) > 0.5 for m in fb_pool)
    assert any(m.emotions.get("determination", 0.0) > 0.4 and m.interaction_mode == "dialogue" for m in fb_pool)

    # Unset target_duration_sec -> sfx_amv_flash honors recommended_duration_sec=14.0 (NOT default 30.0!)
    res = planner.generate(
        CreativeGenerateRequest(
            project_id="p_285",
            media_asset_ids=["v_fb"],
            primary_style_id="sfx_amv_flash",
            avoid_prior_segments=False,
            compile_timeline=False,
            save_to_db=False,
        )
    )
    assert 10.0 <= res.plan.total_duration_seconds <= 18.0, (
        f"Expected ~14s recommended duration for sfx_amv_flash, got {res.plan.total_duration_seconds}s"
    )
