"""Unit tests for the live calibration report."""

from __future__ import annotations

import duckdb

from backend.scripts.calibration_report import (
    NO_DATA_MESSAGE,
    _actual_count_estimate,
    _expected_calibration_error,
    _period_bucket,
    generate_report,
)


def test_actual_count_estimate_uses_midpoint_for_bounded_bracket() -> None:
    assert _actual_count_estimate("100-119") == 109.5
    assert _actual_count_estimate("100–119") == 109.5
    assert _actual_count_estimate("300+") == 300.0
    assert _actual_count_estimate("bad bracket") is None


def test_period_bucket_parses_standard_periods() -> None:
    assert (
        _period_bucket(
            question="",
            period_label="May 1 – May 3, 2026",
            created_at=None,
            market_close_date=None,
        )
        == "2d"
    )
    assert (
        _period_bucket(
            question="Will Elon Musk post 40-65 tweets from May 1 to May 8, 2026?",
            period_label="",
            created_at=None,
            market_close_date=None,
        )
        == "7d"
    )
    assert (
        _period_bucket(
            question="Will Elon Musk post 100+ tweets in May 2026?",
            period_label="",
            created_at=None,
            market_close_date=None,
        )
        == "monthly"
    )


def test_generate_report_prints_insufficient_data_for_missing_database(tmp_path) -> None:
    assert generate_report(tmp_path / "missing.duckdb") == NO_DATA_MESSAGE


def test_generate_report_uses_paper_trades_and_decisions(tmp_path) -> None:
    db_path = tmp_path / "paper.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE paper_trades (
                id VARCHAR PRIMARY KEY,
                market_id VARCHAR NOT NULL,
                bracket VARCHAR NOT NULL,
                direction VARCHAR NOT NULL,
                entry_price FLOAT NOT NULL,
                size FLOAT NOT NULL,
                p_model FLOAT NOT NULL,
                p_market FLOAT NOT NULL,
                kelly FLOAT,
                bankroll_before FLOAT NOT NULL,
                created_at TIMESTAMP NOT NULL,
                status VARCHAR NOT NULL,
                resolved_yes BOOLEAN,
                pnl FLOAT,
                question VARCHAR DEFAULT '',
                period_label VARCHAR DEFAULT '',
                market_close_date VARCHAR DEFAULT NULL,
                actual_bracket VARCHAR DEFAULT NULL,
                tweets_so_far INTEGER DEFAULT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE decisions (
                id TEXT PRIMARY KEY,
                market_id TEXT NOT NULL,
                question TEXT,
                direction VARCHAR(10),
                p_model FLOAT,
                p_market FLOAT,
                ev_roi FLOAT,
                recommended_size FLOAT,
                actual_size FLOAT,
                decision VARCHAR(10),
                decided_at TIMESTAMP,
                resolved_yes BOOLEAN,
                pnl FLOAT,
                notes TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades
              (id, market_id, bracket, direction, entry_price, size, p_model,
               p_market, kelly, bankroll_before, created_at, status,
               resolved_yes, pnl, question, period_label, market_close_date)
            VALUES
              ('p1', 'm1', '40-65', 'YES', 0.5, 100.0, 0.70,
               0.50, 0.10, 1000.0, '2026-05-02 00:00:00', 'resolved',
               TRUE, 100.0, '', 'May 1 – May 3, 2026', '2026-05-03T00:00:00Z'),
              ('p2', 'm2', '100+', 'NO', 0.75, 75.0, 0.25,
               0.25, 0.04, 900.0, '2026-05-02 00:00:00', 'resolved',
               FALSE, 25.0, '', 'May 1 – May 8, 2026', '2026-05-08T00:00:00Z'),
              ('open', 'm3', '200+', 'YES', 0.4, 50.0, 0.60,
               0.40, 0.04, 800.0, '2026-05-02 00:00:00', 'open',
               NULL, NULL, '', 'May 1 – May 8, 2026', '2026-05-08T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO decisions
              (id, market_id, question, direction, p_model, p_market,
               ev_roi, recommended_size, actual_size, decision, decided_at,
               resolved_yes, pnl, notes)
            VALUES
              ('d1', 'm4',
               'Will Elon Musk post 40-65 tweets from May 1 to May 9, 2026?',
               'BUY', 0.65, 0.45, 0.20, 50.0, 50.0, 'BUY',
               '2026-05-01 00:00:00', TRUE, 20.0, NULL),
              ('d2', 'm5',
               'Will Elon Musk post 100+ tweets in May 2026?',
               'SKIP', 0.30, 0.60, -0.50, 0.0, 0.0, 'SKIP',
               '2026-05-10 00:00:00', FALSE, 0.0, NULL)
            """
        )
    finally:
        conn.close()

    report = generate_report(db_path)

    assert "Live calibration report" in report
    assert "Samples: 4 (paper_trades=2, decisions=2)" in report
    assert "- Brier score: 0.0913" in report
    assert "- Hit rate: 100.0% (3/3)" in report
    assert "- Net PnL: +$142.19" in report
    assert "- Expected Calibration Error: 0.3000" in report
    assert "| 2d | 1 |" in report
    assert "| 7d | 1 |" in report
    assert "| 8d | 1 |" in report
    assert "| monthly | 1 |" in report
    assert "| <48h | 1 |" in report
    assert "| 48-168h | 1 |" in report
    assert "| >=168h | 1 |" in report
    assert "| unknown | 1 |" in report


def test_expected_calibration_error_returns_none_for_empty_sample() -> None:
    assert _expected_calibration_error([]) is None


def test_generate_report_returns_insufficient_data_for_schema_without_samples(
    tmp_path,
) -> None:
    db_path = tmp_path / "empty.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE paper_trades (id VARCHAR)")
    finally:
        conn.close()

    assert generate_report(db_path) == NO_DATA_MESSAGE
