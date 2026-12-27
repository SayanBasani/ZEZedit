"""Tests for ZE-18.3: Unified Offline Voice & AI Models Manager API & preview endpoint."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.voice_studio.tts_service import (
    KOKORO_VOICE_CATALOG,
    delete_kokoro_weights,
    verify_kokoro_checksums,
)


def test_models_status_isolated_empty_and_delete(tmp_path: Path):
    st = tmp_path / "st_empty"
    st.mkdir()
    settings = Settings(storage_root=str(st))
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        res = client.get("/api/v1/voice-studio/tts/models")
        assert res.status_code == 200
        body = res.json()
        assert body["kokoro"]["weights_ready"] is False
        assert body["kokoro"]["ready"] is False
        assert body["kokoro"]["voice_count"] == len(KOKORO_VOICE_CATALOG)
        assert "windows_sapi" in body and "whisper" in body and "ollama" in body

        v_res = client.post("/api/v1/voice-studio/tts/models/kokoro/verify")
        assert v_res.status_code == 200
        assert v_res.json()["ok"] is False

    # Verify delete helper works safely inside an isolated directory
    fake_dir = tmp_path / "fake_kokoro"
    fake_dir.mkdir()
    (fake_dir / "kokoro-v1.0.onnx").write_bytes(b"123456")
    (fake_dir / "voices-v1.0.bin").write_bytes(b"abcdef")
    (fake_dir / "manifest.json").write_text(json.dumps({"files": {}}), encoding="utf-8")
    del_out = delete_kokoro_weights(fake_dir)
    assert del_out["deleted"] is True
    assert del_out["freed_bytes"] > 10
    assert not (fake_dir / "kokoro-v1.0.onnx").exists()
    assert not (fake_dir / "voices-v1.0.bin").exists()


def test_verify_real_kokoro_checksums_and_disposable_preview(tmp_path: Path):
    real_weights = Path(r"D:\ZezEdit\storage\models\tts\kokoro")
    chk = verify_kokoro_checksums(real_weights)
    assert chk["ok"] is True, f"Real Kokoro checksums failed: {chk}"
    assert chk["total_bytes"] > 300_000_000

    # Test GET /tts/models against real read-only storage root (zero DB mutations!)
    st = tmp_path / "st_prev"
    st.mkdir()
    settings = Settings(storage_root=str(st))
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # Point kokoro weights lookup to real read-only weights via provider patch only for preview
        from app.voice_studio import tts_service as tts_mod

        real_dir = real_weights
        orig_dir_init = tts_mod.KokoroOnnxSlotProvider.__init__

        def _patched_init(self, s):
            orig_dir_init(self, s)
            self.weights_dir = real_dir

        tts_mod.KokoroOnnxSlotProvider.__init__ = _patched_init
        try:
            res = client.post(
                "/api/v1/voice-studio/tts/preview",
                json={
                    "text": "Previewing offline neural narration in Settings.",
                    "provider_id": "kokoro_onnx",
                    "voice_id": "af_heart",
                    "delivery_style": "storytelling",
                },
            )
            assert res.status_code == 200, res.text
            assert "audio/wav" in res.headers.get("content-type", "")
            assert res.content[:4] == b"RIFF" and len(res.content) > 20000

            # Confirm preview did NOT insert any row into media_assets
            db = st / "db" / "zezedit.db"
            with sqlite3.connect(db) as conn:
                cnt = conn.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0]
            assert cnt == 0
        finally:
            tts_mod.KokoroOnnxSlotProvider.__init__ = orig_dir_init
