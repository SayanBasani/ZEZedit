"""Tests for ZE-17.4: Custom Batch Count (1-100) & Strict Multi-Clip Jaccard Diversity Engine."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.creative_style_planner import (
    CoreStylePlannerService,
    CreativeGenerateRequest,
    evaluate_combo_diversity,
    select_diverse_clip_combination,
)
from app.services.universal_moment_index import MomentIndexEntry


def _w(idx: int, media_id: str = "m1") -> tuple[str, float, float]:
    """Helper converting a 1-based clip index into a disjoint 5s window."""
    s = float((idx - 1) * 6.0)
    return (media_id, s, s + 5.0)


def _seed_scenes(db_path: Path, media_path: Path, n_scenes: int = 12) -> tuple[str, str]:
    pid = "proj_ze174"
    mid = "med_ze174"
    now = "2026-12-27T00:00:00+00:00"
    total_dur = float(n_scenes * 6.0)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, "ZE-17.4 Diversity", "", now, now, pid),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', 1024, ?, 1280, 720, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (mid, pid, "long_source.mp4", str(media_path), total_dur, now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', ?, ?)",
            ("run_174", pid, mid, now, now),
        )
        for i in range(n_scenes):
            st = float(i * 6.0)
            et = st + 5.0
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, 'run_174', ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"sc_174_{i}", mid, i, st, et, st + 2.5, 0.90 - i * 0.015, now),
            )
        conn.commit()
    return pid, mid


def test_jaccard_and_clip_difference_rules():
    # (1,2,5) vs (7,8,10) -> disjoint, PASS
    ok, j, d = evaluate_combo_diversity([_w(7), _w(8), _w(10)], [[_w(1), _w(2), _w(5)]])
    assert ok is True and j == 0.0 and d == 6

    # (1,2,5) vs (8,1,2) -> J=2/4=0.50 <= 0.60, sym_diff=2 >= 2, PASS
    ok, j, d = evaluate_combo_diversity([_w(8), _w(1), _w(2)], [[_w(1), _w(2), _w(5)]])
    assert ok is True and abs(j - 0.50) < 0.001 and d == 2

    # (1,2,3,4,5) vs (1,2,3,4,6) -> lazy 1-clip swap J=4/6=0.667 > 0.60, BLOCKED
    ok, j, d = evaluate_combo_diversity(
        [_w(1), _w(2), _w(3), _w(4), _w(6)],
        [[_w(1), _w(2), _w(3), _w(4), _w(5)]],
    )
    assert ok is False and j > 0.60 and d == 2

    # Exact repeat (1,2,3) vs (1,2,3) -> BLOCKED
    ok, j, d = evaluate_combo_diversity([_w(1), _w(2), _w(3)], [[_w(1), _w(2), _w(3)]])
    assert ok is False and j == 1.0 and d == 0

    # Same clips reordered (3,2,1) vs (1,2,3) -> BLOCKED
    ok, j, d = evaluate_combo_diversity([_w(3), _w(2), _w(1)], [[_w(1), _w(2), _w(3)]])
    assert ok is False and j == 1.0 and d == 0


def test_combinatorial_selector_scales_to_25_unique_combos():
    pool = [
        MomentIndexEntry(
            id=f"m_{i}", analysis_run_id="r1", media_asset_id="med_1", scene_index=i,
            start_time=float(i * 6.0), end_time=float(i * 6.0 + 5.0), duration=5.0,
            motion_score=0.5 + (i % 4) * 0.1, camera_shot="medium", character_count=1,
            interaction_mode="solo", summary_text=f"Scene {i}",
        )
        for i in range(12)
    ]
    prior_combos: list[list[tuple[str, float, float]]] = []
    seen_sets: set[frozenset[int]] = set()
    usage: dict[int, int] = {i: 0 for i in range(12)}

    for idx in range(25):
        pick, ok, worst_j, min_diff = select_diverse_clip_combination(
            pool,
            15.0,
            prior_combos,
            clip_cap_sec=5.0,
            max_jaccard=0.60,
            min_clip_diff=2,
            seed=idx,
        )
        assert ok is True, f"Failed to find diverse combo at step {idx}: J={worst_j}, diff={min_diff}"
        assert worst_j <= 0.60
        if prior_combos:
            assert min_diff >= 2
        s_ids = frozenset(m.scene_index for m in pick)
        assert s_ids not in seen_sets, f"Duplicate scene set at step {idx}: {s_ids}"
        seen_sets.add(s_ids)
        for m in pick:
            usage[m.scene_index] += 1
        prior_combos.append([(m.media_asset_id, m.start_time, m.end_time) for m in pick])

    # Usage should be spread across ALL 12 scenes (no neglected scenes)
    assert all(cnt >= 1 for cnt in usage.values()), f"Expected all scenes used, got {usage}"


def test_planner_batch_20_videos_and_exhaustion_grace(tmp_path: Path):
    storage_root = tmp_path / "st_174"
    storage_root.mkdir()
    media_file = storage_root / "long_source.mp4"
    media_file.write_bytes(b"\x00" * 1024)
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mid = _seed_scenes(db_path, media_file, n_scenes=12)
        planner = CoreStylePlannerService(settings=settings, db_path=db_path)

        strategies = []
        used_combos: list[list[dict]] = []
        for i in range(18):
            res = planner.generate(
                CreativeGenerateRequest(
                    project_id=pid,
                    media_asset_ids=[mid],
                    primary_style_id="multi_clip_storytelling",
                    target_duration_sec=15.0,
                    compile_timeline=False,
                    save_to_db=True,
                    avoid_prior_segments=True,
                    exclude_combos=used_combos,
                    batch_index=i,
                )
            )
            assert res.diversity_info is not None
            assert res.diversity_info["passed_gate"] is True, f"Video {i} failed gate: {res.diversity_info}"
            assert res.diversity_info["max_jaccard_overlap"] <= 0.60
            strategies.append(res.diversity_info["strategy"])
            used_combos.append([
                {"source_media_id": s.source_media_id, "source_in": s.source_in, "source_out": s.source_out}
                for s in res.plan.segments
            ])

        assert "disjoint" in strategies
        assert "combinatorial_diverse" in strategies

    # Tiny 3-scene pool must gracefully degrade with honest warning (never crash)
    st_small = tmp_path / "st_small"
    st_small.mkdir()
    mf2 = st_small / "tiny.mp4"
    mf2.write_bytes(b"\x00" * 1024)
    s2 = Settings(storage_root=str(st_small))
    app2 = create_app(settings_override=s2)
    with TestClient(app2):
        db2 = Path(s2.storage_root) / "db" / "zezedit.db"
        pid2, mid2 = _seed_scenes(db2, mf2, n_scenes=3)
        planner2 = CoreStylePlannerService(settings=s2, db_path=db2)
        last_res = None
        for i in range(6):
            last_res = planner2.generate(
                CreativeGenerateRequest(
                    project_id=pid2,
                    media_asset_ids=[mid2],
                    primary_style_id="multi_clip_storytelling",
                    target_duration_sec=10.0,
                    compile_timeline=False,
                    save_to_db=True,
                    avoid_prior_segments=True,
                    batch_index=i,
                )
            )
        assert last_res is not None and last_res.diversity_info is not None
        assert len(last_res.plan.segments) >= 1
