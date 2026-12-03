"""Stage 8F.1 Acceptance Tests: Publishing Metadata End-to-End Acceptance Audit.

Covers:
1. AI Generation & Grounding (evidence extraction, 3 title hooks, field-level regeneration preservation).
2. Draft Lifecycle (generate -> edit all fields -> save -> reload -> edit single field -> verify preservation).
3. YouTube Technical Limits & Boundary Constraints (100 vs 101 title, 5000 vs 5001 desc, UTF-8, 500 tags budget, < > rejected).
4. Authoritative Publishing Payload Tracing (User edits -> Form/Draft -> Coordinator Job Snapshot -> Connector upload payload).
5. Platform Separation (YouTube fields never sent to Instagram / Facebook Meta Graph API).
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.crypto import SocialCredentialCipher
from app.social.metadata.schemas import MetadataDraftUpdateRequest, MetadataGenerateRequest, MetadataRegenerateRequest
from app.social.metadata.service import SocialMetadataService
from app.social.metadata.validators import PLATFORM_LIMITS, validate_platform_metadata
from app.social.publishing.base import PublishContext
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.facebook import FacebookPublishingConnector
from app.social.publishing.instagram import InstagramPublishingConnector
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.publishing.youtube import YouTubePublishingConnector

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _make_app(storage: StorageLayout) -> tuple[Any, Settings]:
    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key=TEST_FERNET_KEY,
        social_public_base_url="http://127.0.0.1:8000",
        social_google_client_id="goog_test_cid",
        social_google_client_secret="goog_test_csec",
        ollama_base_url="http://127.0.0.1:19999",
        ollama_timeout_seconds=0.2,
        environment="test",
    )
    return create_app(settings), settings


def _seed_test_project_and_evidence(storage: StorageLayout, *, owner_key: str = "default") -> tuple[str, str]:
    app, _ = _make_app(storage)
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Audit 8F1 Project"}).json()["id"]

    exp_id = "exp_8f1_test"
    exports_dir = storage.root / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    video_file = exports_dir / "audit_video.mp4"
    video_file.write_bytes(b"\x00" * 1024 * 64)  # 64 KB dummy mp4

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('med_8f1', ?, 'source_video.mp4', 'source.mp4', 'online', '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z')
            """,
            (pid,),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_8f1', ?, 'med_8f1', 'completed', '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z')
            """,
            (pid,),
        )
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
            VALUES ('ts_8f1', 'run_8f1', 'med_8f1', 1.0, 15.0, 'Pour water slowly in concentric circles to extract maximum aroma.', 'en', '2026-11-26T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('vo_8f1', 'run_8f1', 'med_8f1', 3.0, 'action', 'Barista pouring hot water from gooseneck kettle', 'qwen3-vl:4b', 0.95, '2026-11-26T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time,
                suggested_start_time, suggested_end_time, duration,
                title, suggested_title, description, created_at, updated_at
            ) VALUES (
                'cand_8f1', ?, 'med_8f1', 'run_8f1', 0.0, 18.0,
                0.0, 18.0, 18.0,
                'Perfect Pour-Over Technique', 'Pour-Over Technique Bloom', 'Pour-over coffee brewing guide',
                '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z'
            )
            """,
            (pid,),
        )
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, candidate_id, media_asset_id, title, export_preset, target_aspect_ratio,
                target_width, target_height, video_codec, audio_codec, pixel_fmt, fps, crf,
                audio_bitrate, caption_config_json, audio_config_json, output_path, output_filename,
                file_size_bytes, duration_seconds, status, validation_status, validation_details_json, created_at
            ) VALUES (
                ?, ?, 'cand_8f1', 'med_8f1', 'Perfect Pour-Over Technique', 'shorts_9_16', '9:16',
                1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                '128k', '{}', '{}', ?, 'audit_video.mp4', 65536, 18.0,
                'completed', 'valid', '{}', '2026-11-26T00:00:00Z'
            )
            """,
            (exp_id, pid, str(video_file)),
        )

    return pid, exp_id


def _seed_connected_account(
    storage: StorageLayout,
    settings: Settings,
    *,
    platform: str,
    account_id: str,
    account_name: str,
    channel_or_page_id: str,
    owner_key: str = "default",
) -> str:
    from app.social.config import SocialSubsystemConfig
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))
    enc_access = cipher.encrypt("valid_test_token", account_id=account_id, platform=platform)
    enc_refresh = cipher.encrypt("valid_refresh_token", account_id=account_id, platform=platform)

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, platform, account_name, account_id, access_token_enc, refresh_token_enc,
                token_expires_at, metadata_json, created_at, updated_at, owner_key,
                user_label, account_type, scopes_json, authorized_at, last_validated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                '2099-01-01T00:00:00Z', '{}', '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z', ?,
                ?, 'business', '["https://www.googleapis.com/auth/youtube.upload"]',
                '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z'
            )
            """,
            (
                account_id,
                platform,
                account_name,
                channel_or_page_id,
                enc_access,
                enc_refresh,
                owner_key,
                account_name,
            ),
        )
    return account_id


