"""Musk hourly tweet-activity profile (UTC hours).

Based on observed Austin TX behaviour (CDT = UTC-5 in May/June).
Values are relative weights normalised so their mean = 1.0, i.e.
  sum(HOURLY_PROFILE) == 24

The function effective_hours() integrates this profile over a UTC
datetime range.  The result replaces raw clock-hours in the Poisson
rate calculation so that projected tweet counts correctly account for
quiet overnight periods and busy afternoon/evening windows.

Profile source: EMA blend of prior hand-tuned profile and 30d XTracker
timestamp distribution for @elonmusk.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

# ── Hourly weights (UTC 0..23) ────────────────────────────────────────────────
# CDT = UTC-5 reference column shown for readability.
# EMA blend eta=0.15, updated 2026-05-13
HOURLY_WEIGHTS: dict[int, float] = {
    # UTC  CDT        weight
    0: 1.5017,   # 07pm
    1: 1.7977,   # 08pm
    2: 1.7652,   # 09pm
    3: 1.4649,   # 10pm
    4: 1.0443,   # 11pm
    5: 0.5912,   # 12am
    6: 0.5177,   # 01am
    7: 0.4483,   # 02am
    8: 0.2057,   # 03am
    9: 0.1227,   # 04am
    10: 0.0674,  # 05am
    11: 0.1043,  # 06am
    12: 0.2207,  # 07am
    13: 0.5591,  # 08am
    14: 0.9703,  # 09am
    15: 1.3490,  # 10am
    16: 1.4556,  # 11am
    17: 1.6174,  # 12pm
    18: 1.6171,  # 01pm
    19: 1.3447,  # 02pm
    20: 1.2891,  # 03pm
    21: 1.2937,  # 04pm
    22: 1.2338,  # 05pm
    23: 1.4184,  # 06pm
}

assert set(HOURLY_WEIGHTS) == set(range(24)), "Profile must have 24 UTC hours"
assert round(sum(HOURLY_WEIGHTS.values()), 4) == 24.0, "Profile mean must be 1.0"

HOURLY_PROFILE: list[float] = [HOURLY_WEIGHTS[h] for h in range(24)]


# ── Public API ────────────────────────────────────────────────────────────────

def effective_hours(start: datetime, end: datetime) -> float:
    """Activity-weighted hours ∫h(t)dt over the interval [start, end].

    Walks hour-by-hour in UTC, weighting each segment by HOURLY_PROFILE.
    A quiet 3am hour (weight ≈ 0.05) counts far less than a noon hour
    (weight ≈ 1.35) when estimating how many tweets are coming.

    Both datetimes must be timezone-aware (or naive UTC).
    """
    if end <= start:
        return 0.0

    # Normalise to UTC-aware
    def _to_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    s = _to_utc(start)
    e = _to_utc(end)

    result = 0.0
    t = s

    while t < e:
        h = t.hour
        # Next UTC hour boundary
        next_t = (t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        seg_end = min(next_t, e)
        seg_hours = (seg_end - t).total_seconds() / 3600.0
        result += HOURLY_PROFILE[h] * seg_hours
        t = seg_end

    return round(result, 4)


def activity_weight_now(now: datetime | None = None) -> float:
    """Relative activity multiplier at the given moment (default: now UTC).

    Returns a value around 1.0 on average. Above 1.0 = active period;
    below 1.0 = quiet period.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    h = now.astimezone(timezone.utc).hour
    return HOURLY_PROFILE[h]


def expected_effective_remaining(now: datetime, close: datetime) -> float:
    """Convenience: effective_hours from now until close."""
    return effective_hours(now, close)
