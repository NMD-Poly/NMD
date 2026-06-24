from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from backend.scripts.evaluate_gonogo import (
    GoNoGoSample,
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
) -> GoNoGoSample:
    return GoNoGoSample(
        market_id=f"m{index // 2}",
        direction=direction,
        entry_price=0.5,
        size=10.0,
        p_final=p_final,
        p_market=p_market,
        resolved_yes=resolved_yes,
        raw_pnl=pnl,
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
