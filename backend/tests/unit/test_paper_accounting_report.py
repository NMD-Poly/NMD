from __future__ import annotations

import duckdb
import pytest

from backend.scripts.paper_accounting_report import build_paper_accounting_report


def _seed_tables(db: duckdb.DuckDBPyConnection, *, bankroll: float) -> None:
    db.execute(
        """
        CREATE TABLE paper_config (
            key VARCHAR PRIMARY KEY,
            value VARCHAR NOT NULL
        )
        """
    )
    db.execute(
        "INSERT INTO paper_config (key, value) VALUES ('paper_bankroll', ?)",
        [str(bankroll)],
    )
    db.execute(
        """
        CREATE TABLE paper_trades (
            id VARCHAR PRIMARY KEY,
            status VARCHAR NOT NULL,
            size DOUBLE NOT NULL,
            pnl DOUBLE
        )
        """
    )


def test_paper_accounting_report_marks_reconciled_rows() -> None:
    db = duckdb.connect(":memory:")
    try:
        _seed_tables(db, bankroll=1040.0)
        db.execute(
            """
            INSERT INTO paper_trades (id, status, size, pnl)
            VALUES
              ('open-1', 'open', 10.0, NULL),
              ('resolved-1', 'resolved', 25.0, 50.0)
            """
        )

        report = build_paper_accounting_report(db)

        assert report["status"] == "reconciled"
        assert report["paper_bankroll"] == pytest.approx(1040.0)
        assert report["expected_bankroll"] == pytest.approx(1040.0)
        assert report["bankroll_delta"] == pytest.approx(0.0)
        assert report["open_stakes"] == pytest.approx(10.0)
    finally:
        db.close()


def test_paper_accounting_report_attributes_unreconciled_delta_to_legacy_gap() -> None:
    db = duckdb.connect(":memory:")
    try:
        _seed_tables(db, bankroll=1012.3)
        db.execute(
            """
            INSERT INTO paper_trades (id, status, size, pnl)
            VALUES
              ('open-1', 'open', 10.0, NULL),
              ('resolved-1', 'resolved', 25.0, 50.0)
            """
        )

        report = build_paper_accounting_report(db)

        assert report["status"] == "unreconciled_legacy_delta"
        assert report["expected_bankroll"] == pytest.approx(1040.0)
        assert report["bankroll_delta"] == pytest.approx(-27.7)
        assert report["current_rows_explain_delta"] is False
        assert "no immutable paper ledger" in report["attribution"]
    finally:
        db.close()
