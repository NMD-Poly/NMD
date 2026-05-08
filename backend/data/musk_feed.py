"""Musk-tweet aggregator — thin wrapper over the pluggable source registry.

Strategy reference: STRATEGY.md §6.

Historically this module hard-coded the xcancel + nitter scrapers. The
implementation moved to `backend/data/tweet_sources/` so new APIs (X official,
webhook, etc.) can be added by dropping in a new module. This file remains for
two reasons:

  1. It owns the **DuckDB cache** layer (15-minute TTL, stale-fallback).
  2. It is imported as `from backend.data.musk_feed import fetch_musk_tweets`
     in `backend/routes/tweets.py` and from a few tests. Keeping the surface
     intact avoids touching every consumer.
"""

from __future__ import annotations

import logging
from dataclasses import replace as dc_replace
from datetime import datetime, timezone

import duckdb

from backend.data.tweet_sources import Tweet, fetch_all_enabled

logger = logging.getLogger(__name__)

CACHE_TTL_MINUTES = 15

__all__ = ["Tweet", "fetch_musk_tweets"]


def _cache_is_fresh(db: duckdb.DuckDBPyConnection) -> bool:
    try:
        row = db.execute("SELECT MAX(fetched_at) FROM tweets").fetchone()
        if not row or row[0] is None:
            return False
        last_fetch = row[0]
        if not isinstance(last_fetch, datetime):
            last_fetch = datetime.fromisoformat(str(last_fetch))
        if last_fetch.tzinfo is None:
            last_fetch = last_fetch.replace(tzinfo=timezone.utc)
        age_minutes = (datetime.now(timezone.utc) - last_fetch).total_seconds() / 60
        return age_minutes < CACHE_TTL_MINUTES
    except Exception:
        return False


def _load_cache(db: duckdb.DuckDBPyConnection) -> list[Tweet]:
    try:
        rows = db.execute(
            "SELECT id, text, timestamp, url, source, fetched_at, stale "
            "FROM tweets ORDER BY timestamp DESC LIMIT 50"
        ).fetchall()
        return [
            Tweet(
                id=r[0],
                text=r[1],
                timestamp=r[2] if isinstance(r[2], datetime)
                          else datetime.fromisoformat(str(r[2])),
                url=r[3] or "",
                source=r[4] or "",
                fetched_at=r[5] if isinstance(r[5], datetime)
                            else datetime.fromisoformat(str(r[5])),
                stale=bool(r[6]),
            )
            for r in rows
        ]
    except Exception as exc:
        logger.warning("Cache load failed: %s", exc)
        return []


def _ensure_table(db: duckdb.DuckDBPyConnection) -> None:
    """Create the tweets table on demand. Migrations may not have run yet."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS tweets (
            id          TEXT PRIMARY KEY,
            text        TEXT NOT NULL,
            timestamp   TIMESTAMP NOT NULL,
            url         TEXT,
            source      TEXT,
            fetched_at  TIMESTAMP NOT NULL,
            stale       BOOLEAN DEFAULT FALSE
        )
    """)


def _write_cache(db: duckdb.DuckDBPyConnection, tweets: list[Tweet]) -> None:
    if not tweets:
        return
    try:
        _ensure_table(db)
        db.executemany(
            """
            INSERT INTO tweets (id, text, timestamp, url, source, fetched_at, stale)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (id) DO UPDATE SET fetched_at = EXCLUDED.fetched_at
            """,
            [
                (t.id, t.text, t.timestamp, t.url, t.source, t.fetched_at, t.stale)
                for t in tweets
            ],
        )
    except Exception as exc:
        logger.warning("Cache write failed: %s", exc)


def fetch_musk_tweets(db: duckdb.DuckDBPyConnection) -> list[Tweet]:
    """Return the most recent Musk tweets across all enabled sources.

    Behavior:
      * If the DuckDB cache has a row younger than `CACHE_TTL_MINUTES`, return
        cached rows (no network).
      * Otherwise call every enabled source via the registry and persist the
        union to DuckDB.
      * If every source fails AND the cache has rows, return the cached rows
        with `stale=True`.
      * If every source fails AND the cache is empty, return `[]`.

    Never raises.
    """
    _ensure_table(db)

    if _cache_is_fresh(db):
        logger.debug("Cache fresh — returning cached tweets")
        return _load_cache(db)

    fresh = fetch_all_enabled()

    if not fresh:
        logger.warning("All tweet sources returned empty — falling back to cache")
        return [dc_replace(t, stale=True) for t in _load_cache(db)]

    _write_cache(db, fresh)
    return fresh
