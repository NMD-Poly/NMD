"""DuckDB connection management."""

import os
from pathlib import Path
from typing import Generator, Iterable

import duckdb

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_DB = str(_PROJECT_ROOT / "data" / "polymarket.duckdb")
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "data" / "migrations"
LEGACY_MIGRATION_ERROR_SNIPPETS = (
    "FOREIGN KEY constraints cannot use CASCADE, SET NULL or SET DEFAULT",
    "Table with name estimates does not exist",
    "Table with name signals does not exist",
    "Table with name order_book_snapshots does not exist",
    "Table with name calibration does not exist",
)


def get_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Return a DuckDB connection. Use as FastAPI dependency: Depends(get_db)."""
    path = os.getenv("DUCKDB_PATH", _DEFAULT_DB)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(path)
    try:
        yield conn
    finally:
        conn.close()


def get_test_db() -> duckdb.DuckDBPyConnection:
    """In-memory DB for unit tests."""
    return duckdb.connect(":memory:")


def ensure_signal_history_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create the signal_history table when it is first needed."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS signal_history (
            market_id TEXT NOT NULL,
            bracket TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            p_model FLOAT NOT NULL,
            p_market FLOAT,
            tweets_so_far INTEGER NOT NULL
        )
        """
    )


def _migration_statements(sql: str) -> Iterable[str]:
    for statement in sql.split(";"):
        cleaned = statement.strip()
        if cleaned:
            yield cleaned


def _is_legacy_migration_error(exc: duckdb.Error) -> bool:
    message = str(exc)
    return any(snippet in message for snippet in LEGACY_MIGRATION_ERROR_SNIPPETS)


def init_db(path: str | os.PathLike[str] | None = None) -> duckdb.DuckDBPyConnection:
    """Initialize DuckDB schema and return the open connection."""
    if path is None:
        path = os.getenv("DUCKDB_PATH", "./data/polymarket.duckdb")
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)

    conn = duckdb.connect(str(path))
    for migration_path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        for statement in _migration_statements(migration_path.read_text()):
            try:
                conn.execute(statement)
            except duckdb.Error as exc:
                if not _is_legacy_migration_error(exc):
                    raise
    return conn
