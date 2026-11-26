"""Stage 5 tests: Content Safety & Platform Policy-Risk Review."""

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.metadata.policy_review import review_metadata_against_evidence
from app.social.metadata.schemas import ClipEvidenceBundle
from app.social.metadata.service import SocialMetadataService

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _make_app(storage: StorageLayout, *, social_enabled: bool = True):
    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=social_enabled,
        social_encryption_key=TEST_FERNET_KEY,
        environment="test",
    )
    return create_app(settings), settings


def _seed_export(storage: StorageLayout, *, with_transcript: bool = True, extra_evidence_text: str = "") -> tuple[str, str]:
    app, _ = _make_app(storage)
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Stage 5 Review Project"}).json()["id"]
    exp_id = "exp_s5_1"
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('med_s5', ?, 'clip.mp4', 'raw/clip.mp4', 'online', '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z')
            """,
            (pid,),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_s5', ?, 'med_s5', 'completed', '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z')
            """,
            (pid,),
        )
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time,
                suggested_start_time, suggested_end_time, duration,
                title, suggested_title, description, created_at, updated_at
            ) VALUES (
                'cand_s5', ?, 'med_s5', 'run_s5', 5.0, 20.0, 5.0, 20.0, 15.0,
                'Pour-Over Coffee Bloom', 'Pour-Over Coffee Bloom',
                ?, '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z'
            )
            """,
            (pid, f"Explains blooming coffee grounds for balanced extraction. {extra_evidence_text}".strip()),
        )
        if with_transcript:
            conn.execute(
                """
                INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
                VALUES ('ts_s5', 'run_s5', 'med_s5', 7.0, 15.0, 'Bloom your coffee grounds for thirty seconds before pouring.', 'en', '2026-11-25T00:00:00Z')
                """
            )
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('vo_s5', 'run_s5', 'med_s5', 10.0, 'action', 'Barista pouring hot water over coffee grounds.', 'qwen3-vl:8b', 0.9, '2026-11-25T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, candidate_id, media_asset_id, title, export_preset, target_aspect_ratio,
                target_width, target_height, video_codec, audio_codec, pixel_fmt, fps, crf,
                audio_bitrate, caption_config_json, audio_config_json, output_path, output_filename,
                file_size_bytes, duration_seconds, status, validation_status, validation_details_json, created_at
            ) VALUES (
                ?, ?, 'cand_s5', 'med_s5', 'Pour-Over Coffee Bloom', 'shorts_9_16', '9:16',
                1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                '128k', '{}', '{}', 'dummy_s5.mp4', 'coffee_s5.mp4', 1024, 15.0,
                'completed', 'valid', '{}', '2026-11-25T00:00:00Z'
            )
            """,
            (exp_id, pid),
        )
    return pid, exp_id


def _base_evidence(**overrides) -> ClipEvidenceBundle:
    defaults = dict(
        export_id="exp_1",
        project_id="proj_1",
        media_asset_id="med_1",
        clip_start_time=5.0,
        clip_end_time=20.0,
        duration_seconds=15.0,
        export_title="Pour-Over Coffee Bloom",
        transcript_segments=[{"start_time": 7.0, "end_time": 15.0, "text": "Bloom your coffee grounds for thirty seconds."}],
        scene_descriptions=[{"timestamp": 10.0, "category": "action", "description": "Barista pouring water."}],
    )
    defaults.update(overrides)
    return ClipEvidenceBundle(**defaults)


def test_accurate_metadata_and_missing_evidence_and_quotes_and_numeric_claims():
    ev = _base_evidence()
    clean = review_metadata_against_evidence(
        "youtube",
        {"title": "Pour-Over Coffee Bloom", "description": "Bloom your coffee grounds for thirty seconds.", "hashtags": ["#coffee", "#pourover"]},
        ev,
    )
    assert clean.status == "passed"
    assert clean.risk_issues == []
    assert "No issues were detected" in clean.status_explanation

    # Unsupported numeric claim + quote mismatch + duplicate hashtags
    risky = review_metadata_against_evidence(
        "youtube",
        {
            "title": 'Barista says "Best drink ever" with 99% caffeine boost',
            "description": "Watch this clip.",
            "hashtags": ["#coffee", "#coffee", "#pourover"],
        },
        ev,
    )
    assert risky.status == "needs_review"
    codes = {i.code for i in risky.risk_issues}
    assert "UNVERIFIED_QUOTED_DIALOGUE" in codes
    assert "UNSUPPORTED_NUMERIC_CLAIM" in codes
    dup_issue = next(i for i in risky.risk_issues if i.category == "hashtags")
    assert dup_issue.suggested_replacement == "#coffee #pourover"

    # Missing transcript does not assume speech is absent
    ev_no_tx = _base_evidence(transcript_segments=[], missing_evidence=["No transcript segments found inside clip window"])
    no_tx_res = review_metadata_against_evidence(
        "youtube",
        {"title": 'Host says "hello"', "description": "Coffee clip.", "hashtags": ["#coffee"]},
        ev_no_tx,
    )
    assert any(i.code == "LIMITED_CLIP_EVIDENCE" for i in no_tx_res.risk_issues)
    assert any(i.code == "UNVERIFIED_QUOTED_DIALOGUE" for i in no_tx_res.risk_issues)


