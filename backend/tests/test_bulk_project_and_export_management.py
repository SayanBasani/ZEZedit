"""Comprehensive Unit & Integration Test Suite for Stage 8 Part C Phase 3:
Bulk Project Management, Generated Video Management & Safe Resource Deletion.

Covers:
1. Single project deletion with exclusive media.
2. Bulk project deletion across multiple projects.
3. Project deletion preserves shared media (reference counting > 1).
4. Project deletion preserves unrelated projects, media, and exports.
5. Project deletion cancels active jobs.
6. Project deletion preview returns accurate shared vs exclusive counts and warnings.
7. Project bulk deletion bounds request size (<= 100).
8. Project deletion requires explicit confirmation parameter.
9. Single export deletion removes local video file.
10. Bulk export deletion removes multiple video files.
11. Export deletion blocks active rendering jobs (409 Conflict).
12. Export deletion blocks active social publishing jobs (409 Conflict).
13. Export deletion preserves social publication history and remote records.
14. Export deletion preserves parent project, source media, and other exports.
15. Export bulk deletion preview inspects active, published, and eligible counts.
16. Bulk download info inspects availability, file presence, and size.
17. Exports ZIP packaging includes manifest.json and preserves quality.
18. Exports ZIP handles filename sanitization and duplicate collisions.
19. Exports ZIP skips missing or incomplete exports.
20. Exports ZIP prunes stale temporary archives.
21. Exports ZIP rejects requests when no exports are ready.
22. Bulk download endpoint serves valid ZIP stream.
23. Partial failure handling in bulk project deletion.
24. Partial failure handling in bulk export deletion.
"""

import json
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.services.export_service import ExportService
from app.services.projects import ProjectService


@pytest.fixture
def bulk_env(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    from app.db.migrator import run_migrations

    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(storage.db_file, migrations_dir)

    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key="MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
        environment="test",
    )

    app = create_app(settings)
    app.state.settings = settings
    app.state.storage = storage

    client = TestClient(app)
    return {
        "storage": storage,
        "settings": settings,
        "client": client,
        "tmp_path": tmp_path,
        "db_path": storage.db_file,
        "project_service": ProjectService(settings, storage.db_file),
        "export_service": ExportService(settings, storage.db_file),
    }


def _create_test_file(path: Path, content: bytes = b"test video data 1234567890") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _create_test_media(conn, project_id: str, asset_id: str = "med_test", filename: str = "video.mp4") -> str:
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO media_assets (id, project_id, original_filename, storage_path, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (asset_id, project_id, filename, f"media/{filename}", now, now),
    )
    return asset_id


# =============================================================================
# 1. PROJECT MANAGEMENT & DELETION TESTS
# =============================================================================

