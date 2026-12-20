"""Phase 10: Unified Canonical Metadata, Inheritance, Locking & Bulk Quality Tests."""

from pathlib import Path
import pytest

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.metadata.schemas import (
    BulkMetadataGenerateRequest,
    BulkMetadataTarget,
    BulkValidateItemInput,
    BulkValidateRequest,
    MetadataDraftUpdateRequest,
    MetadataGenerateRequest,
    SharedMetadataContext,
    SharedMetadataUpdateRequest,
)
from app.social.metadata.service import SocialMetadataService
from app.social.metadata.validators import (
    compute_youtube_tags_serialized_length,
    strip_incompatible_platform_fields,
)


def _setup_db(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    db_file = layout.db / "zezedit.db"
    migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
    run_migrations(db_file, migrations_dir)
    settings = Settings(storage_root=storage_root, social_publishing_enabled=True)
    now = "2026-12-03T10:00:00Z"
    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, storage_subdir, created_at, updated_at) VALUES ('proj_1', 'Gaming', '', 'proj_1', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO projects (id, name, description, storage_subdir, created_at, updated_at) VALUES ('proj_2', 'Other', '', 'proj_2', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, media_type,
                file_size_bytes, sha256, duration_seconds, width, height, fps, created_at, updated_at
            ) VALUES ('med_1', 'proj_1', 'CARRYMINATI PLAYS GTA VI [id1].mp4', 'media/proj_1/a.mp4', 'video', 1000, 'abc', 120.0, 1080, 1920, 30.0, ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, media_asset_id, title, target_aspect_ratio,
                output_filename, output_path, duration_seconds, status, created_at
            ) VALUES ('exp_1', 'proj_1', 'med_1', 'Clip One', '9:16', 'c1.mp4', 'exports/c1.mp4', 20.0, 'completed', ?)
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, media_asset_id, title, target_aspect_ratio,
                output_filename, output_path, duration_seconds, status, created_at
            ) VALUES ('exp_2', 'proj_1', 'med_1', 'Clip Two', '9:16', 'c2.mp4', 'exports/c2.mp4', 22.0, 'completed', ?)
            """,
            (now,),
        )
    return settings, db_file


def test_phase10_shared_context_locking_and_platform_isolation(tmp_path: Path):
    settings, db_file = _setup_db(tmp_path)
    svc = SocialMetadataService(settings, db_file)

    # Generate for all 3 platforms
    drafts = svc.generate_metadata(
        MetadataGenerateRequest(
            project_id="proj_1",
            export_id="exp_1",
            platforms=["youtube", "facebook", "instagram"],
            topic="GTA VI",
        )
    )
    assert {d.platform for d in drafts} == {"youtube", "facebook", "instagram"}

    # Lock YouTube title and edit it manually
    svc.update_draft(
        "exp_1",
        "youtube",
        MetadataDraftUpdateRequest(
            project_id="proj_1",
            metadata={"title": "My Custom Locked Title"},
            locked_fields=["title"],
        ),
    )

    # Update shared context -> must NOT overwrite locked YouTube title
    bundle = svc.update_shared_context(
        "exp_1",
        SharedMetadataUpdateRequest(
            project_id="proj_1",
            shared=SharedMetadataContext(topic="Updated Topic", publishing_context="CTA link"),
        ),
    )
    assert bundle.shared.topic == "Updated Topic"
    assert bundle.platforms["youtube"].current["title"] == "My Custom Locked Title"
    assert bundle.field_provenance["youtube"]["title"] == "manual"

    # Regenerate with force_overwrite=True -> locked title still preserved
    regen = svc.generate_metadata(
        MetadataGenerateRequest(
            project_id="proj_1",
            export_id="exp_1",
            platforms=["youtube"],
            topic="New Topic",
            force_overwrite=True,
        )
    )
    assert regen[0].current["title"] == "My Custom Locked Title"

    # Platform field isolation: YouTube-only fields stripped from Facebook & Instagram
    fb_clean = strip_incompatible_platform_fields(
        "facebook", {"description": "Hi", "tags": ["a"], "category_id": "20", "hashtags": ["#Hi"]}
    )
    assert "tags" not in fb_clean and "category_id" not in fb_clean
    ig_clean = strip_incompatible_platform_fields(
        "instagram", {"caption": "Hi", "tags": ["a"], "title": "YT Title", "hashtags": ["#Hi"]}
    )
    assert "tags" not in ig_clean and "title" not in ig_clean

    # Ownership check
    with pytest.raises(NotFoundError):
        svc.get_unified_bundle("exp_1", project_id="proj_2")


def test_phase10_bulk_generate_partial_failure_and_quality_diagnostics(tmp_path: Path):
    settings, db_file = _setup_db(tmp_path)
    svc = SocialMetadataService(settings, db_file)

    bulk = svc.generate_bulk_metadata(
        BulkMetadataGenerateRequest(
            items=[
                BulkMetadataTarget(project_id="proj_1", export_id="exp_1"),
                BulkMetadataTarget(project_id="proj_1", export_id="nonexistent_exp"),
            ],
            platforms=["youtube", "facebook"],
            topic="GTA VI",
        )
    )
    assert bulk.total == 2
    assert bulk.succeeded == 1
    assert bulk.failed == 1
    assert bulk.results[0].success is True
    assert bulk.results[1].success is False

    # Validate cross-clip duplicate description & >500-char YouTube serialized tag limit
    long_tags = [f"very long tag phrase {i}" for i in range(30)]
    assert compute_youtube_tags_serialized_length(long_tags) > 500
    val = svc.validate_bulk_metadata(
        BulkValidateRequest(
            items=[
                BulkValidateItemInput(
                    export_id="exp_1",
                    platform="youtube",
                    metadata={"title": "Clip 1", "description": "Same text", "tags": long_tags},
                ),
                BulkValidateItemInput(
                    export_id="exp_2",
                    platform="youtube",
                    metadata={"title": "Clip 2", "description": "Same text", "tags": ["gta"]},
                ),
            ]
        )
    )
    assert val.overall_status == "invalid"
    codes_1 = [i["code"] for i in val.results[0]["issues"]]
    assert "YOUTUBE_TAGS_OVER_500" in codes_1
    assert "DUPLICATE_DESCRIPTION_ACROSS_CLIPS" in codes_1