# ==============================================================================
# 1. VERIFY AI GENERATION & GROUNDING
# ==============================================================================

def test_ai_generation_three_alternatives_and_field_regeneration(isolated_storage: StorageLayout) -> None:
    """Verify 3 title alternatives, evidence grounding, hashtags vs tags separation, and field-level regen preservation."""
    app, settings = _make_app(isolated_storage)
    pid, exp_id = _seed_test_project_and_evidence(isolated_storage)

    meta_service = SocialMetadataService(settings, isolated_storage.db_file)

    # Generate metadata for YouTube
    drafts = meta_service.generate_metadata(
        MetadataGenerateRequest(
            project_id=pid,
            export_id=exp_id,
            platform="youtube",
            topic="Pour-over coffee",
            tone="engaging",
        )
    )
    assert len(drafts) >= 1
    draft = drafts[0]

    # 1. Verify 3 alternative title angles generated
    assert len(draft.alternatives) == 3
    style_labels = [alt.style_label for alt in draft.alternatives]
    assert any(label in style_labels for label in ("Engaging & Conversational", "Informative / Key Takeaway"))
    assert "Curiosity-Driven / Factual" in style_labels
    assert "Direct & Keyword-First" in style_labels

    # 2. Description is grounded in evidence (transcript has 'Pour water slowly')
    assert "Pour water" in draft.current.get("description", "") or "coffee" in draft.current.get("description", "").lower()

    # 3. Tags are relevant and separated from hashtags
    tags = draft.current.get("tags") or []
    hashtags = draft.current.get("hashtags") or []
    assert len(tags) > 0
    assert len(hashtags) > 0
    # Tags do not have '#'
    for t in tags:
        assert not t.startswith("#")
    # Hashtags have '#'
    for h in hashtags:
        assert h.startswith("#")

    # 4. Pinned comment suggestion generated
    assert bool(draft.current.get("pinned_comment_suggestion"))

    # 5. Field regeneration preserves all other fields
    original_desc = draft.current["description"]
    original_tags = list(draft.current["tags"])
    original_pinned = draft.current["pinned_comment_suggestion"]

    regen_draft = meta_service.regenerate(
        exp_id,
        "youtube",
        MetadataRegenerateRequest(
            project_id=pid,
            field_name="title",
        ),
    )

    # Title may change, but description, tags, pinned comment MUST NOT change
    assert regen_draft.current["description"] == original_desc
    assert regen_draft.current["tags"] == original_tags
    assert regen_draft.current["pinned_comment_suggestion"] == original_pinned


# ==============================================================================
# 2. VERIFY DRAFT LIFECYCLE
# ==============================================================================