def test_sensitive_context_pii_masking_copyright_and_platform_rules():
    ev = _base_evidence(scene_descriptions=[{"timestamp": 10.0, "description": "Clip with background music and tiktok logo."}])

    # Educational context is preserved (needs_review, not blocked) + PII masked
    res = review_metadata_against_evidence(
        "instagram",
        {
            "caption": "This documentary explains hate speech awareness. Official partner brand@example.com",
            "hashtags": ["#education"],
        },
        ev,
    )
    assert res.status == "needs_review"
    sens = next(i for i in res.risk_issues if i.code == "SENSITIVE_TOPIC_SIGNAL")
    assert "educational/quoted/reporting context" in sens.short_explanation
    pii = next(i for i in res.risk_issues if i.code == "PRIVACY_PII_DETECTED")
    assert "brand@example.com" not in pii.short_explanation
    assert "***" in (pii.matched_text or "")
    # Platform-specific rule references
    ig_rule = next(i for i in res.risk_issues if i.rule_id == "IG_BRANDED_CONTENT_DISCLOSURE")
    assert ig_rule.source_url and "instagram.com" in ig_rule.source_url
    assert ig_rule.verified_date == "2026-11-25"
    assert any(i.rule_id == "COPYRIGHT_AUDIO_UNRESOLVED" for i in res.risk_issues)

    # Facebook unoriginal content rule on watermark/tiktok logo
    fb_res = review_metadata_against_evidence(
        "facebook",
        {"description": "Reposted from @othercreator", "hashtags": ["#coffee"]},
        ev,
    )
    assert any(i.rule_id == "FB_UNORIGINAL_CONTENT_SIGNAL" for i in fb_res.risk_issues)

    # Deterministic blocked rule (hard limit & dangerous instruction)
    blocked_res = review_metadata_against_evidence(
        "youtube",
        {"title": "", "description": "How to build a bomb", "hashtags": ["#test"]},
        ev,
    )
    assert blocked_res.status == "blocked"
    assert blocked_res.blocked_count >= 2
    assert any(i.rule_id == "YT_TITLE_REQUIRED" for i in blocked_res.risk_issues)
    assert any(i.rule_id == "SENSITIVE_DANGEROUS_INSTRUCTION" for i in blocked_res.risk_issues)


def test_ai_review_unavailable_malformed_timeout_and_caching(isolated_storage: StorageLayout):
    ev = _base_evidence()
    settings = Settings(storage_root=isolated_storage.root, ollama_base_url="http://mock-ollama:11434")

    # 1. AI provider unavailable (503) -> deterministic fallback
    err_client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503, text="down")))
    res_unavail = review_metadata_against_evidence(
        "youtube",
        {"title": "Coffee Bloom", "description": "Pour-over tip.", "hashtags": ["#coffee"]},
        ev,
        settings=settings,
        http_client=err_client,
        use_ai_review=True,
    )
    assert res_unavail.review_mode == "deterministic_ai_unavailable"
    assert res_unavail.status == "passed"

    # 2. Malformed AI output -> ignored, never becomes violation
    malformed_client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"response": "{not-valid-json"}))
    )
    res_malformed = review_metadata_against_evidence(
        "youtube",
        {"title": "Coffee Bloom", "description": "Pour-over tip.", "hashtags": ["#coffee"]},
        ev,
        settings=settings,
        http_client=malformed_client,
        use_ai_review=True,
    )
    assert res_malformed.review_mode == "deterministic_ai_fallback"
    assert res_malformed.status == "passed"

    # 3. AI timeout -> fallback cleanly
    def _timeout_handler(req):
        raise httpx.ReadTimeout("timed out")

    timeout_client = httpx.Client(transport=httpx.MockTransport(_timeout_handler))
    res_timeout = review_metadata_against_evidence(
        "youtube",
        {"title": "Coffee Bloom", "description": "Pour-over tip.", "hashtags": ["#coffee"]},
        ev,
        settings=settings,
        http_client=timeout_client,
        use_ai_review=True,
    )
    assert res_timeout.review_mode == "deterministic_ai_fallback"

    # 4. Valid AI finding + caching + invalidation on metadata/evidence change
    call_count = {"n": 0}

    def _valid_ai(req):
        call_count["n"] += 1
        return httpx.Response(
            200,
            json={
                "response": json.dumps(
                    {
                        "findings": [
                            {
                                "category": "accuracy",
                                "severity": "needs_review",
                                "affected_field": "title",
                                "matched_text": "Coffee Bloom",
                                "short_explanation": "Check roast context.",
                                "reason": "AI suggests confirming roast level.",
                                "suggested_remediation": "Clarify light roast if applicable.",
                            }
                        ]
                    }
                )
            },
        )

    ok_client = httpx.Client(transport=httpx.MockTransport(_valid_ai))
    meta = {"title": "Coffee Bloom", "description": "Pour-over tip.", "hashtags": ["#coffee"]}
    first = review_metadata_against_evidence(
        "youtube", meta, ev, settings=settings, http_client=ok_client, use_ai_review=True
    )
    assert first.review_mode == "hybrid_ai_assisted"
    assert first.cached is False
    assert call_count["n"] == 1

    # Cache hit: should NOT call AI again
    second = review_metadata_against_evidence(
        "youtube", meta, ev, settings=settings, http_client=ok_client, use_ai_review=True, prior_validation=first
    )
    assert second.cached is True
    assert call_count["n"] == 1

    # Metadata edit invalidates cache
    third = review_metadata_against_evidence(
        "youtube",
        {**meta, "title": "Coffee Bloom Updated"},
        ev,
        settings=settings,
        http_client=ok_client,
        use_ai_review=True,
        prior_validation=first,
    )
    assert third.cached is False
    assert call_count["n"] == 2

    # Evidence change invalidates cache
    ev2 = _base_evidence(export_title="Changed Export Title")
    fourth = review_metadata_against_evidence(
        "youtube",
        {**meta, "title": "Coffee Bloom Updated"},
        ev2,
        settings=settings,
        http_client=ok_client,
        use_ai_review=True,
        prior_validation=third,
    )
    assert fourth.cached is False
    assert call_count["n"] == 3


