"""Integration tests for bulk media operations, bulk project deletion, zip packaging, and social publishing."""

import base64
import io
import json
import os
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app


@pytest.fixture
def social_enabled_client(isolated_storage: StorageLayout):
    """Yield a TestClient with ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=True and a valid 256-bit key."""
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    settings = Settings(
        storage_root=isolated_storage.root,
        ollama_base_url="http://127.0.0.1:19999",
        ollama_timeout_seconds=0.3,
        social_publishing_enabled=True,
        social_encryption_key=key_b64,
    )
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        yield client


def test_bulk_project_deletion_cascades_safely(
    isolated_client: TestClient, isolated_storage: StorageLayout
) -> None:
    """Verify multi-project bulk deletion safely cascades while preserving unselected projects and shared media."""
    # 1. Create two independent projects
    res1 = isolated_client.post("/api/v1/projects", json={"name": "Project Alpha", "description": "To be deleted"})
    assert res1.status_code == 201
    p1_id = res1.json()["id"]

    res2 = isolated_client.post("/api/v1/projects", json={"name": "Project Beta", "description": "To be preserved"})
    assert res2.status_code == 201
    p2_id = res2.json()["id"]

    # 2. Add media assets to both projects
    with sqlite_session(isolated_storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'online', '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')
            """,
            ("asset_p1_1", p1_id, "video1.mp4", str(isolated_storage.media / "video1.mp4")),
        )
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'online', '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')
            """,
            ("asset_p2_1", p2_id, "video2.mp4", str(isolated_storage.media / "video2.mp4")),
        )

    # 3. Bulk delete Project Alpha (requiring explicit confirmation)
    no_confirm_res = isolated_client.post(
        "/api/v1/projects/bulk-delete",
        json={"project_ids": [p1_id], "confirmation": False},
    )
    assert no_confirm_res.status_code == 400

    # With confirmation
    bulk_del_res = isolated_client.post(
        "/api/v1/projects/bulk-delete",
        json={"project_ids": [p1_id], "confirmation": True},
    )
    assert bulk_del_res.status_code == 200
    data = bulk_del_res.json()
    assert p1_id in data["deleted_project_ids"]
    assert data["total_deleted"] == 1

    # 4. Verify Project Alpha is deleted from DB and Project Beta remains
    with sqlite_session(isolated_storage.db_file) as conn:
        p1_row = conn.execute("SELECT id FROM projects WHERE id = ?", (p1_id,)).fetchone()
        assert p1_row is None

        p2_row = conn.execute("SELECT id FROM projects WHERE id = ?", (p2_id,)).fetchone()
        assert p2_row is not None

        # Verify child media asset for Project Alpha was cascaded
        a1_row = conn.execute("SELECT id FROM media_assets WHERE id = 'asset_p1_1'").fetchone()
        assert a1_row is None

        # Verify Project Beta's child media asset is untouched
        a2_row = conn.execute("SELECT id FROM media_assets WHERE id = 'asset_p2_1'").fetchone()
        assert a2_row is not None


