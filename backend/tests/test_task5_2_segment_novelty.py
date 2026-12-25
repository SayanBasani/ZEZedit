"""Task 5.2 tests: segment-level novelty lock, anti-clone deduplication, and montage history persistence."""

import json
import uuid
from pathlib import Path

from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.highlight_discovery import GeneratedCandidate, HighlightDiscoveryEngine, QualityGateResult, ScoreBreakdown
from app.services.narrative_graph import NarrativeGraphEngine, build_narrative_node


def _make_cand(cand_id: str, segs: list[tuple[float, float]], score: float = 85.0) -> GeneratedCandidate:
    s0 = min(a for a, _ in segs)
    s1 = max(b for _, b in segs)
    dur = round(sum(b - a for a, b in segs), 2)
    return GeneratedCandidate(
        id=cand_id,
        start_time=s0,
        end_time=s1,
        duration=dur,
        suggested_title=f"Montage {cand_id}",
        description="Test montage",
        category="Master Edit",
        secondary_categories=["action_motion"],
        score_breakdown=ScoreBreakdown(
            semantic_interest=70.0,
            narrative_completeness=75.0,
            conversation_structure=65.0,
            visual_interest=85.0,
            audio_evidence=70.0,
            opening_clarity=8.0,
            ending_completeness=8.0,
            duration_suitability=10.0,
            context_dependency_penalty=0.0,
            total_score=score,
        ),
        gate_result=QualityGateResult(passed=True, status="recommended", rejection_reasons=[], warnings=[]),
        transcript_refs=[],
        scene_refs=[],
        visual_refs=[],
        audio_refs=[],
        ai_explanation={},
        edit_mode="montage",
        montage_segments=[{"start_time": a, "end_time": b, "duration": b - a} for a, b in segs],
    )


def test_segment_novelty_blocks_clone_and_allows_disjoint_envelope_montage(tmp_path: Path):
    svc = HighlightDiscoveryEngine(db_path=tmp_path / "unused.db")

    # History has a montage with segments [100..105, 500..505, 900..905]
    history = [
        {
            "id": "hist_1",
            "start_time": 100.0,
            "end_time": 905.0,
            "duration": 15.0,
            "title": "Prior Edit",
            "segments_json": json.dumps([
                {"start_time": 100.0, "end_time": 105.0},
                {"start_time": 500.0, "end_time": 505.0},
                {"start_time": 900.0, "end_time": 905.0},
            ]),
        }
    ]

    # 1–2s shifted clone sharing segments [101..106] and [500.5..505.5] -> MUST be rejected
    clone = _make_cand("clone", [(101.0, 106.0), (500.5, 505.5), (700.0, 705.0)])
    assert svc._is_candidate_novel_against_history(clone, history, "strict") is False

    # Genuinely fresh montage whose outer span [50..950] overlaps [100..905] but shares ZERO segments -> MUST be allowed!
    fresh = _make_cand("fresh", [(50.0, 56.0), (310.0, 316.0), (944.0, 950.0)])
    assert svc._is_candidate_novel_against_history(fresh, history, "strict") is True


def test_segment_novelty_reads_legacy_ai_explanation_fallback(tmp_path: Path):
    svc = HighlightDiscoveryEngine(db_path=tmp_path / "unused.db")
    legacy_hist = [
        {
            "id": "hist_legacy",
            "start_time": 296.8,
            "end_time": 838.6,
            "duration": 15.0,
            "title": "Legacy Row",
            "segments_json": None,
            "candidate_ai_explanation_json": json.dumps({
                "montage_segments": [
                    {"start_time": 385.0, "end_time": 390.0},
                    {"start_time": 686.7, "end_time": 691.0},
                ]
            }),
        }
    ]
    clone = _make_cand("legacy_clone", [(385.0, 390.0), (686.7, 691.0), (834.3, 838.6)])
    assert svc._is_candidate_novel_against_history(clone, legacy_hist, "strict") is False


