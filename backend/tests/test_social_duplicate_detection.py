"""Comprehensive test suite for Duplicate Video Upload Detection and User-Controlled Re-uploading.

Covers all 18 B7 test scenarios:
  1. First-time upload with no previous match.
  2. Same export uploaded previously to YouTube.
  3. Same export uploaded previously to Instagram.
  4. Same export uploaded previously to Facebook.
  5. Same export uploaded to multiple accounts.
  6. Same file with a different filename.
  7. Different file with identical filename.
  8. Different video with similar candidate / content match.
  9. Previous upload succeeded.
  10. Previous upload failed.
  11. Previous upload is still processing.
  12. User chooses Upload Again.
  13. User cancels / unconfirmed re-upload rejection.
  14. Network failure handling during a new upload.
  15. Application restarts during an upload (worker recovery preserves hash).
  16. Repeated clicks on Upload Again (idempotency preservation).
  17. Large video hashing without excessive memory consumption (streaming 64KB).
  18. Historical records with missing or invalid hashes (backfill recovery).
"""

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.core.errors import ValidationError
from app.db.migrator import run_migrations
from app.social.duplicates import (
    STREAMING_HASH_CHUNK_SIZE,
    DuplicateDetector,
    backfill_publication_hashes,
    compute_streaming_sha256,
    get_or_compute_export_sha256,
)
from app.social.history import SocialHistoryRepository
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.service import SocialService


