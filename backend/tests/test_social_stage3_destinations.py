"""Stage 3 tests: Default destination selection, eligibility separation, user preferences, and validation contract."""

import base64
import os
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app


def _b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _stage3_client(storage: StorageLayout):
    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key=_b64_key(),
    )
    app = create_app(settings_override=settings)
    return TestClient(app)


def _seed_export(client: TestClient, storage: StorageLayout, *, status: str = "completed") -> tuple[str, str]:
    p_res = client.post("/api/v1/projects", json={"name": "Stage 3 Dest Project"})
    assert p_res.status_code == 201
    pid = p_res.json()["id"]
    exp_id = "exp_stage3_01"
    vid = storage.exports / "stage3_clip.mp4"
    storage.exports.mkdir(parents=True, exist_ok=True)
    vid.write_bytes(b"mock mp4 bytes")

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('med_s3', ?, 'src.mp4', 'dummy', 'online', '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z')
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
                ?, ?, 'med_s3', 'Stage 3 Short', 'shorts_9_16', '9:16',
                1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                '128k', ?, 'stage3_clip.mp4', 14, 15.0,
                ?, 'valid', '2026-11-25T00:00:00Z'
            )
            """,
            (exp_id, pid, str(vid), status),
        )
    return pid, exp_id


def test_default_selects_all_eligible_and_excludes_ineligible(isolated_storage: StorageLayout) -> None:
    with _stage3_client(isolated_storage) as client:
        # 1. Eligible accounts across YouTube (x2), Instagram Business (x1), Facebook Page (x2)
        yt1 = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "youtube",
                "account_name": "Channel A",
                "account_id": "UC_A",
                "access_token": "tok_yt_a",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()
        yt2 = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "youtube",
                "account_name": "Channel B",
                "account_id": "UC_B",
                "access_token": "tok_yt_b",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()
        ig_biz = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "instagram",
                "account_name": "Creator Studio",
                "account_id": "IG_BIZ",
                "account_type": "business",
                "access_token": "tok_ig_biz",
                "scopes": ["instagram_business_content_publish"],
            },
        ).json()
        fb1 = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "facebook",
                "account_name": "Page A",
                "account_id": "FB_A",
                "account_type": "facebook_page",
                "access_token": "tok_fb_a",
                "scopes": ["publish_video", "pages_manage_posts"],
                "metadata": {"tasks": ["CREATE_CONTENT"]},
            },
        ).json()
        fb2 = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "facebook",
                "account_name": "Page B",
                "account_id": "FB_B",
                "account_type": "facebook_page",
                "access_token": "tok_fb_b",
                "scopes": ["publish_video"],
                "metadata": {"tasks": ["MANAGE"]},
            },
        ).json()

        # 2. Ineligible accounts:
        # - Missing upload permission on YouTube (readonly only)
        yt_ro = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "youtube",
                "account_name": "ReadOnly YT",
                "account_id": "UC_RO",
                "access_token": "tok_yt_ro",
                "scopes": ["https://www.googleapis.com/auth/youtube.readonly"],
            },
        ).json()
        # - Personal Instagram account
        ig_pers = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "instagram",
                "account_name": "Personal IG",
                "account_id": "IG_PERS",
                "account_type": "personal",
                "access_token": "tok_ig_p",
                "scopes": ["instagram_business_content_publish"],
            },
        ).json()
        # - Expired YouTube account
        yt_exp = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "youtube",
                "account_name": "Expired YT",
                "account_id": "UC_EXP",
                "access_token": "tok_yt_exp",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()

        past = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        with sqlite_session(isolated_storage.db_file) as conn:
            conn.execute("UPDATE social_accounts SET token_expires_at = ? WHERE id = ?", (past, yt_exp["id"]))
            # Legacy enc_v1 account requiring reconnection
            conn.execute(
                """
                INSERT INTO social_accounts (
                    id, owner_key, platform, account_name, account_id, access_token_enc,
                    created_at, updated_at
                ) VALUES (
                    'soc_legacy_s3', 'default', 'youtube', 'Legacy YT', 'UC_LEG', 'enc_v1:old',
                    '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z'
                )
                """
            )

        sess_res = client.get("/api/v1/social/destinations/session")
        assert sess_res.status_code == 200
        sess = sess_res.json()

        assert sess["preference_mode"] == "all_eligible_connected_accounts"
        assert sess["eligible_count"] == 5
        assert sess["ineligible_count"] == 4

        selected = set(sess["default_selected_account_ids"])
        assert selected == {yt1["id"], yt2["id"], ig_biz["id"], fb1["id"], fb2["id"]}
        assert yt_ro["id"] not in selected
        assert ig_pers["id"] not in selected
        assert yt_exp["id"] not in selected
        assert "soc_legacy_s3" not in selected

        by_id = {a["id"]: a for a in sess["accounts"]}
        assert by_id[yt_ro["id"]]["eligibility_status"] == "missing_permissions"
        assert by_id[ig_pers["id"]]["eligibility_status"] == "unsupported_account_type"
        assert by_id[yt_exp["id"]]["eligibility_status"] == "expired"
        assert by_id["soc_legacy_s3"]["eligibility_status"] == "requires_reconnection"


def test_preferences_isolation_and_remember_last_selected_reconciliation(
    isolated_storage: StorageLayout,
) -> None:
    with _stage3_client(isolated_storage) as client:
        # Owner A connects 2 YouTube channels
        a1 = client.post(
            "/api/v1/social/accounts/connect",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "platform": "youtube",
                "account_name": "Owner A Ch1",
                "account_id": "UC_A1",
                "access_token": "tok_a1",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()
        a2 = client.post(
            "/api/v1/social/accounts/connect",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "platform": "youtube",
                "account_name": "Owner A Ch2",
                "account_id": "UC_A2",
                "access_token": "tok_a2",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()

        # Owner B connects 1 account
        b1 = client.post(
            "/api/v1/social/accounts/connect",
            headers={"X-ZezEdit-Owner": "owner_b"},
            json={
                "platform": "youtube",
                "account_name": "Owner B Ch1",
                "account_id": "UC_B1",
                "access_token": "tok_b1",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()

        # Owner A sets remember_last_selected to [a1] only
        pref_res = client.put(
            "/api/v1/social/destinations/preferences",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "preference_mode": "remember_last_selected",
                "last_selected_account_ids": [a1["id"]],
            },
        )
        assert pref_res.status_code == 200

        # Owner B's preference remains default (all_eligible_connected_accounts)
        b_sess = client.get(
            "/api/v1/social/destinations/session",
            headers={"X-ZezEdit-Owner": "owner_b"},
        ).json()
        assert b_sess["preference_mode"] == "all_eligible_connected_accounts"
        assert b_sess["default_selected_account_ids"] == [b1["id"]]

        # Owner A's session selects only [a1]
        a_sess = client.get(
            "/api/v1/social/destinations/session",
            headers={"X-ZezEdit-Owner": "owner_a"},
        ).json()
        assert a_sess["default_selected_account_ids"] == [a1["id"]]

        # Disconnect a1 -> Owner A's next session removes a1, emits notice, and does NOT silently replace with a2
        assert client.delete(
            f"/api/v1/social/accounts/{a1['id']}",
            headers={"X-ZezEdit-Owner": "owner_a"},
        ).status_code == 200

        a_sess_after = client.get(
            "/api/v1/social/destinations/session",
            headers={"X-ZezEdit-Owner": "owner_a"},
        ).json()
        assert a_sess_after["default_selected_account_ids"] == []
        assert len(a_sess_after["notices"]) == 1
        assert a_sess_after["notices"][0]["account_id"] == a1["id"]


def test_destination_validation_contract_rejects_duplicates_unauthorized_and_ineligible(
    isolated_storage: StorageLayout,
) -> None:
    with _stage3_client(isolated_storage) as client:
        pid, exp_id = _seed_export(client, isolated_storage, status="completed")

        yt_a = client.post(
            "/api/v1/social/accounts/connect",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "platform": "youtube",
                "account_name": "Valid YT",
                "account_id": "UC_V1",
                "access_token": "tok_v1",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()
        ig_pers = client.post(
            "/api/v1/social/accounts/connect",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "platform": "instagram",
                "account_name": "Personal IG",
                "account_id": "IG_P1",
                "account_type": "personal",
                "access_token": "tok_p1",
                "scopes": ["instagram_business_content_publish"],
            },
        ).json()
        other_acc = client.post(
            "/api/v1/social/accounts/connect",
            headers={"X-ZezEdit-Owner": "owner_b"},
            json={
                "platform": "youtube",
                "account_name": "Other User YT",
                "account_id": "UC_OTHER",
                "access_token": "tok_other",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        ).json()

        # 1. Valid mixed selection
        ok_res = client.post(
            "/api/v1/social/destinations/validate",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "project_id": pid,
                "export_id": exp_id,
                "selected_account_ids": [yt_a["id"]],
                "idempotency_key": "idem_123",
            },
        )
        assert ok_res.status_code == 200
        assert ok_res.json()["valid"] is True
        assert ok_res.json()["eligible_count"] == 1

        # 2. Duplicate IDs rejected
        dup_res = client.post(
            "/api/v1/social/destinations/validate",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "project_id": pid,
                "export_id": exp_id,
                "selected_account_ids": [yt_a["id"], yt_a["id"]],
            },
        )
        assert dup_res.status_code == 400

        # 3. Unauthorized / other-owner account ID rejected
        unauth_res = client.post(
            "/api/v1/social/destinations/validate",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "project_id": pid,
                "export_id": exp_id,
                "selected_account_ids": [other_acc["id"]],
            },
        )
        assert unauth_res.status_code == 404

        # 4. Ineligible account yields valid=False with per-account reason
        inelig_res = client.post(
            "/api/v1/social/destinations/validate",
            headers={"X-ZezEdit-Owner": "owner_a"},
            json={
                "project_id": pid,
                "export_id": exp_id,
                "selected_account_ids": [yt_a["id"], ig_pers["id"]],
            },
        )
        assert inelig_res.status_code == 200
        body = inelig_res.json()
        assert body["valid"] is False
        assert body["eligible_count"] == 1
        assert body["ineligible_count"] == 1
