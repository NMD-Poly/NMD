"""Fundamental alpha test on walk-forward fixtures (read-only).

Usage:
    PYTHONPATH=. python3 backend/scripts/alpha_test.py
"""
from __future__ import annotations

import math
import logging
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.historical_rates import load_model
from backend.engine.activity_profile import effective_hours
from backend.tests.backtest.backtest_count_signals import (
    DEFAULT_CHECKPOINTS,
    _checkpoint_time,
    _correct_tweet_count,
    _load_markets,
    _price_snapshot,
    _raw_tweets_so_far,
)

TAU_DAYS = 45.0
EDGE_BIN_MIN = -0.20
EDGE_BIN_MAX = 0.20
EDGE_BIN_STEP = 0.05


@dataclass(frozen=True)
class Sample:
    edge: float
    p_model: float
    p_market: float
    outcome: float


@dataclass(frozen=True)
class BinRow:
    left: float
    right: float
    n: int
    mean_edge: float
    hit_rate: float
    mean_p_market: float
    realized_edge: float


def _collect_samples() -> list[Sample]:
    markets = _load_markets()
    samples: list[Sample] = []

    calibration_logger = logging.getLogger("backend.data.historical_rates")
    original_level = calibration_logger.level
    calibration_logger.setLevel(logging.WARNING)
    try:
        for market in markets:
            # Honest walk-forward: prior fixed at market start (no look-ahead).
            model = load_model(reference_date=market.period_start.date(), tau_days=TAU_DAYS)

            for checkpoint in DEFAULT_CHECKPOINTS:
                signal_at = _checkpoint_time(market, checkpoint)
                raw_count = _raw_tweets_so_far(market, signal_at)
                tweets_so_far = _correct_tweet_count(raw_count)
                eff_elapsed = effective_hours(market.period_start, signal_at)
                eff_remaining = effective_hours(signal_at, market.period_end)
                posterior = model.posterior(tweets_so_far, eff_elapsed)

                for bracket in market.brackets:
                    snapshot = _price_snapshot(bracket, signal_at, after=False)
                    if snapshot is None:
                        continue

                    p_model = posterior.bracket_probability(
                        tweets_so_far=tweets_so_far,
                        effective_remaining=eff_remaining,
                        bracket_min=bracket.bracket_min,
                        bracket_max=bracket.bracket_max,
                    )
                    p_market = snapshot.mid
                    outcome = 1.0 if bracket.resolved_yes else 0.0
                    samples.append(
                        Sample(
                            edge=p_model - p_market,
                            p_model=p_model,
                            p_market=p_market,
                            outcome=outcome,
                        )
                    )
    finally:
        calibration_logger.setLevel(original_level)

    return samples


def _brier(values: list[float]) -> float:
    return statistics.mean(values) if values else float("nan")


def _build_bins(samples: list[Sample]) -> tuple[list[BinRow], int]:
    bin_edges: list[float] = []
    current = EDGE_BIN_MIN
    while current <= EDGE_BIN_MAX + 1e-9:
        bin_edges.append(round(current, 10))
        current += EDGE_BIN_STEP

    bins: list[list[Sample]] = [[] for _ in range(len(bin_edges) - 1)]
    out_of_range = 0

    for sample in samples:
        if sample.edge < EDGE_BIN_MIN or sample.edge > EDGE_BIN_MAX:
            out_of_range += 1
            continue
        assigned = False
        for index, left in enumerate(bin_edges[:-1]):
            right = bin_edges[index + 1]
            is_last = index == len(bin_edges) - 2
            if (left <= sample.edge < right) or (is_last and left <= sample.edge <= right):
                bins[index].append(sample)
                assigned = True
                break
        if not assigned:
            out_of_range += 1

    rows: list[BinRow] = []
    for index, items in enumerate(bins):
        if not items:
            continue
        left = bin_edges[index]
        right = bin_edges[index + 1]
        mean_edge = statistics.mean(item.edge for item in items)
        hit_rate = statistics.mean(item.outcome for item in items)
        mean_p_market = statistics.mean(item.p_market for item in items)
        rows.append(
            BinRow(
                left=left,
                right=right,
                n=len(items),
                mean_edge=mean_edge,
                hit_rate=hit_rate,
                mean_p_market=mean_p_market,
                realized_edge=hit_rate - mean_p_market,
            )
        )

    return rows, out_of_range


