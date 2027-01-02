"""ZE-26.1 Verification: Wire anime_action_telemetry downstream + camera-pan suppression + _peak_subclip fix."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.main import create_app
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.highlight_discovery import HighlightDiscoveryEngine
from app.services.universal_moment_index import (
    MomentIndexEntry,
    MomentSearchRequest,
    UniversalMomentIndexService,
)
from app.services.viral_style_planner import _peak_subclip, _score_impact


def _seed_episode_with_telemetry(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings)
    with TestClient(app):
        pass
    db_file = storage_root / "db" / "zezedit.db"
    now = "2026-12-28T00:00:00+00:00"
    vid_path = tmp_path / "sample.mp4"
    # Tiny real MP4 so _peak_subclip fallback path exercises real file FFmpeg decode cleanly
    subprocess.run(
        [
            settings.ffmpeg_path or "ffmpeg",
            "-y",
            "-f", "lavfi",
            "-i", "testsrc=duration=4:size=160x90:rate=10",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(vid_path),
        ],
        capture_output=True,
        check=True,
    )

    telemetry = {
        "flash_timestamps": [45.4, 46.2, 47.1],
        "impact_markers_count": 3,
        "lighting_bursts": [
            {
                "start_time": 44.5,
                "end_time": 48.0,
                "peak_timestamp": 46.2,
                "peak_intensity": 0.94,
                "mean_sat_burst": 0.8,
                "mean_edge_density": 0.7,
                "dominant_kind": "white_flash",
            }
        ],
        "sakuga_windows": [
            {
                # Smooth camera pan across a talking room: high coherence, near-zero shake
                "start_time": 10.0,
                "end_time": 18.0,
                "peak_timestamp": 14.0,
                "sakuga_motion_score": 0.82,
                "active_frame_ratio": 0.9,
                "edge_energy": 0.25,
                "optical_flow_speed": 0.78,
                "camera_shake_score": 0.02,
                "directional_coherence": 0.93,
                "flow_refined": True,
            },
            {
                # Real anime fight burst: chaotic motion + shake
                "start_time": 44.0,
                "end_time": 50.0,
                "peak_timestamp": 46.2,
                "sakuga_motion_score": 0.95,
                "active_frame_ratio": 1.0,
                "edge_energy": 0.85,
                "optical_flow_speed": 0.94,
                "camera_shake_score": 0.42,
                "directional_coherence": 0.31,
                "flow_refined": True,
            },
        ],
        "optical_flow_refined": 2,
        "audio_peak_timestamps": [45.42, 46.18, 47.08],
        "audio_impact_count": 3,
        "scene_action_weights": {"0": 0.15, "1": 0.92},
    }

    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO projects (id, name, description, created_at, updated_at, storage_subdir) "
            "VALUES ('p1', 'Test', '', ?, ?, 'p1')",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, availability_status,
                metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES ('med1', 'p1', 'ep.mkv', ?, 0, 'video', 4096, 60.0, 160, 90, 10.0, 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (str(vid_path), now, now),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, media_asset_id, project_id, profile, status, progress_pct, current_stage,
                stage_details_json, created_at, updated_at
            ) VALUES ('run1', 'med1', 'p1', 'balanced', 'completed', 100.0, 'completed', ?, ?, ?)
            """,
            (json.dumps({"anime_action_telemetry": telemetry}), now, now),
        )
        conn.execute(
            """
            INSERT INTO video_scenes (
                id, media_asset_id, analysis_run_id, scene_index, start_time, end_time,
                representative_timestamp, change_score, created_at
            )
            VALUES
              ('sc0', 'med1', 'run1', 0, 10.0, 18.0, 14.0, 0.45, ?),
              ('sc1', 'med1', 'run1', 1, 44.0, 50.0, 46.2, 0.36, ?)
            """,
            (now, now),
        )
        # Only sc0 (the talking camera-pan scene!) was indexed into scene_narrative_metadata
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, media_asset_id, analysis_run_id, scene_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, summary_text, created_at
            ) VALUES (
                'snm0', 'med1', 'run1', 'sc0', 0, 10.0, 18.0,
                0.96, 'medium', 2, 'dialogue', '[]',
                '{"actions":{"physical_action_combat":0.7},"emotions":{"neutral_calm":0.8}}',
                'Two characters talking while camera pans smoothly across room.', ?
            )
            """,
            (now,),
        )
        conn.commit()
    return settings, db_file, vid_path


def test_action_styles_rank_unindexed_fight_above_dialogue_camera_pan(tmp_path: Path) -> None:
    settings, db_file, _ = _seed_episode_with_telemetry(tmp_path)
    idx_svc = UniversalMomentIndexService(settings=settings, db_path=db_file)

    moments = idx_svc.search_moments(MomentSearchRequest(media_asset_ids=["med1"], limit=20))
    assert len(moments) == 2

    pan_m = next(m for m in moments if m.scene_index == 0)
    fight_m = next(m for m in moments if m.scene_index == 1)

    assert pan_m.camera_pan_suspect is True
    assert fight_m.camera_pan_suspect is False
    assert (fight_m.anime_action_score or 0.0) > 0.7
    assert _score_impact(fight_m) > _score_impact(pan_m)

    # Generating an action_compilation plan must pick the real fight scene first!
    planner = CoreStylePlannerService(settings=settings, db_path=db_file)
    res = planner.generate(
        CreativeGenerateRequest(
            project_id="p1",
            media_asset_ids=["med1"],
            primary_style_id="action_compilation",
            target_duration_sec=10.0,
            compile_timeline=False,
        )
    )
    assert res.plan.segments[0].source_in >= 44.0


def test_peak_subclip_uses_telemetry_hit_and_handles_real_video_without_typeerror(tmp_path: Path) -> None:
    settings, _, vid_path = _seed_episode_with_telemetry(tmp_path)
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"

    # Case 1: O(1) telemetry hit lock onto ~46.2s flash + 50ms audio collision
    m_tel = MomentIndexEntry(
        id="m1",
        media_asset_id="med1",
        analysis_run_id="run1",
        scene_index=1,
        start_time=40.0,
        end_time=52.0,
        duration=12.0,
        motion_score=0.9,
        camera_shot="medium",
        character_count=1,
        interaction_mode="action",
        anime_action_score=0.92,
        flash_timestamps=[46.2],
        audio_impact_timestamps=[46.18],
    )
    s_in, s_out, pk_off = _peak_subclip(m_tel, {"med1": vid_path}, ffmpeg_bin, 1.0)
    assert s_in <= 46.2 <= s_out
    assert 0.0 <= pk_off <= 1.0

    # Case 2: No telemetry — previously crashed with TypeError on find_action_impact_peak tuple!
    m_raw = MomentIndexEntry(
        id="m2",
        media_asset_id="med1",
        analysis_run_id="run1",
        scene_index=0,
        start_time=0.0,
        end_time=3.5,
        duration=3.5,
        motion_score=0.8,
        camera_shot="medium",
        character_count=0,
        interaction_mode="scenery",
    )
    r_in, r_out, r_pk = _peak_subclip(m_raw, {"med1": vid_path}, ffmpeg_bin, 0.8)
    assert 0.0 <= r_in < r_out <= 3.5
    assert round(r_out - r_in, 2) <= 0.85
    assert r_pk >= 0.0


def test_highlight_discovery_scores_anime_fight_over_camera_pan_dialogue(tmp_path: Path) -> None:
    settings, db_file, _ = _seed_episode_with_telemetry(tmp_path)
    hd = HighlightDiscoveryEngine(settings=settings, db_path=db_file)
    with sqlite_session(db_file) as conn:
        import json as _json
        row = conn.execute("SELECT stage_details_json FROM analysis_runs WHERE id = 'run1'").fetchone()
        tel = _json.loads(row[0])["anime_action_telemetry"]

    t_idx = hd._build_temporal_index(
        words=[],
        segments=[],
        turns=[{"id": "t1", "start_time": 10.5, "end_time": 17.5, "text": "We should walk quietly.", "speaker_label": "S1"}],
        scenes=[
            {"id": "sc0", "scene_index": 0, "start_time": 10.0, "end_time": 18.0, "change_score": 0.45},
            {"id": "sc1", "scene_index": 1, "start_time": 44.0, "end_time": 50.0, "change_score": 0.36},
        ],
        observations=[],
        anime_telemetry=tel,
    )
    pan_cand = hd._score_candidate(
        cand={"start_time": 10.0, "end_time": 18.0, "source": "scene_boundary", "text": ""},
        segments=[],
        turns=[{"id": "t1", "start_time": 10.5, "end_time": 17.5, "text": "We should walk quietly.", "speaker_label": "S1"}],
        scenes=[{"id": "sc0", "scene_index": 0, "start_time": 10.0, "end_time": 18.0, "change_score": 0.45}],
        observations=[],
        audio_data={"has_audio": 1, "rms_energy": 0.1, "speech_percentage": 0.9},
        words=[],
        media_duration=60.0,
        min_duration=3.0,
        max_duration=30.0,
        creative_direction="action_motion",
        generation_run_id="gr1",
        temporal_index=t_idx,
    )
    fight_cand = hd._score_candidate(
        cand={"start_time": 44.0, "end_time": 50.0, "source": "scene_boundary", "text": ""},
        segments=[],
        turns=[],
        scenes=[{"id": "sc1", "scene_index": 1, "start_time": 44.0, "end_time": 50.0, "change_score": 0.36}],
        observations=[],
        audio_data={"has_audio": 1, "rms_energy": 0.15, "speech_percentage": 0.1},
        words=[],
        media_duration=60.0,
        min_duration=3.0,
        max_duration=30.0,
        creative_direction="action_motion",
        generation_run_id="gr1",
        temporal_index=t_idx,
    )
    assert fight_cand.score_breakdown.total_score > pan_cand.score_breakdown.total_score
    assert fight_cand.category.startswith("Action")
