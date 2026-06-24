"""Offline candidate math report for prior and pooling redesign.

This script is deliberately read-only. It does not change the live
Gamma-Poisson prior, count-signals route, or policy defaults.

Usage:
    PYTHONPATH=. python3 backend/scripts/offline_candidate_math.py
"""
from __future__ import annotations

import logging
import math
import statistics
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.historical_rates import (
    HistoricalWindow,
    included_historical_windows,
    load_model,
)
from backend.engine.rate_model import DEFAULT_RECENCY_TAU_DAYS, _negbin_cdf
from backend.scripts.policy_grid_search import _chronological_splits
from backend.tests.backtest.backtest_count_signals import PredictionPoint, run_backtest

EPS = 1e-9
BLP_GRID: tuple[float, ...] = (0.75, 1.0, 1.25, 1.5, 2.0)


@dataclass(frozen=True)
class PriorCandidate:
    name: str
    alpha: float
    beta: float
    log_likelihood: float

    @property
    def mean_rate(self) -> float:
        return self.alpha / self.beta

    @property
    def variance_rate(self) -> float:
        return self.alpha / (self.beta**2)


@dataclass(frozen=True)
class PoolingMetrics:
    name: str
    params: str
    split: str
    n: int
    brier_market: float
    brier_final: float
    brier_delta: float


def _recency_weight(window: HistoricalWindow, reference_date: date, tau_days: float) -> float:
    delta_days = max(0, (reference_date - window.end).days)
    return math.exp(-math.log(2.0) * delta_days / tau_days)


def _interval_probability(
    *,
    alpha: float,
    beta: float,
    hours: float,
    count_min: int,
    count_max: int | None,
) -> float:
    p = beta / (beta + hours)
    if count_max is None:
        return max(EPS, 1.0 - _negbin_cdf(count_min - 1, alpha, p))
    p_hi = _negbin_cdf(count_max, alpha, p)
    p_lo = _negbin_cdf(count_min - 1, alpha, p) if count_min > 0 else 0.0
    return max(EPS, p_hi - p_lo)


def _weighted_interval_log_likelihood(
    *,
    alpha: float,
    beta: float,
    windows: list[HistoricalWindow],
    reference_date: date,
    tau_days: float,
) -> float:
    total = 0.0
    for window in windows:
        if window.end > reference_date or window.hours <= 0:
            continue
        probability = _interval_probability(
            alpha=alpha,
            beta=beta,
            hours=window.hours,
            count_min=window.count_min,
            count_max=window.count_max if window.count_max is not None else window.count_min,
        )
        total += _recency_weight(window, reference_date, tau_days) * math.log(probability)
    return total


def fit_interval_candidate(
    *,
    reference_date: date | None = None,
    tau_days: float = DEFAULT_RECENCY_TAU_DAYS,
) -> tuple[PriorCandidate, PriorCandidate]:
    """Return legacy recency MoM and best interval-censored grid candidate."""
    reference_date = reference_date or date.today()
    windows = included_historical_windows()
    legacy_model = load_model(reference_date=reference_date, tau_days=tau_days)
    legacy = PriorCandidate(
        name="legacy_recency_midpoint_mom",
        alpha=legacy_model.alpha,
        beta=legacy_model.beta,
        log_likelihood=_weighted_interval_log_likelihood(
            alpha=legacy_model.alpha,
            beta=legacy_model.beta,
            windows=windows,
            reference_date=reference_date,
            tau_days=tau_days,
        ),
    )

    mean = legacy.mean_rate
    alpha_grid = (
        1.0,
        1.5,
        2.0,
        3.0,
        4.5,
        6.0,
        8.0,
        12.0,
        18.0,
        27.0,
    )
    mean_grid = tuple(mean * factor for factor in (0.65, 0.75, 0.85, 0.95, 1.0, 1.05, 1.15, 1.25))

    best: PriorCandidate | None = None
    for alpha in alpha_grid:
        for mean_rate in mean_grid:
            beta = alpha / mean_rate
            score = _weighted_interval_log_likelihood(
                alpha=alpha,
                beta=beta,
                windows=windows,
                reference_date=reference_date,
                tau_days=tau_days,
            )
            candidate = PriorCandidate(
                name="interval_censored_grid_mle_candidate",
                alpha=round(alpha, 4),
                beta=round(beta, 4),
                log_likelihood=score,
            )
            if best is None or candidate.log_likelihood > best.log_likelihood:
                best = candidate

    if best is None:
        raise RuntimeError("No interval candidate could be fitted.")
    return legacy, best


