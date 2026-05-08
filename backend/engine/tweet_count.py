"""Poisson probability engine for Musk tweet-count bracket markets.

Model: tweets_so_far is observed; additional tweets X ~ Poisson(rate × hours_remaining).
P(bracket) = P(tweets_so_far + X ∈ [bracket_min, bracket_max]).
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def _norm_cdf(z: float) -> float:
    return float(math.erfc(-z / math.sqrt(2)) / 2)


def _poisson_cdf(k: int, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam). Uses Normal approximation for large lam."""
    if k < 0:
        return 0.0
    if lam <= 0.0:
        return 1.0
    if lam > 150:
        return _norm_cdf((k + 0.5 - lam) / math.sqrt(lam))
    log_pmfs = [i * math.log(lam) - lam - math.lgamma(i + 1) for i in range(k + 1)]
    m = max(log_pmfs)
    total = math.exp(m) * sum(math.exp(l - m) for l in log_pmfs)
    return float(min(1.0, max(0.0, total)))


@dataclass
class TweetCountResult:
    tweets_so_far: int
    hours_elapsed: float
    hours_remaining: float
    rate_per_hour: float
    expected_total: float
    p_model: float
    ci_low: float
    ci_high: float


def compute_bracket_probability(
    tweets_so_far: int,
    hours_elapsed: float,
    hours_remaining: float,
    bracket_min: int,
    bracket_max: int | None,
) -> TweetCountResult:
    """P(final tweet count ∈ [bracket_min, bracket_max]) via Poisson model.

    bracket_max=None means open-ended (e.g. '500+' bracket): P(count >= bracket_min).
    """
    rate = tweets_so_far / max(hours_elapsed, 0.1)
    lam = rate * max(hours_remaining, 0.0)
    expected_total = tweets_so_far + lam

    remaining_min = max(0, bracket_min - tweets_so_far)

    if bracket_max is None:
        p_model = (1.0 - _poisson_cdf(remaining_min - 1, lam)) if remaining_min > 0 else 1.0
    else:
        remaining_max = bracket_max - tweets_so_far
        if remaining_max < 0:
            p_model = 0.0
        else:
            p_hi = _poisson_cdf(remaining_max, lam)
            p_lo = _poisson_cdf(remaining_min - 1, lam) if remaining_min > 0 else 0.0
            p_model = max(0.0, p_hi - p_lo)

    p_model = float(min(1.0, max(0.0, p_model)))
    std = math.sqrt(lam) if lam > 0 else 0.0

    return TweetCountResult(
        tweets_so_far=tweets_so_far,
        hours_elapsed=round(hours_elapsed, 2),
        hours_remaining=round(hours_remaining, 2),
        rate_per_hour=round(rate, 3),
        expected_total=round(expected_total, 1),
        p_model=round(p_model, 4),
        ci_low=round(max(0.0, expected_total - std), 1),
        ci_high=round(expected_total + std, 1),
    )
