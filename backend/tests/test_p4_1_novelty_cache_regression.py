"""Regression test suite for P0 Release Blocker: Permanent Novelty & Cache Reuse.

Covers all 10 mandatory verification requirements:
1. First generation creates candidates.
2. Second Generate More request returns different eligible intervals.
3. Cached Batch 1 candidates cannot bypass novelty checks.
4. Exact duplicate intervals are rejected.
5. High-overlap intervals are rejected according to threshold.
6. Novelty history survives deletion of visible generated items.
7. Reopening existing results does not create a new batch.
8. Retrying the same job does not create duplicate history entries.
9. Two sequential Generate More requests do not return the same batch.
10. Concurrent generation requests cannot both accept the same interval.
"""

import json
import sqlite3
from pathlib import Path
from typing import Dict, Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.services.highlight_discovery import HighlightDiscoveryEngine, GeneratedCandidate, QualityGateResult, ScoreBreakdown


@pytest.fixture
def novelty_test_env(tmp_path: Path):
    """Isolated storage and fully migrated SQLite environment for novelty testing."""
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()

    settings = Settings(
        storage_root=storage_root,
        environment="testing",
        log_level="DEBUG",
    )

    run_migrations(
        db_path=layout.db_file,
        migrations_dir=settings.migrations_dir,
        backup_dir=layout.backups,
    )

    proj_id = "proj_novelty_reg"
    asset_id = "med_novelty_reg"
    run_id = "run_novelty_reg"
    now = "2026-11-24T12:00:00Z"

    dummy_video = storage_root / "media" / "test_synth.mp4"
    dummy_video.parent.mkdir(parents=True, exist_ok=True)
    dummy_video.write_bytes(b"\x00" * 65536)

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, status, storage_subdir, created_at, updated_at)
            VALUES (?, 'Novelty Regression Project', 'active', ?, ?, ?)
            """,
            (proj_id, proj_id, now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                media_type, file_size_bytes, duration_seconds, width, height, fps,
                availability_status, metadata_status, created_at, updated_at
            ) VALUES (
                ?, ?, 'test_synth.mp4', ?, 0,
                'video', 65536, 120.0, 1920, 1080, 25.0,
                'present', 'complete', ?, ?
            )
            """,
            (asset_id, proj_id, str(dummy_video), now, now),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, media_asset_id, project_id, status, profile, config_json,
                progress_pct, current_stage, created_at, updated_at
            ) VALUES (?, ?, ?, 'completed', 'balanced', '{}', 100.0, 'completed', ?, ?)
            """,
            (run_id, asset_id, proj_id, now, now),
        )

        # Populate speech turns every 15s across 120s duration
        turns_data = [
            ("t1", 0.0, 15.0, "The journey begins with opening remarks.", "statement"),
            ("t2", 15.0, 30.0, "Why does local video processing matter so much to creators?", "question"),
            ("t3", 30.0, 45.0, "Because private data must never leave the machine unencrypted.", "statement"),
            ("t4", 45.0, 60.0, "Here comes the turning point in our demonstration.", "statement"),
            ("t5", 60.0, 75.0, "The emotional depth of the narrative accelerates significantly.", "statement"),
            ("t6", 75.0, 90.0, "Can we extract high-energy highlights automatically?", "question"),
            ("t7", 90.0, 105.0, "Yes! Multimodal scoring evaluates visual motion, speech, and cadence.", "statement"),
            ("t8", 105.0, 120.0, "Finally, our concluding thoughts bring the story to a satisfying wrap.", "statement"),
        ]
        for tid, st, et, txt, ttype in turns_data:
            conn.execute(
                """
                INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, speaker_label, text, turn_type, created_at)
                VALUES (?, ?, ?, ?, ?, 'Speaker 1', ?, ?, ?)
                """,
                (tid, run_id, asset_id, st, et, txt, ttype, now),
            )
            conn.execute(
                """
                INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, words_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, '[]', ?)
                """,
                (f"seg_{tid}", run_id, asset_id, st, et, txt, now),
            )

        # 6 Video scenes
        for i in range(6):
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.5, ?)
                """,
                (f"sc_{i}", run_id, asset_id, i, i * 20.0, (i + 1) * 20.0, i * 20.0 + 10.0, now),
            )

    app = create_app(settings)
    client = TestClient(app)

    return {
        "client": client,
        "settings": settings,
        "layout": layout,
        "project_id": proj_id,
        "asset_id": asset_id,
        "run_id": run_id,
    }


