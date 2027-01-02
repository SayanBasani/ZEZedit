"""Tests for ZE-29.8: Structured Observability (JSONL + Correlation IDs + Redaction + Gzip Retention + Logs API)."""

from __future__ import annotations

import gzip
import io
import json
import logging
import os
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import (
    EVENTS_LOG_NAME,
    GzipRotatingFileHandler,
    _JsonlEventFormatter,
    clear_logs,
    configure_logging,
    log_context,
    prune_log_archives,
    query_structured_logs,
    record_anomaly,
)
from app.main import create_app


def test_ze29_8_jsonl_correlation_redaction_and_anomaly(tmp_path: Path):
    log_dir = tmp_path / "logs"
    configure_logging("INFO", log_dir=log_dir)
    try:
        with log_context(job_id="job_abc123", plan_id="plan_xyz", media_asset_id="med_001", stage="rendering_timeline"):
            logging.getLogger("zezedit.test").info("Started render with api_key=sk-supersecret1234567890")
            record_anomaly(
                "fallback_activated",
                "Demucs missing; falling back to numpy HPSS token=ghp_1234567890abcdef1234567890",
                duration_ms=42.7,
            )

        ev_file = log_dir / EVENTS_LOG_NAME
        assert ev_file.is_file()
        rows = [json.loads(ln) for ln in ev_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        matched = [r for r in rows if r.get("job_id") == "job_abc123"]
        assert len(matched) == 2

        # Verify global secret redaction
        joined = json.dumps(matched)
        assert "sk-supersecret1234567890" not in joined
        assert "ghp_1234567890abcdef1234567890" not in joined
        assert "[REDACTED]" in joined

        # Verify anomaly fields & correlation IDs
        anom = next(r for r in matched if r.get("anomaly") == "fallback_activated")
        assert anom["plan_id"] == "plan_xyz"
        assert anom["media_asset_id"] == "med_001"
        assert anom["stage"] == "rendering_timeline"
        assert anom["duration_ms"] == 42.7
        assert anom["level"] == "WARNING"
    finally:
        configure_logging("INFO", log_dir=None)


def test_ze29_8_gzip_rotation_and_retention_pruning(tmp_path: Path):
    log_dir = tmp_path / "rot_logs"
    log_dir.mkdir()
    ev_path = log_dir / EVENTS_LOG_NAME
    handler = GzipRotatingFileHandler(ev_path, maxBytes=400, backupCount=4, encoding="utf-8")
    handler.setFormatter(_JsonlEventFormatter())
    lg = logging.getLogger("zezedit.rot_test")
    lg.setLevel(logging.INFO)
    lg.addHandler(handler)
    try:
        for i in range(40):
            lg.info("Event payload line %d %s", i, "x" * 40)
        handler.close()
    finally:
        lg.removeHandler(handler)

    gz_files = sorted(log_dir.glob(f"{EVENTS_LOG_NAME}.*.gz"))
    assert len(gz_files) >= 1, "Expected gzip-compressed rotated archive(s)"
    with gzip.open(gz_files[0], "rt", encoding="utf-8") as fh:
        content = fh.read()
    assert "Event payload line" in content

    # Verify archive queries work when include_archives=True using a line actually retained in the ring
    sample_archived_line = json.loads(content.splitlines()[0])["message"]
    res = query_structured_logs(log_dir, search=sample_archived_line[:22], include_archives=True)
    assert res["total"] >= 1

    # Age-prune removes stale archives
    old_ts = time.time() - (20 * 86400)
    os.utime(gz_files[0], (old_ts, old_ts))
    pruned = prune_log_archives(log_dir, max_total_bytes=50 * 1024 * 1024, max_age_days=14)
    assert pruned["deleted_files"] >= 1

    # Clear truncates active & removes remaining archives cleanly
    cleared = clear_logs(log_dir)
    assert cleared["cleared_files"] >= 1
    assert ev_path.stat().st_size == 0


def test_ze29_8_logs_api_stats_retention_bundle_and_clear(tmp_path: Path):
    storage_root = tmp_path / "st_logs"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        with log_context(job_id="job_api_99", stage="unit_test"):
            record_anomaly("ffmpeg_test_warn", "Sample FFmpeg warning api_key=sk-secret99999999999")

        # 1. Filtered list endpoint
        r_list = client.get("/api/v1/logs", params={"job_id": "job_api_99", "anomalies_only": "true"})
        assert r_list.status_code == 200
        body = r_list.json()
        assert body["total"] >= 1
        assert body["items"][0]["anomaly"] == "ffmpeg_test_warn"
        assert "sk-secret99999999999" not in body["items"][0]["message"]

        # 2. Stats endpoint
        r_stats = client.get("/api/v1/logs/stats")
        assert r_stats.status_code == 200
        assert r_stats.json()["total_bytes"] > 0

        # 3. Retention PATCH endpoint
        r_ret = client.patch("/api/v1/logs/retention", json={"max_total_mb": 25, "max_age_days": 30})
        assert r_ret.status_code == 200
        assert r_ret.json()["retention"] == {"max_total_mb": 25, "max_age_days": 30}

        # 4. Export Diagnostic Bundle ZIP
        r_zip = client.get("/api/v1/logs/export-bundle")
        assert r_zip.status_code == 200
        assert r_zip.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
            names = zf.namelist()
            assert "diagnostic_summary.json" in names
            assert EVENTS_LOG_NAME in names
            summary = json.loads(zf.read("diagnostic_summary.json").decode("utf-8"))
            assert "recent_failed_jobs" in summary
            ev_txt = zf.read(EVENTS_LOG_NAME).decode("utf-8")
            assert "sk-secret99999999999" not in ev_txt

        # 5. Clear endpoint (unconfirmed no-op, confirmed clears)
        r_noop = client.post("/api/v1/logs/clear", json={"confirm": False})
        assert r_noop.status_code == 200 and r_noop.json()["cancelled"] is True
        r_clr = client.post("/api/v1/logs/clear", json={"confirm": True})
        assert r_clr.status_code == 200 and r_clr.json()["cleared_files"] >= 1
    configure_logging("INFO", log_dir=None)
