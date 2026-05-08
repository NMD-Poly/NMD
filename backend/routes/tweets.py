"""Tweet feed endpoint."""

import asyncio
import logging
from dataclasses import asdict

from fastapi import APIRouter, Depends, Query
import duckdb

from backend.data.musk_feed import fetch_musk_tweets, Tweet
from backend.db import get_db

logger = logging.getLogger(__name__)
router = APIRouter()


def _tweet_to_dict(t: Tweet) -> dict:
    d = asdict(t)
    d["timestamp"] = t.timestamp.isoformat()
    d["fetched_at"] = t.fetched_at.isoformat()
    return d


@router.get("/tweets/latest")
async def get_latest_tweets(
    limit: int = Query(default=20, ge=1, le=100),
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> list[dict]:
    """Return the most recent Musk tweets (cached, 15-min TTL)."""
    tweets = await asyncio.get_event_loop().run_in_executor(
        None, fetch_musk_tweets, db
    )
    return [_tweet_to_dict(t) for t in tweets[:limit]]
