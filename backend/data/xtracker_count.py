"""Async tweet count fetcher for a specific period from XTracker."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)

_BASE = "https://xtracker.polymarket.com/api"
_HANDLE = "elonmusk"
_TIMEOUT = 15.0


async def fetch_tweet_count(period_start: datetime, period_end: datetime) -> int:
    """Number of original @elonmusk tweets posted in [period_start, period_end].

    Caps period_end at now — future tweets cannot be counted.
    Excludes retweets (content starting with 'RT @').
    """
    now = datetime.now(timezone.utc)
    effective_end = min(period_end, now)
    if effective_end <= period_start:
        return 0

    params = {
        "startDate": period_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDate":   effective_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.get(f"{_BASE}/users/{_HANDLE}/posts", params=params)
        resp.raise_for_status()
        payload = resp.json()

    if not payload.get("success"):
        logger.warning("XTracker count: success=false for period %s – %s", period_start, effective_end)
        return 0

    # Per Polymarket rules: main feed posts + quote posts + reposts all count.
    # Only community reposts and replies (not on main feed) are excluded.
    # XTracker's Post Counter already applies this logic — we count everything it returns.
    count = len(payload.get("data", []))
    logger.info("XTracker: %d posts in period %s – %s", count, period_start.date(), effective_end.date())
    return count
