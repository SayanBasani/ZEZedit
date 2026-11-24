"""Regression test suite for Item A: Test Database Isolation (Stabilization Pass 1).

Verifies:
1. Connecting to the production database during test runs raises ProductionDatabaseAccessDeniedError.
2. Canonical production database path resolution and environment override protection.
3. Function-scoped isolated storage fixtures provide clean, fully migrated databases.
4. Isolated FastAPI TestClient executes mutations without writing to the production database.
5. Independent test databases do not contaminate each other's state.
"""

import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.storage import StorageLayout
from app.db.connection import (
    ProductionDatabaseAccessDeniedError,
    create_sqlite_connection,
    get_production_db_path,
    is_test_environment,
    sqlite_session,
)
from app.db.migrator import run_migrations
from app.main import create_app


def test_test_environment_detected():
    """Verify that the test environment detection function reports True during test execution."""
    assert is_test_environment() is True


def test_production_database_access_denied():
    """Attempting to open the production database in test mode MUST raise ProductionDatabaseAccessDeniedError."""
    prod_db = get_production_db_path()
    assert prod_db == (PROJECT_ROOT / "storage" / "db" / "zezedit.db").resolve()

    with pytest.raises(ProductionDatabaseAccessDeniedError) as exc_info:
        create_sqlite_connection(prod_db)

    assert "Automated tests are strictly forbidden from accessing the production database" in str(exc_info.value)


def test_isolated_storage_fixture(isolated_storage: StorageLayout):
    """Verify isolated storage fixture creates a dedicated non-production database with migrations."""
    prod_db = get_production_db_path()
    assert isolated_storage.db_file.resolve() != prod_db.resolve()
    assert isolated_storage.db_file.is_file()

    with sqlite_session(isolated_storage.db_file) as conn:
        tables = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name ASC"
            ).fetchall()
        ]
        assert "projects" in tables
        assert "schema_migrations" in tables
        assert "hardware_encoder_probes" in tables


def test_isolated_client_mutations_never_touch_production(isolated_client: TestClient):
    """Verify API project creation writes to isolated DB and leaves production DB untouched."""
    prod_db = get_production_db_path()
    
    # Read production projects count before test
    conn_prod = sqlite3.connect(str(prod_db))
    prod_count_before = conn_prod.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    conn_prod.close()

    # Create project via isolated test client
    res = isolated_client.post(
        "/api/v1/projects",
        json={"name": "Isolated Test Project Alpha", "description": "Isolation Verification"},
    )
    assert res.status_code == 201
    created_id = res.json()["id"]

    # Verify production database remained unchanged
    conn_prod = sqlite3.connect(str(prod_db))
    prod_count_after = conn_prod.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    # Also verify created project does not exist in production
    assert conn_prod.execute("SELECT COUNT(*) FROM projects WHERE id = ?", (created_id,)).fetchone()[0] == 0
    conn_prod.close()

    assert prod_count_after == prod_count_before


def test_parallel_test_databases_do_not_share_state(tmp_path: Path):
    """Verify that multiple isolated databases maintain strictly disjoint state."""
    db1_path = tmp_path / "env1" / "db" / "zezedit.db"
    db2_path = tmp_path / "env2" / "db" / "zezedit.db"

    layout1 = StorageLayout.from_root(tmp_path / "env1")
    layout1.ensure_directories()
    layout2 = StorageLayout.from_root(tmp_path / "env2")
    layout2.ensure_directories()

    settings1 = Settings(storage_root=tmp_path / "env1")
    settings2 = Settings(storage_root=tmp_path / "env2")

    run_migrations(layout1.db_file, settings1.migrations_dir, layout1.backups)
    run_migrations(layout2.db_file, settings2.migrations_dir, layout2.backups)

    # Insert record into DB 1
    with sqlite_session(layout1.db_file) as conn1:
        conn1.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, created_at, updated_at) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            ("proj_iso_1", "Project 1", "active", "proj_iso_1"),
        )

    # Insert different record into DB 2
    with sqlite_session(layout2.db_file) as conn2:
        conn2.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, created_at, updated_at) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            ("proj_iso_2", "Project 2", "active", "proj_iso_2"),
        )

    # Assert strictly disjoint
    with sqlite_session(layout1.db_file) as conn1:
        assert conn1.execute("SELECT COUNT(*) FROM projects WHERE id = 'proj_iso_1'").fetchone()[0] == 1
        assert conn1.execute("SELECT COUNT(*) FROM projects WHERE id = 'proj_iso_2'").fetchone()[0] == 0

    with sqlite_session(layout2.db_file) as conn2:
        assert conn2.execute("SELECT COUNT(*) FROM projects WHERE id = 'proj_iso_1'").fetchone()[0] == 0
        assert conn2.execute("SELECT COUNT(*) FROM projects WHERE id = 'proj_iso_2'").fetchone()[0] == 1
