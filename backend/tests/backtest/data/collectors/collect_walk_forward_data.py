"""Collect offline fixtures for the count-signal walk-forward backtest.

The backtest itself must not call external APIs. This collector is a deliberate
one-shot data-prep tool that writes a compact JSON fixture with:
  - all bracket markets for resolved Elon tweet-count events,
  - CLOB hourly YES-price history for each bracket token,
  - XTracker tweet timestamps for the same event window.

Usage:
    PYTHONPATH=. python3 -m backend.tests.backtest.data.collectors.collect_walk_forward_data
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.polymarket import REQUEST_TIMEOUT
from backend.data.xtracker_count import _is_countable_post, fetch_tweet_details
from backend.routes.count_signals import _parse_bracket
from backend.scripts.xtracker_ratio import (
    ELON_TWEETS_SERIES_SLUG,
    SAMPLE_FROM,
    SAMPLE_TO,
    _legacy_parse_bracket,
    _parse_period_start,
    _parse_prices,
    _parse_utc_datetime,
    fetch_closed_event_markets,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_CLOB = "https://clob.polymarket.com"
_STORE = Path(__file__).resolve().parents[1] / "store"
_OUT = _STORE / "walk_forward_markets.json"
_FIDELITY_MINUTES = 60
_WIN_PRICE_THRESHOLD = 0.98
_SLEEP_SECONDS = 0.20


def _first_yes_token(raw: dict[str, Any]) -> str | None:
    raw_ids = raw.get("clobTokenIds") or []
    try:
        ids = json.loads(raw_ids) if isinstance(raw_ids, str) else raw_ids
    except json.JSONDecodeError:
        return None
    if not isinstance(ids, list) or not ids:
        return None
    return str(ids[0])


def _parse_market_bracket(question: str) -> tuple[int, int | None] | None:
    try:
        return _parse_bracket(question)
    except ValueError:
        return _legacy_parse_bracket(question)


def _period_start_from_question(question: str, end_dt: datetime) -> datetime | None:
    try:
        return _parse_period_start(question, end_dt)
    except ValueError:
        return None


def _post_ts(post: dict[str, Any]) -> datetime | None:
    for key in ("createdAt", "created_at", "timestamp", "date", "publishedAt", "time"):
        raw = post.get(key)
        if raw is None:
            continue
        if isinstance(raw, (int, float)):
            seconds = raw / 1000 if raw > 1e10 else raw
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        if isinstance(raw, str):
            try:
                parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            if parsed.tzinfo:
                return parsed.astimezone(timezone.utc)
            return parsed.replace(tzinfo=timezone.utc)
    return None


def _normalise_tweets(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for post in posts:
        if not _is_countable_post(post):
            continue
        ts = _post_ts(post)
        if ts is None:
            continue
        text = post.get("text") or post.get("content") or ""
        rows.append(
            {
                "id": str(post.get("id") or post.get("postId") or post.get("tweetId") or ""),
                "ts": ts.isoformat(),
                "utc_hour": ts.hour,
                "text_prefix": str(text)[:60],
            }
        )
    rows.sort(key=lambda item: item["ts"])
    return rows


async def _fetch_price_history(
    client: httpx.AsyncClient,
    token_id: str,
    start: datetime,
    end: datetime,
) -> list[dict[str, float | int]]:
    params = {
        "market": token_id,
        "startTs": int(start.timestamp()),
        "endTs": int(end.timestamp()),
        "fidelity": _FIDELITY_MINUTES,
    }
    response = await client.get(f"{_CLOB}/prices-history", params=params)
    response.raise_for_status()
    history = response.json().get("history", [])
    cleaned: list[dict[str, float | int]] = []
    for row in history:
        try:
            cleaned.append({"t": int(row["t"]), "p": round(float(row["p"]), 6)})
        except (KeyError, TypeError, ValueError):
            continue
    return cleaned


def _candidate_market(raw: dict[str, Any]) -> dict[str, Any] | None:
    question = str(raw.get("question") or "")
    if "tweet" not in question.lower() and "post" not in question.lower():
        return None

    end_dt = _parse_utc_datetime(raw.get("endDate") or raw.get("endDateIso"))
    if end_dt is None:
        return None
    start_dt = _period_start_from_question(question, end_dt)
    if start_dt is None or not (SAMPLE_FROM <= start_dt < SAMPLE_TO):
        return None

    bracket = _parse_market_bracket(question)
    token_id = _first_yes_token(raw)
    prices = _parse_prices(raw.get("outcomePrices"))
    if bracket is None or token_id is None or prices is None:
        return None

    return {
        "question": question,
        "slug": raw.get("slug"),
        "period_start": start_dt,
        "period_end": end_dt,
        "bracket": bracket,
        "token_id": token_id,
        "resolved_yes": prices[0] >= _WIN_PRICE_THRESHOLD,
        "outcome_prices": [round(prices[0], 6), round(prices[1], 6)],
    }


async def collect() -> dict[str, Any]:
    raw_markets = await fetch_closed_event_markets({"series_slug": ELON_TWEETS_SERIES_SLUG})
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}

    for raw in raw_markets:
        market = _candidate_market(raw)
        if market is None:
            continue
        key = (market["period_start"].isoformat(), market["period_end"].isoformat())
        grouped.setdefault(key, []).append(market)

    groups = [
        markets
        for markets in grouped.values()
        if any(m["resolved_yes"] for m in markets)
    ]
    groups.sort(key=lambda items: items[0]["period_start"])
    logger.info("Found %d resolved tweet-count event windows", len(groups))

    output_markets: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        for markets in groups:
            start = markets[0]["period_start"]
            end = markets[0]["period_end"]
            period_label = f"{start.date()}_{end.date()}"
            logger.info("Collecting %s (%d brackets)", period_label, len(markets))

            posts = await fetch_tweet_details(start, end)
            tweets = _normalise_tweets(posts)

            brackets: list[dict[str, Any]] = []
            for market in sorted(
                markets,
                key=lambda item: (item["bracket"][0], item["bracket"][1] or 10**9),
            ):
                history = await _fetch_price_history(client, market["token_id"], start, end)
                await asyncio.sleep(_SLEEP_SECONDS)
                if not history:
                    logger.warning("No price history for %s", market["question"])
                    continue
                lo, hi = market["bracket"]
                brackets.append(
                    {
                        "question": market["question"],
                        "slug": market["slug"],
                        "bracket": [lo, hi],
                        "token_id": market["token_id"],
                        "resolved_yes": market["resolved_yes"],
                        "outcome_prices": market["outcome_prices"],
                        "price_history": history,
                    }
                )

            if brackets:
                output_markets.append(
                    {
                        "id": period_label,
                        "period_start": start.isoformat(),
                        "period_end": end.isoformat(),
                        "tweet_source": "xtracker",
                        "price_source": "clob_prices_history_hourly_yes_p",
                        "tweet_count": len(tweets),
                        "tweets": tweets,
                        "brackets": brackets,
                    }
                )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "events": f"Gamma /events series_slug={ELON_TWEETS_SERIES_SLUG}",
            "prices": "CLOB /prices-history fidelity=60",
            "tweets": "XTracker /users/elonmusk/posts",
            "sample_from": SAMPLE_FROM.isoformat(),
            "sample_to": SAMPLE_TO.isoformat(),
        },
        "markets": output_markets,
    }


async def main_async() -> None:
    data = await collect()
    _STORE.mkdir(parents=True, exist_ok=True)
    _OUT.write_text(json.dumps(data, indent=2))
    logger.info("Saved %d markets to %s", len(data["markets"]), _OUT)


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