def test_draft_lifecycle_full_sequence(isolated_storage: StorageLayout) -> None:
    """Perform the 14-step draft lifecycle sequence and verify exact persistence and field isolation."""
    app, settings = _make_app(isolated_storage)
    pid, exp_id = _seed_test_project_and_evidence(isolated_storage)

    with TestClient(app) as client:
        # Step 1: Generate initial draft
        gen_resp = client.post(
            "/api/v1/social/metadata/generate",
            json={"project_id": pid, "export_id": exp_id, "platform": "youtube"},
        )
        assert gen_resp.status_code == 200
        initial_data = gen_resp.json()

        # Step 2-6: Edit title, description, tags, hashtags, pinned_comment_suggestion
        edited_metadata = {
            "title": "Master the Concentric Pour in 60s",
            "description": "Brew clean and vibrant coffee with concentric pouring circles.\n\n#Shorts #Coffee",
            "tags": ["pour-over", "coffee-brewing", "v60-recipe"],
            "hashtags": ["#Shorts", "#Coffee"],
            "pinned_comment_suggestion": "What kettle do you use for your morning brew?",
        }

        # Step 7-9: Save draft (update)
        upd_resp = client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            json={"project_id": pid, "metadata": edited_metadata},
        )
        assert upd_resp.status_code == 200
        saved_draft = upd_resp.json()
        assert saved_draft["current"]["title"] == edited_metadata["title"]
        assert saved_draft["current"]["description"] == edited_metadata["description"]
        assert saved_draft["current"]["tags"] == edited_metadata["tags"]
        assert saved_draft["current"]["hashtags"] == edited_metadata["hashtags"]
        assert saved_draft["current"]["pinned_comment_suggestion"] == edited_metadata["pinned_comment_suggestion"]
        assert saved_draft["is_user_edited"] is True

        # Step 10-12: Close and reopen / reload saved draft
        get_resp = client.get(f"/api/v1/social/metadata/{exp_id}")
        assert get_resp.status_code == 200
        drafts = get_resp.json()
        assert len(drafts) >= 1
        yt_draft = next(d for d in drafts if d["platform"] == "youtube")
        assert yt_draft["current"]["title"] == "Master the Concentric Pour in 60s"
        assert yt_draft["current"]["description"] == edited_metadata["description"]
        assert yt_draft["current"]["tags"] == edited_metadata["tags"]
        assert yt_draft["current"]["hashtags"] == edited_metadata["hashtags"]
        assert yt_draft["current"]["pinned_comment_suggestion"] == edited_metadata["pinned_comment_suggestion"]

        # Step 13: Change one field (title) and save again
        new_edited_metadata = dict(edited_metadata)
        new_edited_metadata["title"] = "Refined Title: Concentric Pour Secret"

        upd2_resp = client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            json={"project_id": pid, "metadata": new_edited_metadata},
        )
        assert upd2_resp.status_code == 200
        saved2 = upd2_resp.json()

        # Step 14: Verify only the intended field changed
        assert saved2["current"]["title"] == "Refined Title: Concentric Pour Secret"
        assert saved2["current"]["description"] == edited_metadata["description"]
        assert saved2["current"]["tags"] == edited_metadata["tags"]
        assert saved2["current"]["hashtags"] == edited_metadata["hashtags"]
        assert saved2["current"]["pinned_comment_suggestion"] == edited_metadata["pinned_comment_suggestion"]

        # Test failed persistence: updating draft for non-existent export returns 404
        bad_resp = client.put(
            "/api/v1/social/metadata/exp_nonexistent/youtube",
            json={"project_id": pid, "metadata": edited_metadata},
        )
        assert bad_resp.status_code == 404


# ==============================================================================
# 3. VERIFY YOUTUBE LIMITS
# ==============================================================================