def _clip_probability(value: float) -> float:
    return min(0.999, max(0.001, value))


def _logit(value: float) -> float:
    value = _clip_probability(value)
    return math.log(value / (1.0 - value))


def _inv_logit(value: float) -> float:
    return 1.0 / (1.0 + math.exp(-value))


def _pool_weight(point: PredictionPoint) -> float:
    total = point.effective_elapsed + point.effective_remaining
    if total <= 0:
        return 1.0
    return min(1.0, max(0.0, point.effective_elapsed / total))


def linear_pool(point: PredictionPoint) -> float:
    if point.p_market is None:
        return point.p_model
    weight = _pool_weight(point)
    return _clip_probability(weight * point.p_model + (1.0 - weight) * point.p_market)


def logit_pool(point: PredictionPoint) -> float:
    if point.p_market is None:
        return point.p_model
    weight = _pool_weight(point)
    return _clip_probability(
        _inv_logit(weight * _logit(point.p_model) + (1.0 - weight) * _logit(point.p_market))
    )


def posterior_precision_pool(point: PredictionPoint) -> float:
    if point.p_market is None:
        return point.p_model
    time_weight = _pool_weight(point)
    pseudo_observation_weight = point.effective_elapsed / (point.effective_elapsed + 4.5933)
    weight = min(time_weight, pseudo_observation_weight)
    return _clip_probability(weight * point.p_model + (1.0 - weight) * point.p_market)


def beta_cdf_numeric(x: float, alpha: float, beta: float, steps: int = 80) -> float:
    """Small offline-only regularized incomplete beta approximation."""
    x = _clip_probability(x)
    if alpha == 1.0 and beta == 1.0:
        return x
    if steps % 2:
        steps += 1
    h = x / steps
    log_norm = math.lgamma(alpha + beta) - math.lgamma(alpha) - math.lgamma(beta)

    def density(t: float) -> float:
        t = min(1.0 - EPS, max(EPS, t))
        return math.exp(log_norm + (alpha - 1.0) * math.log(t) + (beta - 1.0) * math.log1p(-t))

    total = density(0.0) + density(x)
    for index in range(1, steps):
        total += (4.0 if index % 2 else 2.0) * density(index * h)
    return _clip_probability(total * h / 3.0)


def beta_transformed_pool(alpha: float, beta: float) -> Callable[[PredictionPoint], float]:
    def _pool(point: PredictionPoint) -> float:
        return beta_cdf_numeric(linear_pool(point), alpha, beta)

    return _pool


def _brier(points: list[PredictionPoint], forecast: Callable[[PredictionPoint], float]) -> float:
    return statistics.mean((forecast(point) - point.outcome) ** 2 for point in points)


def _market_brier(points: list[PredictionPoint]) -> float:
    return statistics.mean((point.p_market - point.outcome) ** 2 for point in points if point.p_market is not None)


def _metrics_for_split(
    name: str,
    params: str,
    split: str,
    points: list[PredictionPoint],
    forecast: Callable[[PredictionPoint], float],
) -> PoolingMetrics:
    comparable = [point for point in points if point.p_market is not None]
    brier_market = _market_brier(comparable)
    brier_final = _brier(comparable, forecast)
    return PoolingMetrics(
        name=name,
        params=params,
        split=split,
        n=len(comparable),
        brier_market=round(brier_market, 6),
        brier_final=round(brier_final, 6),
        brier_delta=round(brier_final - brier_market, 6),
    )


