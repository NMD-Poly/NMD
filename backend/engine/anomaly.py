"""Adams Gap — insider-trade protection.

Strategy reference: STRATEGY.md §2.3.

Rule:
    If the 10-minute trading volume on a market exceeds 5× its trailing 1-hour
    average, AND there has been no Musk tweet (or other public news) in the
    last 15 minutes, then the move is being driven by someone we cannot match
    — likely a trader on private information. We pause new BUY signals on this
    market for 30 minutes.

The detector is pure: pass a list of `VolumePoint` (1-minute buckets) plus the
timestamp of the most recent tweet. The signals route runs the rule and, when
active, returns `direction = NONE` with the reason `INSIDER_RISK`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# Tunable parameters — STRATEGY §2.3.
SHORT_WINDOW_MINUTES = 10
LONG_WINDOW_MINUTES = 60
SPIKE_RATIO_THRESHOLD = 5.0
TWEET_RECENCY_MINUTES = 15
COOLDOWN_MINUTES = 30


@dataclass(frozen=True)
class VolumePoint:
    """One minute of trading volume in USD-equivalent."""
    timestamp: datetime
    volume: float


@dataclass(frozen=True)
class AdamsGapResult:
    active: bool
    spike_ratio: float           # v_short / (v_long / 6)
    short_volume: float          # last 10 min total
    long_volume: float           # last 60 min total
    minutes_since_tweet: float | None
    reason: str                  # "INSIDER_RISK" / "OK" / "INSUFFICIENT_DATA"


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def _sum_volume(
    history: list[VolumePoint],
    window_start: datetime,
    window_end: datetime,
) -> float:
    total = 0.0
    for p in history:
        ts = _ensure_utc(p.timestamp)
        if window_start <= ts < window_end:
            total += p.volume
    return total


def adams_gap(
    volume_history: list[VolumePoint],
    last_tweet_at: datetime | None,
    now: datetime | None = None,
    spike_threshold: float = SPIKE_RATIO_THRESHOLD,
    tweet_recency_minutes: int = TWEET_RECENCY_MINUTES,
) -> AdamsGapResult:
    """Run the Adams Gap rule.

    Args:
        volume_history: list of 1-minute volume buckets covering at least the
            last hour. Order does not matter; timestamps must be UTC.
        last_tweet_at: timestamp of the most recent Musk tweet (or other
            tracked public source). `None` means "no tweet on record".
        now: override "now" for tests. Defaults to current UTC.
        spike_threshold: ratio above which we trigger the rule. Default 5.0.
        tweet_recency_minutes: window to consider the tweet "fresh enough"
            to explain the volume spike. Default 15 min.

    Returns:
        `AdamsGapResult` with `active=True` only when the spike fires
        without a recent tweet to explain it.
    """
    now = _ensure_utc(now or _now_utc())

    short_start = now - timedelta(minutes=SHORT_WINDOW_MINUTES)
    long_start = now - timedelta(minutes=LONG_WINDOW_MINUTES)

    # We need enough history to compute a meaningful long-window average.
    if not volume_history:
        return AdamsGapResult(
            active=False,
            spike_ratio=0.0,
            short_volume=0.0,
            long_volume=0.0,
            minutes_since_tweet=None,
            reason="INSUFFICIENT_DATA",
        )

    v_short = _sum_volume(volume_history, short_start, now)
    v_long = _sum_volume(volume_history, long_start, now)

    # Baseline = the prior 50 min, NOT the last 60 min. This excludes the
    # short window itself so the spike does not contaminate its own baseline
    # (otherwise a tall enough spike can never satisfy `5x` of the contaminated
    # average). The strategy doc describes the rule as "5x average" — using
    # the prior period as the average is the cleanest interpretation.
    baseline_volume = v_long - v_short
    baseline_minutes = LONG_WINDOW_MINUTES - SHORT_WINDOW_MINUTES
    long_avg_at_short_scale = baseline_volume / (
        baseline_minutes / SHORT_WINDOW_MINUTES
    )

    if long_avg_at_short_scale <= 0.0:
        # No baseline yet — be conservative and wait for data.
        return AdamsGapResult(
            active=False,
            spike_ratio=0.0,
            short_volume=v_short,
            long_volume=v_long,
            minutes_since_tweet=None,
            reason="INSUFFICIENT_DATA",
        )

    spike_ratio = v_short / long_avg_at_short_scale

    minutes_since_tweet: float | None = None
    if last_tweet_at is not None:
        delta = now - _ensure_utc(last_tweet_at)
        minutes_since_tweet = delta.total_seconds() / 60.0

    spike_fired = spike_ratio >= spike_threshold
    tweet_fresh = (
        minutes_since_tweet is not None
        and minutes_since_tweet <= tweet_recency_minutes
    )

    if spike_fired and not tweet_fresh:
        return AdamsGapResult(
            active=True,
            spike_ratio=round(spike_ratio, 3),
            short_volume=round(v_short, 2),
            long_volume=round(v_long, 2),
            minutes_since_tweet=(
                round(minutes_since_tweet, 1) if minutes_since_tweet is not None else None
            ),
            reason="INSIDER_RISK",
        )

    return AdamsGapResult(
        active=False,
        spike_ratio=round(spike_ratio, 3),
        short_volume=round(v_short, 2),
        long_volume=round(v_long, 2),
        minutes_since_tweet=(
            round(minutes_since_tweet, 1) if minutes_since_tweet is not None else None
        ),
        reason="OK",
    )
