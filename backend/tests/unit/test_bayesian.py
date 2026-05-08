"""Tests for backend/engine/bayesian.py (STRATEGY.md §1.1)."""

import math
import pytest

from backend.engine.bayesian import (
    DEFAULT_WEIGHTS,
    P_MODEL_CLIP_HIGH,
    P_MODEL_CLIP_LOW,
    bayesian_update,
    is_evidence_negligible,
    musk_tweet_log_bf,
)


class TestBayesianUpdate:
    def test_no_evidence_returns_prior(self):
        """Empty evidence list = posterior equals prior."""
        assert bayesian_update(0.5, []) == pytest.approx(0.5, abs=1e-6)
        assert bayesian_update(0.3, []) == pytest.approx(0.3, abs=1e-6)
        assert bayesian_update(0.8, []) == pytest.approx(0.8, abs=1e-6)

    def test_zero_log_bf_is_no_update(self):
        """ln(BF) = 0 means BF = 1, i.e. no information."""
        assert bayesian_update(0.4, [0.0, 0.0, 0.0]) == pytest.approx(0.4, abs=1e-6)

    def test_positive_evidence_pushes_up(self):
        """Positive log-BF should raise the posterior above the prior."""
        prior = 0.5
        post = bayesian_update(prior, [1.0])
        assert post > prior

    def test_negative_evidence_pushes_down(self):
        prior = 0.5
        post = bayesian_update(prior, [-1.0])
        assert post < prior

    def test_symmetric_evidence_around_half(self):
        """Equal +/- log-BF on a 0.5 prior should give a symmetric result."""
        up = bayesian_update(0.5, [0.7])
        down = bayesian_update(0.5, [-0.7])
        # P_up = 1 - P_down (symmetry of sigmoid around 0)
        assert up + down == pytest.approx(1.0, abs=1e-6)

    def test_multiple_evidence_compose_by_sum(self):
        """The math: log-odds add. Two pieces of +0.5 must equal one of +1.0."""
        single = bayesian_update(0.4, [1.0])
        split = bayesian_update(0.4, [0.5, 0.5])
        assert single == pytest.approx(split, abs=1e-6)

    def test_clamps_low(self):
        """Massive negative evidence still respects floor."""
        post = bayesian_update(0.5, [-100.0])
        assert post == P_MODEL_CLIP_LOW

    def test_clamps_high(self):
        """Massive positive evidence still respects ceiling."""
        post = bayesian_update(0.5, [100.0])
        assert post == P_MODEL_CLIP_HIGH

    def test_extreme_prior_clipped_for_logit(self):
        """Prior of exactly 0 or 1 must not crash on log(0)."""
        # Should not raise; clipping happens internally before logit.
        bayesian_update(0.0, [0.0])
        bayesian_update(1.0, [0.0])

    def test_invalid_prior_raises(self):
        with pytest.raises(ValueError):
            bayesian_update(-0.1, [])
        with pytest.raises(ValueError):
            bayesian_update(1.1, [])


class TestMuskTweetLogBF:
    def test_no_signal_returns_zero(self):
        """Zero sentiment + zero entity + zero recency = 0 ln(BF)."""
        assert musk_tweet_log_bf(0.0, 0.0, 0.0) == pytest.approx(0.0)

    def test_positive_aligned_signal(self):
        """+sentiment + matching entity + fresh recency → strongly positive."""
        bf = musk_tweet_log_bf(
            sentiment=0.8, entity_match=1.0, recency=1.0, volatility_multiplier=1.0
        )
        # sentiment_term = 0.6 * 0.8 * 1.0 = 0.48
        # entity_term = 1.2 * 1.0 * 1.0 = 1.2
        # volatility_term = 0.8 * (1.0 - 1.0) = 0
        # total = 1.68
        assert bf == pytest.approx(1.68, abs=1e-6)

    def test_negated_entity(self):
        bf = musk_tweet_log_bf(sentiment=0.5, entity_match=-1.0, recency=1.0)
        # 0.6 * 0.5 + 1.2 * (-1.0) = 0.3 - 1.2 = -0.9
        assert bf == pytest.approx(-0.9, abs=1e-6)

    def test_recency_zero_kills_signal(self):
        """A stale tweet has zero recency → both sentiment and entity zero out."""
        bf = musk_tweet_log_bf(
            sentiment=1.0, entity_match=1.0, recency=0.0, volatility_multiplier=1.0
        )
        assert bf == pytest.approx(0.0)

    def test_volatility_above_one_amplifies(self):
        bf_neutral = musk_tweet_log_bf(0.0, 0.0, 1.0, volatility_multiplier=1.0)
        bf_hot = musk_tweet_log_bf(0.0, 0.0, 1.0, volatility_multiplier=2.0)
        assert bf_hot > bf_neutral

    def test_volatility_negative_raises(self):
        with pytest.raises(ValueError):
            musk_tweet_log_bf(0.0, 0.0, 1.0, volatility_multiplier=-0.1)

    def test_sentiment_out_of_range_raises(self):
        with pytest.raises(ValueError):
            musk_tweet_log_bf(2.0, 0.0, 1.0)

    def test_recency_out_of_range_raises(self):
        with pytest.raises(ValueError):
            musk_tweet_log_bf(0.0, 0.0, 1.5)


class TestEndToEndPipeline:
    """Full pipeline: tweet features -> log_bf -> bayesian_update."""

    def test_strong_positive_tweet_lifts_prior(self):
        """Real example: market at 0.45, Musk says something bullish about DOGE."""
        bf = musk_tweet_log_bf(sentiment=0.8, entity_match=1.0, recency=1.0)
        post = bayesian_update(0.45, [bf])
        assert post > 0.45 + 0.10  # at least 10pp lift

    def test_negligible_tweet_does_nothing(self):
        """Off-topic ramble: low sentiment, no entity match, fresh."""
        # We don't even compute bf in this case (caller should short-circuit).
        assert is_evidence_negligible(sentiment=0.1, entity_match=0.0)
        assert not is_evidence_negligible(sentiment=0.4, entity_match=0.0)
        assert not is_evidence_negligible(sentiment=0.0, entity_match=1.0)

    def test_sigmoid_logit_roundtrip(self):
        """Sanity: sigmoid(logit(p)) == p for p in interior."""
        from backend.engine.bayesian import _logit, _sigmoid

        for p in (0.1, 0.3, 0.5, 0.7, 0.9):
            assert _sigmoid(_logit(p)) == pytest.approx(p, abs=1e-6)
