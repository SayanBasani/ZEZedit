import logging
from fastapi.testclient import TestClient

from app.core.logging import PollingAccessFilter, TransitionLogThrottle
from app.core.request_telemetry import sanitize_request_path
from app.main import app


def test_phase22_request_telemetry_metrics_and_secret_redaction():
    assert sanitize_request_path("/api/v1/social/oauth", b"token=secret_abc&state=xyz&page=1") == (
        "/api/v1/social/oauth?token=[REDACTED]&state=[REDACTED]&page"
    )

    with TestClient(app) as client:
        reset_res = client.post("/api/v1/system/traffic-metrics/reset")
        assert reset_res.status_code == 200

        r1 = client.get("/api/v1/system/info")
        r2 = client.get("/api/v1/system/info")
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.headers.get("x-request-id")

        metrics = client.get("/api/v1/system/traffic-metrics").json()
        assert metrics["total_requests"] == 2
        assert metrics["by_endpoint"]["GET /api/v1/system/info"] == 2
        assert metrics["by_method"]["GET"] == 2
        assert metrics["by_status"]["200"] == 2
        assert metrics["duplicate_repeated_requests"] == 1
        assert metrics["failed_requests"] == 0
        assert metrics["total_response_bytes"] > 0


def test_phase22_health_cache_and_logging_filters():
    with TestClient(app) as client:
        h1 = client.get("/api/v1/health?force_refresh=true")
        h2 = client.get("/api/v1/health")
        assert h1.status_code == 200
        assert h2.status_code == 200
        assert h1.json()["status"] == h2.json()["status"]

    access_filter = PollingAccessFilter()
    rec_poll_200 = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '127.0.0.1 - "GET /api/v1/health HTTP/1.1" 200', (), None
    )
    rec_poll_500 = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '127.0.0.1 - "GET /api/v1/health HTTP/1.1" 500', (), None
    )
    rec_post_200 = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '127.0.0.1 - "POST /api/v1/jobs HTTP/1.1" 201', (), None
    )
    assert access_filter.filter(rec_poll_200) is False
    assert access_filter.filter(rec_poll_500) is True
    assert access_filter.filter(rec_post_200) is True

    throttle = TransitionLogThrottle(cooldown_seconds=300.0)
    assert throttle.should_log("ollama", "down") is True
    assert throttle.should_log("ollama", "down") is False
    assert throttle.should_log("ollama", "up") is True
