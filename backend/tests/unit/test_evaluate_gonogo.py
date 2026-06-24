from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from backend.engine.fees import taker_fee
from backend.scripts.evaluate_gonogo import (
    GoNoGoSample,
    SLIPPAGE_PENALTY_RATE,
    evaluate_samples,
    format_report,
    load_samples,
    load_samples_from_connection,
)
from backend.scripts.readonly_db_source import ReadOnlyDBSource


def _sample(
    index: int,
    *,
    p_final: float,
    p_market: float,
    resolved_yes: bool,
    direction: str = "YES",
    pnl: float = 20.0,
    actual_fill_price: float = 0.5,
    complete_execution: bool = True,
    explicit_no_fill: bool = False,
) -> GoNoGoSample:
    if complete_execution:
        execution_fields = {
            "actual_fill_price": actual_fill_price,
            "filled_size": 10.0,
            "fill_status": "filled",
            "manual_submitted_at": "2026-06-24T18:10:10Z",
            "manual_filled_at": "2026-06-24T18:10:20Z",
            "signal_recorded_at": "2026-06-24T18:10:00Z",
            "quote_snapshot_id": f"quote-{index}",
            "source_linked": True,
            "quote_best_bid": actual_fill_price - 0.01,
            "quote_best_ask": actual_fill_price + 0.01,
        }
    elif explicit_no_fill:
        execution_fields = {
            "fill_status": "no_fill",
            "fill_failure_reason": "manual quote was no longer actionable",
            "manual_submitted_at": "2026-06-24T18:10:10Z",
            "signal_recorded_at": "2026-06-24T18:10:00Z",
            "quote_snapshot_id": f"quote-{index}",
            "source_linked": True,
            "quote_best_bid": actual_fill_price - 0.01,
            "quote_best_ask": actual_fill_price + 0.01,
        }
    else:
        execution_fields = {}
    return GoNoGoSample(
        market_id=f"m{index // 2}",
        direction=direction,
        entry_price=0.5,
        size=10.0,
        p_final=p_final,
        p_market=p_market,
        resolved_yes=resolved_yes,
        raw_pnl=pnl,
        **execution_fields,
    )


def test_evaluate_gonogo_reports_insufficient_data() -> None:
    result = evaluate_samples([_sample(1, p_final=0.7, p_market=0.5, resolved_yes=True)])

    assert result.status == "INSUFFICIENT_DATA"
    assert "Need at least 50" in result.reason
    assert "INSUFFICIENT_DATA" in format_report(result)


def test_format_report_includes_explicit_data_source() -> None:
    result = evaluate_samples([_sample(1, p_final=0.7, p_market=0.5, resolved_yes=True)])
    source = ReadOnlyDBSource(
        kind="snapshot",
        path=Path(".scratch/gonogo-snapshot.duckdb"),
        report_line="Data source: snapshot/backup DB (.scratch/gonogo-snapshot.duckdb)",
    )

    report = format_report(result, source=source)

    assert report.startswith("GO/NO-GO PAPER EVALUATION")
    assert "Data source: snapshot/backup DB" in report


def test_evaluate_gonogo_passes_when_all_gates_clear() -> None:
    samples = [_sample(i, p_final=0.9, p_market=0.4, resolved_yes=True) for i in range(60)]

    result = evaluate_samples(samples, bootstrap_iterations=50, bootstrap_seed=1)

    assert result.status == "GO"
    assert result.brier_final is not None and result.brier_market is not None
    assert result.brier_final < result.brier_market
    assert result.pnl_ci_low is not None and result.pnl_ci_low > 0


def test_evaluate_gonogo_blocks_go_without_execution_evidence() -> None:
    samples = [
        _sample(i, p_final=0.9, p_market=0.4, resolved_yes=True, complete_execution=False)
        for i in range(60)
    ]

    result = evaluate_samples(samples, bootstrap_iterations=50, bootstrap_seed=1)

    assert result.status == "NO_GO"
    assert result.execution_completeness == 0.0
    assert result.missing_execution_evidence == {
        "source_link": 60,
        "bid_ask_quote": 60,
        "fill_metadata": 60,
        "latency": 60,
    }
    assert "execution evidence completeness" in result.reason.lower()


def test_evaluate_gonogo_uses_actual_fill_price_for_execution_pnl() -> None:
    samples = [
        _sample(i, p_final=0.9, p_market=0.4, resolved_yes=True, actual_fill_price=0.8)
        for i in range(60)
    ]

    result = evaluate_samples(samples, bootstrap_iterations=50, bootstrap_seed=1)

    expected_per_trade = 10.0 * (1.0 / 0.8 - 1.0)
    expected_per_trade -= 10.0 * taker_fee(0.8)
    expected_per_trade -= 10.0 * SLIPPAGE_PENALTY_RATE
    assert result.status == "GO"
    assert result.net_execution_pnl == pytest.approx(round(expected_per_trade * 60, 2))
    assert result.net_simulated_pnl != result.net_execution_pnl