@pytest.fixture
def test_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    db_path = storage_root / "db" / "zezedit.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(db_path, migrations_dir)

    settings = Settings(
        app_env="testing",
        storage_root=storage_root,
        social_publishing_enabled=True,
        social_encryption_key="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    )

    exports_dir = storage_root / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    return {
        "settings": settings,
        "db_path": db_path,
        "storage_root": storage_root,
        "exports_dir": exports_dir,
    }


def _create_dummy_mp4(path: Path, content: bytes = b"fake mp4 video bytes 1234567890") -> str:
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def _ensure_project_and_media(
    conn: sqlite3.Connection,
    project_id: str = "proj_01",
    media_asset_id: str = "media_1",
    candidate_id: Optional[str] = None,
):
    conn.execute(
        "INSERT OR IGNORE INTO projects (id, name, status, storage_subdir, created_at, updated_at) VALUES (?, 'Test Project', 'active', ?, '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z')",
        (project_id, project_id),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO media_assets (
            id, project_id, original_filename, storage_path, is_external, media_type,
            file_size_bytes, mime_type, duration_seconds, width, height, fps,
            video_codec, audio_codec, availability_status, metadata_status, created_at, updated_at
        ) VALUES (
            ?, ?, 'test.mp4', 'test.mp4', 0, 'video',
            1024, 'video/mp4', 60.0, 1920, 1080, 30.0,
            'h264', 'aac', 'available', 'ready', '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z'
        )
        """,
        (media_asset_id, project_id),
    )
    if candidate_id:
        conn.execute(
            """
            INSERT OR IGNORE INTO analysis_runs (
                id, media_asset_id, project_id, status, profile, config_json,
                progress_pct, current_stage, created_at, updated_at
            ) VALUES (
                'run_1', ?, ?, 'completed', 'standard', '{}',
                100.0, 'completed', '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z'
            )
            """,
            (media_asset_id, project_id),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                title, review_status, created_at, updated_at
            ) VALUES (?, ?, ?, 'run_1', 0.0, 15.0, 15.0, 'Candidate Title', 'accepted', '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z')
            """,
            (candidate_id, project_id, media_asset_id),
        )


def _insert_export(
    conn: sqlite3.Connection,
    export_id: str,
    project_id: str,
    output_path: str,
    output_filename: str,
    *,
    candidate_id: Optional[str] = None,
    media_asset_id: str = "media_1",
    title: str = "Test Video Short",
    sha256: str = None,
    status: str = "completed",
):
    _ensure_project_and_media(conn, project_id, media_asset_id, candidate_id)
    conn.execute(
        """
        INSERT INTO exports (
            id, project_id, candidate_id, media_asset_id, title,
            export_preset, target_aspect_ratio, target_width, target_height,
            video_codec, audio_codec, pixel_fmt, fps, crf, audio_bitrate,
            caption_config_json, audio_config_json, output_path, output_filename,
            file_size_bytes, duration_seconds, status, validation_status,
            validation_details_json, created_at, sha256
        ) VALUES (
            ?, ?, ?, ?, ?,
            'shorts_reels_9_16', '9:16', 1080, 1920,
            'libx264', 'aac', 'yuv420p', 30.0, 22, '128k',
            '{}', '{}', ?, ?,
            1024, 15.0, ?, 'validated',
            '{}', '2026-11-26T10:00:00Z', ?
        )
        """,
        (
            export_id,
            project_id,
            candidate_id,
            media_asset_id,
            title,
            output_path,
            output_filename,
            status,
            sha256,
        ),
    )


def _insert_account(
    conn: sqlite3.Connection,
    account_id: str,
    platform: str,
    account_name: str,
    owner_key: str = "default",
    settings: Settings = None,
):
    from app.social.crypto import SocialCredentialCipher
    from app.social.config import SocialSubsystemConfig

    used_settings = settings or Settings(
        social_encryption_key="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    )
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(used_settings))
    dummy_enc = cipher.encrypt("valid_test_token_123", account_id=account_id, platform=platform)

    conn.execute(
        """
        INSERT INTO social_accounts (
            id, owner_key, platform, account_name, account_id,
            access_token_enc, refresh_token_enc, token_expires_at,
            scopes_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, NULL, '2099-01-01T00:00:00Z', '[]', '2026-11-26T10:00:00Z', '2026-11-26T10:00:00Z')
        """,
        (account_id, owner_key, platform, account_name, f"ext_{account_id}", dummy_enc),
    )


# -----------------------------------------------------------------------------
# Test Scenarios
# -----------------------------------------------------------------------------

def test_scenario_01_first_time_upload_no_previous_match(test_env):
    """1. First-time upload with no previous match."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    video_path = test_env["exports_dir"] / "new_video.mp4"
    _create_dummy_mp4(video_path)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_new_01", "proj_01", str(video_path), "new_video.mp4")

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_new_01")
    assert res.has_duplicates is False
    assert len(res.matches) == 0
    assert len(res.exact_matches) == 0
    assert len(res.similar_matches) == 0
    assert res.file_sha256 is not None


def test_scenario_02_same_export_uploaded_to_youtube(test_env):
    """2. Same export uploaded previously to YouTube."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    video_path = test_env["exports_dir"] / "yt_video.mp4"
    file_hash = _create_dummy_mp4(video_path)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_yt_01", "proj_01", str(video_path), "yt_video.mp4", sha256=file_hash)
        _insert_account(conn, "acc_yt_01", "youtube", "Channel Basani")

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_yt_01",
        export_id="exp_yt_01",
        project_id="proj_01",
        platform="youtube",
        external_post_id="M0-0syybMXw",
        post_url="https://youtube.com/shorts/M0-0syybMXw",
        title="What was that",
        caption="YouTube short caption #Shorts",
        status="published",
        error_message=None,
        published_at="2026-11-26T05:22:17Z",
        sha256=file_hash,
        metadata={"account_id": "acc_yt_01"},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_yt_01")
    assert res.has_duplicates is True
    assert len(res.exact_matches) == 1
    match = res.exact_matches[0]
    assert match.platform == "youtube"
    assert match.status == "published"
    assert match.remote_id == "M0-0syybMXw"
    assert match.post_url == "https://youtube.com/shorts/M0-0syybMXw"
    assert match.account_name == "Channel Basani"
    assert match.match_type == "exact_file_match"


def test_scenario_03_same_export_uploaded_to_instagram(test_env):
    """3. Same export uploaded previously to Instagram."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    video_path = test_env["exports_dir"] / "ig_video.mp4"
    file_hash = _create_dummy_mp4(video_path)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_ig_01", "proj_01", str(video_path), "ig_video.mp4", sha256=file_hash)
        _insert_account(conn, "acc_ig_01", "instagram", "Insta Creator")

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_ig_01",
        export_id="exp_ig_01",
        project_id="proj_01",
        platform="instagram",
        external_post_id="17987654321098765",
        post_url="https://instagram.com/reel/17987654321098765",
        title="Reels Clip",
        caption="IG Reel #Reels",
        status="published",
        error_message=None,
        published_at="2026-11-26T06:00:00Z",
        sha256=file_hash,
        metadata={"account_id": "acc_ig_01"},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_ig_01")
    assert res.has_duplicates is True
    assert len(res.exact_matches) == 1
    assert res.exact_matches[0].platform == "instagram"
    assert res.exact_matches[0].account_name == "Insta Creator"


def test_scenario_04_same_export_uploaded_to_facebook(test_env):
    """4. Same export uploaded previously to Facebook."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    video_path = test_env["exports_dir"] / "fb_video.mp4"
    file_hash = _create_dummy_mp4(video_path)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_fb_01", "proj_01", str(video_path), "fb_video.mp4", sha256=file_hash)
        _insert_account(conn, "acc_fb_01", "facebook", "Facebook Page")

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_fb_01",
        export_id="exp_fb_01",
        project_id="proj_01",
        platform="facebook",
        external_post_id="998877665544",
        post_url="https://facebook.com/watch/?v=998877665544",
        title="FB Reel",
        caption="FB caption",
        status="published",
        error_message=None,
        published_at="2026-11-26T07:00:00Z",
        sha256=file_hash,
        metadata={"account_id": "acc_fb_01"},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_fb_01")
    assert res.has_duplicates is True
    assert res.exact_matches[0].platform == "facebook"
    assert res.exact_matches[0].account_name == "Facebook Page"


def test_scenario_05_same_export_uploaded_to_multiple_accounts(test_env):
    """5. Same export uploaded to multiple accounts."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    video_path = test_env["exports_dir"] / "multi_video.mp4"
    file_hash = _create_dummy_mp4(video_path)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_multi", "proj_01", str(video_path), "multi_video.mp4", sha256=file_hash)
        _insert_account(conn, "acc_yt_main", "youtube", "Main Channel")
        _insert_account(conn, "acc_yt_second", "youtube", "Second Channel")

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_m1",
        export_id="exp_multi",
        project_id="proj_01",
        platform="youtube",
        external_post_id="vid_111",
        post_url="https://youtube.com/shorts/vid_111",
        title="Short 1",
        caption="desc",
        status="published",
        error_message=None,
        published_at="2026-11-26T07:10:00Z",
        sha256=file_hash,
        metadata={"account_id": "acc_yt_main"},
    )
    history.record_publication(
        pub_id="pub_m2",
        export_id="exp_multi",
        project_id="proj_01",
        platform="youtube",
        external_post_id="vid_222",
        post_url="https://youtube.com/shorts/vid_222",
        title="Short 1",
        caption="desc",
        status="published",
        error_message=None,
        published_at="2026-11-26T07:20:00Z",
        sha256=file_hash,
        metadata={"account_id": "acc_yt_second"},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_multi")
    assert res.has_duplicates is True
    assert len(res.exact_matches) == 2
    acc_names = {m.account_name for m in res.exact_matches}
    assert "Main Channel" in acc_names
    assert "Second Channel" in acc_names


def test_scenario_06_same_file_different_filename(test_env):
    """6. Same file with a different filename (different export, same content sha256)."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    content = b"exact same video stream payload 9999"

    v1 = test_env["exports_dir"] / "render_v1.mp4"
    v2 = test_env["exports_dir"] / "copy_renamed_final.mp4"
    h1 = _create_dummy_mp4(v1, content)
    h2 = _create_dummy_mp4(v2, content)
    assert h1 == h2

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_orig", "proj_01", str(v1), "render_v1.mp4", sha256=h1)
        _insert_export(conn, "exp_renamed", "proj_01", str(v2), "copy_renamed_final.mp4", sha256=h2)
        _insert_account(conn, "acc_yt_01", "youtube", "Channel")

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_orig",
        export_id="exp_orig",
        project_id="proj_01",
        platform="youtube",
        external_post_id="vid_orig",
        post_url="https://youtube.com/shorts/vid_orig",
        title="Original",
        caption="",
        status="published",
        error_message=None,
        published_at="2026-11-26T08:00:00Z",
        sha256=h1,
        metadata={"account_id": "acc_yt_01"},
    )

    detector = DuplicateDetector(db_path, storage_root)
    # Check exp_renamed which has NEVER been published, but shares exact file hash!
    res = detector.check_duplicates("exp_renamed")
    assert res.has_duplicates is True
    assert len(res.exact_matches) == 1
    assert res.exact_matches[0].match_type == "exact_file_match"
    assert res.exact_matches[0].remote_id == "vid_orig"


