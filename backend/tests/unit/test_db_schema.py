"""Unit tests for DuckDB schema initialization."""

from backend.db import init_db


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