def test_1_first_generation_creates_candidates(novelty_test_env):
    """1. First generation creates candidates, records history, and marks generation_type='initial'."""
    client = novelty_test_env["client"]
    pid = novelty_test_env["project_id"]
    aid = novelty_test_env["asset_id"]
    run_id = novelty_test_env["run_id"]
    layout = novelty_test_env["layout"]

    res = client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/discover",
        json={
            "analysis_run_id": run_id,
            "target_clip_count": 2,
            "min_duration": 10.0,
            "max_duration": 25.0,
            "run_synchronously": True,
            "auto_render": False,
        },
    )
    assert res.status_code == 202
    cands = res.json()
    assert len(cands) == 2

    with sqlite_session(layout.db_file) as conn:
        # Verify candidate_generation_runs record
        runs = conn.execute("SELECT * FROM candidate_generation_runs WHERE media_asset_id = ?", (aid,)).fetchall()
        assert len(runs) == 1
        assert runs[0]["generation_type"] == "initial"
        assert runs[0]["candidates_selected"] == 2

        # Verify media_generated_clips_history
        hist = conn.execute("SELECT * FROM media_generated_clips_history WHERE media_asset_id = ?", (aid,)).fetchall()
        assert len(hist) == 2


def test_2_second_generate_more_returns_different_intervals(novelty_test_env):
    """2. Second Generate More request returns different eligible intervals."""
    client = novelty_test_env["client"]
    pid = novelty_test_env["project_id"]
    aid = novelty_test_env["asset_id"]
    run_id = novelty_test_env["run_id"]

    # Batch 1
    res1 = client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/discover",
        json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False},
    )
    assert res1.status_code == 202
    b1_intervals = [(c["start_time"], c["end_time"]) for c in res1.json()]

    # Batch 2 via generate-more endpoint
    res2 = client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/generate-more",
        json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False},
    )
    assert res2.status_code == 202
    b2_cands = res2.json()
    assert len(b2_cands) >= 1

    for c2 in b2_cands:
        for s1, e1 in b1_intervals:
            overlap_dist = abs(c2["start_time"] - s1) + abs(c2["end_time"] - e1)
            assert overlap_dist >= 1.5, f"Batch 2 duplicate interval: [{c2['start_time']}, {c2['end_time']}] vs [{s1}, {e1}]"


def test_3_cached_batch1_cannot_bypass_novelty_checks(novelty_test_env):
    """3. Calling discover again without 'is_generate_more' still enforces novelty and cannot return Batch 1 cache."""
    client = novelty_test_env["client"]
    pid = novelty_test_env["project_id"]
    aid = novelty_test_env["asset_id"]
    run_id = novelty_test_env["run_id"]

    # Batch 1
    res1 = client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/discover",
        json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False},
    )
    b1_cands = res1.json()
    b1_ids = {c["id"] for c in b1_cands}

    # Batch 2: Standard discover call (caller omitted generation_type)
    res2 = client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/discover",
        json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False},
    )
    b2_cands = res2.json()
    b2_ids = {c["id"] for c in b2_cands}

    # Verify no candidate IDs from Batch 1 are returned as Batch 2
    assert b1_ids.isdisjoint(b2_ids)


