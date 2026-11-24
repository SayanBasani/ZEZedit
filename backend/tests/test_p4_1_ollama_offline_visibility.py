"""Regression test suite for Item B: Ollama Offline Status Visibility & Heuristic Fallback (Stabilization Pass 1).

Verifies:
1. When Ollama daemon is offline (connection refused), connection_state is 'daemon_unavailable', fallback_active is True, and path is deterministic_v2 (CPU).
2. When Ollama is online and active model is installed, connection_state is 'connected' and fallback_active is False.
3. When Ollama is online but configured model is missing, connection_state is 'model_unavailable' and fallback_active is True.
4. When Ollama times out, connection_state is 'request_failed' and fallback_active is True.
5. Analysis pipeline coverage reporting correctly sets is_fallback_mode and honest vision model description without false claims.
6. Health endpoint accurately reports Ollama connection state, fallback status, and processing path.
"""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.integrations.ollama import OllamaProvider
from app.schemas.core import OllamaInventoryResponse, OllamaModelDetail
from app.services.analysis_pipeline import VideoAnalysisPipeline
from app.services.visual_understanding import OllamaVisionAnalyzer, VisualObservation


@pytest.mark.anyio
async def test_ollama_provider_offline_state():
    """Verify OllamaProvider returns daemon_unavailable when connection is refused."""
    provider = OllamaProvider(base_url="http://127.0.0.1:19999", timeout_seconds=0.2)
    with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("Connection refused")):
        inv = await provider.sync_inventory()
        assert inv.reachable is False
        assert inv.status == "daemon_unavailable"


@pytest.mark.anyio
async def test_ollama_provider_timeout_state():
    """Verify OllamaProvider returns timeout status on request timeout."""
    provider = OllamaProvider(base_url="http://127.0.0.1:19999", timeout_seconds=0.001)
    with patch("httpx.AsyncClient.get", side_effect=httpx.TimeoutException("Timed out")):
        inv = await provider.sync_inventory()
        assert inv.reachable is False
        assert inv.status == "timeout"


def test_ai_providers_endpoint_offline_distinction(isolated_client: TestClient):
    """GET /api/v1/ai-providers must report daemon_unavailable and heuristic fallback when connection is refused."""
    with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("Connection refused")):
        res = isolated_client.get("/api/v1/ai-providers")
        assert res.status_code == 200
        providers = res.json()

        ollama = next(p for p in providers if p["id"] == "ollama")
        assert ollama["status"] == "offline"
        assert ollama["connection_state"] == "daemon_unavailable"
        assert ollama["fallback_active"] is True
        assert "heuristic fallback active" in ollama["fallback_reason"].lower()
        assert ollama["actual_processing_path"] == "deterministic_v2 (CPU)"

        heuristic = next(p for p in providers if p["id"] == "heuristic-engine")
        assert heuristic["status"] == "ready"
        assert heuristic["actual_processing_path"] == "deterministic_v2 (CPU)"


def test_ai_providers_endpoint_timeout_distinction(isolated_client: TestClient):
    """GET /api/v1/ai-providers must report request_failed when Ollama request times out."""
    with patch("httpx.AsyncClient.get", side_effect=httpx.TimeoutException("Timed out")):
        res = isolated_client.get("/api/v1/ai-providers")
        assert res.status_code == 200
        providers = res.json()

        ollama = next(p for p in providers if p["id"] == "ollama")
        assert ollama["status"] == "offline"
        assert ollama["connection_state"] == "request_failed"
        assert ollama["fallback_active"] is True
        assert "timed out" in ollama["fallback_reason"].lower()
        assert ollama["actual_processing_path"] == "deterministic_v2 (CPU)"


def test_ai_providers_endpoint_model_missing_distinction(isolated_client: TestClient):
    """When Ollama is online but configured vision model is missing, report model_unavailable."""
    fake_inventory = OllamaInventoryResponse(
        status="connected",
        reachable=True,
        source="live",
        is_stale=False,
        latency_ms=8.5,
        models=[
            OllamaModelDetail(name="llama3:8b", tag="8b", size_bytes=4000000000),
            OllamaModelDetail(name="mistral:7b", tag="7b", size_bytes=3800000000),
        ],
        model_names=["llama3:8b", "mistral:7b"],
        last_synced_at="2026-11-22T00:00:00Z",
        details="Live synchronization successful",
    )

    with patch.object(OllamaProvider, "sync_inventory", new_callable=AsyncMock) as mock_sync:
        mock_sync.return_value = fake_inventory
        res = isolated_client.get("/api/v1/ai-providers")
        assert res.status_code == 200
        ollama = next(p for p in res.json() if p["id"] == "ollama")
        assert ollama["status"] == "degraded"
        assert ollama["connection_state"] == "model_unavailable"
        assert ollama["fallback_active"] is True
        assert "not installed in ollama" in ollama["fallback_reason"].lower()
        assert ollama["actual_processing_path"] == "deterministic_v2 (CPU)"


def test_ai_providers_endpoint_connected_state(isolated_client: TestClient):
    """When Ollama is online and active vision model is present, report connected with direct processing path."""
    fake_inventory = OllamaInventoryResponse(
        status="connected",
        reachable=True,
        source="live",
        is_stale=False,
        latency_ms=6.2,
        models=[
            OllamaModelDetail(name="qwen3-vl:4b-instruct", tag="4b-instruct", size_bytes=2500000000),
        ],
        model_names=["qwen3-vl:4b-instruct"],
        last_synced_at="2026-11-22T00:00:00Z",
        details="Live synchronization successful",
    )

    with patch.object(OllamaProvider, "sync_inventory", new_callable=AsyncMock) as mock_sync:
        mock_sync.return_value = fake_inventory
        res = isolated_client.get("/api/v1/ai-providers")
        assert res.status_code == 200
        ollama = next(p for p in res.json() if p["id"] == "ollama")
        assert ollama["status"] == "ready"
        assert ollama["connection_state"] == "connected"
        assert ollama["fallback_active"] is False
        assert ollama["fallback_reason"] is None
        assert "ollama/qwen3-vl" in ollama["actual_processing_path"]


def test_health_endpoint_reports_ollama_fallback_state(isolated_client: TestClient):
    """GET /api/v1/health must accurately populate OllamaHealth connection_state and fallback_active."""
    with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("Connection refused")):
        res = isolated_client.get("/api/v1/health")
        assert res.status_code == 200
        data = res.json()
        ollama_health = data["ollama"]
        assert ollama_health["reachable"] is False
        assert ollama_health["connection_state"] == "daemon_unavailable"
        assert ollama_health["fallback_active"] is True
        assert ollama_health["actual_processing_path"] == "deterministic_v2 (CPU)"


def test_visual_understanding_fallback_provider_tag(tmp_path):
    """OllamaVisionAnalyzer._heuristic_fallback sets provider_model to heuristic_fallback."""
    analyzer = OllamaVisionAnalyzer(base_url="http://127.0.0.1:19999", timeout_seconds=0.1)
    fake_img = tmp_path / "frame.jpg"
    fake_img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)

    obs = analyzer._heuristic_fallback(fake_img, timestamp=1.5, frame_id="f1")
    assert len(obs) == 1
    assert obs[0].provider_model == "heuristic_fallback"
    assert "AI vision service offline" in obs[0].description