def test_evaluate_gonogo_allows_small_explicit_no_fill_tail() -> None:
    samples = [
        _sample(
            i,
            p_final=0.9,
            p_market=0.4,
            resolved_yes=True,
            complete_execution=i < 57,
            explicit_no_fill=i >= 57,
        )
        for i in range(60)
    ]

    result = evaluate_samples(samples, bootstrap_iterations=50, bootstrap_seed=1)

    assert result.status == "GO"
    assert result.execution_complete_count == 57
    assert result.execution_completeness == pytest.approx(0.95)
    assert result.missing_execution_evidence == {
        "source_link": 0,
        "bid_ask_quote": 0,
        "fill_metadata": 0,
        "latency": 0,
    }
    assert result.net_execution_pnl is not None


def test_evaluate_gonogo_fails_when_model_loses_to_market() -> None:
    samples = [_sample(i, p_final=0.9, p_market=0.1, resolved_yes=False, pnl=-10.0) for i in range(60)]

    result = evaluate_samples(samples, bootstrap_iterations=50, bootstrap_seed=1)

    assert result.status == "NO_GO"
    assert result.brier_delta is not None and result.brier_delta > 0


def test_load_samples_uses_p_final_when_available(tmp_path) -> None:
    db_path = tmp_path / "paper.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE paper_trades (
                market_id VARCHAR,
                direction VARCHAR,
                entry_price FLOAT,
                size FLOAT,
                p_model FLOAT,
                p_final FLOAT,
                p_market FLOAT,
                status VARCHAR,
                resolved_yes BOOLEAN,
                pnl FLOAT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades VALUES
              ('m1', 'YES', 0.5, 10.0, 0.20, 0.80, 0.50, 'resolved', TRUE, 10.0)
            """
        )
    finally:
        conn.close()

    samples = load_samples(db_path)

    assert len(samples) == 1
    assert samples[0].p_final == pytest.approx(0.80)


def test_load_samples_from_connection_uses_existing_duckdb_connection() -> None:
    conn = duckdb.connect(":memory:")
    try:
        conn.execute(
            """
            CREATE TABLE paper_trades (
                market_id VARCHAR,
                direction VARCHAR,
                entry_price FLOAT,
                size FLOAT,
                p_model FLOAT,
                p_final FLOAT,
                p_market FLOAT,
                status VARCHAR,
                resolved_yes BOOLEAN,
                pnl FLOAT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades VALUES
              ('m1', 'NO', 0.45, 10.0, 0.20, 0.30, 0.55, 'resolved', FALSE, 12.0),
              ('m2', 'YES', 0.50, 10.0, 0.80, 0.85, 0.50, 'open', NULL, NULL)
            """
        )

        samples = load_samples_from_connection(conn)
    finally:
        conn.close()

    assert len(samples) == 1
    assert samples[0].market_id == "m1"
    assert samples[0].direction == "NO"


def test_load_samples_from_connection_links_execution_evidence() -> None:
    conn = duckdb.connect(":memory:")
    try:
        conn.execute(
            """
            CREATE TABLE paper_trades (
                market_id VARCHAR,
                bracket VARCHAR,
                direction VARCHAR,
                entry_price FLOAT,
                size FLOAT,
                p_model FLOAT,
                p_final FLOAT,
                p_market FLOAT,
                status VARCHAR,
                resolved_yes BOOLEAN,
                pnl FLOAT,
                signal_recorded_at TIMESTAMPTZ,
                quote_snapshot_id VARCHAR,
                manual_submitted_at VARCHAR,
                manual_filled_at VARCHAR,
                filled_size FLOAT,
                actual_fill_price FLOAT,
                fill_status VARCHAR,
                fill_failure_reason VARCHAR
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE signal_history (
                market_id VARCHAR,
                bracket VARCHAR,
                recorded_at TIMESTAMPTZ
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE signal_quote_snapshots (
                id VARCHAR,
                best_bid FLOAT,
                best_ask FLOAT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO signal_history VALUES
              ('m1', '40-65', '2026-06-24T18:10:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO signal_quote_snapshots VALUES
              ('quote-1', 0.59, 0.61)
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades VALUES
              ('m1', '40-65', 'YES', 0.5, 10.0, 0.20, 0.80, 0.50,
               'resolved', TRUE, 10.0, '2026-06-24T18:10:00+00:00',
               'quote-1', '2026-06-24T18:10:10Z', '2026-06-24T18:10:20Z',
               10.0, 0.60, 'filled', NULL)
            """
        )

        samples = load_samples_from_connection(conn)
    finally:
        conn.close()

    assert len(samples) == 1
    sample = samples[0]
    assert sample.source_linked is True
    assert sample.quote_best_bid == pytest.approx(0.59)
    assert sample.quote_best_ask == pytest.approx(0.61)
    assert sample.actual_fill_price == pytest.approx(0.60)
    assert sample.execution_complete is True