def make_score_breakdown(total: float = 85.0) -> ScoreBreakdown:
    return ScoreBreakdown(
        semantic_interest=80.0,
        narrative_completeness=80.0,
        conversation_structure=80.0,
        visual_interest=80.0,
        audio_evidence=80.0,
        opening_clarity=80.0,
        ending_completeness=80.0,
        duration_suitability=80.0,
        context_dependency_penalty=0.0,
        total_score=total,
    )


def test_4_exact_duplicate_intervals_rejected(novelty_test_env):
    """4. Exact duplicate intervals (< 2.5s tolerance at both ends) are rejected by novelty filter."""
    settings = novelty_test_env["settings"]
    layout = novelty_test_env["layout"]
    aid = novelty_test_env["asset_id"]
    pid = novelty_test_env["project_id"]
    run_id = novelty_test_env["run_id"]

    engine = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)

    # Batch 1 generates initial clip
    b1 = engine.discover_highlights(
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        target_clip_count=1,
        min_duration=10.0,
        max_duration=25.0,
    )
    assert len(b1) == 1
    b1_start, b1_end = b1[0]["start_time"], b1[0]["end_time"]

    # Batch 2 must reject exact or near-exact duplicate of [b1_start, b1_end]
    b2 = engine.discover_highlights(
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        target_clip_count=3,
        min_duration=10.0,
        max_duration=25.0,
    )
    assert len(b2) >= 1

    for c in b2:
        exact_match = abs(c["start_time"] - b1_start) < 2.5 and abs(c["end_time"] - b1_end) < 2.5
        assert not exact_match, f"Discovered candidate [{c['start_time']}, {c['end_time']}] matched excluded interval [{b1_start}, {b1_end}]"


def test_5_high_overlap_intervals_rejected_by_threshold(novelty_test_env):
    """5. High-overlap intervals (tIoU >= 0.50 or overlap ratio >= 0.60) are rejected."""
    settings = novelty_test_env["settings"]
    layout = novelty_test_env["layout"]
    aid = novelty_test_env["asset_id"]
    pid = novelty_test_env["project_id"]
    run_id = novelty_test_env["run_id"]

    engine = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)

    # Batch 1
    b1 = engine.discover_highlights(
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        target_clip_count=2,
        min_duration=10.0,
        max_duration=25.0,
    )
    assert len(b1) == 2
    b1_intervals = [(c["start_time"], c["end_time"]) for c in b1]

    # Batch 2
    b2 = engine.discover_highlights(
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        target_clip_count=3,
        min_duration=10.0,
        max_duration=25.0,
    )
    assert len(b2) >= 1

    for c in b2:
        for s1, e1 in b1_intervals:
            inter = max(0.0, min(c["end_time"], e1) - max(c["start_time"], s1))
            union = max(0.001, max(c["end_time"], e1) - min(c["start_time"], s1))
            tiou = inter / union
            assert tiou < 0.50, f"Candidate [{c['start_time']}, {c['end_time']}] had excessive overlap ({tiou:.2f}) with [{s1}, {e1}]"


def test_6_novelty_history_survives_deletion_of_visible_items(novelty_test_env):
    """6. Deleting visible candidate scripts does not delete novelty history, and subsequent generation still excludes them."""
    client = novelty_test_env["client"]
    pid = novelty_test_env["project_id"]
    aid = novelty_test_env["asset_id"]
    run_id = novelty_test_env["run_id"]
    layout = novelty_test_env["layout"]

    res1 = client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/discover",
        json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False},
    )
    b1_cands = res1.json()
    b1_start, b1_end = b1_cands[0]["start_time"], b1_cands[0]["end_time"]

    # Delete all candidates from shorts_candidates
    for c in b1_cands:
        del_res = client.delete(f"/api/v1/projects/{pid}/highlights/{c['id']}")
        assert del_res.status_code == 200

    # Verify history is still present
    with sqlite_session(layout.db_file) as conn:
        hist_count = conn.execute("SELECT COUNT(*) FROM media_generated_clips_history WHERE media_asset_id = ?", (aid,)).fetchone()[0]
        assert hist_count == len(b1_cands)

    # Generate again
    res2 = client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/discover",
        json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False},
    )
    b2_cands = res2.json()
    for c in b2_cands:
        overlap_dist = abs(c["start_time"] - b1_start) + abs(c["end_time"] - b1_end)
        assert overlap_dist >= 1.5