def test_scenario_07_different_file_identical_filename(test_env):
    """7. Different file with identical filename (different hash)."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]

    dir1 = test_env["exports_dir"] / "batch1"
    dir2 = test_env["exports_dir"] / "batch2"
    dir1.mkdir(exist_ok=True)
    dir2.mkdir(exist_ok=True)

    v1 = dir1 / "output.mp4"
    v2 = dir2 / "output.mp4"
    h1 = _create_dummy_mp4(v1, b"first unique video stream bytes")
    h2 = _create_dummy_mp4(v2, b"second totally different video stream bytes")

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_diff_1", "proj_01", str(v1), "output.mp4", sha256=h1, candidate_id="c1")
        _insert_export(conn, "exp_diff_2", "proj_01", str(v2), "output.mp4", sha256=h2, candidate_id="c2")

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_diff_1",
        export_id="exp_diff_1",
        project_id="proj_01",
        platform="youtube",
        external_post_id="v_1",
        post_url="https://youtube.com/shorts/v_1",
        title="V1",
        caption="",
        status="published",
        error_message=None,
        published_at="2026-11-26T08:00:00Z",
        sha256=h1,
        metadata={},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_diff_2")
    # exp_diff_2 has different hash and different candidate_id
    assert res.has_duplicates is False
    assert len(res.exact_matches) == 0


def test_scenario_08_different_video_candidate_similarity(test_env):
    """8. Different video with candidate similarity (Level 2 similar content match)."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]

    v1 = test_env["exports_dir"] / "cand_render_480p.mp4"
    v2 = test_env["exports_dir"] / "cand_render_1080p.mp4"
    h1 = _create_dummy_mp4(v1, b"render 480p unique bytes")
    h2 = _create_dummy_mp4(v2, b"render 1080p unique bytes")

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        # Both share candidate_id 'cand_shared_99'
        _insert_export(conn, "exp_c1", "proj_01", str(v1), "cand_render_480p.mp4", candidate_id="cand_shared_99", sha256=h1)
        _insert_export(conn, "exp_c2", "proj_01", str(v2), "cand_render_1080p.mp4", candidate_id="cand_shared_99", sha256=h2)

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_c1",
        export_id="exp_c1",
        project_id="proj_01",
        platform="youtube",
        external_post_id="vid_c1",
        post_url="https://youtube.com/shorts/vid_c1",
        title="Candidate Short",
        caption="",
        status="published",
        error_message=None,
        published_at="2026-11-26T08:30:00Z",
        sha256=h1,
        metadata={},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_c2")
    assert res.has_duplicates is True
    assert len(res.exact_matches) == 0
    assert len(res.similar_matches) == 1
    match = res.similar_matches[0]
    assert match.match_type == "similar_content"
    assert match.match_reason == "Possible duplicate — video content appears similar."


