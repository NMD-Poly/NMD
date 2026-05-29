"""Unit tests for the paper-trade calibration report."""

from __future__ import annotations

import duckdb

from backend.scripts.calibration_report import (
    NO_DATA_MESSAGE,
    _actual_count_estimate,
    generate_report,
)


def test_actual_count_estimate_uses_midpoint_for_bounded_bracket() -> None:
    assert _actual_count_estimate("100-119") == 109.5
    assert _actual_count_estimate("100–119") == 109.5
    assert _actual_count_estimate("300+") == 300.0
    assert _actual_count_estimate("bad bracket") is None


def test_generate_report_prints_no_data_for_missing_database(tmp_path) -> None:
    assert generate_report(tmp_path / "missing.duckdb") == NO_DATA_MESSAGE


def test_generate_report_uses_resolved_trades_with_tweets_so_far(tmp_path) -> None:
    db_path = tmp_path / "paper.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE paper_trades (
                bracket VARCHAR NOT NULL,
                actual_bracket VARCHAR,
                tweets_so_far INTEGER,
                status VARCHAR NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades
              (bracket, actual_bracket, tweets_so_far, status, created_at)
            VALUES
              ('40-65', '100-119', 114, 'resolved', '2026-01-01 00:00:00'),
              ('140-159', '140-159', 149, 'resolved', '2026-01-02 00:00:00'),
              ('200-219', '200-219', NULL, 'resolved', '2026-01-03 00:00:00'),
              ('220-239', '220-239', 230, 'open', '2026-01-04 00:00:00')
            """
        )
    finally:
        conn.close()

    report = generate_report(db_path)

    assert "| bracket_bought | actual_bracket | tweets_so_far | ratio |" in report
    assert "| 40-65 | 100-119 | 114 | 1.04 |" in report
    assert "| 140-159 | 140-159 | 149 | 1.00 |" in report
    assert "Median XTracker/Polymarket ratio: 1.02 (2 samples)" in report