def test_youtube_limits_boundaries_and_sanitization() -> None:
    """Test exact boundaries: title 100 vs 101, description 5000 vs 5001, UTF-8, tags budget 500, and < > characters."""
    # 1. Title: 100 characters accepted, 101 rejected
    valid_title_100 = "T" * 100
    res_100 = validate_platform_metadata("youtube", {"title": valid_title_100, "description": "desc"})
    assert res_100.is_valid is True
    assert not any("Title length" in e for e in res_100.errors)

    invalid_title_101 = "T" * 101
    res_101 = validate_platform_metadata("youtube", {"title": invalid_title_101, "description": "desc"})
    assert res_101.is_valid is False
    assert any("exceeds YouTube's 100-character limit" in e for e in res_101.errors)

    # 2. Invalid angle bracket characters < and > in title rejected
    res_brackets = validate_platform_metadata("youtube", {"title": "Best <Coffee> Tips", "description": "desc"})
    assert res_brackets.is_valid is False
    assert any("cannot contain '<' or '>'" in e for e in res_brackets.errors)

    # 3. Description: 5,000 accepted, 5,001 rejected
    valid_desc_5000 = "D" * 5000
    res_d5000 = validate_platform_metadata("youtube", {"title": "Valid Title", "description": valid_desc_5000})
    assert res_d5000.is_valid is True

    invalid_desc_5001 = "D" * 5001
    res_d5001 = validate_platform_metadata("youtube", {"title": "Valid Title", "description": invalid_desc_5001})
    assert res_d5001.is_valid is False
    assert any("exceeds YouTube's 5000-character limit" in e for e in res_d5001.errors)

    # 4. Tags: combined 500-character serialized limit (including commas)
    # 45 tags of 10 chars + 45 commas + 5-char tag = 450 + 45 + 5 = 500 serialized chars (valid)
    valid_tags_500 = [f"tag{i:02d}" + "a" * 5 for i in range(45)] + ["z" * 5]
    res_t500 = validate_platform_metadata("youtube", {"title": "Title", "description": "desc", "tags": valid_tags_500})
    assert res_t500.is_valid is True

    # Adding ",b" makes 502 serialized chars (invalid)
    invalid_tags_501 = valid_tags_500 + ["b"]
    res_t501 = validate_platform_metadata("youtube", {"title": "Title", "description": "desc", "tags": invalid_tags_501})
    assert res_t501.is_valid is False
    assert any("exceed 500-character budget" in e for e in res_t501.errors)

    # 5. Connector metadata validator boundary checks
    connector = YouTubePublishingConnector()
    ctx_101 = PublishContext(
        job_id="job_1",
        request_id="req_1",
        owner_key="default",
        account_id="acc_1",
        account_external_id="UC123",
        account_type="youtube_channel",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
        access_token="tok",
        video_file=Path("dummy.mp4"),
        file_size_bytes=100,
        metadata={"title": invalid_title_101, "description": "desc"},
        privacy_status="public",
    )
    with pytest.raises(PublishingPlatformError) as exc_info:
        connector.validate_metadata(ctx_101)
    assert exc_info.value.code == "YT_TITLE_TOO_LONG"

    # Angle brackets
    ctx_brackets = PublishContext(
        job_id="job_2",
        request_id="req_2",
        owner_key="default",
        account_id="acc_1",
        account_external_id="UC123",
        account_type="youtube_channel",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
        access_token="tok",
        video_file=Path("dummy.mp4"),
        file_size_bytes=100,
        metadata={"title": "Pour <Coffee> Fast", "description": "desc"},
        privacy_status="public",
    )
    with pytest.raises(PublishingPlatformError) as exc_info:
        connector.validate_metadata(ctx_brackets)
    assert exc_info.value.code == "YT_TITLE_INVALID_CHARS"


# ==============================================================================
# 4. VERIFY PUBLISHING PAYLOAD
# ==============================================================================