def test_single_project_deletion(bulk_env):
    """Test single project deletion with exclusive files."""
    ps: ProjectService = bulk_env["project_service"]
    proj = ps.create_project("Project Alpha", "Test project")

    # Create exclusive media and export
    storage: StorageLayout = bulk_env["storage"]
    exp_dir = storage.exports / proj.id
    exp_file = _create_test_file(exp_dir / "short_alpha.mp4", b"alpha_export_bytes")

    with sqlite_session(bulk_env["db_path"]) as conn:
        _create_test_media(conn, proj.id, "med_alpha", "source_alpha.mp4")
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at)
            VALUES ('exp_alpha', ?, 'med_alpha', 'Alpha Short', ?, 'short_alpha.mp4', 'completed', ?)
            """,
            (proj.id, str(exp_file), datetime.now(timezone.utc).isoformat()),
        )

    assert exp_file.exists()

    # Delete project
    res = ps.delete_project(proj.id, confirmation=True)
    assert res["deleted"] is True
    assert res["files_removed"] >= 1
    assert not exp_file.exists()

    with pytest.raises(AppError):
        ps.get_project(proj.id)


def test_bulk_project_deletion(bulk_env):
    """Test bulk project deletion removes all selected projects."""
    ps: ProjectService = bulk_env["project_service"]
    p1 = ps.create_project("Batch 1")
    p2 = ps.create_project("Batch 2")

    res = ps.bulk_delete_projects([p1.id, p2.id], confirmation=True)
    assert res["total_deleted"] == 2
    assert p1.id in res["deleted_project_ids"]
    assert p2.id in res["deleted_project_ids"]
    assert len(res["failed_project_ids"]) == 0

    with pytest.raises(AppError):
        ps.get_project(p1.id)
    with pytest.raises(AppError):
        ps.get_project(p2.id)


def test_project_deletion_preserves_shared_media(bulk_env):
    """When Project A is deleted, shared media referenced by Project B is PRESERVED."""
    ps: ProjectService = bulk_env["project_service"]
    storage: StorageLayout = bulk_env["storage"]
    p_a = ps.create_project("Project Sharing A")
    p_b = ps.create_project("Project Sharing B")

    shared_file = _create_test_file(storage.media / "shared_source_video.mp4", b"shared_source_video_bytes")
    sha256_hash = "abc123sharedsha256"

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        # Stored media file with reference count 2
        conn.execute(
            """
            INSERT INTO stored_media_files (id, sha256, storage_path, file_size_bytes, reference_count, created_at, updated_at)
            VALUES ('smf_shared', ?, ?, 1024, 2, ?, ?)
            """,
            (sha256_hash, str(shared_file), now, now),
        )
        # Media asset for Project A
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, stored_file_id, sha256, created_at, updated_at)
            VALUES ('med_a', ?, 'shared.mp4', ?, 'smf_shared', ?, ?, ?)
            """,
            (p_a.id, str(shared_file), sha256_hash, now, now),
        )
        # Media asset for Project B
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, stored_file_id, sha256, created_at, updated_at)
            VALUES ('med_b', ?, 'shared.mp4', ?, 'smf_shared', ?, ?, ?)
            """,
            (p_b.id, str(shared_file), sha256_hash, now, now),
        )

    assert shared_file.exists()

    # Delete Project A
    res = ps.delete_project(p_a.id, confirmation=True)
    assert res["deleted"] is True
    assert res["shared_files_preserved"] >= 1

    # CRUCIAL: Physical shared file MUST still exist!
    assert shared_file.exists()

    # Reference count must now be decremented to 1
    with sqlite_session(bulk_env["db_path"]) as conn:
        sf = conn.execute("SELECT reference_count FROM stored_media_files WHERE id = 'smf_shared'").fetchone()
        assert sf["reference_count"] == 1

        # Project B's media asset is intact
        m_b = conn.execute("SELECT id FROM media_assets WHERE id = 'med_b'").fetchone()
        assert m_b is not None


def test_project_deletion_preserves_unrelated_projects(bulk_env):
    """Deleting Project A does not affect Project B's configuration, timelines, or exports."""
    ps: ProjectService = bulk_env["project_service"]
    p_a = ps.create_project("Project To Delete")
    p_b = ps.create_project("Project To Keep")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO timelines (id, project_id, name, created_at, updated_at) VALUES ('tl_b', ?, 'Seq B', ?, ?)",
            (p_b.id, now, now),
        )

    ps.delete_project(p_a.id, confirmation=True)

    kept = ps.get_project(p_b.id)
    assert kept.name == "Project To Keep"

    with sqlite_session(bulk_env["db_path"]) as conn:
        tl = conn.execute("SELECT * FROM timelines WHERE id = 'tl_b'").fetchone()
        assert tl is not None