def test_scenario_09_previous_upload_succeeded(test_env):
    """9. Previous upload succeeded (status 'published')."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    v = test_env["exports_dir"] / "succ.mp4"
    h = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_succ", "proj_01", str(v), "succ.mp4", sha256=h)

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_succ",
        export_id="exp_succ",
        project_id="proj_01",
        platform="youtube",
        external_post_id="vid_succ",
        post_url="https://youtube.com/shorts/vid_succ",
        title="Succ",
        caption="",
        status="published",
        error_message=None,
        published_at="2026-11-26T08:40:00Z",
        sha256=h,
        metadata={},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_succ")
    assert res.has_duplicates is True
    assert res.exact_matches[0].status == "published"


def test_scenario_10_previous_upload_failed(test_env):
    """10. Previous upload failed (status 'failed')."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    v = test_env["exports_dir"] / "fail.mp4"
    h = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_fail", "proj_01", str(v), "fail.mp4", sha256=h)

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_fail",
        export_id="exp_fail",
        project_id="proj_01",
        platform="youtube",
        external_post_id=None,
        post_url=None,
        title="Fail",
        caption="",
        status="failed",
        error_message="Quota exceeded",
        published_at="2026-11-26T08:50:00Z",
        sha256=h,
        metadata={},
    )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_fail")
    assert res.has_duplicates is True
    assert res.exact_matches[0].status == "failed"


