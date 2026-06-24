from __future__ import annotations

from datetime import date

from backend.scripts.offline_candidate_math import (
    _interval_probability,
    beta_cdf_numeric,
    fit_interval_candidate,
)


def test_interval_probability_stays_in_probability_bounds() -> None:
    probability = _interval_probability(
        alpha=4.0,
        beta=2.0,
        hours=48.0,
        count_min=40,
        count_max=65,
    )

    assert 0.0 < probability <= 1.0


def test_beta_cdf_identity_when_a_and_b_are_one() -> None:
    assert beta_cdf_numeric(0.37, 1.0, 1.0) == 0.37


def test_interval_candidate_fit_returns_legacy_and_candidate() -> None:
    legacy, candidate = fit_interval_candidate(reference_date=date(2026, 6, 7))

    assert legacy.alpha > 0
    assert legacy.beta > 0
    assert candidate.alpha > 0
    assert candidate.beta > 0
    assert candidate.name == "interval_censored_grid_mle_candidate"
