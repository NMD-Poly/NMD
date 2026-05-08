"""Nitter / xcancel public-aggregator tweet source.

Refactored from the original `backend/data/musk_feed.py`. Implements the
`TweetSource` Protocol from `backend.data.tweet_sources` and self-registers
on import.

Two mirrors are tried in priority order; the first non-empty response wins.
On total failure the source returns `[]` and lets the registry move on.
"""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timezone
from typing import ClassVar

import httpx
from bs4 import BeautifulSoup

from backend.data.tweet_sources import Tweet, register

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 10.0
MIN_REQUEST_INTERVAL_S = 30  # per-domain throttle (respects robots.txt spirit)

MIRRORS = [
    ("xcancel", "https://xcancel.com/elonmusk"),
    ("nitter", "https://nitter.net/elonmusk"),
]


def _tweet_id(text: str, timestamp: datetime) -> str:
    raw = f"{text.strip()}{timestamp.isoformat()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _parse(html: str, source_label: str, base_url: str) -> list[Tweet]:
    """Extract tweets from Nitter-compatible HTML."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[Tweet] = []
    now = datetime.now(timezone.utc)

    for item in soup.select(".timeline-item"):
        if item.select_one(".retweet-header"):
            continue
        content_el = item.select_one(".tweet-content")
        date_el = item.select_one(".tweet-date a")
        link_el = item.select_one(".tweet-link")
        if not content_el or not date_el:
            continue

        text = content_el.get_text(separator=" ", strip=True)
        raw_title = date_el.get("title", "")
        href = link_el.get("href", "") if link_el else ""
        if not text or not raw_title:
            continue

        try:
            dt_str = raw_title.replace(" · ", " ").replace(" UTC", "+00:00")
            ts = datetime.strptime(dt_str, "%b %d, %Y %I:%M %p%z")
        except ValueError:
            logger.debug("Could not parse Nitter timestamp: %s", raw_title)
            continue

        url = base_url.rstrip("/") + href if href.startswith("/") else href
        out.append(Tweet(
            id=_tweet_id(text, ts),
            text=text,
            timestamp=ts,
            url=url,
            source=source_label,
            fetched_at=now,
            stale=False,
        ))

    return out


class NitterSource:
    """Public aggregator scraper. Used as the always-on baseline source."""

    name: ClassVar[str] = "nitter"
    enabled: bool = True

    _last_request_at: float = 0.0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < MIN_REQUEST_INTERVAL_S:
            time.sleep(MIN_REQUEST_INTERVAL_S - elapsed)
        self._last_request_at = time.monotonic()

    def _scrape(self, label: str, url: str) -> list[Tweet]:
        self._throttle()
        try:
            with httpx.Client(timeout=REQUEST_TIMEOUT, follow_redirects=True) as client:
                resp = client.get(
                    url,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; research-bot/1.0)"},
                )
                resp.raise_for_status()
            tweets = _parse(resp.text, label, url)
            logger.info("Scraped %d tweets from %s", len(tweets), label)
            return tweets
        except Exception as exc:
            logger.warning("Nitter mirror %s failed: %s", label, exc)
            return []

    def fetch(self) -> list[Tweet]:
        """Try mirrors in order, return on first non-empty response."""
        for label, url in MIRRORS:
            tweets = self._scrape(label, url)
            if tweets:
                return tweets
        return []


# Self-registration at import time.
register(NitterSource())
