"""Tests for ZE-29.5: Scene-Type Classification & Per-Shot Effect Suitability Gate."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.advanced_visual_planner import apply_velocity_ramps_to_segments
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.editing_plan_compiler import EditingPlanSegment
from app.services.shot_suitability_engine import (
    annotate_segments_with_suitability,
    classify_shot_and_effect_suitability,
    compute_speech_density,
    enforce_effect_suitability_gate,
)
from app.services.universal_moment_index import (
    MomentIndexEntry,
    load_anime_action_telemetry,
    summarize_interval_anime_telemetry,
)


def _mk_moment(
    scene_index: int = 1,
    *,
    dur: float = 4.0,
    motion: float = 0.5,
    camera_shot: str = "medium",
    interaction_mode: str = "solo",
    character_count: int = 1,
    anime_action_score: float | None = 0.25,
    camera_pan_suspect: bool = False,
    flashes: list[float] | None = None,
    bursts: list[float] | None = None,
    audio_hits: list[float] | None = None,
    emotions: dict[str, float] | None = None,
    actions: dict[str, float] | None = None,
) -> MomentIndexEntry:
    st = float(scene_index * 10.0)
    return MomentIndexEntry(
        id=f"m_{scene_index}",
        media_asset_id="ep1",
        analysis_run_id="r1",
        scene_index=scene_index,
        start_time=st,
        end_time=st + dur,
        duration=dur,
        motion_score=motion,
        camera_shot=camera_shot,
        character_count=character_count,
        interaction_mode=interaction_mode,
        anime_action_score=anime_action_score,
        camera_pan_suspect=camera_pan_suspect,
        flash_timestamps=flashes or [],
        lighting_burst_timestamps=bursts or [],
        audio_impact_timestamps=audio_hits or [],
        emotions=emotions or {},
        actions=actions or {},
    )


def test_classify_all_six_canonical_shot_types():
    # (a) combat_sakuga_impact
    combat = _mk_moment(
        1, motion=0.88, camera_shot="medium", interaction_mode="action",
        anime_action_score=0.76, flashes=[11.2], audio_hits=[11.25],
        actions={"physical_action_combat": 0.85},
    )
    r_combat = classify_shot_and_effect_suitability(combat, speech_density=0.05)
    assert r_combat.shot_type == "combat_sakuga_impact"
    assert r_combat.allow_velocity_ramp is True
    assert r_combat.allow_flash is True
    assert r_combat.allow_shake is True
    assert r_combat.allow_optical_flow is True
    assert r_combat.duck_source_audio_in_ramp is True
    assert r_combat.exclude_from_action is False
    assert (r_combat.slow_valley_min_sec, r_combat.slow_valley_max_sec) == (0.35, 0.75)

    # (b) hero_reaction_closeup
    reaction = _mk_moment(
        2, motion=0.32, camera_shot="closeup", interaction_mode="solo",
        character_count=1, anime_action_score=0.32, emotions={"awe": 0.78},
    )
    r_react = classify_shot_and_effect_suitability(reaction, speech_density=0.10)
    assert r_react.shot_type == "hero_reaction_closeup"
    assert r_react.allow_slow_mo is True
    assert r_react.slow_mo_mode == "brief_reaction"
    assert (r_react.slow_valley_min_sec, r_react.slow_valley_max_sec) == (0.40, 0.60)
    assert r_react.allow_flash is False
    assert r_react.allow_shake is False
    assert r_react.allow_bw_freeze is True

    # (c) dialogue_static_talking
    talking = _mk_moment(
        3, motion=0.72, camera_shot="medium", interaction_mode="dialogue",
        character_count=2, anime_action_score=0.30,
    )
    r_talk = classify_shot_and_effect_suitability(talking, speech_density=0.82)
    assert r_talk.shot_type == "dialogue_static_talking"
    assert r_talk.exclude_from_action is True
    assert r_talk.allow_velocity_ramp is False
    assert r_talk.allow_slow_mo is False
    assert r_talk.allow_flash is False
    assert r_talk.allow_shake is False
    assert r_talk.recommended_speed == 1.0

    # (d) establishing_or_pan (pan suspect without visual hit AND calm wide shot)
    pan = _mk_moment(
        4, motion=0.84, camera_shot="wide", interaction_mode="scenery",
        anime_action_score=0.45, camera_pan_suspect=True,
    )
    r_pan = classify_shot_and_effect_suitability(pan, speech_density=0.0)
    assert r_pan.shot_type == "establishing_or_pan"
    assert r_pan.exclude_from_action is True
    assert r_pan.allow_velocity_ramp is False
    assert r_pan.allow_flash is False
    assert r_pan.allow_shake is False
    assert r_pan.allow_dissolve is True

    wide = _mk_moment(
        5, motion=0.22, camera_shot="establishing", interaction_mode="scenery",
        character_count=0, anime_action_score=0.12,
    )
    r_wide = classify_shot_and_effect_suitability(wide, speech_density=0.0)
    assert r_wide.shot_type == "establishing_or_pan"
    assert r_wide.exclude_from_action is True

    # (e) scenic_emotional_mood
    scenic = _mk_moment(
        6, motion=0.24, camera_shot="wide", interaction_mode="scenery",
        character_count=1, anime_action_score=0.18, emotions={"melancholy": 0.72},
    )
    r_scenic = classify_shot_and_effect_suitability(scenic, speech_density=0.0)
    assert r_scenic.shot_type == "scenic_emotional_mood"
    assert r_scenic.allow_slow_mo is True
    assert r_scenic.slow_mo_mode == "gentle_uniform"
    assert 0.75 <= r_scenic.recommended_speed <= 0.85
    assert r_scenic.allow_velocity_ramp is False
    assert r_scenic.allow_shake is False
    assert r_scenic.allow_dissolve is True

    # (f) rapid_montage_micro (<0.75s)
    r_micro = classify_shot_and_effect_suitability(combat, speech_density=0.0, slot_duration_sec=0.52)
    assert r_micro.shot_type == "rapid_montage_micro"
    assert r_micro.source_shot_type == "combat_sakuga_impact"
    assert r_micro.allow_velocity_ramp is False
    assert r_micro.allow_slow_mo is False
    assert r_micro.allow_flash is False
    assert r_micro.recommended_speed == 1.0


def test_velocity_ramps_and_effect_gate_enforce_per_shot_policies():
    combat = _mk_moment(1, motion=0.9, anime_action_score=0.80, flashes=[11.0])
    reaction = _mk_moment(2, camera_shot="closeup", emotions={"shock": 0.8}, anime_action_score=0.35)
    talking = _mk_moment(3, interaction_mode="dialogue", anime_action_score=0.22)
    pan = _mk_moment(4, camera_shot="wide", camera_pan_suspect=True, anime_action_score=0.40)
    scenic = _mk_moment(5, camera_shot="wide", interaction_mode="scenery", emotions={"calm": 0.75}, anime_action_score=0.15)
    pool = [combat, reaction, talking, pan, scenic]

    segs = [
        EditingPlanSegment(
            source_media_id="ep1", source_in=m.start_time, source_out=m.start_time + 2.2,
            metadata={"beat_locked": True, "slot_duration_sec": 2.2, "on_drop": True, "scene_index": m.scene_index},
        )
        for m in pool
    ]
    annotate_segments_with_suitability(segs, pool, {"ep1": [(30.0, 34.0)]}, respect_slot_micro=True)

    ramped = apply_velocity_ramps_to_segments(
        segs,
        slow_mo_intensity=0.8,
        speed_up_intensity=0.75,
        preserve_beat_duration=True,
        eased_curve=True,
        duck_source_audio_volume=0.08,
        apply_impact_vfx=True,
        enable_smooth_slowmo=True,
    )

    # combat -> 7-step ramp + flash/shake + ducked audio
    assert len(ramped[0].speed_segments) == 7
    assert ramped[0].effects_override["impact_flash_duration_sec"] == pytest.approx(0.06)
    assert ramped[0].volume == pytest.approx(0.08)

    # reaction closeup -> brief slow-mo (0.40..0.60s), NO flash, NO shake
    assert len(ramped[1].speed_segments) == 7
    assert 0.35 <= ramped[1].metadata["velocity_profile"]["slow_valley_tl_sec"] <= 0.62
    assert "impact_flash_duration_sec" not in (ramped[1].effects_override or {})
    assert "shake_intensity" not in (ramped[1].effects_override or {})

    # talking & pan -> skipped cleanly at 1.0x with zero FX
    assert ramped[2].speed_segments == [] and ramped[2].speed == 1.0
    assert ramped[2].metadata["velocity_profile"]["skipped_reason"] == "dialogue_static_talking"
    assert ramped[3].speed_segments == [] and ramped[3].speed == 1.0
    assert ramped[3].metadata["velocity_profile"]["skipped_reason"] == "establishing_or_pan"

    # scenic -> gentle uniform 0.80x without whip-ramp
    assert ramped[4].speed_segments == [] and ramped[4].speed == pytest.approx(0.80)

    # Test gate stripping injected bad FX on talking & viral micro-cut rules
    dirty_talk = EditingPlanSegment(
        source_media_id="ep1", source_in=30.0, source_out=33.0,
        speed=0.6, transition_in="dissolve", transition_duration_sec=0.3,
        effects_override={"impact_flash_duration_sec": 0.08, "shake_intensity": 0.5, "rgb_split_px": 4},
        metadata={"scene_index": 3},
    )
    dirty_micro_combat = EditingPlanSegment(
        source_media_id="ep1", source_in=10.5, source_out=11.0,
        effects_override={"impact_flash_duration_sec": 0.06, "rgb_split_px": 3},
        metadata={"scene_index": 1, "slot_duration_sec": 0.50},
    )
    dirty_micro_talk = EditingPlanSegment(
        source_media_id="ep1", source_in=30.5, source_out=31.0,
        effects_override={"impact_flash_duration_sec": 0.06, "rgb_split_px": 3},
        metadata={"scene_index": 3, "slot_duration_sec": 0.50},
    )
    annotate_segments_with_suitability([dirty_talk, dirty_micro_combat, dirty_micro_talk], pool, {"ep1": [(30.0, 34.0)]})
    logs = enforce_effect_suitability_gate([dirty_talk, dirty_micro_combat, dirty_micro_talk], style_id="sfx_amv_flash")
    assert len(logs) >= 2
    assert dirty_talk.effects_override is None
    assert dirty_talk.speed == 1.0 and dirty_talk.transition_in is None
    # Viral AMV flash allowed ONLY on real combat micro-cut, stripped on talking micro-cut
    assert dirty_micro_combat.effects_override is not None and "impact_flash_duration_sec" in dirty_micro_combat.effects_override
    assert dirty_micro_talk.effects_override is None


def test_planner_velocity_excludes_talking_and_story_keeps_talking_clean(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    settings = Settings(storage_root=storage_root, ffmpeg_path="ffmpeg", ffprobe_path="ffprobe")
    now = datetime.now(timezone.utc).isoformat()

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'ZE295', 'p1', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, created_at, updated_at
            ) VALUES ('m1', 'p1', 'ep.mkv', 'media/p1/ep.mkv', 0, 'video', 1024, 300.0, 1920, 1080, 24.0, 'h264', 'aac', 'available', 'ready', '{}', ?, ?)
            """,
            (now, now),
        )
        stage_details = {
            "anime_action_telemetry": {
                "op_ed_windows": [],
                "flash_timestamps": [61.2, 81.2, 101.2, 121.2],
                "audio_impact_timestamps": [61.2, 81.2, 101.2, 121.2],
                "scene_action_weights": {"1": 0.28, "2": 0.30, "3": 0.85, "4": 0.82, "5": 0.80, "6": 0.78},
            }
        }
        conn.execute(
            "INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, progress_pct, stage_details_json, created_at, updated_at) VALUES ('r1', 'm1', 'p1', 'completed', 'balanced', 100.0, ?, ?, ?)",
            (json.dumps(stage_details), now, now),
        )
        conn.execute(
            "INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, created_at) VALUES ('t1', 'r1', 'm1', 15.0, 50.0, 'Talking calmly about training rules.', ?)",
            (now,),
        )
        rows = [
            (1, 20.0, 24.0, 0.78, "dialogue", "medium", "Calm conversation 1"),
            (2, 35.0, 39.0, 0.76, "dialogue", "medium", "Calm conversation 2"),
            (3, 60.0, 64.0, 0.88, "action", "medium", "Punch impact clash"),
            (4, 80.0, 84.0, 0.86, "action", "medium", "Energy beam burst"),
            (5, 100.0, 104.0, 0.84, "action", "medium", "Sword strike hit"),
            (6, 120.0, 124.0, 0.82, "action", "medium", "Final slam impact"),
        ]
        for idx, st, et, mot, mode, cam, summary in rows:
            conn.execute(
                "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES (?, 'r1', 'm1', ?, ?, ?, ?, ?, ?)",
                (f"vs_{idx}", idx, st, et, st + 1.2, mot, now),
            )
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, 'r1', 'm1', ?, ?, ?, ?, ?, ?, 2, ?, '[]', '{}', '{}', ?, ?)
                """,
                (f"snm_{idx}", f"vs_{idx}", idx, st, et, mot, cam, mode, summary, now),
            )
        conn.commit()

    planner = CoreStylePlannerService(settings=settings, db_path=layout.db_file)
    vel_resp = planner.generate(
        CreativeGenerateRequest(
            project_id="p1", media_asset_ids=["m1"], primary_style_id="velocity_edit",
            target_duration_sec=8.0, music_mode="none", compile_timeline=False, save_to_db=False,
        )
    )
    assert vel_resp.plan.segments
    for s in vel_resp.plan.segments:
        assert s.metadata["shot_type"] == "combat_sakuga_impact"
        assert s.metadata["scene_index"] in {3, 4, 5, 6}


LIVE_DB = Path(r"D:\ZezEdit\storage\db\zezedit.db")


@pytest.mark.skipif(not LIVE_DB.is_file(), reason="Live ZezEdit DB not available")
def test_ze29_5_read_only_real_mashle_shot_suitability_distribution():
    """Read-only audit of real Mashle S01E04 & S01E12 scenes confirming sane classification counts."""
    conn = sqlite3.connect(f"file:{LIVE_DB.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT m.id, m.original_filename
            FROM media_assets m
            JOIN analysis_runs r ON r.media_asset_id = m.id AND r.status = 'completed'
            WHERE m.original_filename LIKE '%Mashle%'
            GROUP BY m.id
            """
        ).fetchall()
        if not rows:
            pytest.skip("No completed Mashle analysis runs found in live DB")

        for asset in rows:
            mid = str(asset["id"])
            tel_map = load_anime_action_telemetry(conn, [mid])
            tel = tel_map.get(mid)
            speech = [
                (float(r["start_time"]), float(r["end_time"]))
                for r in conn.execute(
                    "SELECT start_time, end_time FROM transcript_segments WHERE media_asset_id = ?",
                    (mid,),
                ).fetchall()
            ]
            snm_rows = conn.execute(
                """
                SELECT s.scene_index, s.start_time, s.end_time, s.motion_score, s.camera_shot,
                       s.character_count, s.interaction_mode, s.signals_json
                FROM scene_narrative_metadata s
                WHERE s.media_asset_id = ?
                ORDER BY s.scene_index ASC
                """,
                (mid,),
            ).fetchall()
            if not snm_rows:
                continue

            counts: dict[str, int] = {}
            combat_high_speech_no_flash = 0
            combat_pan_no_hit = 0
            for r in snm_rows:
                st = float(r["start_time"])
                et = float(r["end_time"])
                t_sum = summarize_interval_anime_telemetry(st, et, tel, scene_index=int(r["scene_index"]))
                sig = json.loads(r["signals_json"] or "{}")
                m = MomentIndexEntry(
                    id=f"{mid}_{r['scene_index']}",
                    media_asset_id=mid,
                    analysis_run_id="ro",
                    scene_index=int(r["scene_index"]),
                    start_time=st,
                    end_time=et,
                    duration=max(0.0, et - st),
                    motion_score=float(r["motion_score"] or 0.0),
                    camera_shot=str(r["camera_shot"] or ""),
                    character_count=int(r["character_count"] or 0),
                    interaction_mode=str(r["interaction_mode"] or ""),
                    emotions=sig.get("emotions") or {},
                    actions=sig.get("actions") or {},
                    anime_action_score=t_sum.get("anime_action_score"),
                    camera_pan_suspect=bool(t_sum.get("camera_pan_suspect")),
                    flash_timestamps=t_sum.get("flash_timestamps") or [],
                    audio_impact_timestamps=t_sum.get("audio_impact_timestamps") or [],
                    lighting_burst_timestamps=t_sum.get("lighting_burst_timestamps") or [],
                )
                sp = compute_speech_density(st, et, speech)
                res = classify_shot_and_effect_suitability(m, sp)
                counts[res.shot_type] = counts.get(res.shot_type, 0) + 1
                if res.shot_type == "combat_sakuga_impact":
                    if sp >= 0.60 and not m.flash_timestamps and (m.anime_action_score or 0.0) < 0.78:
                        combat_high_speech_no_flash += 1
                    if m.camera_pan_suspect and not (m.flash_timestamps or m.lighting_burst_timestamps):
                        combat_pan_no_hit += 1

            print(f"\n[ZE-29.5] {asset['original_filename'][:42]} ({len(snm_rows)} scenes): {counts}")
            assert combat_high_speech_no_flash == 0
            assert combat_pan_no_hit == 0
            assert counts.get("combat_sakuga_impact", 0) >= 1
            assert counts.get("combat_sakuga_impact", 0) <= int(len(snm_rows) * 0.35), f"combat_sakuga_impact too loose: {counts}"
            assert counts.get("dialogue_static_talking", 0) >= 1
            assert counts.get("establishing_or_pan", 0) >= 1
    finally:
        conn.close()
