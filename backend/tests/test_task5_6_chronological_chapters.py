"""Task 5.6 tests: chapter-local graph clustering, strict chronological ordering, and dead-pause bridging."""

import uuid
from pathlib import Path
from types import SimpleNamespace

from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.highlight_discovery import HighlightDiscoveryEngine
from app.services.montage_planner import plan_senior_editorial_montage
from app.services.narrative_graph import NarrativeGraphEngine, build_narrative_node


def _beat(bid: str, s0: float, s1: float, hook: float = 50.0, emo: float = 60.0, total: float = 75.0):
    return SimpleNamespace(
        id=bid,
        start_time=s0,
        end_time=s1,
        duration=round(s1 - s0, 3),
        suggested_title=f"Beat {bid}",
        transcript_excerpt="Sample chapter dialogue line.",
        score_breakdown=SimpleNamespace(
            hook_strength=hook,
            visual_interest=70.0,
            emotional_intensity=emo,
            action_motion=40.0,
            total_score=total,
        ),
    )


def test_long_episode_keeps_threads_inside_local_chapters():
    engine = NarrativeGraphEngine(min_edge_coherence=0.40)
    # Chapter A: t=60..115s, Chapter B: t=820..880s (even with same character + shared secret topic!)
    nodes = [
        build_narrative_node(
            node_id="a1", scene_index=1, start_time=60.0, end_time=67.0,
            text="Why did the secret archive open so early?", character_ids=["char_01"], speaker_labels=["S1"],
            signals_dict={"emotions": {"surprise": 0.8}, "genres": {"dramatic": 0.8}}, base_score=92.0,
        ),
        build_narrative_node(
            node_id="a2", scene_index=2, start_time=78.0, end_time=86.0,
            text="Because the secret ledger was unlocked inside the archive.", character_ids=["char_01"], speaker_labels=["S1"],
            signals_dict={"emotions": {"anger": 0.85}, "genres": {"dramatic": 0.85}}, base_score=86.0,
        ),
        build_narrative_node(
            node_id="a3", scene_index=3, start_time=102.0, end_time=110.0,
            text="Close the archive door right now!", character_ids=["char_01"], speaker_labels=["S1"],
            signals_dict={"emotions": {"anger": 0.9}, "genres": {"dramatic": 0.9}}, base_score=87.0,
        ),
        build_narrative_node(
            node_id="b1", scene_index=40, start_time=820.0, end_time=828.0,
            text="Look at the secret seal on the temple gate!", character_ids=["char_01"], speaker_labels=["S1"],
            signals_dict={"emotions": {"anger": 0.9}, "genres": {"dramatic": 0.9}}, base_score=90.0,
        ),
        build_narrative_node(
            node_id="b2", scene_index=41, start_time=842.0, end_time=850.0,
            text="The temple secret awakens before midnight.", character_ids=["char_01"], speaker_labels=["S1"],
            signals_dict={"emotions": {"anger": 0.9}, "genres": {"dramatic": 0.9}}, base_score=89.0,
        ),
    ]
    threads = engine.select_coherent_montage_threads(
        nodes, target_count=2, min_duration=12.0, max_duration=60.0, creative_direction="dramatic", story_mode="auto"
    )
    assert len(threads) == 2
    for th_nodes, _, _ in threads:
        starts = [n.start_time for n in th_nodes]
        assert starts == sorted(starts)
        assert (max(n.end_time for n in th_nodes) - min(starts)) <= 120.0
        # Never mix Chapter A (<200s) with Chapter B (>800s)
        assert all(t < 200.0 for t in starts) or all(t > 800.0 for t in starts)


def test_chronological_planner_never_rewinds_and_bridges_micro_gaps():
    # Middle beat b2 has highest hook_strength (98), earlier beat b1 has 40 -> chronological=True MUST NOT put b2 before b1!
    b1 = _beat("b1", 10.0, 15.0, hook=40.0, total=76.0)
    b2 = _beat("b2", 15.8, 21.0, hook=98.0, total=88.0)  # 0.8s micro-gap from b1 -> should bridge cleanly!
    b3 = _beat("b3", 32.0, 38.0, hook=50.0, emo=92.0, total=84.0)  # 11s dead pause trimmed out

    node_map = {
        b.id: build_narrative_node(
            node_id=b.id, scene_index=i, start_time=b.start_time, end_time=b.end_time,
            text="Dialogue progression", character_ids=["c1"], camera_shot="medium",
        )
        for i, b in enumerate((b1, b2, b3))
    }
    plans, _ = plan_senior_editorial_montage(
        [b2, b3, b1], node_map, artistic_style="natural", chronological=True
    )
    assert len(plans) == 2  # b1+b2 bridged across 0.8s gap into [10..21], b3 stays [32..38]
    assert plans[0].start_time == 10.0
    assert plans[0].end_time == 21.0
    assert plans[0].boundary_reason == "dead_pause_bridged"
    assert plans[0].role == "hook"
    assert plans[1].start_time == 32.0
    assert plans[1].role == "climax"


def test_discover_highlights_produces_strictly_chronological_chapter_montage(tmp_path: Path):
    db_path = tmp_path / "test_chronological.db"
    run_migrations(db_path, Path(r"D:\ZezEdit\backend\migrations"))

    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"med_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'ChronoProj', 'chr_sub', '2026-01-01', '2026-01-01')",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, duration_seconds, created_at, updated_at)
            VALUES (?, ?, 'ep.mkv', '/tmp/ep.mkv', 'video', 900.0, '2026-01-01', '2026-01-01')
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
        beats = [
            (40.0, 46.0, "Look at the ancient seal breaking now!"),
            (54.0, 60.0, "Why did the seal open before midnight?!"),
            (70.0, 77.0, "Because the guardian lost control of the blade!"),
            (680.0, 686.0, "Hours later the ancient seal shines in another city."),
            (695.0, 701.0, "Now the second guardian awakens too!"),
        ]
        for idx, (s0, s1, txt) in enumerate(beats):
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.65, '2026-01-01')
                """,
                (f"sc_{idx}", run_id, asset_id, idx, s0, s1, (s0 + s1) / 2.0),
            )
            conn.execute(
                """
                INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, speaker_label, text, segment_ids_json, turn_type, created_at)
                VALUES (?, ?, ?, ?, ?, 'Speaker 1', ?, '[]', 'exclamation', '2026-01-01')
                """,
                (f"turn_{idx}", run_id, asset_id, s0, s1, txt),
            )
            conn.execute(
                """
                INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, words_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, '[]', '2026-01-01')
                """,
                (f"seg_{idx}", run_id, asset_id, s0, s1, txt),
            )

    svc = HighlightDiscoveryEngine(db_path=db_path)
    results = svc.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        creative_direction="dramatic",
        target_clip_count=2,
        edit_mode="montage",
        use_ai_explanations=False,
    )
    assert len(results) >= 1
    for res in results:
        segs = res["montage_segments"]
        assert len(segs) >= 2
        starts = [s["start_time"] for s in segs]
        assert starts == sorted(starts)
        assert (max(s["end_time"] for s in segs) - min(starts)) <= 210.0
