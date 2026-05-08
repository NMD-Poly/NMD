"""XTracker (Polymarket's official X tracker) tweet source.

REST API — no scraping, no auth required for public endpoints.

Base URL: https://xtracker.polymarket.com/api
Endpoint: GET /users/elonmusk/posts?startDate=<ISO>&endDate=<ISO>

Latency: ~3-5 min behind real-time (XTracker polling cadence).
Retweets are excluded from the feed (content starts with "RT @").
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import ClassVar

import httpx

from backend.data.tweet_sources import Tweet, register

logger = logging.getLogger(__name__)

BASE_URL = "https://xtracker.polymarket.com/api"
HANDLE = "elonmusk"
REQUEST_TIMEOUT = 15.0
LOOKBACK_HOURS = 24


def _tweet_url(platform_id: str) -> str:
    return f"https://x.com/{HANDLE}/status/{platform_id}"


def _fetch_posts(start: datetime, end: datetime) -> list[Tweet]:
    url = f"{BASE_URL}/users/{HANDLE}/posts"
    params = {
        "startDate": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDate": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    now = datetime.now(timezone.utc)

    with httpx.Client(timeout=REQUEST_TIMEOUT) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()

    payload = resp.json()
    if not payload.get("success"):
        logger.warning("XTracker returned success=false")
        return []

    out: list[Tweet] = []
    for raw in payload.get("data", []):
        content: str = raw.get("content") or ""
        if content.startswith("RT @"):
            continue

        platform_id: str = raw.get("platformId") or ""
        created_raw: str = raw.get("createdAt") or ""
        if not content or not platform_id or not created_raw:
            continue

        try:
            ts = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
        except ValueError:
            logger.debug("XTracker: could not parse timestamp %s", created_raw)
            continue

        out.append(Tweet(
            id=platform_id,
            text=content,
            timestamp=ts,
            url=_tweet_url(platform_id),
            source="xtracker",
            fetched_at=now,
            stale=False,
        ))

    return out


class XTrackerSource:
    """Official Polymarket XTracker REST source for @elonmusk posts."""

    name: ClassVar[str] = "xtracker"
    enabled: bool = True

    def fetch(self) -> list[Tweet]:
        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=LOOKBACK_HOURS)
        try:
            tweets = _fetch_posts(start, now)
            logger.info("XTracker: fetched %d original tweets", len(tweets))
            return tweets
        except Exception as exc:
            logger.warning("XTracker fetch failed: %s", exc)
            return []


register(XTrackerSource())
