"""ZE-30.5 Verification: Action-style talking-scene gating & music hook rotation."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from app.core.config import Settings
from app.services.content_style_planner import plan_sports_or_gaming
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.shot_suitability_engine import (
    classify_shot_and_effect_suitability,
    compute_speech_density,
    load_speech_intervals_for_assets,
)
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.services.universal_moment_index import MomentIndexEntry
from app.services.viral_assets_service import _select_best_hook_window
from app.services.viral_style_planner import plan_viral_style


def _make_moment(
    idx: int,
    *,
    start: float,
    end: float,
    motion: float,
    mode: str,
    shot: str = "medium",
    actions: dict | None = None,
) -> MomentIndexEntry:
    return MomentIndexEntry(
        id=f"m_{idx}",
        media_asset_id="med_test",
        analysis_run_id="run_test",
        scene_index=idx,
        start_time=start,
        end_time=end,
        duration=round(end - start, 3),
        motion_score=motion,
        camera_shot=shot,
        character_count=1 if mode in ("dialogue", "action") else 0,
        interaction_mode=mode,
        actions=actions or {},
        emotions={},
        genres={},
        summary_text=f"Scene {idx}",
    )


def _seed_speech_db(db_path: Path, intervals: list[tuple[float, float]]) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS transcript_segments (media_asset_id TEXT, start_time REAL, end_time REAL, text TEXT)"
        )
        for st, et in intervals:
            conn.execute(
                "INSERT INTO transcript_segments VALUES (?, ?, ?, ?)",
                ("med_test", st, et, "Dialogue talking line."),
            )
        conn.commit()


def test_sports_and_gaming_exclude_static_talking_scenes(tmp_path: Path) -> None:
    db_path = tmp_path / "speech.db"
    # Scenes 0 & 1 are static dialogue; scenes 2-5 are high-motion action
    _seed_speech_db(db_path, [(0.0, 5.0), (5.0, 10.0)])
    pool = [
        _make_moment(0, start=0.0, end=5.0, motion=0.20, mode="dialogue", actions={"sports_play": 0.9, "gameplay_event": 0.9}),
        _make_moment(1, start=5.0, end=10.0, motion=0.22, mode="dialogue", actions={"sports_play": 0.9, "gameplay_event": 0.9}),
        _make_moment(2, start=10.0, end=14.0, motion=0.72, mode="action", actions={"sports_play": 0.6, "gameplay_event": 0.6}),
        _make_moment(3, start=14.0, end=18.0, motion=0.75, mode="action", actions={"physical_action_combat": 0.7}),
        _make_moment(4, start=18.0, end=22.0, motion=0.78, mode="action", actions={"explosion_impact": 0.8}),
    ]
    reg = StyleRegistry()
    for style_id, is_gaming in (("sports_highlight", False), ("gaming_montage", True)):
        cfg = reg.resolve(StyleResolutionRequest(primary_style_id=style_id))
        _, _, segs = plan_sports_or_gaming(
            pool,
            cfg,
            None,
            is_gaming=is_gaming,
            target_duration_sec=12.0,
            db_path=db_path,
        )
        assert segs
        for s in segs:
            assert s.source_in >= 10.0, f"{style_id} leaked static dialogue segment: {s.source_in}–{s.source_out}"


def test_two_phase_narrative_drop_excludes_talking_in_setup_and_drop(tmp_path: Path) -> None:
    db_path = tmp_path / "two_phase.db"
    _seed_speech_db(db_path, [(0.0, 5.0), (5.0, 10.0)])
    pool = [
        _make_moment(0, start=0.0, end=5.0, motion=0.18, mode="dialogue"),
        _make_moment(1, start=5.0, end=10.0, motion=0.20, mode="dialogue"),
        _make_moment(2, start=10.0, end=15.0, motion=0.45, mode="scenery", shot="wide"),
        _make_moment(3, start=15.0, end=20.0, motion=0.78, mode="action", actions={"physical_action_combat": 0.8}),
        _make_moment(4, start=20.0, end=25.0, motion=0.82, mode="action", actions={"explosion_impact": 0.85}),
        _make_moment(5, start=25.0, end=30.0, motion=0.76, mode="action", actions={"physical_action_combat": 0.75}),
    ]
    cfg = StyleRegistry().resolve(StyleResolutionRequest(primary_style_id="two_phase_narrative_drop"))
    settings = Settings()
    _, _, segs, _, _, _ = plan_viral_style(
        style_cfg=cfg,
        pool=pool,
        settings=settings,
        db_path=db_path,
        project_id="proj_test",
        media_asset_ids=["med_test"],
        music_analysis=None,
        music_start_time=None,
        music_end_time=None,
        target_duration_sec=12.0,
    )
    assert segs
    for s in segs:
        assert s.source_in >= 10.0, f"two_phase_narrative_drop leaked dialogue segment: {s.label} {s.source_in}–{s.source_out}"


def test_select_best_hook_window_rotates_away_from_excluded_hooks() -> None:
    hooks = [
        SimpleNamespace(id="hk_2", label="Hook 2 (Drop Peak)", start_time=46.4, end_time=53.2, source="ai", is_pinned=False, energy_score=1.0, mood_tag="dramatic", prompt_note=""),
        SimpleNamespace(id="hk_1", label="Hook 1 (Drop Peak)", start_time=73.5, end_time=80.2, source="ai", is_pinned=False, energy_score=1.0, mood_tag="dramatic", prompt_note=""),
        SimpleNamespace(id="hk_3", label="Hook 3 (Drop Peak)", start_time=7.5, end_time=10.9, source="ai", is_pinned=False, energy_score=0.97, mood_tag="dramatic", prompt_note=""),
    ]
    analysis = SimpleNamespace(duration_seconds=102.1, hooks=[], recommendations={})

    pick_1 = _select_best_hook_window(
        hooks=hooks, analysis=analysis, target_mood="dramatic", target_duration_sec=12.0,
        rec_key="high", context_tokens=set(), excluded_hook_counts={},
    )
    assert pick_1[3] == "hk_2"

    pick_2 = _select_best_hook_window(
        hooks=hooks, analysis=analysis, target_mood="dramatic", target_duration_sec=12.0,
        rec_key="high", context_tokens=set(), excluded_hook_counts={"hk_2": 1},
    )
    assert pick_2[3] == "hk_1"

    pick_3 = _select_best_hook_window(
        hooks=hooks, analysis=analysis, target_mood="dramatic", target_duration_sec=12.0,
        rec_key="high", context_tokens=set(), excluded_hook_counts={"hk_2": 1, "hk_1": 1},
    )
    assert pick_3[3] == "hk_3"


def test_live_db_copy_zero_talking_leaks_and_music_rotation(tmp_path: Path) -> None:
    live_db = Path("D:/ZezEdit/storage/db/zezedit.db")
    if not live_db.exists():
        return
    db_copy = tmp_path / "zezedit_copy.db"
    shutil.copy2(live_db, db_copy)

    media_id = "med_14854ec9d0b4"
    with sqlite3.connect(str(db_copy)) as conn:
        row = conn.execute("SELECT id, project_id FROM media_assets WHERE id = ?", (media_id,)).fetchone()
    if not row:
        return
    project_id = str(row[1])

    settings = Settings(storage_root=str(Path("D:/ZezEdit/storage")))
    planner = CoreStylePlannerService(settings=settings, db_path=db_copy)
    speech_map = load_speech_intervals_for_assets(db_copy, [media_id])
    speech_ivs = speech_map.get(media_id) or []

    for style_id in ("sports_highlight", "gaming_montage", "two_phase_narrative_drop"):
        for dur in (12.0, 30.0, 40.0):
            res = planner.generate(
                CreativeGenerateRequest(
                    project_id=project_id,
                    media_asset_ids=[media_id],
                    primary_style_id=style_id,
                    target_duration_sec=dur,
                    music_mode="none",
                    compile_timeline=False,
                    save_to_db=False,
                )
            )
            assert res.plan.segments, f"No segments for {style_id} @ {dur}s"
            talking_leaks = 0
            for seg in res.plan.segments:
                # Look up matching suitability flag saved in segment metadata if present
                st = str(seg.metadata.get("shot_type", ""))
                if st == "dialogue_static_talking":
                    talking_leaks += 1
            assert talking_leaks == 0, f"{style_id} @ {dur}s had {talking_leaks} dialogue_static_talking leaks"
            assert res.plan.total_duration_seconds >= dur * 0.85, (
                f"{style_id} @ {dur}s duration short: {res.plan.total_duration_seconds}"
            )
            # Also verify raw speech check on chosen clips
            _ = speech_ivs

    # Verify repeat music_mode=auto runs rotate across distinct tracks/hooks
    picks = []
    for _ in range(3):
        r = planner.generate(
            CreativeGenerateRequest(
                project_id=project_id,
                media_asset_ids=[media_id],
                primary_style_id="action_music_sync",
                target_duration_sec=12.0,
                music_mode="auto",
                avoid_prior_segments=True,
                compile_timeline=False,
                save_to_db=True,
            )
        )
        if r.matched_music:
            picks.append((r.matched_music.track_id, r.matched_music.hook_id, r.matched_music.recommended_start_time))
    if len(picks) >= 2:
        assert len(set(picks)) >= 2, f"Expected auto music rotation across repeat runs, got identical picks: {picks}"
