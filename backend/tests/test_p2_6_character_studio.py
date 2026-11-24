"""Test suite for Milestone P2.6: Character Extraction Studio & Persistent Character Library (Module H)."""

import json
import sqlite3
import subprocess
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import MediaFileMissingError, StorageQuotaExceededError
from app.core.storage import StorageLayout
from app.db.migrator import run_migrations
from app.main import create_app
from app.models.character import (
    ConfirmCandidateRequest,
    ExtractionJobConfig,
    MergeCandidatesRequest,
    RenameCandidateRequest,
    SplitCandidateRequest,
    UpdateProfileRequest,
)
from app.services.character_service import CharacterService


@pytest.fixture
def p2_6_env(tmp_path: Path):
    """Isolated environment with migrations up to 0025, stored media files, and synthetic video."""
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    db_path = layout.db_file

    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(db_path, migrations_dir)

    settings = Settings(
        storage_root=storage_root,
        ffmpeg_path="ffmpeg",
        ffprobe_path="ffprobe",
        ffmpeg_threads=2,
    )

    # Generate synthetic 3-second test video
    raw_dir = storage_root / "projects" / "proj_p2_6" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    video_path = raw_dir / "p2_6_interview.mp4"

    cmd = [
        "ffmpeg",
        "-y",
        "-f", "lavfi",
        "-i", "testsrc=duration=3:size=640x360:rate=25",
        "-f", "lavfi",
        "-i", "sine=frequency=440:duration=3",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(video_path),
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    proj_id = "proj_p2_6"
    stored_file_id = "stf_p2_6_test"
    asset_id = "med_p2_6_test"
    sha256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    now = "2026-11-21T02:00:00Z"

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO projects (id, name, description, storage_subdir, status, created_at, updated_at)
            VALUES (?, 'P2.6 Character Test Project', 'P2.6 Module H', 'proj_p2_6', 'active', ?, ?)
            """,
            (proj_id, now, now),
        )
        cur.execute(
            """
            INSERT INTO stored_media_files (
                id, sha256, file_size_bytes, storage_path, reference_count,
                container_format, video_codec, audio_codec, width, height,
                duration_seconds, created_at, updated_at
            ) VALUES (?, ?, 1024, ?, 1, 'mp4', 'h264', 'aac', 640, 360, 3.0, ?, ?)
            """,
            (stored_file_id, sha256, str(video_path), now, now),
        )
        cur.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, file_size_bytes, duration_seconds,
                width, height, fps, video_codec, audio_codec, stored_file_id, availability_status, created_at, updated_at
            ) VALUES (
                ?, ?, 'p2_6_interview.mp4', ?, 1, 1024, 3.0,
                640, 360, 25.0, 'h264', 'aac', ?, 'present', ?, ?
            )
            """,
            (asset_id, proj_id, str(video_path), stored_file_id, now, now),
        )
        # Insert analysis run and transcript segment for dialogue correlation test
        cur.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_p2_6_1', ?, ?, 'completed', ?, ?)
            """,
            (proj_id, asset_id, now, now),
        )
        cur.execute(
            """
            INSERT INTO transcript_segments (
                id, analysis_run_id, media_asset_id, start_time, end_time, text, language, confidence, words_json, created_at
            ) VALUES ('seg_p2_6_1', 'run_p2_6_1', ?, 0.5, 2.5, 'Welcome to the interview show today.', 'en', 0.95, '[]', ?)
            """,
            (asset_id, now),
        )
        conn.commit()

    return {
        "settings": settings,
        "db_path": db_path,
        "storage_root": storage_root,
        "project_id": proj_id,
        "media_asset_id": asset_id,
        "stored_file_id": stored_file_id,
        "video_path": video_path,
    }


def test_p2_6_frame_sampling_and_clustering(p2_6_env):
    """Test frame sampling, CPU face/saliency detection, non-overlapping screen time, and prominence %."""
    service = CharacterService(
        settings=p2_6_env["settings"],
        db_path=p2_6_env["db_path"],
    )

    cfg = ExtractionJobConfig(
        media_asset_id=p2_6_env["media_asset_id"],
        sample_interval_sec=1.0,
        min_face_size=20,
    )

    job_status = service.run_extraction_job(p2_6_env["project_id"], cfg)
    assert job_status.status == "completed"
    assert job_status.frames_sampled >= 3
    assert job_status.detections_count >= 1
    assert job_status.candidates_count >= 1
    assert job_status.stored_file_id == p2_6_env["stored_file_id"]

    candidates = service.get_candidates(p2_6_env["project_id"], job_id=job_status.id)
    assert len(candidates) >= 1
    c1 = candidates[0]
    assert c1.review_status == "provisional"
    assert c1.observation_count >= 1
    assert c1.sampled_screen_time_seconds > 0.0
    # Prominence percentage must be calculated and non-zero
    assert c1.prominence_pct > 0.0
    assert c1.prominence_pct <= 100.0

    # Verify observations
    assert len(c1.observations) >= 1
    obs = c1.observations[0]
    assert Path(obs.thumbnail_path).exists()
    assert Path(obs.thumbnail_path).stat().st_size > 0
    assert obs.bounding_box.width > 0
    assert obs.bounding_box.height > 0

    # Verify dialogue association has tentative honesty attribution
    overlapping_obs = [o for o in c1.observations if 0.5 <= o.timestamp <= 2.5]
    if overlapping_obs:
        assert overlapping_obs[0].unverified_dialogue is not None
        assert "Welcome to the interview show" in overlapping_obs[0].unverified_dialogue
        assert "Tentative attribution" in overlapping_obs[0].unverified_dialogue
        assert "Unverified speaker identity" in overlapping_obs[0].unverified_dialogue


def test_p2_6_deduplication_job_reuse(p2_6_env):
    """Test P1.8 deduplication alignment: reuses existing completed job unless force_rerun is True."""
    service = CharacterService(
        settings=p2_6_env["settings"],
        db_path=p2_6_env["db_path"],
    )

    cfg1 = ExtractionJobConfig(
        media_asset_id=p2_6_env["media_asset_id"],
        sample_interval_sec=1.0,
    )
    job1 = service.run_extraction_job(p2_6_env["project_id"], cfg1)
    assert job1.status == "completed"

    # Second run without force_rerun should reuse job1
    cfg2 = ExtractionJobConfig(
        media_asset_id=p2_6_env["media_asset_id"],
        sample_interval_sec=1.0,
        force_rerun=False,
    )
    job2 = service.run_extraction_job(p2_6_env["project_id"], cfg2)
    assert job2.id == job1.id

    # Third run with force_rerun should generate a new job
    cfg3 = ExtractionJobConfig(
        media_asset_id=p2_6_env["media_asset_id"],
        sample_interval_sec=1.0,
        force_rerun=True,
    )
    job3 = service.run_extraction_job(p2_6_env["project_id"], cfg3)
    assert job3.id != job1.id
    assert job3.status == "completed"


def test_p2_6_missing_media_protection(p2_6_env):
    """Test P1.7 missing media protection: immediate rejection with MediaFileMissingError."""
    # Mark media as missing in database
    with sqlite3.connect(p2_6_env["db_path"]) as conn:
        conn.execute(
            "UPDATE media_assets SET availability_status = 'missing' WHERE id = ?",
            (p2_6_env["media_asset_id"],),
        )

    service = CharacterService(
        settings=p2_6_env["settings"],
        db_path=p2_6_env["db_path"],
    )

    cfg = ExtractionJobConfig(
        media_asset_id=p2_6_env["media_asset_id"],
        sample_interval_sec=1.0,
    )

    with pytest.raises(MediaFileMissingError) as exc_info:
        service.run_extraction_job(p2_6_env["project_id"], cfg)

    assert "missing or inaccessible" in str(exc_info.value).lower()


def test_p2_6_storage_quota_enforcement(p2_6_env):
    """Test P1.9 storage quota preflight check rejects when temp storage limit is exceeded."""
    # Configure tiny temporary storage quota
    with sqlite3.connect(p2_6_env["db_path"]) as conn:
        conn.execute(
            """
            UPDATE storage_quotas
            SET temp_storage_limit_bytes = 10
            WHERE id = 'default'
            """
        )

    service = CharacterService(
        settings=p2_6_env["settings"],
        db_path=p2_6_env["db_path"],
    )

    cfg = ExtractionJobConfig(
        media_asset_id=p2_6_env["media_asset_id"],
        sample_interval_sec=1.0,
    )

    with pytest.raises(StorageQuotaExceededError) as exc_info:
        service.run_extraction_job(p2_6_env["project_id"], cfg)

    assert "quota" in str(exc_info.value).lower() and "exceed" in str(exc_info.value).lower()


def test_p2_6_human_review_and_audit_events(p2_6_env):
    """Test candidate review workflow: rename, split, merge, reject, and confirm with audit logs."""
    service = CharacterService(
        settings=p2_6_env["settings"],
        db_path=p2_6_env["db_path"],
    )

    cfg = ExtractionJobConfig(
        media_asset_id=p2_6_env["media_asset_id"],
        sample_interval_sec=0.5,
    )
    job_status = service.run_extraction_job(p2_6_env["project_id"], cfg)
    candidates = service.get_candidates(p2_6_env["project_id"], job_id=job_status.id)
    assert len(candidates) >= 1
    c1 = candidates[0]

    # 1. Rename candidate
    renamed = service.rename_candidate(p2_6_env["project_id"], c1.id, "Host Alice")
    assert renamed.label == "Host Alice"

    # 2. Split candidate if multiple observations exist
    if len(c1.observations) >= 2:
        split_obs_ids = [c1.observations[-1].id]
        orig_c, new_c = service.split_candidate(
            p2_6_env["project_id"],
            c1.id,
            SplitCandidateRequest(
                observation_ids_to_split=split_obs_ids,
                new_candidate_label="Guest Bob",
            ),
        )
        assert orig_c.observation_count < len(c1.observations)
        assert new_c.label == "Guest Bob"
        assert new_c.observation_count == 1

        # 3. Merge candidates
        merged = service.merge_candidates(
            p2_6_env["project_id"],
            MergeCandidatesRequest(
                source_candidate_ids=[new_c.id],
                target_candidate_id=orig_c.id,
                new_label="Alice & Guest Combined",
            ),
        )
        assert merged.id == orig_c.id
        assert merged.label == "Alice & Guest Combined"

    # 4. Confirm to Character Library
    profile = service.confirm_candidate(
        p2_6_env["project_id"],
        c1.id,
        ConfirmCandidateRequest(
            name="Alice Host Verified",
            biography="Lead podcast host",
            appearance_tags=["host", "studio", "mic"],
        ),
    )
    assert profile.name == "Alice Host Verified"
    assert profile.biography == "Lead podcast host"
    assert "host" in profile.appearance_tags

    # 5. Export JSON
    export_payload = service.export_character_json(p2_6_env["project_id"], profile.id)
    assert export_payload.profile.id == profile.id
    assert "disclaimer" in export_payload.model_dump()
    assert "biometric" in export_payload.disclaimer.lower()

    # 6. Verify audit events recorded in database
    with sqlite3.connect(p2_6_env["db_path"]) as conn:
        actions = [
            r[0]
            for r in conn.execute(
                "SELECT action_type FROM character_review_events WHERE project_id = ? ORDER BY created_at ASC",
                (p2_6_env["project_id"],),
            ).fetchall()
        ]
        assert "rename" in actions
        assert "confirm" in actions


def test_p2_6_global_media_routes(p2_6_env):
    """Test REST API route parity under /api/v1/media/{media_asset_id}/characters/..."""
    app = create_app()
    app.state.settings = p2_6_env["settings"]

    client = TestClient(app)
    asset_id = p2_6_env["media_asset_id"]

    # 1. Trigger extraction via media route
    res_extract = client.post(
        f"/api/v1/media/{asset_id}/characters/extract",
        json={"media_asset_id": asset_id, "sample_interval_sec": 1.0, "force_rerun": True},
    )
    assert res_extract.status_code == 200
    job_data = res_extract.json()
    assert job_data["status"] == "completed"

    # 2. Check latest status
    res_status = client.get(f"/api/v1/media/{asset_id}/characters/status")
    assert res_status.status_code == 200
    assert res_status.json()["id"] == job_data["id"]

    # 3. List candidates
    res_cands = client.get(f"/api/v1/media/{asset_id}/characters/candidates")
    assert res_cands.status_code == 200
    cands = res_cands.json()
    assert len(cands) >= 1
    cand_id = cands[0]["id"]

    # 4. Rename candidate
    res_rename = client.patch(
        f"/api/v1/media/{asset_id}/characters/candidates/{cand_id}",
        json={"label": "Interviewee Jane"},
    )
    assert res_rename.status_code == 200
    assert res_rename.json()["label"] == "Interviewee Jane"

    # 5. Confirm to library
    res_confirm = client.post(
        f"/api/v1/media/{asset_id}/characters/candidates/{cand_id}/confirm",
        json={"name": "Jane Doe", "biography": "Guest expert", "appearance_tags": ["expert", "guest"]},
    )
    assert res_confirm.status_code == 200
    profile = res_confirm.json()
    assert profile["name"] == "Jane Doe"

    # 6. List library
    res_lib = client.get(f"/api/v1/media/{asset_id}/characters/library")
    assert res_lib.status_code == 200
    assert len(res_lib.json()) >= 1

    # 7. Export JSON
    res_export = client.get(f"/api/v1/media/{asset_id}/characters/library/{profile['id']}/export")
    assert res_export.status_code == 200
    exp = res_export.json()
    assert exp["profile"]["name"] == "Jane Doe"
    assert "disclaimer" in exp
