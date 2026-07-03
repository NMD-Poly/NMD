"""Regression tests for the real walk-forward fixture and engine pipeline."""

from __future__ import annotations

import json
import math

from backend.tests.backtest.backtest_count_signals import (
    DEFAULT_CHECKPOINTS,
    WALK_FORWARD_FIXTURE,
    run_backtest,
)


def _fixture_payload() -> dict:
    return json.loads(WALK_FORWARD_FIXTURE.read_text())


def _fixture_bracket_count(payload: dict) -> int:
    return sum(len(market.get("brackets", [])) for market in payload.get("markets", []))


def _fixture_price_rows(payload: dict) -> list[dict]:
    return [
        row
        for market in payload.get("markets", [])
        for bracket in market.get("brackets", [])
        for row in bracket.get("price_history", [])
    ]


def test_real_fixture_runs_engine_pipeline_on_collected_windows() -> None:
    payload = _fixture_payload()

    result = run_backtest(verbose=False)

    assert len(result.markets) == payload["stats"]["windows_collected"]
    assert len(result.markets) >= 50
    assert len(result.market_briers) == len(result.markets) * len(DEFAULT_CHECKPOINTS)
    assert len(result.points) == _fixture_bracket_count(payload) * len(DEFAULT_CHECKPOINTS)
    assert result.checkpoints == DEFAULT_CHECKPOINTS
    assert math.isfinite(result.held_out_normalized_brier)
    assert result.held_out_normalized_brier <= 0.20
    assert any(point.p_market is not None for point in result.points)

    for point in result.points:
        assert 0.0 <= point.p_model <= 1.0
        assert 0.0 <= point.p_final <= 1.0
        if point.p_market is not None:
            assert 0.0 < point.p_market < 1.0
        assert point.effective_elapsed > 0.0
        assert point.effective_remaining > 0.0


def test_real_fixture_does_not_treat_midpoint_history_as_executable_quotes() -> None:
    payload = _fixture_payload()
    price_rows = _fixture_price_rows(payload)
    explicit_bid_ask_rows = [
        row
        for row in price_rows
        if row.get("bid") is not None and row.get("ask") is not None
    ]

    result = run_backtest(verbose=False)

    assert len(price_rows) > 0
    assert explicit_bid_ask_rows == []
    assert result.trades == []
    assert {
        point.price_source
        for point in result.points
        if point.price_source is not None
    } == {"clob_hourly_single_price_proxy"}
