"""Tests for backend/engine/anomaly.py (STRATEGY.md §2.3)."""

from datetime import datetime, timedelta, timezone

import pytest

from backend.engine.anomaly import (
    SPIKE_RATIO_THRESHOLD,
    VolumePoint,
    adams_gap,
)


NOW = datetime(2026, 5, 4, 12, 0, 0, tzinfo=timezone.utc)


def _flat_history(per_minute: float, minutes: int = 60) -> list[VolumePoint]:
    """Build `minutes` of 1-minute buckets each carrying `per_minute` volume."""
    return [
        VolumePoint(timestamp=NOW - timedelta(minutes=m + 1), volume=per_minute)
        for m in range(minutes)
    ]


def _spiked_history(
    quiet_per_minute: float,
    spike_total: float,
) -> list[VolumePoint]:
    """50 quiet minutes (40-60 ago) + 10 minutes carrying `spike_total` total."""
    quiet = [
        VolumePoint(timestamp=NOW - timedelta(minutes=m + 11), volume=quiet_per_minute)
        for m in range(50)
    ]
    spike = [
        VolumePoint(timestamp=NOW - timedelta(minutes=m + 1), volume=spike_total / 10)
        for m in range(10)
    ]
    return quiet + spike


class TestAdamsGap:
    def test_no_history_insufficient(self):
        result = adams_gap([], last_tweet_at=None, now=NOW)
        assert result.active is False
        assert result.reason == "INSUFFICIENT_DATA"

    def test_zero_baseline_insufficient(self):
        history = [VolumePoint(timestamp=NOW - timedelta(minutes=5), volume=0.0)]
        result = adams_gap(history, last_tweet_at=None, now=NOW)
        assert result.reason == "INSUFFICIENT_DATA"

    def test_quiet_market_ok(self):
        """Steady volume, no spike → not active."""
        history = _flat_history(per_minute=10.0)
        result = adams_gap(history, last_tweet_at=None, now=NOW)
        assert result.active is False
        assert result.reason == "OK"
        # ratio ≈ 1.0
        assert result.spike_ratio == pytest.approx(1.0, abs=0.01)

    def test_spike_without_tweet_triggers(self):
        """5x spike in last 10 min, no tweet → INSIDER_RISK."""
        # quiet baseline: 60 quiet min × 10 = 600 base; long_avg_at_10min = 100
        # spike total = 600 → ratio = 6.0 ≥ 5
        history = _spiked_history(quiet_per_minute=10.0, spike_total=600.0)
        result = adams_gap(history, last_tweet_at=None, now=NOW)
        assert result.active is True
        assert result.reason == "INSIDER_RISK"
        assert result.spike_ratio >= SPIKE_RATIO_THRESHOLD

    def test_spike_with_recent_tweet_explained(self):
        """Same spike but a tweet 5 min ago → not active (tweet explains it)."""
        history = _spiked_history(quiet_per_minute=10.0, spike_total=600.0)
        recent_tweet = NOW - timedelta(minutes=5)
        result = adams_gap(history, last_tweet_at=recent_tweet, now=NOW)
        assert result.active is False
        assert result.reason == "OK"
        assert result.minutes_since_tweet == pytest.approx(5.0, abs=0.1)

    def test_spike_with_stale_tweet_still_active(self):
        """Tweet 30 min old does not explain a fresh spike."""
        history = _spiked_history(quiet_per_minute=10.0, spike_total=600.0)
        stale_tweet = NOW - timedelta(minutes=30)
        result = adams_gap(history, last_tweet_at=stale_tweet, now=NOW)
        assert result.active is True
        assert result.reason == "INSIDER_RISK"

    def test_below_threshold_not_active(self):
        """Mild 3x bump is suspicious but does not fire the rule."""
        # baseline 600 → long_avg_at_10min = 100; spike 300 → ratio = 3.0
        history = _spiked_history(quiet_per_minute=10.0, spike_total=300.0)
        result = adams_gap(history, last_tweet_at=None, now=NOW)
        assert result.active is False
        assert result.spike_ratio < SPIKE_RATIO_THRESHOLD

    def test_naive_datetime_handled(self):
        """Volume points without tz info should not crash."""
        naive_now = NOW.replace(tzinfo=None)
        history = [VolumePoint(timestamp=naive_now - timedelta(minutes=2), volume=100.0)]
        result = adams_gap(history, last_tweet_at=None, now=NOW)
        # The volume point falls in the short window even with naive timestamps.
        assert result.short_volume >= 100.0

    def test_custom_threshold(self):
        """Caller can lower the threshold for sensitivity testing."""
        history = _spiked_history(quiet_per_minute=10.0, spike_total=300.0)
        result = adams_gap(history, last_tweet_at=None, now=NOW, spike_threshold=2.5)
        assert result.active is True
