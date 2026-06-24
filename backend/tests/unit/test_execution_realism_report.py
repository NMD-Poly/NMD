from __future__ import annotations

import duckdb
import pytest

from backend.scripts.execution_realism_report import build_execution_realism_report


def _seed_tables(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(
        """
        CREATE TABLE paper_trades (
            id VARCHAR PRIMARY KEY,
            market_id VARCHAR NOT NULL,
            bracket VARCHAR NOT NULL,
            direction VARCHAR NOT NULL,
            entry_price DOUBLE NOT NULL,
            size DOUBLE NOT NULL,
            p_final DOUBLE,
            p_market DOUBLE,
            status VARCHAR NOT NULL,
            resolved_yes BOOLEAN,
            pnl DOUBLE,
            signal_recorded_at TIMESTAMPTZ,
            quote_snapshot_id VARCHAR,
            manual_opened_at VARCHAR,
            manual_submitted_at VARCHAR,
            manual_filled_at VARCHAR,
            filled_size DOUBLE,
            actual_fill_price DOUBLE,
            fill_status VARCHAR,
            fill_failure_reason VARCHAR
        )
        """
    )
    db.execute(
        """
        CREATE TABLE signal_history (
            market_id VARCHAR NOT NULL,
            bracket VARCHAR NOT NULL,
            recorded_at TIMESTAMPTZ NOT NULL,
            p_final DOUBLE,
            p_market DOUBLE,
            direction VARCHAR,
            edge DOUBLE,
            window_status VARCHAR
        )
        """
    )
    db.execute(
        """
        CREATE TABLE signal_quote_snapshots (
            id VARCHAR PRIMARY KEY,
            market_id VARCHAR NOT NULL,
            bracket VARCHAR NOT NULL,
            signal_recorded_at TIMESTAMPTZ NOT NULL,
            status VARCHAR NOT NULL,
            best_bid DOUBLE,
            best_ask DOUBLE,
            spread DOUBLE,
            slippage DOUBLE,
            quote_age_ms BIGINT,
            missing_reason VARCHAR
        )
        """
    )


def test_execution_realism_report_marks_missing_evidence_incomplete() -> None:
    db = duckdb.connect(":memory:")
    try:
        _seed_tables(db)
        db.execute(
            """
            INSERT INTO paper_trades (
                id, market_id, bracket, direction, entry_price, size, p_final,
                p_market, status, resolved_yes, pnl, fill_status
            )
            VALUES ('legacy-1', 'm1', '40-65', 'YES', 0.5, 10.0, 0.7,
                    0.5, 'resolved', TRUE, 10.0, 'pending')
            """
        )

        report = build_execution_realism_report(db)

        assert report["status"] == "INCOMPLETE_EXECUTION_EVIDENCE"
        assert report["total_trades"] == 1
        assert report["resolved_trades"] == 1
        assert report["complete_execution_count"] == 0
        assert report["missing"]["source_link"] == 1
        assert report["missing"]["quote_snapshot"] == 1
        assert report["missing"]["fill_metadata"] == 1
        assert report["execution_net_pnl"] is None
    finally:
        db.close()


def test_execution_realism_report_uses_actual_fill_price_for_pnl() -> None:
    db = duckdb.connect(":memory:")
    try:
        _seed_tables(db)
        signal_time = "2026-06-24T18:10:00+00:00"
        db.execute(
            """
            INSERT INTO signal_history (
                market_id, bracket, recorded_at, p_final, p_market,
                direction, edge, window_status
            )
            VALUES ('m1', '40-65', ?, 0.7, 0.5, 'YES', 0.2, 'live')
            """,
            [signal_time],
        )
        db.execute(
            """
            INSERT INTO signal_quote_snapshots (
                id, market_id, bracket, signal_recorded_at, status, best_bid,
                best_ask, spread, slippage, quote_age_ms, missing_reason
            )
            VALUES ('quote-1', 'm1', '40-65', ?, 'ok', 0.49,
                    0.51, 0.02, 0.01, 1500, NULL)
            """,
            [signal_time],
        )
        db.execute(
            """
            INSERT INTO paper_trades (
                id, market_id, bracket, direction, entry_price, size, p_final,
                p_market, status, resolved_yes, pnl, signal_recorded_at,
                quote_snapshot_id, manual_opened_at, manual_submitted_at,
                manual_filled_at, filled_size, actual_fill_price, fill_status
            )
            VALUES ('filled-1', 'm1', '40-65', 'YES', 0.5, 10.0, 0.7,
                    0.5, 'resolved', TRUE, 10.0, ?, 'quote-1',
                    '2026-06-24T18:10:05Z', '2026-06-24T18:10:10Z',
                    '2026-06-24T18:10:20Z', 10.0, 0.6, 'filled')
            """,
            [signal_time],
        )

        report = build_execution_realism_report(db)

        assert report["status"] == "COMPLETE_EXECUTION_EVIDENCE"
        assert report["execution_completeness"] == pytest.approx(1.0)
        assert report["idealized_pnl"] == pytest.approx(10.0)
        assert report["execution_net_pnl"] == pytest.approx(6.67)
        assert report["win_rate"] == pytest.approx(1.0)
        assert report["average_realized_edge"] == pytest.approx(0.1)
        assert report["average_slippage"] == pytest.approx(0.01)
        assert report["average_latency_seconds"] == pytest.approx(10.0)
        assert report["slices"]["direction"]["YES"]["execution_net_pnl"] == pytest.approx(6.67)
    finally:
        db.close()