def test_7_reopening_existing_results_does_not_create_new_batch(novelty_test_env):
    """7. GET /media/{aid}/highlights retrieves existing candidates without creating a new generation run."""
    client = novelty_test_env["client"]
    pid = novelty_test_env["project_id"]
    aid = novelty_test_env["asset_id"]
    run_id = novelty_test_env["run_id"]
    layout = novelty_test_env["layout"]

    client.post(
        f"/api/v1/projects/{pid}/media/{aid}/highlights/discover",
        json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False},
    )

    # Reopening candidates multiple times via GET
    res_get1 = client.get(f"/api/v1/projects/{pid}/media/{aid}/highlights")
    assert res_get1.status_code == 200
    res_get2 = client.get(f"/api/v1/projects/{pid}/media/{aid}/highlights")
    assert res_get2.status_code == 200

    with sqlite_session(layout.db_file) as conn:
        run_count = conn.execute("SELECT COUNT(*) FROM candidate_generation_runs WHERE media_asset_id = ?", (aid,)).fetchone()[0]
        assert run_count == 1  # Still exactly 1 run


def test_8_retrying_same_job_does_not_create_duplicate_history(novelty_test_env):
    """8. Re-running discover with the exact same job_id returns cached candidates and avoids duplicate history."""
    settings = novelty_test_env["settings"]
    layout = novelty_test_env["layout"]
    aid = novelty_test_env["asset_id"]
    pid = novelty_test_env["project_id"]
    run_id = novelty_test_env["run_id"]

    from app.services.jobs import JobOrchestrator
    orchestrator = JobOrchestrator(settings=settings, db_path=layout.db_file)
    job = orchestrator.create_job(
        job_type="candidate_generation",
        project_id=pid,
        media_asset_id=aid,
    )
    test_job_id = job.id

    engine = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)

    # First execution with job_id
    res1 = engine.discover_highlights(
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        job_id=test_job_id,
        target_clip_count=2,
    )
    assert len(res1) == 2

    with sqlite_session(layout.db_file) as conn:
        hist_count_1 = conn.execute("SELECT COUNT(*) FROM media_generated_clips_history WHERE media_asset_id = ?", (aid,)).fetchone()[0]
        assert hist_count_1 == 2

    # Second execution (job retry) with identical job_id
    res2 = engine.discover_highlights(
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        job_id=test_job_id,
        target_clip_count=2,
    )
    assert len(res2) == 2

    with sqlite_session(layout.db_file) as conn:
        hist_count_2 = conn.execute("SELECT COUNT(*) FROM media_generated_clips_history WHERE media_asset_id = ?", (aid,)).fetchone()[0]
        # History must NOT be duplicated
        assert hist_count_2 == 2
        # Runs must NOT be duplicated
        runs_count = conn.execute("SELECT COUNT(*) FROM candidate_generation_runs WHERE job_id = ?", (test_job_id,)).fetchone()[0]
        assert runs_count == 1


