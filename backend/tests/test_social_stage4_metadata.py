"""Stage 4 tests: Clip-scoped evidence extraction, AI metadata generation, editing, validation, and risk review."""

import json
import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.metadata.schemas import MetadataGenerateRequest
from app.social.metadata.service import SocialMetadataService


def _enabled_settings(storage: StorageLayout) -> Settings:
    return Settings(
        storage_root=storage.root,
        social_publishing_enabled=True,
        ollama_base_url="http://127.0.0.1:19999",
        ollama_timeout_seconds=0.2,
    )


def _seed_clip_with_evidence(storage: StorageLayout) -> tuple[str, str]:
    settings = _enabled_settings(storage)
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Metadata Project"}).json()["id"]

    exp_id = "exp_meta_01"
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('med_m1', ?, 'src.mp4', 'dummy.mp4', 'online', '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z')
            """,
            (pid,),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_m1', ?, 'med_m1', 'completed', '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z')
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
                'cand_m1', ?, 'med_m1', 'run_m1', 10.0, 25.0, 10.0, 25.0, 15.0,
                'Coffee Brewing Tip', 'Pour-Over Coffee Bloom Tip',
                'Explains why blooming fresh coffee grounds for 30 seconds improves extraction.',
                '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z'
            )
            """,
            (pid,),
        )
        # Inside clip [10.0, 25.0]
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
            VALUES ('ts_in', 'run_m1', 'med_m1', 12.0, 18.0, 'Always bloom your pour-over coffee grounds for thirty seconds.', 'en', '2026-11-25T00:00:00Z')
            """
        )
        # Outside clip [10.0, 25.0] — MUST be excluded!
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
            VALUES ('ts_out', 'run_m1', 'med_m1', 45.0, 55.0, 'Unrelated secret astronaut rocket launch outside clip.', 'en', '2026-11-25T00:00:00Z')
            """
        )
        # Visual observation inside clip
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('vo_in', 'run_m1', 'med_m1', 15.0, 'action', 'Barista pouring hot water in a spiral over a glass dripper.', 'qwen3-vl:8b', 0.92, '2026-11-25T00:00:00Z')
            """
        )
        # Visual observation outside clip — MUST be excluded!
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('vo_out', 'run_m1', 'med_m1', 60.0, 'scene', 'Mountain helicopter landing.', 'qwen3-vl:8b', 0.88, '2026-11-25T00:00:00Z')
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
                ?, ?, 'cand_m1', 'med_m1', 'Pour-Over Coffee Bloom Tip', 'shorts_9_16', '9:16',
                1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                '128k', '{}', '{}', 'dummy_out.mp4', 'coffee.mp4', 1024, 15.0,
                'completed', 'valid', '{}', '2026-11-25T00:00:00Z'
            )
            """,
            (exp_id, pid),
        )
    return pid, exp_id


def test_clip_timestamp_filtering_and_offline_fallback(isolated_storage: StorageLayout) -> None:
    pid, exp_id = _seed_clip_with_evidence(isolated_storage)
    settings = _enabled_settings(isolated_storage)
    svc = SocialMetadataService(settings=settings, db_path=isolated_storage.db_file)

    drafts = svc.generate_metadata(
        MetadataGenerateRequest(
            project_id=pid,
            export_id=exp_id,
            platforms=["youtube", "instagram", "facebook"],
        )
    )
    assert len(drafts) == 3
    by_plat = {d.platform: d for d in drafts}

    yt = by_plat["youtube"]
    assert yt.generation_mode == "deterministic_fallback"
    assert len(yt.evidence.transcript_segments) == 1
    assert "thirty seconds" in yt.evidence.transcript_segments[0]["text"]
    assert len(yt.evidence.scene_descriptions) == 1
    assert "dripper" in yt.evidence.scene_descriptions[0]["description"]

    # Out-of-clip evidence must NEVER appear in evidence or generated text
    serialized = json.dumps(yt.model_dump())
    assert "astronaut" not in serialized
    assert "helicopter" not in serialized

    # Platform-specific field structures
    assert "title" in yt.current and "description" in yt.current
    assert "caption" in by_plat["instagram"].current
    assert "description" in by_plat["facebook"].current
    assert len(yt.alternatives) in (2, 3)