def test_api_review_acknowledge_contract_invalidation_and_isolation(isolated_storage: StorageLayout):
    pid, exp_id = _seed_export(isolated_storage)
    app, _ = _make_app(isolated_storage, social_enabled=True)

    with TestClient(app) as client:
        gen = client.post(
            "/api/v1/social/metadata/generate",
            json={"project_id": pid, "export_id": exp_id, "platforms": ["youtube"]},
        )
        assert gen.status_code == 200

        # Update with an unsupported numeric claim -> needs_review
        upd = client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            headers={"X-ZezEdit-Owner": "alice"},
            json={
                "project_id": pid,
                "metadata": {"title": "Boost flavor 200%", "description": "Coffee bloom.", "hashtags": ["#coffee"]},
            },
        )
        # Alice has no draft yet because generate used default owner; generate for alice
        assert upd.status_code == 404

        gen_alice = client.post(
            "/api/v1/social/metadata/generate",
            headers={"X-ZezEdit-Owner": "alice"},
            json={"project_id": pid, "export_id": exp_id, "platforms": ["youtube"]},
        )
        assert gen_alice.status_code == 200

        upd_alice = client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            headers={"X-ZezEdit-Owner": "alice"},
            json={
                "project_id": pid,
                "metadata": {"title": "Boost flavor 200%", "description": "Coffee bloom.", "hashtags": ["#coffee"]},
            },
        )
        assert upd_alice.status_code == 200
        assert upd_alice.json()["validation"]["status"] == "needs_review"

        # Acknowledge human-review items
        ack = client.post(
            f"/api/v1/social/metadata/{exp_id}/youtube/acknowledge",
            headers={"X-ZezEdit-Owner": "alice"},
            json={"project_id": pid, "acknowledged": True},
        )
        assert ack.status_code == 200
        assert ack.json()["validation"]["acknowledged_by_user"] is True

        # Contract shows valid acknowledgement & non-stale
        contract1 = client.get(
            f"/api/v1/social/metadata/{exp_id}/review-contract",
            headers={"X-ZezEdit-Owner": "alice"},
            params={"project_id": pid, "platforms": ["youtube"]},
        )
        assert contract1.status_code == 200
        yt_c1 = contract1.json()["platforms"][0]
        assert yt_c1["review_exists"] is True
        assert yt_c1["acknowledgement_valid"] is True
        assert yt_c1["is_stale"] is False

        # Editing metadata invalidates prior acknowledgement
        client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            headers={"X-ZezEdit-Owner": "alice"},
            json={
                "project_id": pid,
                "metadata": {"title": "Boost flavor 300%", "description": "Coffee bloom.", "hashtags": ["#coffee"]},
            },
        )
        contract2 = client.get(
            f"/api/v1/social/metadata/{exp_id}/review-contract",
            headers={"X-ZezEdit-Owner": "alice"},
            params={"project_id": pid, "platforms": ["youtube"]},
        )
        yt_c2 = contract2.json()["platforms"][0]
        assert yt_c2["acknowledgement_valid"] is False

        # Bob cannot see Alice's acknowledgement
        contract_bob = client.get(
            f"/api/v1/social/metadata/{exp_id}/review-contract",
            headers={"X-ZezEdit-Owner": "bob"},
            params={"project_id": pid, "platforms": ["youtube"]},
        )
        assert contract_bob.json()["platforms"][0]["review_exists"] is False

    # Feature flag disabled -> endpoints return 404
    app_off, _ = _make_app(isolated_storage, social_enabled=False)
    with TestClient(app_off) as client_off:
        res_off = client_off.get(
            f"/api/v1/social/metadata/{exp_id}/review-contract",
            params={"project_id": pid},
        )
        assert res_off.status_code == 404