def pooling_candidate_report() -> tuple[PoolingMetrics, ...]:
    calibration_logger = logging.getLogger("backend.data.historical_rates")
    original_level = calibration_logger.level
    calibration_logger.setLevel(logging.WARNING)
    try:
        backtest = run_backtest(verbose=False, tau_days=DEFAULT_RECENCY_TAU_DAYS)
    finally:
        calibration_logger.setLevel(original_level)

    splits = _chronological_splits(backtest.markets)
    points_by_split = {
        "train": [point for point in backtest.points if point.market_id in splits.train],
        "validation": [point for point in backtest.points if point.market_id in splits.validation],
        "oos": [point for point in backtest.points if point.market_id in splits.oos],
    }

    candidates: list[tuple[str, str, Callable[[PredictionPoint], float]]] = [
        ("linear", "identity", linear_pool),
        ("logit", "identity", logit_pool),
        ("posterior_precision", "pseudo_beta=4.5933", posterior_precision_pool),
    ]

    best_blp: tuple[float, float] | None = None
    best_validation = math.inf
    for alpha in BLP_GRID:
        for beta in BLP_GRID:
            forecast = beta_transformed_pool(alpha, beta)
            validation_brier = _brier(
                [point for point in points_by_split["validation"] if point.p_market is not None],
                forecast,
            )
            if validation_brier < best_validation:
                best_validation = validation_brier
                best_blp = (alpha, beta)
    if best_blp is not None:
        candidates.append(
            (
                "beta_transformed_linear",
                f"a={best_blp[0]:.2f},b={best_blp[1]:.2f}",
                beta_transformed_pool(*best_blp),
            )
        )

    rows: list[PoolingMetrics] = []
    for name, params, forecast in candidates:
        for split, points in points_by_split.items():
            rows.append(_metrics_for_split(name, params, split, points, forecast))
    return tuple(rows)


def _print_prior_report() -> None:
    legacy, interval = fit_interval_candidate()
    print("PRIOR CANDIDATE REPORT")
    print("  name                            alpha    beta   E[lambda]  Var[lambda]  weighted_loglik")
    for row in (legacy, interval):
        print(
            f"  {row.name:<31} {row.alpha:>7.4f} {row.beta:>7.4f} "
            f"{row.mean_rate:>10.4f} {row.variance_rate:>11.4f} {row.log_likelihood:>16.2f}"
        )
    if interval.log_likelihood > legacy.log_likelihood:
        print("  prior verdict: interval candidate improves weighted interval likelihood")
    else:
        print("  prior verdict: legacy midpoint prior remains stronger on this grid")


def _print_pooling_report() -> None:
    rows = pooling_candidate_report()
    print("")
    print("POOLING CANDIDATE REPORT")
    print("  method                    params              split          n  brier_mkt  brier_final  delta")
    for row in rows:
        print(
            f"  {row.name:<25} {row.params:<19} {row.split:<10} {row.n:>5} "
            f"{row.brier_market:.6f} {row.brier_final:.6f} {row.brier_delta:+.6f}"
        )
    oos_rows = [row for row in rows if row.split == "oos"]
    promoted = [
        row
        for row in oos_rows
        if row.brier_delta < 0.0 and row.name != "linear"
    ]
    print("")
    if promoted:
        best = min(promoted, key=lambda row: row.brier_delta)
        print(f"PROMOTE_CANDIDATE: {best.name} {best.params} improves OOS Brier vs market.")
    else:
        print("KEEP_CURRENT_PAPER_ONLY: no non-linear pooling candidate clears OOS Brier vs market.")


def main() -> None:
    _print_prior_report()
    _print_pooling_report()


if __name__ == "__main__":
    main()
