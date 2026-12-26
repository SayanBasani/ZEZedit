"""Tests for ZE-13.2 Persistent Custom Presenter Profiles DB & CRUD API."""

from __future__ import annotations

import hashlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def isolated_client(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(
        environment="test",
        storage_root=storage_root,
        auto_initialize=True,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, storage_root


def _make_png_bytes(width: int = 320, height: int = 320) -> bytes:
    img = np.full((height, width, 3), (48, 60, 88), dtype=np.uint8)
    cv2.circle(img, (width // 2, height // 2), min(width, height) // 4, (200, 180, 160), -1)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def test_presenter_profile_crud_and_consent_enforcement(isolated_client):
    client, storage_root = isolated_client

    # Create a project to verify scoping
    proj_res = client.post("/api/v1/projects", json={"name": "Presenter Test Project"})
    assert proj_res.status_code == 201
    proj_id = proj_res.json()["id"]

    # Reference photo creation requires explicit consent
    blocked = client.post(
        "/api/v1/voice-studio/presenters",
        json={
            "project_id": proj_id,
            "name": "My Real Face",
            "source_type": "reference_photo",
            "consent_confirmed": False,
        },
    )
    assert blocked.status_code == 400
    assert "consent" in blocked.json()["detail"].lower()

    # Global synthetic 2D presenter works cleanly
    global_res = client.post(
        "/api/v1/voice-studio/presenters",
        json={
            "name": "Global Studio Host",
            "source_type": "synthetic_2d",
            "preset_id": "maya_creator",
            "default_layout": "pip_bl",
        },
    )
    assert global_res.status_code == 201
    global_profile = global_res.json()
    assert global_profile["project_id"] is None
    assert global_profile["is_locked"] is True

    # Project-scoped presenter
    proj_pres = client.post(
        "/api/v1/voice-studio/presenters",
        json={
            "project_id": proj_id,
            "name": "Host Alpha",
            "source_type": "synthetic_2d",
            "preset_id": "alex_studio",
        },
    )
    assert proj_pres.status_code == 201
    pid = proj_pres.json()["id"]

    # Listing scoped to project returns global + project profile
    listed = client.get(f"/api/v1/voice-studio/presenters?project_id={proj_id}")
    assert listed.status_code == 200
    ids = {p["id"] for p in listed.json()}
    assert {global_profile["id"], pid}.issubset(ids)

    # Upload without consent rejected
    png_bytes = _make_png_bytes(256, 256)
    no_consent = client.post(
        f"/api/v1/voice-studio/presenters/{pid}/reference-image",
        files={"file": ("face.png", png_bytes, "image/png")},
        data={"consent_confirmed": "false"},
    )
    assert no_consent.status_code == 400

    # Too small image rejected
    tiny_png = _make_png_bytes(64, 64)
    too_small = client.post(
        f"/api/v1/voice-studio/presenters/{pid}/reference-image",
        files={"file": ("tiny.png", tiny_png, "image/png")},
        data={"consent_confirmed": "true"},
    )
    assert too_small.status_code == 400

    # Unsupported extension rejected
    bad_ext = client.post(
        f"/api/v1/voice-studio/presenters/{pid}/reference-image",
        files={"file": ("script.txt", b"hello", "text/plain")},
        data={"consent_confirmed": "true"},
    )
    assert bad_ext.status_code == 400

    # Valid upload persists exact unmodified bytes & SHA-256 identity lock
    expected_sha = hashlib.sha256(png_bytes).hexdigest()
    upload = client.post(
        f"/api/v1/voice-studio/presenters/{pid}/reference-image",
        files={"file": ("host.png", png_bytes, "image/png")},
        data={"consent_confirmed": "true"},
    )
    assert upload.status_code == 200
    body = upload.json()
    assert body["profile"]["source_type"] == "reference_photo"
    assert body["profile"]["provider_id"] == "cpu_photo_rig"
    assert body["profile"]["has_reference_image"] is True
    assert body["profile"]["reference_image_sha256"] == expected_sha
    assert body["profile"]["consent_confirmed"] is True
    assert body["profile"]["consent_timestamp"] is not None
    assert body["validation"]["width"] == 256
    assert body["validation"]["height"] == 256
    assert body["validation"]["sha256"] == expected_sha

    # Serving endpoint returns exact unmodified bytes
    served = client.get(f"/api/v1/voice-studio/presenters/{pid}/reference-image")
    assert served.status_code == 200
    assert served.content == png_bytes

    # Update layout & name
    patched = client.patch(
        f"/api/v1/voice-studio/presenters/{pid}",
        json={"name": "Host Alpha Locked", "default_layout": "side_by_side"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Host Alpha Locked"
    assert patched.json()["default_layout"] == "side_by_side"

    # Delete cleans up DB and managed folder on disk
    deleted = client.delete(f"/api/v1/voice-studio/presenters/{pid}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert not (storage_root / "presenters" / pid).exists()

    missing = client.get(f"/api/v1/voice-studio/presenters/{pid}")
    assert missing.status_code == 404