def test_bulk_export_deletion_and_zip_download(
    isolated_client: TestClient, isolated_storage: StorageLayout
) -> None:
    """Verify bulk deletion of rendered exports and bulk ZIP download packaging."""
    # 1. Create a project and media asset
    proj_res = isolated_client.post("/api/v1/projects", json={"name": "Exports Test Project"})
    assert proj_res.status_code == 201
    pid = proj_res.json()["id"]

    # 2. Create physical dummy MP4 files inside storage root
    exports_dir = isolated_storage.exports
    exports_dir.mkdir(parents=True, exist_ok=True)
    file1 = exports_dir / "rendered_clip_1.mp4"
    file2 = exports_dir / "rendered_clip_2.mp4"
    file1.write_bytes(b"dummy mp4 video bytes 1")
    file2.write_bytes(b"dummy mp4 video bytes 2")

    # 3. Insert export records
    exp1_id = "exp_test_001"
    exp2_id = "exp_test_002"
    with sqlite_session(isolated_storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('media_01', ?, 'source.mp4', 'dummy', 'online', '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')
            """,
            (pid,),
        )
        for eid, fpath, title in [
            (exp1_id, file1, "Viral Short One"),
            (exp2_id, file2, "Viral Short Two"),
        ]:
            conn.execute(
                """
                INSERT INTO exports (
                    id, project_id, media_asset_id, title, export_preset, target_aspect_ratio,
                    target_width, target_height, video_codec, audio_codec, pixel_fmt, fps, crf,
                    audio_bitrate, output_path, output_filename, file_size_bytes, duration_seconds,
                    status, validation_status, created_at
                ) VALUES (
                    ?, ?, 'media_01', ?, 'shorts_9_16', '9:16',
                    1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                    '128k', ?, ?, 24, 15.0,
                    'completed', 'valid', '2026-11-24T00:00:00Z'
                )
                """,
                (eid, pid, title, str(fpath), fpath.name),
            )

    # 4. Test Bulk ZIP Download
    zip_res = isolated_client.post(
        f"/api/v1/projects/{pid}/exports/download-zip",
        json={"export_ids": [exp1_id, exp2_id]},
    )
    assert zip_res.status_code == 200
    assert zip_res.headers["content-type"] == "application/zip"

    # Verify ZIP contents
    zip_bytes = io.BytesIO(zip_res.content)
    with zipfile.ZipFile(zip_bytes, mode="r") as zf:
        namelist = zf.namelist()
        assert "manifest.json" in namelist
        # Verify exported video filenames inside zip
        assert any("Viral_Short_One" in name for name in namelist)
        assert any("Viral_Short_Two" in name for name in namelist)

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["total_requested"] == 2
        assert manifest["total_included"] == 2

    # 5. Test Bulk Export Deletion (delete exp1 only)
    del_res = isolated_client.post(
        f"/api/v1/projects/{pid}/exports/bulk-delete",
        json={"export_ids": [exp1_id]},
    )
    assert del_res.status_code == 200
    del_data = del_res.json()
    assert exp1_id in del_data["deleted_export_ids"]
    assert del_data["total_deleted"] == 1

    # Verify physical file1 is unlinked, but file2 and media_01 remain intact
    assert not file1.exists()
    assert file2.exists()

    with sqlite_session(isolated_storage.db_file) as conn:
        assert conn.execute("SELECT id FROM exports WHERE id = ?", (exp1_id,)).fetchone() is None
        assert conn.execute("SELECT id FROM exports WHERE id = ?", (exp2_id,)).fetchone() is not None
        assert conn.execute("SELECT id FROM media_assets WHERE id = 'media_01'").fetchone() is not None


def test_social_publishing_platforms_and_capabilities(social_enabled_client: TestClient) -> None:
    """Verify social platforms endpoint exposes official specifications and capability matrix."""
    res = social_enabled_client.get("/api/v1/social/platforms")
    assert res.status_code == 200
    platforms = {p["platform"]: p for p in res.json()}

    assert "youtube" in platforms
    assert "instagram" in platforms
    assert "facebook" in platforms

    yt = platforms["youtube"]
    assert yt["direct_api_supported"] is True
    assert yt["manual_fallback_supported"] is True
    assert "studio.youtube.com" in yt["manual_upload_url"]
    assert "9:16" in yt["specs"]["aspect_ratios"]
    assert yt["specs"]["max_duration_seconds"] == 60


def test_social_account_token_encryption_at_rest(
    social_enabled_client: TestClient, isolated_storage: StorageLayout
) -> None:
    """Verify social credentials are encrypted with AES-256-GCM at rest and never leaked."""
    secret_token = "ya29.a0AfH6SM_test_super_secret_oauth_bearer_token"
    refresh_token = "1//04_refresh_token_secret"

    connect_res = social_enabled_client.post(
        "/api/v1/social/accounts/connect",
        json={
            "platform": "youtube",
            "account_name": "Studio Master Channel",
            "access_token": secret_token,
            "refresh_token": refresh_token,
            "account_id": "UC_channel_12345",
            "expires_in_seconds": 3600,
        },
    )
    assert connect_res.status_code == 201
    acc_data = connect_res.json()
    acc_id = acc_data["id"]

    # Plaintext token must NEVER appear in API response
    res_str = json.dumps(acc_data)
    assert secret_token not in res_str
    assert refresh_token not in res_str
    assert acc_data["has_refresh_token"] is True
    assert acc_data["is_expired"] is False

    # Check SQLite database directly to confirm token is encrypted with enc_v2 (AES-256-GCM)
    with sqlite_session(isolated_storage.db_file) as conn:
        row = conn.execute("SELECT access_token_enc, refresh_token_enc FROM social_accounts WHERE id = ?", (acc_id,)).fetchone()
        assert row is not None
        assert row["access_token_enc"].startswith("enc_v2:")
        assert secret_token not in row["access_token_enc"]
        assert row["refresh_token_enc"].startswith("enc_v2:")

    # Disconnect account
    dis_res = social_enabled_client.delete(f"/api/v1/social/accounts/{acc_id}")
    assert dis_res.status_code == 200
    with sqlite_session(isolated_storage.db_file) as conn:
        assert conn.execute("SELECT id FROM social_accounts WHERE id = ?", (acc_id,)).fetchone() is None


def test_social_publishing_and_manual_fallback(
    social_enabled_client: TestClient, isolated_storage: StorageLayout
) -> None:
    """Verify social publishing simulation and one-click manual upload fallback."""
    # 1. Setup project and completed export
    p_res = social_enabled_client.post("/api/v1/projects", json={"name": "Publishing Project"})
    pid = p_res.json()["id"]

    vid_file = isolated_storage.exports / "social_export.mp4"
    isolated_storage.exports.mkdir(parents=True, exist_ok=True)
    vid_file.write_bytes(b"mock video data for social publishing")

    exp_id = "exp_social_1"
    with sqlite_session(isolated_storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('media_soc', ?, 'src.mp4', 'dummy', 'online', '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')
            """,
            (pid,),
        )
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, media_asset_id, title, export_preset, target_aspect_ratio,
                target_width, target_height, video_codec, audio_codec, pixel_fmt, fps, crf,
                audio_bitrate, output_path, output_filename, file_size_bytes, duration_seconds,
                status, validation_status, created_at
            ) VALUES (
                ?, ?, 'media_soc', 'Beach Sunset Highlights', 'shorts_9_16', '9:16',
                1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                '128k', ?, 'social_export.mp4', 36, 12.0,
                'completed', 'valid', '2026-11-24T00:00:00Z'
            )
            """,
            (exp_id, pid, str(vid_file)),
        )

    # 2. Test Direct Publish Simulation (YouTube Shorts)
    pub_res = social_enabled_client.post(
        "/api/v1/social/publish",
        json={
            "project_id": pid,
            "export_id": exp_id,
            "platform": "youtube",
            "title": "Sunset Highlights #Shorts",
            "caption": "Amazing evening captured with ZEZEdit.",
            "privacy_status": "public",
            "is_test_mode": True,
        },
    )
    assert pub_res.status_code == 200
    pub_data = pub_res.json()
    assert pub_data["status"] == "published"
    assert "youtube.com/shorts/" in pub_data["post_url"]

    # 3. Test Manual Fallback Generation (Instagram Reels)
    manual_res = social_enabled_client.post(
        "/api/v1/social/manual-fallback",
        json={
            "project_id": pid,
            "export_id": exp_id,
            "platform": "instagram",
            "custom_title": "Beach Reels",
        },
    )
    assert manual_res.status_code == 200
    m_data = manual_res.json()
    assert m_data["platform"] == "instagram"
    assert "instagram.com" in m_data["manual_upload_url"]
    assert "#Shorts" in m_data["hashtags"]
    assert len(m_data["upload_guidance"]) >= 3
    assert f"/api/v1/projects/{pid}/exports/{exp_id}/video" in m_data["download_url"]

    # 4. Verify publication audit history
    hist_res = social_enabled_client.get(f"/api/v1/social/history?project_id={pid}")
    assert hist_res.status_code == 200
    history = hist_res.json()
    assert len(history) >= 2  # The direct publish and the manual fallback
    platforms_logged = [h["platform"] for h in history]
    assert "youtube" in platforms_logged
    assert "instagram" in platforms_logged