def test_narrative_graph_blocks_overlapping_intervals_across_sibling_threads():
    engine = NarrativeGraphEngine(min_edge_coherence=0.2)
    nodes = [
        build_narrative_node(
            node_id="b1", scene_index=1, start_time=10.0, end_time=16.0,
            text="sword clash attack hero", character_ids=["c1"], speaker_labels=["A"],
            camera_shot="wide", narrative_role_hint="setup", motion_score=0.8, base_score=90.0,
        ),
        build_narrative_node(
            node_id="b1_shift", scene_index=2, start_time=11.0, end_time=17.0,
            text="sword clash attack hero shifted", character_ids=["c1"], speaker_labels=["A"],
            camera_shot="medium", narrative_role_hint="setup", motion_score=0.8, base_score=89.0,
        ),
        build_narrative_node(
            node_id="b2", scene_index=3, start_time=22.0, end_time=28.0,
            text="final slash impact hero", character_ids=["c1"], speaker_labels=["A"],
            camera_shot="closeup", narrative_role_hint="climax", motion_score=0.9, base_score=88.0,
        ),
        build_narrative_node(
            node_id="b3", scene_index=4, start_time=60.0, end_time=66.0,
            text="second fight kicks off", character_ids=["c2"], speaker_labels=["B"],
            camera_shot="wide", narrative_role_hint="setup", motion_score=0.85, base_score=82.0,
        ),
        build_narrative_node(
            node_id="b4", scene_index=5, start_time=70.0, end_time=76.0,
            text="second fight finishes strong", character_ids=["c2"], speaker_labels=["B"],
            camera_shot="closeup", narrative_role_hint="climax", motion_score=0.85, base_score=81.0,
        ),
    ]
    threads = engine.select_coherent_montage_threads(nodes, target_count=3, min_duration=10.0, max_duration=30.0)
    used_ids = [n.node_id for th, _, _ in threads for n in th]
    assert not ("b1" in used_ids and "b1_shift" in used_ids)


def test_discover_candidates_generate_more_montage_never_repeats_segments(tmp_path: Path):
    db_path = tmp_path / "test_novelty.db"
    run_migrations(db_path, Path(r"D:\ZezEdit\backend\migrations"))

    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"med_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Test', 'test_proj', '2026-01-01', '2026-01-01')",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, duration_seconds, created_at, updated_at)
            VALUES (?, ?, 'test.mkv', '/tmp/test.mkv', 'video', 120.0, '2026-01-01', '2026-01-01')
            """,
            (asset_id, proj_id),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, created_at, updated_at)
            VALUES (?, ?, ?, 'completed', 'balanced', '2026-01-01', '2026-01-01')
            """,
            (run_id, asset_id, proj_id),
        )
        # Seed 6 well-separated scenes + turns across 120s so run 1 & run 2 have distinct material
        for idx in range(6):
            s0 = float(idx * 18 + 2)
            s1 = s0 + 6.0
            sc_id = f"sc_{idx}"
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.7, '2026-01-01')
                """,
                (sc_id, run_id, asset_id, idx, s0, s1, (s0 + s1) / 2.0),
            )
            conn.execute(
                """
                INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, speaker_label, text, segment_ids_json, turn_type, created_at)
                VALUES (?, ?, ?, ?, ?, 'Speaker 1', ?, '[]', 'statement', '2026-01-01')
                """,
                (f"turn_{idx}", run_id, asset_id, s0, s1, f"Action beat number {idx} striking fast!"),
            )
            conn.execute(
                """
                INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, words_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, '[]', '2026-01-01')
                """,
                (f"seg_{idx}", run_id, asset_id, s0, s1, f"Action beat number {idx} striking fast!"),
            )

    svc = HighlightDiscoveryEngine(db_path=db_path)
    first_batch = svc.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        creative_direction="action_motion",
        target_clip_count=1,
        edit_mode="montage",
    )
    assert len(first_batch) == 1
    first_segs = [(s["start_time"], s["end_time"]) for s in first_batch[0]["montage_segments"]]
    assert len(first_segs) >= 2

    # Verify segments_json was persisted in media_generated_clips_history
    with sqlite_session(db_path) as conn:
        row = conn.execute("SELECT segments_json FROM media_generated_clips_history LIMIT 1").fetchone()
        assert row is not None and row["segments_json"] is not None

    second_batch = svc.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        creative_direction="action_motion",
        target_clip_count=1,
        edit_mode="montage",
        is_generate_more=True,
    )
    if second_batch:
        second_segs = [(s["start_time"], s["end_time"]) for s in second_batch[0].get("montage_segments") or [{"start_time": second_batch[0]["start_time"], "end_time": second_batch[0]["end_time"]}]]
        _, ratio, matched = svc._segments_overlap_metrics(first_segs, second_segs)
        assert ratio < 0.25 and matched < 2
