"""Phase 2 tests: ZE-2.1 Universal Taxonomy & Moment Index, ZE-2.2 Optical-Flow Match-Cut & Multi-Source, ZE-2.3 Entity Overrides."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.services.motion_continuity import (
    analyze_frame_pair,
    compute_match_cut_score,
    extract_continuity_signature_from_video,
)
from app.services.narrative_taxonomy import (
    ACTION_TAXONOMY,
    EMOTION_TAXONOMY,
    GENRE_TAXONOMY,
    classify_text_signals,
)


def _setup_db(tmp_path: Path):
    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    return Settings(storage_root=storage_root), db_path


def _seed_multi_source_scenes(db_path: Path):
    now = "2026-12-25T18:10:00Z"
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_u', 'Universal', 'active', 'proj_u', '{}', ?, ?)",
            (now, now),
        )
        for mid, fname in (("med_a", "sports.mp4"), ("med_b", "anime.mkv")):
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, 'proj_u', ?, ?, 0, 'video', 100, 30.0, 1280, 720, 30.0, 'h264', 'aac',
                          'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (mid, fname, f"/tmp/{fname}", now, now),
            )
            conn.execute(
                "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, profile, config_json, progress_pct, created_at, updated_at) "
                "VALUES (?, 'proj_u', ?, 'completed', 'balanced', '{}', 100.0, ?, ?)",
                (f"run_{mid}", mid, now, now),
            )

        # Sports goal scene in med_a
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, prosody_json, summary_text, created_at
            ) VALUES (?, 'run_med_a', 'med_a', 0, 2.0, 7.0, 0.88, 'wide', 3, 'group', ?, ?, '{}', ?, ?)
            """,
            (
                "snm_a1",
                json.dumps(["char_1"]),
                json.dumps({"emotions": {"triumph": 0.9}, "actions": {"sports_play": 0.95}, "genres": {"sports": 0.9}}),
                "Striker scores winning goal in stadium",
                now,
            ),
        )
        # Anime explosion + transformation in med_b
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, prosody_json, summary_text, created_at
            ) VALUES (?, 'run_med_b', 'med_b', 1, 10.0, 14.5, 0.94, 'close', 1, 'solo', ?, ?, '{}', ?, ?)
            """,
            (
                "snm_b1",
                json.dumps(["char_2"]),
                json.dumps(
                    {
                        "emotions": {"determination": 0.85},
                        "actions": {"explosion_impact": 0.9, "transformation_reveal": 0.8},
                        "genres": {"action": 0.95},
                    }
                ),
                "Hero awakens glowing aura amid shockwave",
                now,
            ),
        )
        # Two fragmented character rows in med_b for manual merge test
        conn.execute(
            "INSERT INTO narrative_characters (id, analysis_run_id, media_asset_id, character_key, appearance_count, descriptor_json, first_seen_time, last_seen_time, created_at) "
            "VALUES ('nc_1', 'run_med_b', 'med_b', 'char_1', 2, '{}', 1.0, 5.0, ?)",
            (now,),
        )
        conn.execute(
            "INSERT INTO narrative_characters (id, analysis_run_id, media_asset_id, character_key, appearance_count, descriptor_json, first_seen_time, last_seen_time, created_at) "
            "VALUES ('nc_2', 'run_med_b', 'med_b', 'char_2', 1, '{}', 10.0, 14.5, ?)",
            (now,),
        )
        conn.commit()


def test_ze_2_1_expanded_universal_taxonomy():
    assert len(EMOTION_TAXONOMY) >= 14
    assert len(ACTION_TAXONOMY) >= 14
    assert len(GENRE_TAXONOMY) >= 12

    sig_sport = classify_text_signals("Incredible goal in the stadium championship match with triumph!")
    assert sig_sport.actions.get("sports_play", 0.0) > 0.0
    assert sig_sport.emotions.get("triumph", 0.0) > 0.0
    assert sig_sport.genres.get("sports", 0.0) > 0.0

    sig_game = classify_text_signals("Clutch headshot combo in boss fight gameplay!")
    assert sig_game.actions.get("gameplay_event", 0.0) > 0.0
    assert sig_game.genres.get("gaming", 0.0) > 0.0


def test_ze_2_2_optical_flow_match_cut_scoring():
    # Build two synthetic rightward-panning frames with warm orange palette
    base = np.zeros((180, 320, 3), dtype=np.uint8)
    base[:] = (30, 120, 220)
    cv2.rectangle(base, (60, 40), (140, 140), (255, 255, 255), -1)

    shifted_right = np.roll(base, shift=12, axis=1)
    shifted_left = np.roll(base, shift=-12, axis=1)

    sig_right_a = analyze_frame_pair(base, shifted_right)
    sig_right_b = analyze_frame_pair(base, shifted_right)
    sig_left = analyze_frame_pair(base, shifted_left)

    same_dir = compute_match_cut_score(sig_right_a, sig_right_b)
    opp_dir = compute_match_cut_score(sig_right_a, sig_left)

    assert sig_right_a.flow_dx > 0.0
    assert sig_left.flow_dx < 0.0
    assert same_dir.direction_continuity > opp_dir.direction_continuity
    assert same_dir.total_score > opp_dir.total_score
    assert same_dir.is_match_cut_candidate is True

    # Real fixture video extraction sanity check
    fixture = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    if fixture.exists():
        real_sig = extract_continuity_signature_from_video(fixture, 0.0, 2.0, edge="end")
        assert real_sig is not None
        assert len(real_sig.color_hist) > 0


def test_ze_2_1_to_2_3_multi_source_search_and_entity_override_api(tmp_path: Path):
    settings, db_path = _setup_db(tmp_path)
    _seed_multi_source_scenes(db_path)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # Taxonomy endpoint
        r_tax = client.get("/api/v1/styles/taxonomy")
        assert r_tax.status_code == 200
        assert len(r_tax.json()["emotions"]) >= 14
        assert len(r_tax.json()["actions"]) >= 14

        # Multi-source search pooling across med_a and med_b
        r_multi = client.post(
            "/api/v1/styles/moments/search",
            json={"media_asset_ids": ["med_a", "med_b"], "min_motion": 0.5},
        )
        assert r_multi.status_code == 200
        items = r_multi.json()
        assert len(items) == 2
        assert {i["media_asset_id"] for i in items} == {"med_a", "med_b"}

        # Single-asset action filter
        r_sport = client.get("/api/v1/styles/media/med_a/moments?action=sports_play")
        assert r_sport.status_code == 200
        assert len(r_sport.json()) == 1
        assert r_sport.json()[0]["id"] == "snm_a1"

        # Entity rename + merge override
        r_ren = client.post(
            "/api/v1/styles/media/med_b/entities/override",
            json={"action": "rename", "character_key": "char_1", "display_name": "Hero"},
        )
        assert r_ren.status_code == 200
        hero = next(e for e in r_ren.json() if e["character_key"] == "char_1")
        assert hero["display_name"] == "Hero"

        r_merge = client.post(
            "/api/v1/styles/media/med_b/entities/override",
            json={"action": "merge", "character_key": "char_2", "target_character_key": "char_1"},
        )
        assert r_merge.status_code == 200
        entities = {e["character_key"]: e for e in r_merge.json()}
        assert entities["char_1"]["appearance_count"] == 3
        assert entities["char_2"]["excluded"] is True
        assert len(entities["char_1"]["appearances"]) == 1