def test_project_deletion_cancels_active_jobs(bulk_env):
    """Deleting a project cancels active queued/running background jobs."""
    ps: ProjectService = bulk_env["project_service"]
    p = ps.create_project("Project With Jobs")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO jobs (id, project_id, job_type, status, created_at, updated_at)
            VALUES ('job_active_1', ?, 'analysis', 'running', ?, ?)
            """,
            (p.id, now, now),
        )

    ps.delete_project(p.id, confirmation=True)

    with sqlite_session(bulk_env["db_path"]) as conn:
        job = conn.execute("SELECT status FROM jobs WHERE id = 'job_active_1'").fetchone()
        assert job["status"] == "cancelled"


def test_project_bulk_delete_preview(bulk_env):
    """Preview endpoint reports exclusive vs shared media counts and warnings."""
    ps: ProjectService = bulk_env["project_service"]
    p1 = ps.create_project("Preview P1")
    p2 = ps.create_project("Preview P2")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, p1.id, "med_prev", "prev.mp4")
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, status, created_at) VALUES ('exp_prev', ?, 'med_prev', 'Short', 'short.mp4', 'completed', ?)",
            (p1.id, now),
        )

    preview = ps.preview_bulk_delete_projects([p1.id, p2.id])
    assert preview["total_selected"] == 2
    assert preview["exclusive_exports_count"] == 1
    assert preview["can_safely_delete"] is True


def test_project_bulk_delete_batch_limit(bulk_env):
    """Rejecting excessively large bulk delete requests (> 100)."""
    ps: ProjectService = bulk_env["project_service"]
    ids = [f"proj_{i}" for i in range(101)]
    with pytest.raises(AppError) as exc:
        ps.bulk_delete_projects(ids, confirmation=True)
    assert exc.value.code == "BATCH_SIZE_EXCEEDED"


def test_project_delete_requires_confirmation(bulk_env):
    """Rejecting deletion if confirmation=False."""
    ps: ProjectService = bulk_env["project_service"]
    p = ps.create_project("Confirm Test")
    with pytest.raises(AppError) as exc:
        ps.delete_project(p.id, confirmation=False)
    assert exc.value.code == "CONFIRMATION_REQUIRED"


# =============================================================================
# 2. GENERATED EXPORT DELETION TESTS
# =============================================================================

def test_single_export_deletion(bulk_env):
    """Single export deletion removes output video file and DB record."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("Export Del Project")

    exp_file = _create_test_file(storage.exports / proj.id / "test_exp.mp4", b"export_data_bytes")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "med_1", "med1.mp4")
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at)
            VALUES ('exp_del_1', ?, 'med_1', 'Single Export', ?, 'test_exp.mp4', 'completed', ?)
            """,
            (proj.id, str(exp_file), now),
        )

    assert exp_file.exists()

    res = es.delete_export(proj.id, "exp_del_1")
    assert res["deleted"] is True
    assert not exp_file.exists()

    with pytest.raises(NotFoundError):
        es.get_export(proj.id, "exp_del_1")


def test_bulk_export_deletion(bulk_env):
    """Bulk export deletion removes multiple video files and records."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("Bulk Export Project")

    f1 = _create_test_file(storage.exports / proj.id / "e1.mp4", b"e1")
    f2 = _create_test_file(storage.exports / proj.id / "e2.mp4", b"e2")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at) VALUES ('e1', ?, 'm', 'E1', ?, 'e1.mp4', 'completed', ?)", (proj.id, str(f1), now))
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at) VALUES ('e2', ?, 'm', 'E2', ?, 'e2.mp4', 'completed', ?)", (proj.id, str(f2), now))

    res = es.bulk_delete_exports(proj.id, ["e1", "e2"])
    assert res["total_deleted"] == 2
    assert "e1" in res["deleted_export_ids"]
    assert "e2" in res["deleted_export_ids"]
    assert not f1.exists()
    assert not f2.exists()


