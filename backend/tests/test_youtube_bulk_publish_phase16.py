"""Phase 16 tests: YouTube metadata quality, independent field generation, isolation, and real progress."""

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.metadata.schemas import ClipEvidenceBundle, IndependentFieldsGenerateRequest
from app.social.metadata.service import SocialMetadataService
from app.social.publishing.scheduler import BulkBatchCreateRequest, BulkScheduleItemInput, BulkSchedulerService


def _seed_two_exports(db_path: Path, storage_root: Path):
    exp_dir = storage_root / "exports"
    exp_dir.mkdir(parents=True, exist_ok=True)
    f1 = exp_dir / "clip_a.mp4"
    f2 = exp_dir / "clip_b.mp4"
    f1.write_bytes(b"fake_mp4_a" * 50)
    f2.write_bytes(b"fake_mp4_b" * 50)

    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, storage_subdir, created_at, updated_at) VALUES ('p16', 'Phase 16 Proj', '', 'p16', '2026-12-03T00:00:00Z', '2026-12-03T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, duration_seconds, file_size_bytes, sha256, created_at, updated_at) "
            "VALUES ('ma16', 'p16', 'raw_source.mp4', 'exports/clip_a.mp4', 'video', 120.0, 500, 'sha16', '2026-12-03T00:00:00Z', '2026-12-03T00:00:00Z')"
        )
        for eid, title, fname, path in [
            ("exp16_a", "Clip A Solar", "clip_a.mp4", "exports/clip_a.mp4"),
            ("exp16_b", "Clip B Coding", "clip_b.mp4", "exports/clip_b.mp4"),
        ]:
            conn.execute(
                "INSERT INTO exports (id, project_id, media_asset_id, title, target_aspect_ratio, output_filename, output_path, duration_seconds, file_size_bytes, status, created_at) "
                "VALUES (?, 'p16', 'ma16', ?, '9:16', ?, ?, 30.0, 500, 'completed', '2026-12-03T00:00:00Z')",
                (eid, title, fname, path),
            )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, created_at, updated_at) "
            "VALUES ('acc_yt16', 'default', 'youtube', 'Channel 16', 'UC_16', 'channel', 'enc_tok', '2026-12-03T00:00:00Z', '2026-12-03T00:00:00Z')"
        )


def test_phase16_independent_fields_partial_failure_manual_preservation_and_isolation(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(storage_root=storage_root, testing=True, social_publishing_enabled=True)
    app = create_app(settings)
    with TestClient(app) as client:
        db_file = storage_root / "db" / "zezedit.db"
        _seed_two_exports(db_file, storage_root)
        svc = SocialMetadataService(settings, db_file)

        # 1. Partial failure: tags & thumbnail succeed while description returns empty
        with patch.object(
            svc.generator,
            "generate_for_platform",
            return_value=(
                {"title": "Valid Solar Title", "description": "", "tags": ["solar", "energy"]},
                [],
                "provider_ai",
                "mock_provider",
                "mock_model",
            ),
        ):
            res_partial = svc.generate_fields(
                IndependentFieldsGenerateRequest(
                    project_id="p16",
                    export_id="exp16_a",
                    platform="youtube",
                    requested_fields=["title", "description", "tags", "thumbnail"],
                )
            )
        assert res_partial.overall_ready is False
        assert res_partial.fields["title"].status == "generated"
        assert res_partial.fields["description"].status == "failed"
        assert res_partial.fields["tags"].status == "generated"
        assert len(res_partial.missing_context_notes) >= 1

        # 2. Manual-edit preservation: edit description manually, regenerate title only -> description preserved
        res_manual = svc.generate_fields(
            IndependentFieldsGenerateRequest(
                project_id="p16",
                export_id="exp16_a",
                platform="youtube",
                requested_fields=["title", "description"],
                manual_values={"description": "Manually written description for Clip A solar highlight."},
            )
        )
        assert res_manual.overall_ready is True
        assert res_manual.fields["description"].status == "manual"
        assert "Manually written description" in res_manual.fields["description"].value

        # 3. Per-video isolation via API endpoint
        r_b = client.post(
            "/api/v1/social/metadata/generate-fields",
            json={
                "project_id": "p16",
                "export_id": "exp16_b",
                "platform": "youtube",
                "requested_fields": ["title", "description", "tags"],
            },
        )
        assert r_b.status_code == 200
        b_data = r_b.json()
        assert b_data["overall_ready"] is True
        assert "Clip B Coding" in b_data["fields"]["title"]["value"]
        assert "Manually written description" not in b_data["fields"]["description"]["value"]


def test_phase16_sanitizer_recovers_missing_description_and_batch_exposes_byte_progress(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(storage_root=storage_root, testing=True, social_publishing_enabled=True)
    app = create_app(settings)
    with TestClient(app):
        db_file = storage_root / "db" / "zezedit.db"
        _seed_two_exports(db_file, storage_root)
        svc = SocialMetadataService(settings, db_file)

        # Verify _sanitize_platform_payload recovers when provider omits description
        ev = ClipEvidenceBundle(
            project_id="p16",
            export_id="exp16_a",
            media_asset_id="ma16",
            export_title="Clip A Solar",
            aspect_ratio="9:16",
            duration_seconds=30.0,
        )
        sanitized = svc.generator._sanitize_platform_payload(
            "youtube", {"title": "Clip A Solar", "description": "", "tags": ["solar"]}, ev
        )
        assert len(sanitized["description"]) >= 10

        # Verify batch snapshot + real byte-level progress enrichment
        sched = BulkSchedulerService(settings, db_file)
        batch = sched.create_batch(
            BulkBatchCreateRequest(
                name="P16 Batch",
                idempotency_key="p16_batch_1",
                schedule_mode="immediate",
                confirmed_by_user=True,
                items=[
                    BulkScheduleItemInput(
                        project_id="p16",
                        export_id="exp16_a",
                        account_id="acc_yt16",
                        platform="youtube",
                        privacy_status="public",
                        metadata={"title": "Clip A Public", "description": "Valid description A", "tags": ["solar"]},
                    )
                ],
            )
        )
        job_id = batch.jobs[0].id
        with sqlite_session(db_file) as conn:
            conn.execute(
                "INSERT INTO social_publish_requests (id, owner_key, project_id, export_id, idempotency_key, confirmed_by_user, confirmed_at, overall_status, created_at, updated_at) "
                "VALUES ('req_16', 'default', 'p16', 'exp16_a', 'req_k_16', 1, '2026-12-03T00:00:00Z', 'running', '2026-12-03T00:00:00Z', '2026-12-03T00:00:00Z')"
            )
            conn.execute(
                "INSERT INTO social_publish_jobs (id, request_id, owner_key, account_id, platform, project_id, export_id, status, current_stage, upload_bytes_sent, upload_total_bytes, created_at, updated_at) "
                "VALUES ('pj_16', 'req_16', 'default', 'acc_yt16', 'youtube', 'p16', 'exp16_a', 'uploading', 'uploading', 250, 500, '2026-12-03T00:00:00Z', '2026-12-03T00:00:00Z')"
            )
            conn.execute(
                "UPDATE scheduled_publications SET publish_job_id = 'pj_16', status = 'publishing' WHERE id = ?",
                (job_id,),
            )

        fetched = sched.get_batch(batch.id)
        assert fetched.jobs[0].privacy_status == "public"
        assert fetched.jobs[0].bytes_uploaded == 250
        assert fetched.jobs[0].total_bytes == 500
        assert fetched.jobs[0].progress_percent == 50.0
        assert fetched.jobs[0].upload_stage == "uploading"
