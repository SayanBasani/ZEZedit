"""Task 5.5 tests: contiguous Action Burst Clustering and Hard Action-Floor gate."""

import uuid
from pathlib import Path

from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.highlight_discovery import HighlightDiscoveryEngine


def test_cluster_action_bursts_merges_rapid_anime_cuts_into_continuous_block(tmp_path: Path):
    svc = HighlightDiscoveryEngine(db_path=tmp_path / "unused.db")
    scenes = []
    t = 40.0
    # 9 contiguous rapid fight cuts (1.4s..2.0s each -> total 15.3s)
    for i in range(9):
        dur = 1.7
        scenes.append({
            "id": f"sc_{i}",
            "scene_index": i,
            "start_time": round(t, 2),
            "end_time": round(t + dur, 2),
            "change_score": 0.68,
        })
        t += dur
    # Followed by a slow calm dialogue shot (18s, low motion)
    scenes.append({
        "id": "sc_calm",
        "scene_index": 9,
        "start_time": round(t, 2),
        "end_time": round(t + 18.0, 2),
        "change_score": 0.12,
    })

    bursts = svc._cluster_action_bursts(scenes, min_duration=10.0, max_duration=60.0)
    assert len(bursts) == 1
    assert bursts[0]["start_time"] == 40.0
    assert bursts[0]["end_time"] == round(40.0 + 9 * 1.7, 2)
    assert bursts[0]["cut_count"] == 9


def test_action_floor_gate_blocks_talking_scene_and_captures_full_fight_burst(tmp_path: Path):
    db_path = tmp_path / "test_action_gate.db"
    run_migrations(db_path, Path(r"D:\ZezEdit\backend\migrations"))

    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"med_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'ActionTest', 'act_sub', '2026-01-01', '2026-01-01')",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, duration_seconds, created_at, updated_at)
            VALUES (?, ?, 'fight_ep.mkv', '/tmp/fight_ep.mkv', 'video', 120.0, '2026-01-01', '2026-01-01')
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
        # Segment 1 [5..29s]: calm talking dialogue across 3 slow scenes (NO action)
        for idx, (s0, s1) in enumerate([(5.0, 13.0), (13.0, 21.0), (21.0, 29.0)]):
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.14, '2026-01-01')
                """,
                (f"calm_sc_{idx}", run_id, asset_id, idx, s0, s1, (s0 + s1) / 2.0),
            )
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('obs_calm', ?, ?, 15.0, 'scene_setting', 'Multi-frame strip (18.0 KB, motion=0.10, emotion=neutral_calm, activity=calm_dialogue).', 'heuristic_fallback', 0.8, '2026-01-01')
            """,
            (run_id, asset_id),
        )
        conn.execute(
            """
            INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, speaker_label, text, segment_ids_json, turn_type, created_at)
            VALUES ('turn_calm', ?, ?, 6.0, 28.0, 'Speaker 1', 'Let us talk calmly about tomorrow plans and dinner tonight?', '[]', 'question', '2026-01-01')
            """,
            (run_id, asset_id),
        )
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, words_json, created_at)
            VALUES ('seg_calm', ?, ?, 6.0, 28.0, 'Let us talk calmly about tomorrow plans and dinner tonight?', '[]', '2026-01-01')
            """,
            (run_id, asset_id),
        )

        # Segment 2 [55..73s]: real high-motion rapid anime fight burst (8 cuts x 2.25s = 18s)
        for i in range(8):
            s0 = 55.0 + i * 2.25
            s1 = s0 + 2.25
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0.78, '2026-01-01')
                """,
                (f"fight_sc_{i}", run_id, asset_id, 10 + i, s0, s1, (s0 + s1) / 2.0),
            )
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('obs_fight', ?, ?, 62.0, 'action_intensity', 'Fast sword combat clash and martial arts dodge sequence', 'qwen3-vl:4b-instruct', 0.92, '2026-01-01')
            """,
            (run_id, asset_id),
        )

    svc = HighlightDiscoveryEngine(db_path=db_path)

    # Under action_motion: talking scene [5..29s] must NOT win; full fight burst [55..73s] must win!
    action_results = svc.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        creative_direction="action_motion",
        min_duration=10.0,
        max_duration=45.0,
        target_clip_count=2,
        edit_mode="montage",
        use_ai_explanations=False,
    )
    assert len(action_results) >= 1
    for res in action_results:
        assert res["start_time"] >= 50.0
        assert res["duration"] >= 10.0

    # Under engaging_dialogue (with force_rediscovery=True): calm talking scene [5..29s] must still be selected!
    dialogue_results = svc.discover_highlights(
        project_id=proj_id,
        media_asset_id=asset_id,
        analysis_run_id=run_id,
        creative_direction="engaging_dialogue",
        min_duration=10.0,
        max_duration=45.0,
        target_clip_count=1,
        edit_mode="single",
        force_rediscovery=True,
        novelty_mode="relaxed",
        use_ai_explanations=False,
    )
    assert len(dialogue_results) >= 1
    assert dialogue_results[0]["start_time"] < 30.0