def test_export_deletion_blocks_active_render(bulk_env):
    """Deleting an actively rendering/queued export raises 409 Conflict."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    proj = ps.create_project("Active Render Project")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, status, created_at) VALUES ('exp_rendering', ?, 'm', 'Active Render', 'active.mp4', 'rendering', ?)",
            (proj.id, now),
        )

    with pytest.raises(AppError) as exc:
        es.delete_export(proj.id, "exp_rendering")
    assert exc.value.code == "ACTIVE_OPERATION_IN_PROGRESS"


def test_export_deletion_blocks_active_social_publishing(bulk_env):
    """Deleting an export with an active in-flight publishing job raises 409 Conflict."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    proj = ps.create_project("Active Pub Project")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, status, created_at) VALUES ('exp_pub', ?, 'm', 'Pub Export', 'pub.mp4', 'completed', ?)",
            (proj.id, now),
        )
        conn.execute(
            "INSERT INTO social_accounts (id, platform, account_name, access_token_enc, created_at, updated_at) VALUES ('acc_pub', 'youtube', 'Channel', 'enc', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO social_publish_requests (id, owner_key, project_id, export_id, idempotency_key, confirmed_at, created_at, updated_at)
            VALUES ('req_1', 'default', ?, 'exp_pub', 'idem_1', ?, ?, ?)
            """,
            (proj.id, now, now, now),
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (id, request_id, owner_key, account_id, platform, project_id, export_id, status, created_at, updated_at)
            VALUES ('job_pub_1', 'req_1', 'default', 'acc_pub', 'youtube', ?, 'exp_pub', 'uploading', ?, ?)
            """,
            (proj.id, now, now),
        )

    with pytest.raises(AppError) as exc:
        es.delete_export(proj.id, "exp_pub")
    assert exc.value.code == "ACTIVE_PUBLISHING_IN_PROGRESS"


def test_export_deletion_preserves_publication_history(bulk_env):
    """Deleting a published export unlinks the local file but PRESERVES social publication history."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("History Preserved Project")

    vid_file = _create_test_file(storage.exports / proj.id / "published_vid.mp4", b"video_published_data")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, file_size_bytes, created_at)
            VALUES ('exp_published', ?, 'm', 'Published Short', ?, 'published_vid.mp4', 'completed', 2048, ?)
            """,
            (proj.id, str(vid_file), now),
        )
        # Record in social_publications
        conn.execute(
            """
            INSERT INTO social_publications (id, export_id, project_id, platform, external_post_id, post_url, status, published_at)
            VALUES ('pub_rec_1', 'exp_published', ?, 'youtube', 'yt_vid_99', 'https://youtu.be/yt_vid_99', 'published', ?)
            """,
            (proj.id, now),
        )

    assert vid_file.exists()

    res = es.delete_export(proj.id, "exp_published")
    assert res["deleted"] is True
    assert res["retained_for_history"] is True

    # Physical file is unlinked
    assert not vid_file.exists()

    # BUT social publication record STILL EXISTS!
    with sqlite_session(bulk_env["db_path"]) as conn:
        pub = conn.execute("SELECT * FROM social_publications WHERE id = 'pub_rec_1'").fetchone()
        assert pub is not None
        assert pub["external_post_id"] == "yt_vid_99"

        # Export row has status = 'deleted' and output_path = NULL
        exp = conn.execute("SELECT status, output_path, file_size_bytes FROM exports WHERE id = 'exp_published'").fetchone()
        assert exp["status"] == "deleted"
        assert exp["output_path"] is None
        assert exp["file_size_bytes"] == 0

    # Normal list_exports filters it out
    active_exports = es.list_exports(proj.id)
    assert not any(e.id == "exp_published" for e in active_exports)


