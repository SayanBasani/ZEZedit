"""Tests for ZE-18.5: Persistent Server-Side Batch Job (1–100) & Peak Action/Expression Clip Ranking."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.creative_batch_service import (
    BATCH_JOB_TYPE,
    CreativeBatchRequest,
    CreativeBatchService,
)
from app.services.creative_style_planner import (
    CoreStylePlannerService,
    CreativeGenerateRequest,
    evaluate_combo_diversity,
    score_moment_peak_quality,
)
from app.services.universal_moment_index import MomentIndexEntry


def _seed_project_and_scenes(db_path: Path, media_path: Path, n_scenes: int = 12) -> tuple[str, str]:
    pid = "proj_ze185"
    mid = "med_ze185"
    now = "2026-12-27T00:00:00+00:00"
    total_dur = float(n_scenes * 6.0)
    with sqlite_session_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, "ZE-18.5 Batch Test", "", now, now, pid),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', 2048, ?, 1280, 720, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (mid, pid, "episode_source.mp4", str(media_path), total_dur, now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', ?, ?)",
            ("run_185", pid, mid, now, now),
        )
        for i in range(n_scenes):
            st = float(i * 6.0)
            et = st + 5.0
            conn.execute(
                """
                INSERT INTO video_scenes (
                    id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                    representative_timestamp, change_score, created_at
                ) VALUES (?, 'run_185', ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"sc_185_{i}", mid, i, st, et, st + 2.5, 0.92 - i * 0.02, now),
            )
        conn.commit()
    return pid, mid


def sqlite_session_conn(db_path: Path):
    return sqlite3.connect(db_path)


def test_score_moment_peak_quality_prefers_action_closeup_expression():
    peak_moment = MomentIndexEntry(
        id="m_peak",
        analysis_run_id="r1",
        media_asset_id="med_1",
        scene_index=0,
        start_time=10.0,
        end_time=14.0,
        duration=4.0,
        motion_score=0.92,
        actions={"fight": 0.95},
        emotions={"anger": 0.88},
        camera_shot="closeup",
        character_count=1,
        character_ids=["char_hero"],
        interaction_mode="solo",
        summary_text="Close-up angry punch impact.",
    )
    flat_wide = MomentIndexEntry(
        id="m_flat",
        analysis_run_id="r1",
        media_asset_id="med_1",
        scene_index=1,
        start_time=20.0,
        end_time=35.0,
        duration=15.0,
        motion_score=0.10,
        actions={},
        emotions={},
        camera_shot="wide",
        character_count=0,
        character_ids=[],
        interaction_mode="none",
        summary_text="Empty hallway wide establishing shot.",
    )
    medium_mid = MomentIndexEntry(
        id="m_mid",
        analysis_run_id="r1",
        media_asset_id="med_1",
        scene_index=2,
        start_time=40.0,
        end_time=44.0,
        duration=4.0,
        motion_score=0.45,
        actions={"walk": 0.35},
        emotions={"neutral": 0.25},
        camera_shot="medium",
        character_count=1,
        character_ids=[],
        interaction_mode="solo",
        summary_text="Character walks down corridor.",
    )

    s_peak = score_moment_peak_quality(peak_moment)
    s_mid = score_moment_peak_quality(medium_mid)
    s_flat = score_moment_peak_quality(flat_wide)

    assert s_peak > s_mid > s_flat
    assert s_peak >= 0.80
    assert s_flat <= 0.15


def test_server_batch_persists_3_diverse_plans_and_queues_renders(tmp_path: Path):
    storage_root = tmp_path / "st_185_sync"
    storage_root.mkdir()
    media_file = storage_root / "episode_source.mp4"
    media_file.write_bytes(b"\x00" * 2048)

    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mid = _seed_project_and_scenes(db_path, media_file, n_scenes=12)

        svc = CreativeBatchService(settings=settings, db_path=db_path)
        req = CreativeBatchRequest(
            request=CreativeGenerateRequest(
                project_id=pid,
                media_asset_ids=[mid],
                primary_style_id="multi_clip_storytelling",
                target_duration_sec=15.0,
                compile_timeline=True,
                save_to_db=True,
            ),
            output_count=3,
            auto_render=True,
            render_preset_id="shorts_reels_9_16",
            target_aspect_ratio="9:16",
        )

        queued_calls: list[tuple[str, str, str]] = []

        def _fake_submit_render(self, project_id: str, timeline_id: str, render_req, parent_job_id=None):
            jid = f"job_rnd_{len(queued_calls) + 1}"
            queued_calls.append((project_id, timeline_id, render_req.title or ""))
            return {
                "job_id": jid,
                "timeline_id": timeline_id,
                "status": "queued",
                "message": "ok",
            }

        with patch(
            "app.services.creative_batch_service.TimelineRenderer.submit_timeline_render",
            autospec=True,
            side_effect=_fake_submit_render,
        ):
            status = svc.submit_batch(req, run_sync=True)

        assert status.batch_job_id.startswith("job_batch_")
        assert status.status == "completed"
        assert status.progress_pct == 100.0
        assert status.output_count == 3
        assert status.completed_count == 3
        assert status.queued_render_count == 3
        assert status.failed_count == 0
        assert len(status.items) == 3
        assert len(queued_calls) == 3
        assert [it.render_job_id for it in status.items] == ["job_rnd_1", "job_rnd_2", "job_rnd_3"]
        assert all("(#" in (it.title or "") for it in status.items)

        # Verify persisted row inside SQLite jobs table
        with sqlite3.connect(db_path) as conn:
            row = conn.execute(
                "SELECT job_type, status, progress_pct FROM jobs WHERE id = ?",
                (status.batch_job_id,),
            ).fetchone()
            assert row is not None
            assert row[0] == BATCH_JOB_TYPE
            assert row[1] == "completed"
            assert float(row[2]) == 100.0

            # Verify all 3 persisted creative plans satisfy Jaccard <= 0.60
            import json

            plan_combos = []
            for it in status.items:
                assert it.plan_id is not None
                prow = conn.execute(
                    "SELECT plan_json FROM creative_editing_plans WHERE id = ?",
                    (it.plan_id,),
                ).fetchone()
                assert prow is not None
                pdata = json.loads(prow[0])
                combo = [
                    (s["source_media_id"], float(s["source_in"]), float(s["source_out"]))
                    for s in pdata.get("segments", [])
                    if s.get("track_slot") != "secondary"
                ]
                assert combo
                ok, jaccard, sym_diff = evaluate_combo_diversity(combo, plan_combos, max_jaccard=0.60, min_clip_diff=2)
                assert ok is True, f"Diversity failed on item {it.index}: J={jaccard}, diff={sym_diff}"
                plan_combos.append(combo)


