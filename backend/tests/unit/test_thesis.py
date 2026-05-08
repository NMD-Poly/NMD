"""Unit tests for backend/models/thesis.py."""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock

from backend.models.thesis import (
    _tokenize,
    _sentiment,
    _recency_weight,
    _horizon_hours,
    match_tweet_to_markets,
    rule_estimate,
)


def _mock_market(id="m1", question="Will DOGE reach $1?", yes_price=0.45, close_date=None):
    m = MagicMock()
    m.id = id
    m.question = question
    m.yes_price = yes_price
    m.close_date = close_date or (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    return m


def _ts(hours_ago: float = 1.0) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=hours_ago)


class TestTokenize:
    def test_removes_stop_words(self):
        tokens = _tokenize("Will the Fed raise interest rates?")
        assert "the" not in tokens
        assert "will" not in tokens

    def test_lowercases(self):
        tokens = _tokenize("DOGE Bitcoin")
        assert "doge" in tokens
        assert "bitcoin" in tokens

    def test_short_words_excluded(self):
        tokens = _tokenize("is it ok")
        assert len(tokens) == 0


class TestSentiment:
    def test_positive_tweet(self):
        tokens = _tokenize("DOGE approved confirmed surge gain")
        score = _sentiment(tokens)
        assert score > 0

    def test_negative_tweet(self):
        tokens = _tokenize("failed rejected cancelled blocked")
        score = _sentiment(tokens)
        assert score < 0

    def test_neutral_tweet(self):
        tokens = _tokenize("thinking about lunch today")
        score = _sentiment(tokens)
        assert score == 0.0

    def test_bounded(self):
        tokens = _tokenize("win won victory success great")
        score = _sentiment(tokens)
        assert -1.0 <= score <= 1.0


class TestRecencyWeight:
    def test_fresh_tweet_long_horizon(self):
        # 1h old tweet, market closes in 30 days → near 1.0
        weight = _recency_weight(_ts(1), 720.0)
        assert weight > 0.99

    def test_fresh_tweet_short_horizon(self):
        # 1h old tweet, market closes in 12h → still high
        weight = _recency_weight(_ts(1), 12.0)
        assert weight > 0.90

    def test_old_tweet_short_horizon(self):
        # 6h old tweet, market closes in 8h → lower weight
        weight = _recency_weight(_ts(6), 8.0)
        assert weight < 0.30

    def test_tweet_older_than_horizon(self):
        # Tweet is older than remaining horizon → weight = 0
        weight = _recency_weight(_ts(20), 10.0)
        assert weight == 0.0


class TestMatchTweetToMarkets:
    def test_doge_tweet_matches_doge_market(self):
        markets = [
            _mock_market(id="d1", question="Will DOGE reach $1 by end of 2025?"),
            _mock_market(id="t1", question="Will Tesla stock exceed $400?"),
            _mock_market(id="x1", question="Will the US impose new tariffs on China?"),
        ]
        results = match_tweet_to_markets("DOGE is going to the moon!", markets)
        assert len(results) > 0
        assert results[0].market_id == "d1"

    def test_irrelevant_tweet_returns_empty(self):
        markets = [_mock_market(question="Will DOGE reach $1?")]
        results = match_tweet_to_markets("I love pizza", markets)
        assert len(results) == 0

    def test_max_three_results(self):
        markets = [_mock_market(id=f"d{i}", question=f"Will DOGE reach ${i}?") for i in range(10)]
        results = match_tweet_to_markets("DOGE bitcoin crypto", markets)
        assert len(results) <= 3

    def test_sorted_by_confidence_desc(self):
        markets = [
            _mock_market(id="a", question="DOGE moon rocket launch confirmed"),
            _mock_market(id="b", question="DOGE price?"),
        ]
        results = match_tweet_to_markets("DOGE is confirmed", markets)
        if len(results) >= 2:
            assert results[0].match_confidence >= results[1].match_confidence


class TestRuleEstimate:
    def test_positive_tweet_increases_p_model(self):
        close = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        result = rule_estimate("DOGE confirmed approved surge win", _ts(1), 0.45, close)
        assert result.p_model > 0.45

    def test_negative_tweet_decreases_p_model(self):
        close = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        result = rule_estimate("DOGE failed rejected cancelled", _ts(1), 0.55, close)
        assert result.p_model < 0.55

    def test_neutral_tweet_stays_near_market(self):
        close = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        result = rule_estimate("thinking about things today", _ts(1), 0.50, close)
        assert abs(result.p_model - 0.50) < 0.05

    def test_p_model_clamped(self):
        close = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        result = rule_estimate("win won victory success great confirmed approved", _ts(1), 0.95, close)
        assert result.p_model <= 0.95

    def test_old_tweet_has_low_recency(self):
        close = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat()
        result = rule_estimate("DOGE confirmed approved!", _ts(20), 0.45, close)
        assert result.recency_weight == 0.0
        # With zero recency, p_model should equal p_market
        assert result.p_model == pytest.approx(0.45, abs=0.01)

    def test_short_horizon_requires_higher_ev_for_llm(self):
        close_short = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
        close_long  = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        result_short = rule_estimate("DOGE confirmed approved surge", _ts(1), 0.45, close_short)
        result_long  = rule_estimate("DOGE confirmed approved surge", _ts(1), 0.45, close_long)
        # Short horizon needs 12% EV vs 7% — same tweet may not trigger LLM for short but does for long
        # At minimum, if short requires_llm=True then long also must be True (same p_model shift)
        if result_short.requires_llm:
            assert result_long.requires_llm

    def test_source_is_rule_based(self):
        close = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        result = rule_estimate("anything", _ts(1), 0.50, close)
        assert result.source == "rule_based"