def test_scenario_11_previous_upload_still_processing(test_env):
    """11. Previous upload is still processing (active job in social_publish_jobs)."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    v = test_env["exports_dir"] / "proc.mp4"
    h = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_proc", "proj_01", str(v), "proc.mp4", sha256=h)
        _insert_account(conn, "acc_proc", "youtube", "Channel")

        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, metadata_versions_json, review_versions_json,
                privacy_settings_json, confirmed_by_user, confirmed_at,
                allow_reupload, overall_status, created_at, updated_at
            ) VALUES ('spreq_proc', 'default', 'proj_01', 'exp_proc', 'idem_proc', '[]', '{}', '{}', '{}', 1, '2026-11-26T09:00:00Z', 0, 'uploading', '2026-11-26T09:00:00Z', '2026-11-26T09:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform,
                project_id, export_id, metadata_snapshot_json, review_snapshot_json,
                privacy_status, status, current_stage,
                upload_bytes_sent, upload_total_bytes, upload_progress_pct,
                sha256, created_at, updated_at
            ) VALUES ('spjob_proc', 'spreq_proc', 'default', 'acc_proc', 'youtube', 'proj_01', 'exp_proc', '{\"title\":\"Processing Short\"}', '{}', 'public', 'uploading', 'uploading_video', 500, 1024, 48.8, ?, '2026-11-26T09:00:00Z', '2026-11-26T09:00:00Z')
            """,
            (h,),
        )

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_proc")
    assert res.has_duplicates is True
    assert res.exact_matches[0].status == "uploading"
    assert res.exact_matches[0].title == "Processing Short"


