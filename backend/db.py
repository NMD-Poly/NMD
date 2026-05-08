"""DuckDB connection management."""

import os
from pathlib import Path

import duckdb


def get_db() -> duckdb.DuckDBPyConnection:
    """Return a DuckDB connection. Use as FastAPI dependency: Depends(get_db)."""
    path = os.getenv("DUCKDB_PATH", "./data/polymarket.duckdb")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(path)


def get_test_db() -> duckdb.DuckDBPyConnection:
    """In-memory DB for unit tests."""
    return duckdb.connect(":memory:")
