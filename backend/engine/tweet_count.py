"""Bayesian tweet-count probability engine for Musk bracket markets.

Replaces the previous naive MLE Poisson model with a Gamma-Poisson
conjugate model that:

  1. Starts from a calibrated historical prior (GammaPoissonModel).
  2. Updates with observed tweets in elapsed *effective* hours
     (activity-weighted, not raw clock-hours).
  3. Projects via NegativeBinomial marginal over the remaining
     effective hours — correctly capturing Musk's burst behaviour.

Usage
-----
    result = compute_bracket_probability(
        tweets_so_far=42,
        period_start=datetime(2026, 5, 7, 16, tzinfo=timezone.utc),
        now=datetime.now(timezone.utc),
        period_end=datetime(2026, 5, 9, 16, tzinfo=timezone.utc),
        bracket_min=40,
        bracket_max=70,
    )

The legacy signature (hours_elapsed / hours_remaining) is still accepted
for backward compatibility but uses a flat activity profile (no timezone
correction).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from backend.engine.activity_profile import effective_hours
from backend.engine.rate_model import GammaPoissonModel, default_model


# ── Result dataclass ──────────────────────────────────────────────────────────

@dataclass
class TweetCountResult:
    tweets_so_far: int
    hours_elapsed: float          # raw clock hours
    hours_remaining: float        # raw clock hours
    effective_elapsed: float      # activity-weighted elapsed hours
    effective_remaining: float    # activity-weighted remaining hours
    rate_per_hour: float          # posterior-mean rate (tweets / effective-hr)
    expected_total: float         # tweets_so_far + rate × eff_remaining
    p_model: float
    ci_low: float
    ci_high: float
    model_alpha: float            # posterior α — for diagnostics
    model_beta: float             # posterior β


# ── Main computation ──────────────────────────────────────────────────────────

def compute_bracket_probability(
    tweets_so_far: int,
    bracket_min: int,
    bracket_max: Optional[int],
    # --- Preferred: pass absolute datetimes ---
    period_start: Optional[datetime] = None,
    now: Optional[datetime] = None,
    period_end: Optional[datetime] = None,
    # --- Legacy fallback: raw hours ---
    hours_elapsed: float = 0.0,
    hours_remaining: float = 0.0,
    # --- Model override ---
    model: Optional[GammaPoissonModel] = None,
) -> TweetCountResult:
    """P(final_count ∈ [bracket_min, bracket_max]) via Bayesian NegBin model.

    Preferred call: provide period_start, now, period_end (datetime objects).
    Legacy call: provide hours_elapsed and hours_remaining (flat profile).

    bracket_max=None → open-ended upper bracket ("300+" style).
    """
    if model is None:
        model = default_model()

    # ── Compute effective hours ───────────────────────────────────────────────
    if period_start is not None and now is not None:
        _now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        _start = period_start if period_start.tzinfo else period_start.replace(tzinfo=timezone.utc)

        eff_elapsed = effective_hours(_start, _now)
        raw_elapsed = max((_now - _start).total_seconds() / 3600.0, 0.0)

        if period_end is not None:
            _end = period_end if period_end.tzinfo else period_end.replace(tzinfo=timezone.utc)
            eff_remaining = effective_hours(_now, _end)
            raw_remaining = max((_end - _now).total_seconds() / 3600.0, 0.0)
        else:
            eff_remaining = max(hours_remaining, 0.0)
            raw_remaining = max(hours_remaining, 0.0)
    else:
        # Legacy flat-profile fallback
        eff_elapsed   = max(hours_elapsed, 0.1)
        eff_remaining = max(hours_remaining, 0.0)
        raw_elapsed   = eff_elapsed
        raw_remaining = eff_remaining

    eff_elapsed = max(eff_elapsed, 1e-6)

    # ── Bayesian update ───────────────────────────────────────────────────────
    posterior = model.posterior(tweets_so_far, eff_elapsed)

    # ── Compute probability ───────────────────────────────────────────────────
    p_model = posterior.bracket_probability(
        tweets_so_far=tweets_so_far,
        effective_remaining=eff_remaining,
        bracket_min=bracket_min,
        bracket_max=bracket_max,
    )

    expected_total = posterior.expected_total(tweets_so_far, eff_remaining)
    ci_low, ci_high = posterior.ci(tweets_so_far, eff_remaining)
    rate = posterior.prior_mean_rate  # posterior mean rate

    return TweetCountResult(
        tweets_so_far=tweets_so_far,
        hours_elapsed=round(raw_elapsed, 2),
        hours_remaining=round(raw_remaining, 2),
        effective_elapsed=round(eff_elapsed, 2),
        effective_remaining=round(eff_remaining, 2),
        rate_per_hour=round(rate, 3),
        expected_total=round(expected_total, 1),
        p_model=round(p_model, 4),
        ci_low=ci_low,
        ci_high=ci_high,
        model_alpha=round(posterior.alpha, 3),
        model_beta=round(posterior.beta, 3),
    )
