"""Tests for Task 4.4: Narrative Scene-Beat Graph & Coherence Rejection Gate."""

import json
import uuid
from pathlib import Path

from app.core.config import Settings, PROJECT_ROOT
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.highlight_discovery import HighlightDiscoveryEngine
from app.services.narrative_graph import NarrativeGraphEngine, build_narrative_node


def test_graph_separates_plots_and_rejects_disjoint_beats() -> None:
    graph = NarrativeGraphEngine(min_edge_coherence=0.42)

    # Plot A: Hero & Partner vault heist confrontation (non-contiguous!)
    a1 = build_narrative_node(
        node_id="a1",
        scene_index=0,
        start_time=2.0,
        end_time=8.0,
        text="Why did the vault alarm trigger before midnight?! Look at the security breach.",
        character_ids=["char_01", "char_02"],
        speaker_labels=["Speaker 1"],
        signals_dict={"emotions": {"anger": 0.85}, "actions": {"confrontation_argument": 0.85}, "genres": {"dramatic": 0.85}},
        base_score=86.0,
    )
    a2 = build_narrative_node(
        node_id="a2",
        scene_index=4,
        start_time=45.0,
        end_time=52.0,
        text="Because someone leaked our vault access key during the security briefing!",
        character_ids=["char_01"],
        speaker_labels=["Speaker 1"],
        signals_dict={"emotions": {"anger": 0.90}, "actions": {"confrontation_argument": 0.80}, "genres": {"dramatic": 0.90}},
        base_score=89.0,
    )

    # Plot B: Completely unrelated comedy coffee shop subplot (different chars, zero topic, comedy vs anger)
    b1 = build_narrative_node(
        node_id="b1",
        scene_index=2,
        start_time=20.0,
        end_time=26.0,
        text="Haha that espresso foam mustache looks hilarious on you today!",
        character_ids=["char_03", "char_04"],
        speaker_labels=["Speaker 3"],
        signals_dict={"emotions": {"joy": 0.88}, "actions": {"celebration_triumph": 0.70}, "genres": {"comedy": 0.90}},
        base_score=88.0,
    )

    edge_aa = graph.score_pair(a1, a2, creative_direction="dramatic")
    edge_ab = graph.score_pair(a1, b1, creative_direction="dramatic")
    assert edge_aa.is_coherent is True
    assert edge_aa.total_coherence >= 0.65
    assert edge_ab.is_coherent is False
    assert edge_ab.total_coherence < 0.30

    threads = graph.select_coherent_montage_threads(
        [a1, b1, a2],
        target_count=2,
        min_duration=8.0,
        max_duration=35.0,
        creative_direction="dramatic",
    )
    assert len(threads) == 1
    chosen_ids = {n.node_id for n in threads[0][0]}
    assert chosen_ids == {"a1", "a2"}  # b1 was rejected instead of mixed in!


def test_completely_disconnected_clips_are_all_rejected() -> None:
    graph = NarrativeGraphEngine(min_edge_coherence=0.42)
    n1 = build_narrative_node(
        node_id="n1",
        scene_index=0,
        start_time=1.0,
        end_time=6.0,
        text="Rocket propulsion orbital velocity calculation diagram.",
        character_ids=["char_10"],
        signals_dict={"emotions": {"neutral_calm": 0.8}, "genres": {"educational": 0.9}},
        base_score=75.0,
    )
    n2 = build_narrative_node(
        node_id="n2",
        scene_index=3,
        start_time=40.0,
        end_time=46.0,
        text="Heartbroken crying tears farewell at the train station.",
        character_ids=["char_20"],
        signals_dict={"emotions": {"sadness": 0.92}, "genres": {"emotional": 0.9}},
        base_score=76.0,
    )
    threads = graph.select_coherent_montage_threads([n1, n2], target_count=1, min_duration=8.0, max_duration=30.0)
    assert threads == []


def test_discover_highlights_montage_uses_scene_narrative_metadata(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path, environment="test")
    layout = StorageLayout.from_root(tmp_path)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)

    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Graph Proj', 'gp_sub', datetime('now'), datetime('now'))",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                file_size_bytes, duration_seconds, width, height, fps, created_at, updated_at
            ) VALUES (?, ?, 'movie.mp4', 'movie.mp4', 0, 1000, 90.0, 1280, 720, 30.0, datetime('now'), datetime('now'))
            """,
            (asset_id, proj_id),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', datetime('now'), datetime('now'))",
            (run_id, proj_id, asset_id),
        )
        rows = [
            # Plot A scenes (0 and 2): char_01 & char_02
            ("t1", 2.0, 9.0, "Why did you erase the mission ledger?!", "Speaker 1", 0, ["char_01", "char_02"], "anger", "dramatic"),
            # Unrelated comedic interlude (1): char_03
            ("t2", 24.0, 30.0, "Waiter dropped pancakes laughing everywhere!", "Speaker 3", 1, ["char_03"], "joy", "comedy"),
            # Plot A climax (2): char_01 & char_02
            ("t3", 55.0, 63.0, "Because erasing that ledger was our only escape!", "Speaker 2", 2, ["char_01", "char_02"], "anger", "dramatic"),
        ]
        for tid, st, en, txt, spk, sc_idx, cids, emo, gen in rows:
            conn.execute(
                """
                INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, text, speaker_label, turn_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'statement', datetime('now'))
                """,
                (tid, run_id, asset_id, st, en, txt, spk),
            )
            conn.execute(
                """
                INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, words_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, '[]', datetime('now'))
                """,
                (f"seg_{tid}", run_id, asset_id, st, en, txt),
            )
            sc_id = f"sc_{sc_idx}"
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.85, datetime('now'))
                """,
                (sc_id, run_id, asset_id, sc_idx, st - 1.0, en + 1.0, (st + en) * 0.5),
            )
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_id, scene_index,
                    start_time, end_time, strip_path, motion_score, camera_shot,
                    character_count, interaction_mode, character_ids_json,
                    signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '', 0.4, 'closeup', ?, ?, ?, ?, '{}', ?, datetime('now'))
                """,
                (
                    f"snm_{sc_idx}",
                    run_id,
                    asset_id,
                    sc_id,
                    sc_idx,
                    st - 1.0,
                    en + 1.0,
                    len(cids),
                    "duo" if len(cids) == 2 else "solo",
                    json.dumps(cids),
                    json.dumps({"emotions": {emo: 0.9}, "genres": {gen: 0.9}, "primary_emotion": emo, "primary_genre": gen}),
                    txt,
                ),
            )

    engine = HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)
    results = engine.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        creative_direction="dramatic",
        target_clip_count=2,
        min_duration=10.0,
        max_duration=40.0,
        edit_mode="montage",
        story_mode="storyline",
        use_ai_explanations=False,
    )

    assert len(results) == 1  # Strictly 1 coherent montage; comedic char_03 interlude was rejected
    cand = results[0]
    assert cand["edit_mode"] == "montage"
    assert cand["ai_explanation"]["coherence_score"] >= 0.55
    seg_chars = {cid for seg in cand["montage_segments"] for cid in seg.get("character_ids", [])}
    assert seg_chars == {"char_01", "char_02"}
    assert "char_03" not in seg_chars
