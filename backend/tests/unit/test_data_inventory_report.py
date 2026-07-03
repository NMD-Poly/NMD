"""Unit tests for the data inventory and accuracy roadmap report."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import duckdb

from backend.scripts.data_inventory_report import PAPER_EVIDENCE_TARGET, build_report


def _write_fixture_files(root: Path) -> None:
    store = root / "backend" / "tests" / "backtest" / "data" / "store"
    store.mkdir(parents=True)
    (root / "data").mkdir()

    (store / "walk_forward_markets.json").write_text(
        json.dumps(
            {
                "markets": [
                    {
                        "id": "window-1",
                        "period_start": "2026-05-01T00:00:00+00:00",
                        "period_end": "2026-05-08T00:00:00+00:00",
                        "tweet_source": "xtracker",
                        "tweets": [
                            {"ts": "2026-05-01T01:00:00+00:00"},
                            {"ts": "2026-05-01T02:00:00+00:00"},
                        ],
                        "brackets": [
                            {
                                "bracket": [0, 99],
                                "resolved_yes": True,
                                "price_history": [
                                    {"t": 1, "p": 0.45},
                                    {"t": 2, "p": 0.65},
                                ],
                            }
                        ],
                    }
                ]
            }
        )
    )
    (store / "clob_price_snapshots.json").write_text(
        json.dumps(
            {
                "stats": {
                    "markets": 1,
                    "snapshots_total": 3,
                    "snapshots_with_explicit_bid_ask": 0,
                    "snapshots_with_single_price_proxy": 3,
                }
            }
        )
    )

    csv_path = root / "data" / "musk_tweets.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "createdAt", "fullText", "isReply"])
        writer.writeheader()
        writer.writerow(
            {
                "id": "1",
                "createdAt": "2025-04-13 21:28:44+00:00",
                "fullText": "post",
                "isReply": "False",
            }
        )


def _write_evidence_db(path: Path, *, resolved_count: int = 2) -> None:
    conn = duckdb.connect(str(path))
    try:
        conn.execute(
            """
            CREATE TABLE signal_history (
                market_id TEXT,
                bracket TEXT,
                recorded_at TIMESTAMP,
                observed_at TIMESTAMP,
                collected_at TIMESTAMP,
                collection_run_id VARCHAR,
                p_model FLOAT,
                p_market FLOAT,
                tweets_so_far INTEGER,
                is_actionable BOOLEAN,
                best_bid FLOAT,
                best_ask FLOAT,
                spread FLOAT,
                slippage FLOAT,
                count_quality TEXT,
                window_status TEXT,
                quote_recorded_at TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            INSERT INTO signal_history
              (market_id, bracket, recorded_at, observed_at, collected_at,
               collection_run_id,
               p_model, p_market, tweets_so_far,
               is_actionable, best_bid, best_ask, spread, slippage, count_quality,
               window_status, quote_recorded_at)
            VALUES
              ('m1', '0-99', '2026-06-01 00:00:00',
               '2026-06-01 00:00:00', '2026-06-01 00:00:02',
               'collection-run-1',
               0.55, 0.50, 12,
               TRUE, 0.49, 0.51, 0.02, 0.01, 'ok', 'live', '2026-06-01 00:00:00'),
              ('m1', '100+', '2026-06-01 00:05:00', NULL, NULL, NULL, 0.45, 0.50, 12,
               FALSE, NULL, NULL, NULL, NULL, 'ok', 'live', NULL)
            """
        )
        conn.execute(
            """
            CREATE TABLE paper_trades (
                id VARCHAR,
                direction VARCHAR,
                status VARCHAR,
                resolved_yes BOOLEAN,
                pnl FLOAT,
                p_model FLOAT,
                p_final FLOAT,
                p_market FLOAT,
                created_at TIMESTAMP,
                actual_bracket VARCHAR,
                resolved_count INTEGER,
                resolved_count_source VARCHAR,
                resolved_count_recorded_at TIMESTAMPTZ
            )
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades
              (id, direction, status, resolved_yes, pnl, p_model, p_final,
               p_market, created_at, actual_bracket, resolved_count,
               resolved_count_source, resolved_count_recorded_at)
            VALUES
              ('p1', 'YES', 'resolved', TRUE, 10.0, 0.70, 0.65, 0.50,
               '2026-06-01 00:00:00', '0-99', 54, 'xtracker_period_count',
               '2026-06-01 00:10:00+00'),
              ('p2', 'NO', 'resolved', FALSE, 5.0, 0.30, 0.35, 0.50,
               '2026-06-02 00:00:00', '100+', NULL, NULL, NULL),
              ('p3', 'YES', 'open', NULL, NULL, 0.60, 0.55, 0.45,
               '2026-06-03 00:00:00', NULL, NULL, NULL, NULL)
            """
        )
        for idx in range(3, resolved_count + 1):
            conn.execute(
                """
                INSERT INTO paper_trades
                  (id, direction, status, resolved_yes, pnl, p_model, p_final,
                   p_market, created_at, actual_bracket, resolved_count,
                   resolved_count_source, resolved_count_recorded_at)
                VALUES
                  (?, 'YES', 'resolved', TRUE, 1.0, 0.70, 0.65, 0.50,
                   '2026-06-02 00:00:00', '0-99', NULL, NULL, NULL)
                """,
                [f"p-extra-{idx}"],
            )
        conn.execute(
            """
            CREATE TABLE signal_quote_snapshots (
                id VARCHAR,
                market_id VARCHAR,
                bracket VARCHAR,
                token_id VARCHAR,
                side VARCHAR,
                signal_recorded_at TIMESTAMPTZ,
                book_timestamp TIMESTAMPTZ,
                collected_at TIMESTAMPTZ,
                collection_run_id VARCHAR,
                quote_age_ms BIGINT,
                best_bid FLOAT,
                best_ask FLOAT,
                spread FLOAT,
                slippage FLOAT,
                bid_levels_json TEXT,
                ask_levels_json TEXT,
                status VARCHAR,
                missing_reason VARCHAR
            )
            """
        )
        conn.execute(
            """
            INSERT INTO signal_quote_snapshots
              (id, market_id, bracket, token_id, side, signal_recorded_at,
               book_timestamp, collected_at, collection_run_id, quote_age_ms,
               best_bid, best_ask, spread,
               slippage, bid_levels_json, ask_levels_json, status, missing_reason)
            VALUES
              ('snap-1', 'm1', '0-99', 'token-yes', 'YES',
               '2026-06-01 00:00:00+00', '2026-06-01 00:00:00+00',
               '2026-06-01 00:00:05+00', 'collection-run-1',
               125, 0.49, 0.51, 0.02, 0.01,
               '[{"price":0.49,"size":100.0}]',
               '[{"price":0.51,"size":80.0}]',
               'ok', NULL),
              ('snap-2', 'm1', '100+', 'token-no', 'NO',
               '2026-06-01 00:05:00+00', NULL,
               NULL, NULL, NULL, NULL, NULL, NULL, NULL,
               '[]', '[]', 'missing', 'book_unavailable')
            """
        )
        conn.execute(
            """
            CREATE TABLE manual_execution_journal (
                id VARCHAR,
                collection_run_id VARCHAR,
                market_id VARCHAR
            )
            """
        )
        conn.execute(
            """
            INSERT INTO manual_execution_journal
              (id, collection_run_id, market_id)
            VALUES
              ('journal-1', 'collection-run-1', 'm1')
            """
        )
        conn.execute(
            """
            CREATE TABLE decisions (
                id VARCHAR,
                decision VARCHAR,
                resolved_yes BOOLEAN,
                pnl FLOAT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE scheduler_runs (
                id VARCHAR,
                recorded_at TIMESTAMP
            )
            """
        )
    finally:
        conn.close()


def test_build_report_flags_bid_ask_and_paper_evidence_gaps(tmp_path: Path) -> None:
    _write_fixture_files(tmp_path)
    db_path = tmp_path / "data" / "polymarket.duckdb"
    _write_evidence_db(db_path)

    report = build_report(project_root=tmp_path, db_path=db_path)

    assert "Walk-forward fixture: **1** markets, **1** brackets, **2** price rows" in report
    assert "Explicit historical bid/ask rows: **0/2**" in report
    assert "Checkpoint bid/ask snapshots: **0/3** explicit" in report
    assert "Historical execution/PnL replay remains blocked" in report
    assert "Resolved paper trades: **2** / target **50**" in report
    assert "Resolved exact close counts: **1/2** timestamped" in report
    assert "Quote snapshots: **2** total, **1** ok, **1** missing" in report
    assert "Quote missing reasons: `book_unavailable=1`" in report
    assert "Quote snapshots with explicit bid/ask: **1/2**" in report
    assert "Signal rows with observed/collected timestamps: **1/2**" in report
    assert "Quote source-to-collector lag: max **5.0s**" in report
    assert "Collection run coverage: signal **1/2**, quote **1/2**, journal **1/1**" in report
    assert "Collection run groups: **1** linked ids" in report
    assert "Forward evidence status: **INSUFFICIENT_FORWARD_EVIDENCE**" in report
    assert "resolved paper trades are below the target sample size" in report
    assert "current local evidence is below that threshold" in report
    assert "Scheduler runs: **0**" in report


def test_build_report_uses_met_sample_size_wording_at_forward_target(tmp_path: Path) -> None:
    _write_fixture_files(tmp_path)
    db_path = tmp_path / "data" / "polymarket.duckdb"
    _write_evidence_db(db_path, resolved_count=PAPER_EVIDENCE_TARGET)

    report = build_report(project_root=tmp_path, db_path=db_path)

    assert (
        f"Resolved paper trades: **{PAPER_EVIDENCE_TARGET}** / target "
        f"**{PAPER_EVIDENCE_TARGET}**"
    ) in report
    assert "Forward evidence status: **READY_FOR_GONOGO_REVIEW**" in report
    assert "resolved paper trades meet the target sample size" in report
    assert "Go/No-Go review still must pass execution, fill, profitability, and safety gates" in report
    assert "current local evidence is below that threshold" not in report


def test_build_report_external_dataset_verdict_is_secondary_and_gated(
    tmp_path: Path,
) -> None:
    _write_fixture_files(tmp_path)
    db_path = tmp_path / "data" / "polymarket.duckdb"
    _write_evidence_db(db_path)

    report = build_report(project_root=tmp_path, db_path=db_path)

    assert "External internet datasets: **secondary, not primary**" in report
    assert "count semantics" in report
    assert "freshness" in report
    assert "license" in report
    assert "official Polymarket/XTracker endpoints" in report