def test_9_two_sequential_generate_more_requests_do_not_return_same_batch(novelty_test_env):
    """9. Batch 1 (initial), Batch 2 (more), and Batch 3 (more) are all mutually distinct."""
    client = novelty_test_env["client"]
    pid = novelty_test_env["project_id"]
    aid = novelty_test_env["asset_id"]
    run_id = novelty_test_env["run_id"]

    # Batch 1
    r1 = client.post(f"/api/v1/projects/{pid}/media/{aid}/highlights/discover", json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False})
    b1_intervals = [(c["start_time"], c["end_time"]) for c in r1.json()]

    # Batch 2
    r2 = client.post(f"/api/v1/projects/{pid}/media/{aid}/highlights/generate-more", json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False})
    b2_intervals = [(c["start_time"], c["end_time"]) for c in r2.json()]

    # Batch 3
    r3 = client.post(f"/api/v1/projects/{pid}/media/{aid}/highlights/generate-more", json={"analysis_run_id": run_id, "target_clip_count": 2, "run_synchronously": True, "auto_render": False})
    b3_intervals = [(c["start_time"], c["end_time"]) for c in r3.json()]

    for s3, e3 in b3_intervals:
        for s1, e1 in b1_intervals:
            assert abs(s3 - s1) + abs(e3 - e1) >= 1.5
        for s2, e2 in b2_intervals:
            assert abs(s3 - s2) + abs(e3 - e2) >= 1.5


def make_candidate(cand_id: str, start_time: float, end_time: float, gen_run_id: str, score: float = 85.0) -> GeneratedCandidate:
    return GeneratedCandidate(
        id=cand_id,
        start_time=start_time,
        end_time=end_time,
        duration=end_time - start_time,
        suggested_title=f"Title {cand_id}",
        description=f"Description {cand_id}",
        category="dialogue",
        secondary_categories=[],
        score_breakdown=make_score_breakdown(score),
        gate_result=QualityGateResult(passed=True, status="recommended", rejection_reasons=[], warnings=[]),
        transcript_refs=[],
        scene_refs=[],
        visual_refs=[],
        audio_refs=[],
        ai_explanation={},
        creative_direction="best_overall",
        generation_run_id=gen_run_id,
    )


def test_10_concurrent_generation_requests_cannot_accept_same_interval(novelty_test_env):
    """10. Transaction-level concurrency guard prevents overlapping candidates from being persisted simultaneously."""
    settings = novelty_test_env["settings"]
    layout = novelty_test_env["layout"]
    aid = novelty_test_env["asset_id"]
    pid = novelty_test_env["project_id"]
    run_id = novelty_test_env["run_id"]

    engine = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)

    # Candidate A and Candidate B both propose interval [10.0, 25.0]
    cand_a = make_candidate("cand_concurrent_a", 10.0, 25.0, "cgr_con_a", 85.0)
    cand_b = make_candidate("cand_concurrent_b", 10.0, 25.0, "cgr_con_b", 84.0)

    # Persist cand_a first
    engine._persist_candidates_and_history(
        candidates=[cand_a],
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        job_id=None,
        generation_run_id="cgr_con_a",
        creative_direction="best_overall",
        aspect_ratio="9:16",
        requested_count=1,
        min_duration=10.0,
        max_duration=30.0,
        candidates_discovered=1,
        candidates_selected=1,
        candidates_rejected=0,
        novelty_exclusions=0,
        warnings=[],
    )

    # Attempt to persist cand_b (overlapping)
    res_b = engine._persist_candidates_and_history(
        candidates=[cand_b],
        project_id=pid,
        media_asset_id=aid,
        analysis_run_id=run_id,
        job_id=None,
        generation_run_id="cgr_con_b",
        creative_direction="best_overall",
        aspect_ratio="9:16",
        requested_count=1,
        min_duration=10.0,
        max_duration=30.0,
        candidates_discovered=1,
        candidates_selected=1,
        candidates_rejected=0,
        novelty_exclusions=0,
        warnings=[],
    )

    # cand_b must be excluded by concurrency guard!
    assert len(res_b) == 0

    with sqlite_session(layout.db_file) as conn:
        hist_count = conn.execute("SELECT COUNT(*) FROM media_generated_clips_history WHERE media_asset_id = ?", (aid,)).fetchone()[0]
        # Only cand_a was accepted
        assert hist_count == 1
