"""Tests for ZE-29.2 Dependency & External Tool Manager Service & API."""

from __future__ import annotations

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationError
from app.db.migrator import run_migrations
from app.main import create_app
from app.services.jobs import JobOrchestrator
from app.services.tool_manager_service import ToolManagerService


def _isolated_service(tmp_path: Path) -> ToolManagerService:
    storage_root = tmp_path / "storage"
    (storage_root / "db").mkdir(parents=True, exist_ok=True)
    db_path = storage_root / "db" / "zezedit.db"
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(db_path, migrations_dir)
    settings = Settings(storage_root=str(storage_root))
    return ToolManagerService(settings=settings, job_manager=JobOrchestrator(settings, db_path))


def test_tool_manager_inventory_and_allowlist_guards(tmp_path: Path):
    svc = _isolated_service(tmp_path)
    tools = svc.list_tools()
    ids = {t.id for t in tools}

    assert "pkg:fastapi" in ids
    assert "pkg:demucs" in ids
    assert "cli:ffmpeg" in ids
    assert "cli:ffprobe" in ids
    assert "cli:yt-dlp" in ids
    assert "cli:deno" in ids
    assert "cli:bun" in ids
    assert "cli:ollama" in ids
    assert "model:kokoro-v1.0" in ids

    fastapi_item = next(t for t in tools if t.id == "pkg:fastapi")
    assert fastapi_item.installed is True
    assert fastapi_item.protected_from_delete is True
    assert "delete" not in fastapi_item.allowed_actions

    with pytest.raises(NotFoundError):
        svc.validate_action("pkg:nonexistent-evil", "install")

    with pytest.raises(ValidationError):
        svc.validate_action("pkg:fastapi", "delete")

    with pytest.raises(ValidationError):
        svc.validate_action("cli:ffmpeg", "delete")


def test_tool_manager_job_orchestration_and_cancel(tmp_path: Path):
    svc = _isolated_service(tmp_path)
    job = svc.jobs.create_job(
        job_type="tool_manager",
        input_config={"tool_id": "pkg:edge-tts", "action": "upgrade", "tool_name": "edge-tts"},
        auto_dispatch=False,
    )
    job_id = job.id

    seen_argv: list[str] = []

    def fake_runner(argv):
        seen_argv.extend(argv)
        return 0

    svc.execute_action_sync(job_id, "pkg:edge-tts", "upgrade", subprocess_runner=fake_runner)
    status = svc.get_tool_job(job_id)
    assert status.status == "completed"
    assert status.progress_pct == 100.0
    assert "edge-tts" in seen_argv
    assert "--upgrade" in seen_argv
    assert any("Completed upgrade for edge-tts" in ln for ln in status.logs)

    # Verify cancel transitions cleanly on a queued job
    cancel_job = svc.jobs.create_job(
        job_type="tool_manager",
        input_config={"tool_id": "pkg:demucs", "action": "install", "tool_name": "demucs"},
        auto_dispatch=False,
    )
    cancelled = svc.cancel_tool_job(cancel_job.id)
    assert cancelled.status == "cancelled"


def test_setup_tools_api_routes():
    client = TestClient(create_app())
    resp = client.get("/api/v1/setup/tools")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(item["id"] == "cli:ffmpeg" for item in data)

    bad = client.post("/api/v1/setup/tools/pkg:fastapi/action", json={"action": "delete"})
    assert bad.status_code == 400
    missing = client.post("/api/v1/setup/tools/pkg:does-not-exist/action", json={"action": "install"})
    assert missing.status_code == 404