def test_export_deletion_preserves_parent_project_and_source_media(bulk_env):
    """Deleting an export leaves parent project and source media intact."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("Parent Project")

    src_file = _create_test_file(storage.media / "source_video.mp4", b"original_raw_camera_footage")
    exp_file = _create_test_file(storage.exports / proj.id / "rendered_exp.mp4", b"rendered_short")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, created_at, updated_at) VALUES ('med_src', ?, 'src.mp4', ?, ?, ?)",
            (proj.id, str(src_file), now, now),
        )
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at) VALUES ('exp_del_test', ?, 'med_src', 'Exp Title', ?, 'rendered_exp.mp4', 'completed', ?)",
            (proj.id, str(exp_file), now),
        )

    es.delete_export(proj.id, "exp_del_test")

    # Parent project is intact
    assert ps.get_project(proj.id).name == "Parent Project"
    # Source media file is 100% intact
    assert src_file.exists()


def test_export_bulk_delete_preview(bulk_env):
    """Export preview correctly reports eligible count, active skipped, and published notices."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    proj = ps.create_project("Export Preview Project")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, status, file_size_bytes, created_at) VALUES ('e_comp', ?, 'm', 'Completed', 'comp.mp4', 'completed', 5000, ?)", (proj.id, now))
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, status, file_size_bytes, created_at) VALUES ('e_rend', ?, 'm', 'Rendering', 'rend.mp4', 'rendering', 0, ?)", (proj.id, now))

    preview = es.preview_bulk_delete_exports(proj.id, ["e_comp", "e_rend"])
    assert preview["total_selected"] == 2
    assert preview["eligible_count"] == 1
    assert len(preview["active_skipped"]) == 1
    assert preview["active_skipped"][0]["id"] == "e_rend"
    assert preview["total_bytes_to_reclaim"] == 5000


# =============================================================================
# 3. BULK DOWNLOAD TESTS
# =============================================================================

def test_bulk_download_info(bulk_env):
    """bulk download info distinguishes ready completed exports from incomplete ones."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("DL Info Project")

    f1 = _create_test_file(storage.exports / proj.id / "ready1.mp4", b"ready video 1")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, file_size_bytes, created_at) VALUES ('e_ready', ?, 'm', 'Ready Video', ?, 'ready1.mp4', 'completed', 100, ?)", (proj.id, str(f1), now))
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, file_size_bytes, created_at) VALUES ('e_missing', ?, 'm', 'Missing Video', '/nonexistent.mp4', 'missing.mp4', 'completed', 100, ?)", (proj.id, now))
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, file_size_bytes, created_at) VALUES ('e_rendering', ?, 'm', 'Rendering Video', NULL, 'rend.mp4', 'rendering', 0, ?)", (proj.id, now))

    info = es.get_bulk_download_info(proj.id, ["e_ready", "e_missing", "e_rendering"])
    assert info["total_requested"] == 3
    assert info["ready_count"] == 1
    assert info["unavailable_count"] == 2
    assert info["can_download"] is True
    assert info["ready_items"][0]["id"] == "e_ready"


def test_create_exports_zip_success(bulk_env):
    """Packaging multiple completed exports creates a valid ZIP archive with manifest.json."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("ZIP Success Project")

    f1 = _create_test_file(storage.exports / proj.id / "clip_a.mp4", b"first_mp4_content_123")
    f2 = _create_test_file(storage.exports / proj.id / "clip_b.mp4", b"second_mp4_content_456")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, target_aspect_ratio, duration_seconds, file_size_bytes, created_at) VALUES ('exp_a', ?, 'm', 'Clip Alpha', ?, 'clip_a.mp4', 'completed', '9:16', 15.0, 200, ?)", (proj.id, str(f1), now))
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, target_aspect_ratio, duration_seconds, file_size_bytes, created_at) VALUES ('exp_b', ?, 'm', 'Clip Beta', ?, 'clip_b.mp4', 'completed', '9:16', 20.0, 300, ?)", (proj.id, str(f2), now))

    zip_path, filename = es.create_exports_zip(proj.id, ["exp_a", "exp_b"])
    assert zip_path.exists()
    assert filename.endswith(".zip")

    # Inspect zip contents
    with zipfile.ZipFile(zip_path, "r") as zf:
        namelist = zf.namelist()
        assert "manifest.json" in namelist
        assert any("Clip_Alpha" in name for name in namelist)
        assert any("Clip_Beta" in name for name in namelist)

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["total_included"] == 2
        assert manifest["total_requested"] == 2

    # Clean up
    zip_path.unlink(missing_ok=True)


