"""Unit tests for DuckDB schema initialization."""

import duckdb
import pytest

from backend.db import (
    _DEFAULT_DB,
    close_db,
    ensure_manual_execution_journal_table,
    ensure_signal_history_table,
    ensure_signal_quote_snapshots_table,
    get_db,
    init_db,
)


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


def test_evidence_tables_include_observed_and_collected_timestamp_columns() -> None:
    db = duckdb.connect(":memory:")
    try:
        ensure_signal_history_table(db)
        ensure_signal_quote_snapshots_table(db)

        signal_columns = {
            row[1]
            for row in db.execute("PRAGMA table_info('signal_history')").fetchall()
        }
        quote_columns = {
            row[1]
            for row in db.execute("PRAGMA table_info('signal_quote_snapshots')").fetchall()
        }

        assert {"observed_at", "collected_at", "collection_run_id"} <= signal_columns
        assert {"collected_at", "collection_run_id"} <= quote_columns

        ensure_manual_execution_journal_table(db)
        journal_columns = {
            row[1]
            for row in db.execute("PRAGMA table_info('manual_execution_journal')").fetchall()
        }
        assert "collection_run_id" in journal_columns
    finally:
        db.close()