def _linear_regression(rows: list[BinRow]) -> tuple[float, float]:
    if len(rows) < 2:
        return float("nan"), float("nan")

    x = [row.mean_edge for row in rows]
    y = [row.realized_edge for row in rows]
    x_mean = statistics.mean(x)
    y_mean = statistics.mean(y)

    ss_x = sum((value - x_mean) ** 2 for value in x)
    if ss_x <= 0:
        return float("nan"), float("nan")

    cov_xy = sum((xv - x_mean) * (yv - y_mean) for xv, yv in zip(x, y))
    beta = cov_xy / ss_x
    intercept = y_mean - beta * x_mean

    y_hat = [intercept + beta * xv for xv in x]
    ss_res = sum((yv - yh) ** 2 for yv, yh in zip(y, y_hat))
    ss_tot = sum((yv - y_mean) ** 2 for yv in y)
    r2 = float("nan") if ss_tot <= 0 else (1.0 - (ss_res / ss_tot))
    return beta, r2


def main() -> None:
    samples = _collect_samples()
    if not samples:
        raise RuntimeError("No comparable bracket samples with p_market snapshots.")

    brier_market = _brier([(sample.p_market - sample.outcome) ** 2 for sample in samples])
    brier_model = _brier([(sample.p_model - sample.outcome) ** 2 for sample in samples])

    bin_rows, out_of_range = _build_bins(samples)
    beta, r2 = _linear_regression(bin_rows)

    print("ALPHA TEST (walk_forward_markets.json, all brackets)")
    print(f"samples={len(samples)} tau_days={TAU_DAYS} checkpoints={tuple(int(cp * 100) for cp in DEFAULT_CHECKPOINTS)}%")
    print("")
    print("TEST 1 — Isolated Brier")
    print(f"  Brier_market = {brier_market:.6f}")
    print(f"  Brier_model  = {brier_model:.6f}")
    if brier_model < brier_market:
        print("  verdict: alpha (model beats market on Brier)")
    else:
        print("  verdict: no-alpha (model does not beat market on Brier)")

    print("")
    print("TEST 2 — Edge calibration regression")
    print(f"  bins with data: {len(bin_rows)} / {int((EDGE_BIN_MAX - EDGE_BIN_MIN) / EDGE_BIN_STEP)}")
    print(f"  samples outside edge range [{EDGE_BIN_MIN:+.2f}, {EDGE_BIN_MAX:+.2f}]: {out_of_range}")
    print("  bin | n | mean(E) | hit_rate | mean(p_market) | realized_edge")
    for row in bin_rows:
        print(
            f"  [{row.left:+.2f},{row.right:+.2f}) | {row.n:>3} | {row.mean_edge:+.4f} | "
            f"{row.hit_rate:.4f} | {row.mean_p_market:.4f} | {row.realized_edge:+.4f}"
        )
    print(f"  regression: RealizedEdge ~ E  => beta={beta:+.6f}, R^2={r2:.4f}, n_bins={len(bin_rows)}")
    if math.isfinite(beta) and beta > 0:
        print("  verdict: alpha (beta > 0)")
    else:
        print("  verdict: no-alpha (beta <= 0 or insufficient bins)")

    print("")
    if brier_model < brier_market and math.isfinite(beta) and beta > 0:
        print("FINAL VERDICT: ALPHA")
    else:
        print("FINAL VERDICT: NO-ALPHA")


if __name__ == "__main__":
    main()