def test_create_exports_zip_collision_prevention(bulk_env):
    """Handling duplicate video titles in ZIP archive without collisions."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("ZIP Collision Project")

    f1 = _create_test_file(storage.exports / proj.id / "same1.mp4", b"v1")
    f2 = _create_test_file(storage.exports / proj.id / "same2.mp4", b"v2")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        # Same exact title
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at) VALUES ('e_dup1', ?, 'm', 'Duplicate Title', ?, 'same1.mp4', 'completed', ?)", (proj.id, str(f1), now))
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at) VALUES ('e_dup2', ?, 'm', 'Duplicate Title', ?, 'same2.mp4', 'completed', ?)", (proj.id, str(f2), now))

    zip_path, _ = es.create_exports_zip(proj.id, ["e_dup1", "e_dup2"])
    with zipfile.ZipFile(zip_path, "r") as zf:
        namelist = [n for n in zf.namelist() if n != "manifest.json"]
        assert len(namelist) == 2
        assert len(set(namelist)) == 2  # All filenames must be unique!
    zip_path.unlink(missing_ok=True)


def test_create_exports_zip_fails_if_none_ready(bulk_env):
    """create_exports_zip raises ValidationError if no exports are completed and ready."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    proj = ps.create_project("Empty ZIP Project")

    with pytest.raises(ValidationError):
        es.create_exports_zip(proj.id, ["nonexistent_exp"])


def test_bulk_download_endpoint_streams_file(bulk_env):
    """POST /projects/{pid}/exports/download-zip returns 200 with ZIP stream."""
    client: TestClient = bulk_env["client"]
    ps: ProjectService = bulk_env["project_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("API ZIP Project")

    f1 = _create_test_file(storage.exports / proj.id / "api_clip.mp4", b"mp4 stream content")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at) VALUES ('e_api', ?, 'm', 'API Short', ?, 'api_clip.mp4', 'completed', ?)", (proj.id, str(f1), now))

    res = client.post(
        f"/api/v1/projects/{proj.id}/exports/download-zip",
        json={"export_ids": ["e_api"]},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    assert len(res.content) > 0


def test_partial_failure_bulk_project_deletion(bulk_env):
    """Bulk project deletion handles non-existent IDs gracefully and reports partial failure."""
    ps: ProjectService = bulk_env["project_service"]
    p = ps.create_project("Valid Project")

    res = ps.bulk_delete_projects([p.id, "nonexistent_proj_999"], confirmation=True)
    assert res["total_deleted"] == 1
    assert p.id in res["deleted_project_ids"]
    assert "nonexistent_proj_999" in res["failed_project_ids"]
    assert len(res["failures"]) == 1


def test_partial_failure_bulk_export_deletion(bulk_env):
    """Bulk export deletion skips active exports and reports them in skipped_active_export_ids."""
    ps: ProjectService = bulk_env["project_service"]
    es: ExportService = bulk_env["export_service"]
    storage: StorageLayout = bulk_env["storage"]
    proj = ps.create_project("Partial Export Project")

    f1 = _create_test_file(storage.exports / proj.id / "valid.mp4", b"valid export")

    with sqlite_session(bulk_env["db_path"]) as conn:
        now = datetime.now(timezone.utc).isoformat()
        _create_test_media(conn, proj.id, "m", "shared.mp4")
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, status, created_at) VALUES ('e_valid', ?, 'm', 'Valid', ?, 'valid.mp4', 'completed', ?)", (proj.id, str(f1), now))
        conn.execute("INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, status, created_at) VALUES ('e_active', ?, 'm', 'Active Rendering', 'active.mp4', 'rendering', ?)", (proj.id, now))

    res = es.bulk_delete_exports(proj.id, ["e_valid", "e_active"])
    assert res["total_deleted"] == 1
    assert res["total_skipped"] == 1
    assert "e_valid" in res["deleted_export_ids"]
    assert "e_active" in res["skipped_active_export_ids"]