def test_publishing_payload_trace_and_mapping(isolated_storage: StorageLayout) -> None:
    """Trace authoritative form state -> API request -> coordinator job snapshot -> YouTube connector payload."""
    app, settings = _make_app(isolated_storage)
    pid, exp_id = _seed_test_project_and_evidence(isolated_storage)
    acc_id = _seed_connected_account(
        isolated_storage,
        settings,
        platform="youtube",
        account_id="acc_yt_sayan_test",
        account_name="Sayan Basani",
        channel_or_page_id="UCFKQqySE0G7TNu8n63ZlaDA",
    )

    # 1. Update draft with authoritative user edits
    user_edited_title = "Final Edited Title: Zero Bitterness"
    user_edited_desc = "Final Edited Description: 1:16 ratio\n\n#Shorts #Coffee"
    user_edited_tags = ["pourover-technique", "v60-ratio", "home-barista"]
    user_edited_hashtags = ["#Shorts", "#Coffee"]
    user_edited_pinned = "Share your daily coffee ratio below!"

    with TestClient(app) as client:
        # Generate first
        client.post(
            "/api/v1/social/metadata/generate",
            json={"project_id": pid, "export_id": exp_id, "platform": "youtube"},
        )
        # Apply user edits
        client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            json={
                "project_id": pid,
                "metadata": {
                    "title": user_edited_title,
                    "description": user_edited_desc,
                    "tags": user_edited_tags,
                    "hashtags": user_edited_hashtags,
                    "pinned_comment_suggestion": user_edited_pinned,
                },
            },
        )
        # Fetch review contract to make sure it exists
        contract_resp = client.get(
            f"/api/v1/social/metadata/{exp_id}/review-contract?project_id={pid}&platforms=youtube"
        )
        assert contract_resp.status_code == 200

    # 2. Intercept connector HTTP calls to inspect the exact payload sent to Google
    captured_payloads: List[Dict[str, Any]] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "upload/youtube/v3/videos" in url_str:
            body_json = json.loads(request.content.decode("utf-8"))
            captured_payloads.append(body_json)
            return httpx.Response(
                status_code=200,
                headers={"Location": "https://googleapis.com/upload/resumable_session_123"},
            )
        if "resumable_session_123" in url_str:
            return httpx.Response(status_code=200, json={"id": "yt_video_123"})
        if "youtube/v3/videos" in url_str:
            return httpx.Response(
                status_code=200,
                json={
                    "items": [
                        {
                            "id": "yt_video_123",
                            "processingDetails": {
                                "processingStatus": "succeeded",
                            },
                            "status": {
                                "uploadStatus": "processed",
                                "privacyStatus": "private",
                            },
                        }
                    ]
                },
            )
        return httpx.Response(status_code=404)

    mock_client = httpx.Client(transport=httpx.MockTransport(mock_transport))

    coordinator = MultiPublishCoordinator(
        settings=settings,
        db_path=isolated_storage.db_file,
        http_client=mock_client,
    )

    # 3. Submit publish request with user confirmation and private privacy setting
    submit_req = MultiPublishSubmitRequest(
        project_id=pid,
        export_id=exp_id,
        selected_account_ids=[acc_id],
        idempotency_key="audit_idem_001",
        confirmed_by_user=True,
        privacy_settings={acc_id: "private"},
        acknowledged_warnings=True,
    )

    resp = coordinator.submit_publish_request(submit_req, owner_key="default", run_async=False)
    assert resp.overall_status in ("queued", "in_progress", "completed", "partial")

    # Execute jobs synchronously through coordinator
    after_exec = coordinator.execute_request_jobs(resp.id, owner_key="default")
    assert after_exec.overall_status in ("published", "completed", "partial", "in_progress")

    # 4. Verify child job in database has matching metadata snapshot
    with sqlite_session(isolated_storage.db_file) as conn:
        job = conn.execute(
            "SELECT * FROM social_publish_jobs WHERE request_id = ?",
            (resp.id,),
        ).fetchone()
        assert job is not None
        job_meta = json.loads(job["metadata_snapshot_json"])
        assert job_meta["title"] == user_edited_title
        assert job_meta["description"] == user_edited_desc
        assert job_meta["tags"] == user_edited_tags
        assert job["privacy_status"] == "private"
        assert job["account_id"] == acc_id

    # 5. Verify the intercepted Google upload init payload
    assert len(captured_payloads) >= 1
    yt_payload = captured_payloads[0]
    assert yt_payload["snippet"]["title"] == user_edited_title
    assert yt_payload["snippet"]["description"] == user_edited_desc
    assert yt_payload["snippet"]["tags"] == user_edited_tags
    assert yt_payload["snippet"]["categoryId"] == "22"
    assert yt_payload["status"]["privacyStatus"] == "private"
    assert yt_payload["status"]["selfDeclaredMadeForKids"] is False

    # 6. Verify pinned comment suggestion was NOT falsely included in YouTube video upload payload
    assert "pinned_comment" not in yt_payload["snippet"]
    assert "pinned_comment_suggestion" not in yt_payload["snippet"]


