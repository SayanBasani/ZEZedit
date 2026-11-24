"""Pytest configuration and authoritative test database isolation fixtures.

Guarantees:
1. Automated tests never connect to or modify the production SQLite database.
2. An isolated, fully migrated temporary storage environment is established per test session.
3. Dedicated function-scoped isolated fixtures (isolated_db, isolated_storage, isolated_client)
   prevent state contamination between parallel or sequential tests.
4. Clean safe teardown of all temporary resources.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

# =============================================================================
# EARLY INITIALIZATION: MUST RUN BEFORE ANY `app.*` MODULES ARE IMPORTED
# This ensures that any module-level `create_app()` or `get_settings()` calls
# resolve strictly to the isolated temporary test storage, never to production.
# =============================================================================
_SESSION_STORAGE_DIR: str = tempfile.mkdtemp(prefix="zezedit_session_test_storage_")
os.environ["ZEZEDIT_TEST_MODE"] = "1"
os.environ["ZEZEDIT_STORAGE_ROOT"] = _SESSION_STORAGE_DIR

from typing import Generator, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.storage import StorageLayout
from app.db.connection import (
    ProductionDatabaseAccessDeniedError,
    create_sqlite_connection,
    get_production_db_path,
    sqlite_session,
)
from app.db.migrator import run_migrations
from app.main import create_app

# Reset settings cache so it binds to the session test storage root
get_settings.cache_clear()
_session_settings = get_settings()

# Run migrations on the session test database so module-level app or default queries succeed
_session_layout = StorageLayout.from_root(Path(_SESSION_STORAGE_DIR))
_session_layout.ensure_directories()
run_migrations(_session_layout.db_file, _session_settings.migrations_dir, _session_layout.backups)


def pytest_unconfigure(config: pytest.Config) -> None:
    """Safely tear down isolated session storage and reset environment."""
    global _SESSION_STORAGE_DIR
    if _SESSION_STORAGE_DIR and os.path.exists(_SESSION_STORAGE_DIR):
        try:
            shutil.rmtree(_SESSION_STORAGE_DIR, ignore_errors=True)
        except Exception:
            pass
        _SESSION_STORAGE_DIR = None

    os.environ.pop("ZEZEDIT_TEST_MODE", None)
    os.environ.pop("ZEZEDIT_STORAGE_ROOT", None)
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def verify_not_production_db() -> Generator[None, None, None]:
    """Protective guard executing on every test to ensure production DB is never connected."""
    prod_db = get_production_db_path()
    current_settings = get_settings()
    current_layout = StorageLayout.from_root(current_settings.storage_root)

    if current_layout.db_file.resolve() == prod_db.resolve():
        raise ProductionDatabaseAccessDeniedError(
            f"CRITICAL TEST ISOLATION FAILURE: Test attempted to execute against production DB at '{prod_db}'"
        )

    # Invalidate in-memory storage scan caches between tests to avoid cross-fixture bleeding
    from app.services.storage import StorageService
    StorageService.invalidate_cache()

    yield

    StorageService.invalidate_cache()


@pytest.fixture
def isolated_storage(tmp_path: Path) -> StorageLayout:
    """Create a completely isolated function-scoped storage layout with full migrations."""
    storage_dir = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_dir)
    layout.ensure_directories()

    settings = Settings(storage_root=storage_dir)
    run_migrations(layout.db_file, settings.migrations_dir, layout.backups)
    return layout


@pytest.fixture
def isolated_settings(isolated_storage: StorageLayout) -> Settings:
    """Return Settings configured with an isolated function-scoped storage root."""
    return Settings(
        storage_root=isolated_storage.root,
        ollama_base_url="http://127.0.0.1:19999",  # non-existent port for offline determinism
        ollama_timeout_seconds=0.3,
    )


@pytest.fixture
def isolated_db(isolated_storage: StorageLayout) -> Iterator[create_sqlite_connection]:
    """Yield an isolated SQLite connection with migrations applied, closing on exit."""
    with sqlite_session(isolated_storage.db_file) as conn:
        yield conn


@pytest.fixture
def isolated_client(isolated_settings: Settings) -> Generator[TestClient, None, None]:
    """Yield a FastAPI TestClient wired to an isolated test application."""
    app = create_app(settings_override=isolated_settings)
    with TestClient(app) as client:
        yield client