def test_mocked_ai_provider_and_malformed_json_fallback(isolated_storage: StorageLayout) -> None:
    pid, exp_id = _seed_clip_with_evidence(isolated_storage)
    settings = _enabled_settings(isolated_storage)

    def good_ai(request: httpx.Request) -> httpx.Response:
        inner = {
            "recommended": {
                "title": "Why Blooming Coffee Grounds Matters",
                "description": "Blooming coffee grounds for 30 seconds helps even extraction.",
                "hashtags": ["#Coffee", "#PourOver", "#Shorts"],
                "tags": ["coffee", "pourover"],
                "pinned_comment_suggestion": "How long do you bloom your coffee?",
            },
            "alternatives": [
                {
                    "style_label": "Engaging & Conversational",
                    "metadata": {
                        "title": "Do You Bloom Your Pour-Over Coffee?",
                        "description": "A 30-second bloom makes a noticeable difference.",
                        "hashtags": ["#CoffeeTips", "#Shorts"],
                    },
                },
                {
                    "style_label": "Curiosity-Driven (Factual)",
                    "metadata": {
                        "title": "What Happens During a 30-Second Coffee Bloom",
                        "description": "Watch how water interacts with fresh grounds.",
                        "hashtags": ["#CoffeeScience", "#Shorts"],
                    },
                },
            ],
        }
        return httpx.Response(200, json={"response": json.dumps(inner)})

    with httpx.Client(transport=httpx.MockTransport(good_ai)) as mc:
        svc = SocialMetadataService(settings=settings, db_path=isolated_storage.db_file, http_client=mc)
        drafts = svc.generate_metadata(
            MetadataGenerateRequest(project_id=pid, export_id=exp_id, platforms=["youtube"])
        )
        assert drafts[0].generation_mode == "ai_model"
        assert drafts[0].model_name == settings.default_model
        assert drafts[0].current["title"] == "Why Blooming Coffee Grounds Matters"

    # Malformed AI output falls back cleanly without crashing
    def bad_ai(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"response": "not valid json {{{"})

    with httpx.Client(transport=httpx.MockTransport(bad_ai)) as mc_bad:
        svc_bad = SocialMetadataService(settings=settings, db_path=isolated_storage.db_file, http_client=mc_bad)
        drafts_bad = svc_bad.generate_metadata(
            MetadataGenerateRequest(project_id=pid, export_id=exp_id, platforms=["instagram"], force_overwrite=True)
        )
        assert drafts_bad[0].generation_mode == "deterministic_fallback"
        assert drafts_bad[0].current["caption"]


def test_editing_preservation_single_platform_and_field_regen_and_risk_review(
    isolated_storage: StorageLayout,
) -> None:
    pid, exp_id = _seed_clip_with_evidence(isolated_storage)
    settings = _enabled_settings(isolated_storage)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        # 1. Generate drafts
        gen_res = client.post(
            "/api/v1/social/metadata/generate",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={"project_id": pid, "export_id": exp_id, "platforms": ["youtube", "instagram"]},
        )
        assert gen_res.status_code == 200

        # 2. User edits YouTube title with a virality promise + >100 chars -> triggers risk & blocked validation
        long_title = "Guaranteed viral secret hack! " + ("A" * 90)
        edit_res = client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={"project_id": pid, "metadata": {"title": long_title}},
        )
        assert edit_res.status_code == 200
        yt_edited = edit_res.json()
        assert yt_edited["is_user_edited"] is True
        assert yt_edited["validation"]["status"] == "blocked"
        assert any(i["code"] == "MISLEADING_OR_SENSATIONAL_CLAIM" for i in yt_edited["validation"]["risk_issues"])

        # 3. Regenerating YouTube without force_overwrite returns 409 (preserves user edits!)
        regen_blocked = client.post(
            f"/api/v1/social/metadata/{exp_id}/youtube/regenerate",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={"project_id": pid, "force_overwrite": False},
        )
        assert regen_blocked.status_code == 409

        # 4. Single-field regeneration (hashtags) updates hashtags while preserving edited title
        field_regen = client.post(
            f"/api/v1/social/metadata/{exp_id}/youtube/regenerate",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={"project_id": pid, "field_name": "hashtags"},
        )
        assert field_regen.status_code == 200
        assert field_regen.json()["current"]["title"] == long_title

        # 5. Switch variant & restore recommended
        alt_res = client.post(
            f"/api/v1/social/metadata/{exp_id}/youtube/select-variant",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={"project_id": pid, "variant_id": "alt_1"},
        )
        assert alt_res.status_code == 200
        assert alt_res.json()["active_variant_id"] == "alt_1"

        restore_res = client.post(
            f"/api/v1/social/metadata/{exp_id}/youtube/restore?project_id={pid}",
            headers={"X-ZezEdit-Owner": "owner_a"},
        )
        assert restore_res.status_code == 200
        assert restore_res.json()["active_variant_id"] == "recommended"

        # 6. Owner B cannot see Owner A's drafts
        b_list = client.get(
            f"/api/v1/social/metadata/{exp_id}",
            headers={"X-ZezEdit-Owner": "owner_b"},
        )
        assert b_list.status_code == 200
        assert b_list.json() == []


def test_metadata_endpoints_disabled_when_feature_flag_off(isolated_storage: StorageLayout) -> None:
    settings = Settings(storage_root=isolated_storage.root, social_publishing_enabled=False)
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        res = client.post("/api/v1/social/metadata/generate", json={})
        assert res.status_code == 404
