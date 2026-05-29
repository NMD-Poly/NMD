"""Unit tests for DuckDB schema initialization."""

import duckdb
import pytest

from backend.db import _DEFAULT_DB, close_db, get_db, init_db


def test_default_db_path_is_absolute_project_data_file() -> None:
    assert _DEFAULT_DB.endswith("/data/polymarket.duckdb")
    assert _DEFAULT_DB.startswith("/")


def test_get_db_yields_singleton_and_close_db_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    close_db()
    db_path = tmp_path / "polymarket.duckdb"
    monkeypatch.setenv("DUCKDB_PATH", str(db_path))

    first_dependency = get_db()
    first_conn = next(first_dependency)
    first_conn.execute("SELECT 1")
    first_dependency.close()

    second_dependency = get_db()
    second_conn = next(second_dependency)
    assert second_conn is first_conn
    second_dependency.close()

    with pytest.raises(duckdb.ConnectionException):
        close_db()
        first_conn.execute("SELECT 1")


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
        paper_trade_columns = {
            row[0]
            for row in db.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = ?
                """,
                ["paper_trades"],
            ).fetchall()
        }

        assert paper_trades == ("paper_trades",)
        assert paper_config == ("paper_config",)
        assert bankroll == ("1000.0",)
        assert "tweets_so_far" in paper_trade_columns
    finally:
        db.close()
