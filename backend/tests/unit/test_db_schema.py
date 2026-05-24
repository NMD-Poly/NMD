"""Unit tests for DuckDB schema initialization."""

import duckdb
import pytest

from backend.db import _DEFAULT_DB, get_db, init_db


def test_default_db_path_is_absolute_project_data_file() -> None:
    assert _DEFAULT_DB.endswith("/data/polymarket.duckdb")
    assert _DEFAULT_DB.startswith("/")


def test_get_db_yields_and_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    db_path = tmp_path / "polymarket.duckdb"
    monkeypatch.setenv("DUCKDB_PATH", str(db_path))

    dependency = get_db()
    conn = next(dependency)
    conn.execute("SELECT 1")

    dependency.close()

    with pytest.raises(duckdb.ConnectionException):
        conn.execute("SELECT 1")


def test_init_db_creates_paper_tables_and_default_bankroll() -> None:
    db = init_db(":memory:")
    try:
        paper_trades = db.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name = ?",
            ["paper_trades"],
        ).fetchone()
        paper_config = db.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name = ?",
            ["paper_config"],
        ).fetchone()
        bankroll = db.execute(
            "SELECT value FROM paper_config WHERE key = ?",
            ["paper_bankroll"],
        ).fetchone()

        assert paper_trades == ("paper_trades",)
        assert paper_config == ("paper_config",)
        assert bankroll == ("1000.0",)
    finally:
        db.close()
