"""SQLite WAL connection factory."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


"""SQLite WAL connection factory with test database isolation protection."""

import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class ProductionDatabaseAccessDeniedError(RuntimeError):
    """Raised when automated test execution attempts to connect to the production database."""
    pass


def is_test_environment() -> bool:
    """Check if the current process is executing within an automated test runner."""
    return bool(
        os.environ.get("ZEZEDIT_TEST_MODE") == "1"
        or os.environ.get("PYTEST_CURRENT_TEST")
        or "pytest" in sys.modules
    )


def get_production_db_path() -> Path:
    """Get the canonical resolved path to the production SQLite database."""
    custom = os.environ.get("ZEZEDIT_PRODUCTION_DB_PATH")
    if custom:
        return Path(custom).resolve()
    from app.core.config import PROJECT_ROOT
    return (PROJECT_ROOT / "storage" / "db" / "zezedit.db").resolve()


def create_sqlite_connection(db_path: Path | str) -> sqlite3.Connection:
    """Open an isolated SQLite connection with mandatory WAL and FK pragmas.

    Enforces test isolation: prevents automated test runners from connecting to the production database.
    """
    path_obj = Path(db_path).resolve()

    if is_test_environment() and os.environ.get("ZEZEDIT_ALLOW_PRODUCTION_DB_ACCESS") != "1":
        prod_path = get_production_db_path()
        if path_obj == prod_path:
            raise ProductionDatabaseAccessDeniedError(
                f"Automated tests are strictly forbidden from accessing the production database at '{path_obj}'. "
                "Use an isolated test database (e.g. tmp_path or isolated test fixture)."
            )

    path_obj.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path_obj), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def sqlite_session(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a properly configured SQLite connection."""
    conn = create_sqlite_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


def create_sqlite_read_only_connection(db_path: Path | str) -> sqlite3.Connection:
    """Open a genuine SQLite URI read-only connection (`mode=ro`) without WAL or write PRAGMAs."""
    path_obj = Path(db_path).resolve()

    if is_test_environment() and os.environ.get("ZEZEDIT_ALLOW_PRODUCTION_DB_ACCESS") != "1":
        prod_path = get_production_db_path()
        if path_obj == prod_path:
            raise ProductionDatabaseAccessDeniedError(
                f"Automated tests are strictly forbidden from accessing the production database at '{path_obj}'. "
                "Use an isolated test database (e.g. tmp_path or isolated test fixture)."
            )

    if not path_obj.exists() or not path_obj.is_file():
        raise FileNotFoundError(f"SQLite database does not exist or is not a regular file: '{path_obj}'")

    uri = f"{path_obj.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def sqlite_read_only_session(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a genuine read-only SQLite URI (`mode=ro`) connection."""
    conn = create_sqlite_read_only_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()