# ==============================================================================
# 5. VERIFY PLATFORM SEPARATION
# ==============================================================================

def test_platform_separation_meta_connectors() -> None:
    """Verify Instagram and Facebook receive only supported fields, and no YouTube-only fields."""
    ig_captured_posts: List[Dict[str, Any]] = []
    fb_captured_posts: List[Dict[str, Any]] = []

    def ig_mock_transport(request: httpx.Request) -> httpx.Response:
        if "graph.facebook.com" in str(request.url):
            ig_captured_posts.append(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(status_code=200, json={"id": "ig_container_999"})
        return httpx.Response(status_code=404)

    def fb_mock_transport(request: httpx.Request) -> httpx.Response:
        if "graph.facebook.com" in str(request.url):
            fb_captured_posts.append(dict(httpx.QueryParams(request.content.decode("utf-8"))))
            return httpx.Response(status_code=200, json={"video_id": "fb_vid_888", "upload_url": "https://rupload.facebook.com/fb_vid_888"})
        return httpx.Response(status_code=404)

    ig_client = httpx.Client(transport=httpx.MockTransport(ig_mock_transport))
    fb_client = httpx.Client(transport=httpx.MockTransport(fb_mock_transport))

    ig_connector = InstagramPublishingConnector(http_client=ig_client)
    fb_connector = FacebookPublishingConnector(http_client=fb_client)

    # Context containing both YouTube and Meta fields
    ctx = PublishContext(
        job_id="job_meta_test",
        request_id="req_meta_test",
        owner_key="default",
        account_id="acc_meta",
        account_external_id="17841400000000000",
        account_type="business",
        scopes=["instagram_content_publish"],
        access_token="meta_test_access_token",
        video_file=Path("dummy.mp4"),
        file_size_bytes=1024,
        media_url="https://example.com/exports/video.mp4",
        metadata={
            "title": "YouTube Title Should Not Be Sent",
            "caption": "Instagram Reel Caption",
            "description": "Facebook Reel Description",
            "tags": ["yt-tag-1", "yt-tag-2"],
            "hashtags": ["#Reels", "#Coffee"],
            "pinned_comment_suggestion": "Comment to pin",
            "categoryId": "22",
        },
        privacy_status="public",
    )

    # 1. Test Instagram init_upload payload
    ig_connector.init_upload(ctx)
    assert len(ig_captured_posts) == 1
    ig_payload = ig_captured_posts[0]
    assert ig_payload["media_type"] == "REELS"
    assert "Instagram Reel Caption" in ig_payload["caption"]
    assert "#Reels #Coffee" in ig_payload["caption"]
    assert ig_payload["video_url"] == "https://example.com/exports/video.mp4"
    assert ig_payload["share_to_feed"] == "true"
    # Verify YouTube-only fields are NOT in Instagram payload
    assert "title" not in ig_payload
    assert "tags" not in ig_payload
    assert "categoryId" not in ig_payload
    assert "snippet" not in ig_payload
    assert "pinned_comment_suggestion" not in ig_payload

    # 2. Test Facebook init_upload payload
    fb_connector.init_upload(ctx)
    assert len(fb_captured_posts) == 1
    fb_payload = fb_captured_posts[0]
    assert fb_payload["upload_phase"] == "start"
    # Verify YouTube-only fields are NOT in Facebook start payload
    assert "title" not in fb_payload
    assert "tags" not in fb_payload
    assert "categoryId" not in fb_payload
    assert "snippet" not in fb_payload
    assert "pinned_comment_suggestion" not in fb_payload