def test_scenario_12_and_13_user_cancels_and_upload_again_flow(test_env):
    """12 & 13. User unconfirmed re-upload rejected (Cancel) vs User chooses Upload Again."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    settings = test_env["settings"]
    v = test_env["exports_dir"] / "flow.mp4"
    h = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_flow", "proj_01", str(v), "flow.mp4", sha256=h)
        _insert_account(conn, "acc_flow", "youtube", "Flow Channel", settings=settings)

    history = SocialHistoryRepository(db_path)
    history.record_publication(
        pub_id="pub_flow_prev",
        export_id="exp_flow",
        project_id="proj_01",
        platform="youtube",
        external_post_id="prev_id",
        post_url="https://youtube.com/shorts/prev_id",
        title="Flow Short",
        caption="",
        status="published",
        error_message=None,
        published_at="2026-11-26T09:10:00Z",
        sha256=h,
        metadata={"account_id": "acc_flow"},
    )

    coordinator = MultiPublishCoordinator(settings, db_path)

    # Mock metadata draft & review contract so coordinator passes Stage 4 & 5 checks
    with patch.object(coordinator.metadata_service, "list_drafts") as mock_drafts, \
         patch.object(coordinator.metadata_service, "get_review_contract") as mock_contract, \
         patch.object(coordinator.cipher, "decrypt", return_value="dummy_access_token"):

        mock_draft = MagicMock()
        mock_draft.platform = "youtube"
        mock_draft.current = {"title": "Flow Short", "description": "desc"}
        mock_draft.validation.status = "valid"
        mock_draft.validation.review_cache_key = "key1"
        mock_drafts.return_value = [mock_draft]

        contract_item = MagicMock()
        contract_item.platform = "youtube"
        contract_item.review_exists = True
        contract_item.is_stale = False
        contract_item.has_blocking_issues = False
        contract_item.needs_review_count = 0
        contract_item.current_metadata_hash = "h1"

        contract_mock = MagicMock()
        contract_mock.platforms = [contract_item]
        mock_contract.return_value = contract_mock

        # Scenario 13: Submission with allow_reupload = False MUST BE REJECTED
        req_blocked = MultiPublishSubmitRequest(
            project_id="proj_01",
            export_id="exp_flow",
            selected_account_ids=["acc_flow"],
            idempotency_key="idem_blocked_123",
            confirmed_by_user=True,
            allow_reupload=False,
        )
        with pytest.raises(ValidationError) as exc_info:
            coordinator.submit_publish_request(req_blocked, run_async=False)
        assert "Duplicate upload detected" in str(exc_info.value)
        assert exc_info.value.details.get("has_duplicates") is True

        # Scenario 12: Submission with allow_reupload = True PROCEEDS NORMALLY
        req_allowed = MultiPublishSubmitRequest(
            project_id="proj_01",
            export_id="exp_flow",
            selected_account_ids=["acc_flow"],
            idempotency_key="idem_allowed_123",
            confirmed_by_user=True,
            allow_reupload=True,
        )
        # Mock executor to avoid real background network call
        with patch.object(coordinator, "execute_request_jobs"):
            parent = coordinator.submit_publish_request(req_allowed, run_async=False)

        assert parent is not None
        assert parent.allow_reupload is True
        assert len(parent.jobs) == 1
        assert parent.jobs[0].sha256 == h


def test_scenario_14_network_failure_during_upload(test_env):
    """14. Network failure during a new upload (reflected accurately in jobs & duplicates)."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    v = test_env["exports_dir"] / "net_fail.mp4"
    h = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_net", "proj_01", str(v), "net_fail.mp4", sha256=h)
        _insert_account(conn, "acc_net", "youtube", "Channel")

        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, metadata_versions_json, review_versions_json,
                privacy_settings_json, confirmed_by_user, confirmed_at,
                allow_reupload, overall_status, created_at, updated_at
            ) VALUES ('spreq_net', 'default', 'proj_01', 'exp_net', 'idem_net', '[]', '{}', '{}', '{}', 1, '2026-11-26T09:20:00Z', 1, 'failed', '2026-11-26T09:20:00Z', '2026-11-26T09:20:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform,
                project_id, export_id, metadata_snapshot_json, review_snapshot_json,
                privacy_status, status, current_stage, error_message,
                upload_bytes_sent, upload_total_bytes, upload_progress_pct,
                sha256, created_at, updated_at
            ) VALUES ('spjob_net', 'spreq_net', 'default', 'acc_net', 'youtube', 'proj_01', 'exp_net', '{\"title\":\"Net Short\"}', '{}', 'public', 'failed', 'failed', 'Connection reset by peer', 100, 1024, 9.7, ?, '2026-11-26T09:20:00Z', '2026-11-26T09:20:00Z')
            """,
            (h,),
        )

    detector = DuplicateDetector(db_path, storage_root)
    # The detector checks active/completed jobs or publications
    # If job status is failed, we also check whether it's listed
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        # record publication record for failed attempt as history repository does
        SocialHistoryRepository(db_path).record_publication(
            pub_id="pub_net_fail",
            export_id="exp_net",
            project_id="proj_01",
            platform="youtube",
            external_post_id=None,
            post_url=None,
            title="Net Short",
            caption="",
            status="failed",
            error_message="Connection reset by peer",
            published_at="2026-11-26T09:20:00Z",
            sha256=h,
            metadata={"account_id": "acc_net"},
        )

    res = detector.check_duplicates("exp_net")
    assert res.has_duplicates is True
    assert res.exact_matches[0].status == "failed"


def test_scenario_15_application_restart_during_upload_recovery(test_env):
    """15. Application restarts during an upload (repository recovery preserves hash & status)."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    v = test_env["exports_dir"] / "restart.mp4"
    h = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_res", "proj_01", str(v), "restart.mp4", sha256=h)
        _insert_account(conn, "acc_res", "youtube", "Channel")

        # Simulate stuck job in uploading status from before crash
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, metadata_versions_json, review_versions_json,
                privacy_settings_json, confirmed_by_user, confirmed_at,
                allow_reupload, overall_status, created_at, updated_at
            ) VALUES ('spreq_res', 'default', 'proj_01', 'exp_res', 'idem_res', '[]', '{}', '{}', '{}', 1, '2026-11-26T09:30:00Z', 1, 'uploading', '2026-11-26T09:30:00Z', '2026-11-26T09:30:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform,
                project_id, export_id, metadata_snapshot_json, review_snapshot_json,
                privacy_status, status, current_stage, worker_claim_token,
                upload_bytes_sent, upload_total_bytes, upload_progress_pct,
                sha256, created_at, updated_at
            ) VALUES ('spjob_res', 'spreq_res', 'default', 'acc_res', 'youtube', 'proj_01', 'exp_res', '{\"title\":\"Restart Short\"}', '{}', 'public', 'uploading', 'uploading', 'wrk_stuck_token', 200, 1024, 19.5, ?, '2026-11-26T09:30:00Z', '2026-11-26T09:30:00Z')
            """,
            (h,),
        )

    from app.social.publishing.repository import SocialPublishingRepository
    repo = SocialPublishingRepository(db_path)
    recovered = repo.recover_interrupted_jobs()
    assert recovered == 1

    # Verified job status was reset to queued without losing sha256
    job = repo.get_job(job_id="spjob_res", owner_key="default")
    assert job.status == "queued"
    assert job.sha256 == h

    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_res")
    assert res.has_duplicates is True
    assert res.exact_matches[0].status == "queued"


def test_scenario_16_repeated_clicks_upload_again_idempotency(test_env):
    """16. Repeated clicks on Upload Again (idempotency preservation)."""
    db_path = test_env["db_path"]
    settings = test_env["settings"]
    v = test_env["exports_dir"] / "idempotent.mp4"
    h = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _insert_export(conn, "exp_idem", "proj_01", str(v), "idempotent.mp4", sha256=h)
        _insert_account(conn, "acc_idem", "youtube", "Channel", settings=settings)

    coordinator = MultiPublishCoordinator(settings, db_path)

    with patch.object(coordinator.metadata_service, "list_drafts") as mock_drafts, \
         patch.object(coordinator.metadata_service, "get_review_contract") as mock_contract, \
         patch.object(coordinator.cipher, "decrypt", return_value="dummy_access_token"):

        mock_draft = MagicMock()
        mock_draft.platform = "youtube"
        mock_draft.current = {"title": "Idem Short", "description": "desc"}
        mock_draft.validation.status = "valid"
        mock_draft.validation.review_cache_key = "k"
        mock_drafts.return_value = [mock_draft]

        contract_item = MagicMock()
        contract_item.platform = "youtube"
        contract_item.review_exists = True
        contract_item.is_stale = False
        contract_item.has_blocking_issues = False
        contract_item.needs_review_count = 0
        contract_item.current_metadata_hash = "h"

        contract_mock = MagicMock()
        contract_mock.platforms = [contract_item]
        mock_contract.return_value = contract_mock

        req = MultiPublishSubmitRequest(
            project_id="proj_01",
            export_id="exp_idem",
            selected_account_ids=["acc_idem"],
            idempotency_key="same_user_click_key_12345",
            confirmed_by_user=True,
            allow_reupload=True,
        )

        with patch.object(coordinator, "execute_request_jobs"):
            first_resp = coordinator.submit_publish_request(req, run_async=False)
            # Repeated click with identical idempotency key
            second_resp = coordinator.submit_publish_request(req, run_async=False)

        assert first_resp.id == second_resp.id
        assert len(first_resp.jobs) == 1
        assert first_resp.jobs[0].id == second_resp.jobs[0].id


def test_scenario_17_large_video_streaming_hash_memory(test_env):
    """17. Large video hashing without excessive memory consumption (streaming 64KB chunks)."""
    large_video = test_env["exports_dir"] / "large_mock_video.mp4"
    # Create 2 MB file consisting of repeated patterns
    chunk_pattern = b"A" * STREAMING_HASH_CHUNK_SIZE
    with open(large_video, "wb") as f:
        for _ in range(32):  # 32 * 64KB = 2 MB
            f.write(chunk_pattern)

    expected_hash = hashlib.sha256(chunk_pattern * 32).hexdigest()
    calculated_hash = compute_streaming_sha256(large_video)
    assert calculated_hash == expected_hash
    assert len(calculated_hash) == 64


def test_scenario_18_historical_records_backfill_and_recovery(test_env):
    """18. Historical records with missing or invalid hashes (backfill recovery)."""
    db_path = test_env["db_path"]
    storage_root = test_env["storage_root"]
    v = test_env["exports_dir"] / "historical.mp4"
    actual_hash = _create_dummy_mp4(v)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        # Historical record: sha256 IS NULL
        _insert_export(conn, "exp_hist", "proj_01", str(v), "historical.mp4", sha256=None)
        # Publication record: sha256 IS NULL
        conn.execute(
            """
            INSERT INTO social_publications (
                id, export_id, project_id, platform, external_post_id,
                post_url, title, caption, status, error_message, published_at,
                sha256, metadata_json
            ) VALUES (
                'pub_hist_01', 'exp_hist', 'proj_01', 'youtube', 'hist_vid_123',
                'https://youtube.com/shorts/hist_vid_123', 'Old Short', '', 'published',
                NULL, '2026-11-20T00:00:00Z', NULL, '{}'
            )
            """
        )

    # Run backfill
    backfilled = backfill_publication_hashes(db_path, storage_root)
    assert backfilled >= 1

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        exp_row = conn.execute("SELECT sha256 FROM exports WHERE id = 'exp_hist'").fetchone()
        pub_row = conn.execute("SELECT sha256 FROM social_publications WHERE id = 'pub_hist_01'").fetchone()

        assert exp_row["sha256"] == actual_hash
        assert pub_row["sha256"] == actual_hash

    # Duplicate check now immediately finds exact match
    detector = DuplicateDetector(db_path, storage_root)
    res = detector.check_duplicates("exp_hist")
    assert res.has_duplicates is True
    assert res.exact_matches[0].match_type == "exact_file_match"
    assert res.exact_matches[0].remote_id == "hist_vid_123"
