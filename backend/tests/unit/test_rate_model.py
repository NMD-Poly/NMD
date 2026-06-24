"""Unit tests for GammaPoissonModel (rate_model.py)."""
import math
from datetime import date

import pytest
from backend.engine.rate_model import (
    GammaPoissonModel,
    RateObservation,
    default_model,
    DEFAULT_ALPHA,
    DEFAULT_BETA,
)


class TestDefaults:
    def test_default_model_loads(self):
        m = default_model()
        assert m.alpha == DEFAULT_ALPHA
        assert m.beta  == DEFAULT_BETA

    def test_prior_mean_rate(self):
        m = GammaPoissonModel(alpha=4.0, beta=2.0)
        assert m.prior_mean_rate == pytest.approx(2.0, rel=1e-6)

    def test_prior_std_rate(self):
        m = GammaPoissonModel(alpha=4.0, beta=2.0)
        assert m.prior_std_rate == pytest.approx(math.sqrt(4) / 2, rel=1e-6)


class TestPosterior:
    def test_posterior_increases_alpha_by_tweets(self):
        m = GammaPoissonModel(4.0, 2.0)
        p = m.posterior(10, 5.0)
        assert p.alpha == pytest.approx(14.0)

    def test_posterior_increases_beta_by_elapsed(self):
        m = GammaPoissonModel(4.0, 2.0)
        p = m.posterior(0, 8.0)
        assert p.beta == pytest.approx(10.0)

    def test_posterior_rate_drops_if_no_tweets(self):
        m = GammaPoissonModel(4.0, 2.0)       # prior mean = 2.0/hr
        p = m.posterior(0, 10.0)              # 0 tweets in 10 eff-hrs
        assert p.prior_mean_rate < m.prior_mean_rate

    def test_posterior_rate_rises_if_many_tweets(self):
        m = GammaPoissonModel(4.0, 2.0)       # prior mean = 2.0/hr
        p = m.posterior(30, 5.0)              # 6 tweets/eff-hr observed
        assert p.prior_mean_rate > m.prior_mean_rate

    def test_posterior_is_immutable(self):
        m = GammaPoissonModel(4.0, 2.0)
        _ = m.posterior(5, 3.0)
        assert m.alpha == 4.0                 # original unchanged


class TestBracketProbability:
    def test_impossible_bracket_already_exceeded(self):
        m = GammaPoissonModel(4.0, 2.0)
        # bracket 0-10 but already at 15 tweets → P = 0
        p = m.bracket_probability(15, 10.0, 0, 10)
        assert p == pytest.approx(0.0)

    def test_certain_bracket_already_met_no_time(self):
        m = GammaPoissonModel(4.0, 2.0)
        # time up, 25 tweets, bracket 20-30 → 1.0
        p = m.bracket_probability(25, 0.0, 20, 30)
        assert p == pytest.approx(1.0)

    def test_certain_bracket_missed_no_time(self):
        m = GammaPoissonModel(4.0, 2.0)
        # time up, 10 tweets, bracket 20-30 → 0.0
        p = m.bracket_probability(10, 0.0, 20, 30)
        assert p == pytest.approx(0.0)

    def test_open_bracket_full_probability_when_already_met(self):
        m = GammaPoissonModel(4.0, 2.0)
        # "500+" bracket, already at 600, no time → 1.0
        p = m.bracket_probability(600, 0.0, 500, None)
        assert p == pytest.approx(1.0)

    def test_open_bracket_zero_when_not_met_no_time(self):
        m = GammaPoissonModel(4.0, 2.0)
        p = m.bracket_probability(10, 0.0, 500, None)
        assert p == pytest.approx(0.0)

    def test_probability_in_zero_one(self):
        m = GammaPoissonModel(4.0, 2.0)
        for tweets in [0, 20, 50]:
            for remaining in [1.0, 12.0, 48.0]:
                p = m.bracket_probability(tweets, remaining, 40, 70)
                assert 0.0 <= p <= 1.0

    def test_higher_tweets_raises_prob_of_higher_bracket(self):
        m = GammaPoissonModel(4.0, 2.0)
        p_low  = m.bracket_probability(10, 24.0, 80, 120)
        p_high = m.bracket_probability(60, 24.0, 80, 120)
        assert p_high > p_low

    def test_more_remaining_raises_open_bracket_prob(self):
        m = GammaPoissonModel(4.0, 2.0)
        p_short = m.bracket_probability(5, 1.0, 50, None)
        p_long  = m.bracket_probability(5, 48.0, 50, None)
        assert p_long > p_short


class TestExpectedTotal:
    def test_no_remaining_time(self):
        m = GammaPoissonModel(4.0, 2.0)
        assert m.expected_total(42, 0.0) == pytest.approx(42.0)

    def test_expected_grows_with_remaining(self):
        m = GammaPoissonModel(4.0, 2.0)
        assert m.expected_total(10, 24.0) > m.expected_total(10, 6.0)