def test_server_batch_isolates_item_failure_as_partial_failed(tmp_path: Path):
    storage_root = tmp_path / "st_185_partial"
    storage_root.mkdir()
    media_file = storage_root / "episode_source.mp4"
    media_file.write_bytes(b"\x00" * 2048)

    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mid = _seed_project_and_scenes(db_path, media_file, n_scenes=12)

        real_generate = CoreStylePlannerService.generate
        call_counter = {"n": 0}

        def _flaky_generate(self, request):
            idx = call_counter["n"]
            call_counter["n"] += 1
            if idx == 1:
                raise RuntimeError("Simulated transient planner failure on item #2")
            return real_generate(self, request)

        svc = CreativeBatchService(settings=settings, db_path=db_path)
        req = CreativeBatchRequest(
            request=CreativeGenerateRequest(
                project_id=pid,
                media_asset_ids=[mid],
                primary_style_id="multi_clip_storytelling",
                target_duration_sec=15.0,
                compile_timeline=False,
                save_to_db=True,
            ),
            output_count=3,
            auto_render=False,
        )

        with patch.object(CoreStylePlannerService, "generate", autospec=True, side_effect=_flaky_generate):
            status = svc.submit_batch(req, run_sync=True)

        assert status.status == "partial_failed"
        assert status.completed_count == 2
        assert status.failed_count == 1
        assert status.queued_render_count == 0
        assert [it.status for it in status.items] == ["completed", "failed", "completed"]
        assert "Simulated transient planner failure" in (status.items[1].error or "")
        assert status.error_message and "1 of 3" in status.error_message


def test_styles_batch_api_endpoints_async_202_and_status(tmp_path: Path):
    storage_root = tmp_path / "st_185_api"
    storage_root.mkdir()
    media_file = storage_root / "episode_source.mp4"
    media_file.write_bytes(b"\x00" * 2048)

    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mid = _seed_project_and_scenes(db_path, media_file, n_scenes=12)

        resp = client.post(
            "/api/v1/styles/generate-batch",
            json={
                "request": {
                    "project_id": pid,
                    "media_asset_ids": [mid],
                    "primary_style_id": "multi_clip_storytelling",
                    "target_duration_sec": 15.0,
                    "compile_timeline": False,
                    "save_to_db": True,
                },
                "output_count": 3,
                "auto_render": False,
            },
        )
        assert resp.status_code == 202, resp.text
        created = resp.json()
        batch_id = created["batch_job_id"]
        assert batch_id.startswith("job_batch_")
        assert created["output_count"] == 3

        # Poll until background daemon thread completes
        final = created
        deadline = time.time() + 15.0
        while time.time() < deadline:
            r_get = client.get(f"/api/v1/styles/batches/{batch_id}")
            assert r_get.status_code == 200, r_get.text
            final = r_get.json()
            if final["status"] in ("completed", "partial_failed", "failed"):
                break
            time.sleep(0.1)

        assert final["status"] == "completed", final
        assert final["completed_count"] == 3
        assert len(final["items"]) == 3

        # List endpoint includes the persisted batch even after a fresh query
        r_list = client.get(f"/api/v1/styles/batches?project_id={pid}")
        assert r_list.status_code == 200, r_list.text
        listed = r_list.json()
        assert any(b["batch_job_id"] == batch_id for b in listed)

        # Unknown batch returns 404
        r_404 = client.get("/api/v1/styles/batches/job_batch_missing")
        assert r_404.status_code == 404