class TestCI:
    def test_ci_lo_le_hi(self):
        m = GammaPoissonModel(4.0, 2.0)
        lo, hi = m.ci(20, 12.0)
        assert lo <= hi

    def test_ci_lo_nonnegative(self):
        m = GammaPoissonModel(4.0, 2.0)
        lo, _ = m.ci(0, 1.0)
        assert lo >= 0.0


class TestFit:
    def test_fewer_than_3_returns_default(self):
        m = GammaPoissonModel.fit([(87, 48.0), (120, 48.0)])
        assert m.alpha == DEFAULT_ALPHA
        assert m.beta  == DEFAULT_BETA

    def test_fit_returns_model_with_reasonable_rate(self):
        # ~2 tweets/eff-hr historical → prior mean ≈ 2
        windows = [(96, 48.0), (80, 48.0), (110, 48.0), (88, 48.0), (104, 48.0)]
        m = GammaPoissonModel.fit(windows)
        assert 1.0 < m.prior_mean_rate < 4.0

    def test_fit_higher_variance_gives_lower_alpha(self):
        low_var  = [(90, 48.0), (91, 48.0), (92, 48.0), (90, 48.0), (91, 48.0)]
        high_var = [(40, 48.0), (120, 48.0), (80, 48.0), (200, 48.0), (60, 48.0)]
        m_lv = GammaPoissonModel.fit(low_var)
        m_hv = GammaPoissonModel.fit(high_var)
        # Higher variance → lower α (more uncertainty in rate)
        assert m_hv.alpha < m_lv.alpha

    def test_empty_returns_default(self):
        m = GammaPoissonModel.fit([])
        assert m.alpha == DEFAULT_ALPHA
        assert m.beta == DEFAULT_BETA


class TestRecencyWeightedFit:
    def test_fewer_than_3_valid_windows_returns_default(self):
        m = GammaPoissonModel.fit_recency_weighted(
            windows_with_dates=[
                (90, 48.0, date(2026, 5, 1)),
                (95, 48.0, date(2026, 5, 2)),
            ],
            reference_date=date(2026, 5, 3),
            tau_days=45.0,
        )
        assert m.alpha == DEFAULT_ALPHA
        assert m.beta == DEFAULT_BETA

    def test_ignores_windows_after_reference_date(self):
        reference = date(2026, 5, 15)
        past_only = [
            (90, 48.0, date(2026, 5, 1)),
            (110, 48.0, date(2026, 5, 7)),
            (70, 48.0, date(2026, 5, 12)),
        ]
        with_future = past_only + [(400, 48.0, date(2026, 6, 1))]

        baseline = GammaPoissonModel.fit_recency_weighted(
            past_only,
            reference_date=reference,
            tau_days=45.0,
        )
        no_lookahead = GammaPoissonModel.fit_recency_weighted(
            with_future,
            reference_date=reference,
            tau_days=45.0,
        )

        assert no_lookahead.alpha == baseline.alpha
        assert no_lookahead.beta == baseline.beta

    def test_recency_weighting_moves_mean_toward_recent_regime(self):
        windows = [
            (35, 48.0, date(2025, 1, 1)),   # old, low rate
            (36, 48.0, date(2025, 1, 3)),
            (140, 48.0, date(2026, 5, 8)),  # recent, high rate
            (150, 48.0, date(2026, 5, 10)),
            (145, 48.0, date(2026, 5, 12)),
        ]
        unweighted = GammaPoissonModel.fit([(count, hours) for count, hours, _ in windows])
        recency = GammaPoissonModel.fit_recency_weighted(
            windows,
            reference_date=date(2026, 5, 15),
            tau_days=45.0,
        )

        assert recency.prior_mean_rate > unweighted.prior_mean_rate

    def test_non_positive_weighted_variance_returns_default(self):
        same_rate = [
            (96, 48.0, date(2026, 5, 1)),
            (192, 96.0, date(2026, 5, 2)),
            (48, 24.0, date(2026, 5, 3)),
        ]
        m = GammaPoissonModel.fit_recency_weighted(
            same_rate,
            reference_date=date(2026, 5, 10),
            tau_days=45.0,
        )
        assert m.alpha == DEFAULT_ALPHA
        assert m.beta == DEFAULT_BETA

    def test_interval_count_variance_enters_weighted_moments(self):
        observations = [
            (
                RateObservation(mean_count=100.0, count_variance=36.0, hours=100.0),
                date(2026, 5, 1),
            ),
            (
                RateObservation(mean_count=100.0, count_variance=36.0, hours=100.0),
                date(2026, 5, 2),
            ),
            (
                RateObservation(mean_count=100.0, count_variance=36.0, hours=100.0),
                date(2026, 5, 3),
            ),
        ]

        model = GammaPoissonModel.fit_recency_weighted_observations(
            observations,
            reference_date=date(2026, 5, 4),
            tau_days=45.0,
        )

        expected_mean = 1.0
        expected_variance = 36.0 / (100.0**2)
        assert model.prior_mean_rate == pytest.approx(expected_mean, rel=1e-4)
        assert model.alpha == pytest.approx(expected_mean**2 / expected_variance, rel=1e-4)
        assert model.beta == pytest.approx(expected_mean / expected_variance, rel=1e-4)
