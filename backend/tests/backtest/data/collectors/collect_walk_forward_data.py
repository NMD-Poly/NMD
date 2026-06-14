"""Collect offline fixtures for the count-signal walk-forward backtest.

The backtest must stay offline. This collector performs one networked prep step
and writes a JSON fixture with real resolved markets, real tweet timestamps,
and hourly CLOB prices.

Data principles:
  - market windows/outcomes come from resolved Gamma markets;
  - tweets are real timestamps from XTracker and/or local musk_tweets.csv;
  - no synthetic tweet interpolation from final*fraction.

Usage:
    PYTHONPATH=. python3 -m backend.tests.backtest.data.collectors.collect_walk_forward_data
"""
from __future__ import annotations

import asyncio
import bisect
import csv
import json
import logging
import sys
from dataclasses import dataclass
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
    _legacy_parse_bracket,
    _parse_period_start,
    _parse_prices,
    _parse_utc_datetime,
    fetch_closed_event_markets,
    fetch_closed_markets,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_CLOB = "https://clob.polymarket.com"
_STORE = Path(__file__).resolve().parents[1] / "store"
_OUT = _STORE / "walk_forward_markets.json"
_CSV = ROOT / "data" / "musk_tweets.csv"
_FIDELITY_MINUTES = 60
_WIN_PRICE_THRESHOLD = 0.98
_SLEEP_SECONDS = 0.12
_MAX_PAGES = 10


@dataclass(frozen=True)
class CsvTweet:
    ts: datetime
    tweet_id: str
    text_prefix: str


@dataclass(frozen=True)
class CandidateMarket:
    question: str
    slug: str
    period_start: datetime
    period_end: datetime
    bracket: tuple[int, int | None]
    token_id: str
    resolved_yes: bool
    outcome_prices: tuple[float, float]


@dataclass(frozen=True)
class WindowStats:
    key: str
    bracket_count: int
    winner_count: int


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


def _looks_artificial_tweet_id(raw: object) -> bool:
    return str(raw or "").startswith("cmock")


def _normalise_xtracker_tweets(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for post in posts:
        post_id = post.get("id") or post.get("postId") or post.get("tweetId") or ""
        if _looks_artificial_tweet_id(post_id):
            continue
        if not _is_countable_post(post):
            continue
        ts = _post_ts(post)
        if ts is None:
            continue
        text = post.get("text") or post.get("content") or ""
        rows.append(
            {
                "id": str(post_id),
                "ts": ts.isoformat(),
                "utc_hour": ts.hour,
                "text_prefix": str(text)[:60],
            }
        )
    rows.sort(key=lambda item: item["ts"])
    return rows


def _parse_bool(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "t", "yes", "y"}


def _parse_csv_datetime(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_countable_csv_row(row: dict[str, str]) -> bool:
    if _parse_bool(row.get("isReply")):
        return False
    if (row.get("inReplyToId") or "").strip():
        return False
    if (row.get("inReplyToUserId") or "").strip():
        return False
    return True


def _load_csv_tweets() -> list[CsvTweet]:
    if not _CSV.exists():
        logger.warning("CSV tweet source not found: %s", _CSV)
        return []

    rows: list[CsvTweet] = []
    with _CSV.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if not _is_countable_csv_row(row):
                continue
            ts = _parse_csv_datetime(row.get("createdAt", ""))
            if ts is None:
                continue
            text = (row.get("fullText") or "")[:60]
            rows.append(CsvTweet(ts=ts, tweet_id=str(row.get("id") or ""), text_prefix=text))

    rows.sort(key=lambda item: item.ts)
    logger.info("CSV tweets loaded: %d", len(rows))
    return rows


def _slice_csv_tweets(
    csv_rows: list[CsvTweet],
    period_start: datetime,
    period_end: datetime,
) -> list[dict[str, Any]]:
    if not csv_rows:
        return []
    ts_index = [row.ts for row in csv_rows]
    left = bisect.bisect_left(ts_index, period_start)
    right = bisect.bisect_right(ts_index, period_end)

    out: list[dict[str, Any]] = []
    for row in csv_rows[left:right]:
        out.append(
            {
                "id": row.tweet_id,
                "ts": row.ts.isoformat(),
                "utc_hour": row.ts.hour,
                "text_prefix": row.text_prefix,
            }
        )
    return out


def _candidate_market(raw: dict[str, Any]) -> CandidateMarket | None:
    question = str(raw.get("question") or "")
    if "tweet" not in question.lower() and "post" not in question.lower():
        return None

    slug = str(raw.get("slug") or "")
    if slug.startswith("arch-"):
        return None

    end_dt = _parse_utc_datetime(raw.get("endDate") or raw.get("endDateIso"))
    if end_dt is None:
        return None

    start_dt = _period_start_from_question(question, end_dt)
    if start_dt is None or start_dt >= end_dt:
        start_dt = _parse_utc_datetime(raw.get("startDate") or raw.get("startDateIso"))
    if start_dt is None or start_dt >= end_dt:
        return None

    bracket = _parse_market_bracket(question)
    token_id = _first_yes_token(raw)
    prices = _parse_prices(raw.get("outcomePrices"))
    if bracket is None or token_id is None or prices is None:
        return None

    return CandidateMarket(
        question=question,
        slug=slug,
        period_start=start_dt,
        period_end=end_dt,
        bracket=bracket,
        token_id=token_id,
        resolved_yes=prices[0] >= _WIN_PRICE_THRESHOLD,
        outcome_prices=(round(prices[0], 6), round(prices[1], 6)),
    )


def _window_key(start: datetime, end: datetime) -> tuple[str, str]:
    return start.isoformat(), end.isoformat()


def _bracket_sort_key(bracket: tuple[int, int | None]) -> tuple[int, int]:
    lo, hi = bracket
    return lo, 10**9 if hi is None else hi


def _collect_windows(raw_markets: list[dict[str, Any]]) -> tuple[list[list[CandidateMarket]], dict[str, int]]:
    grouped: dict[tuple[str, str], dict[tuple[int, int | None], CandidateMarket]] = {}

    for raw in raw_markets:
        market = _candidate_market(raw)
        if market is None:
            continue

        window = grouped.setdefault(
            _window_key(market.period_start, market.period_end),
            {},
        )
        existing = window.get(market.bracket)
        if existing is None:
            window[market.bracket] = market
            continue

        # Keep deterministic choice for duplicate bracket rows.
        if market.resolved_yes and not existing.resolved_yes:
            window[market.bracket] = market

    selected: list[list[CandidateMarket]] = []
    with_winner = 0
    with_exact_winner = 0

    for markets_by_bracket in grouped.values():
        markets = sorted(markets_by_bracket.values(), key=lambda m: _bracket_sort_key(m.bracket))
        winners = sum(1 for market in markets if market.resolved_yes)
        if winners > 0:
            with_winner += 1
        if winners == 1:
            with_exact_winner += 1
            selected.append(markets)

    selected.sort(key=lambda rows: rows[0].period_start)
    stats = {
        "windows_total": len(grouped),
        "windows_with_winner": with_winner,
        "windows_with_exactly_one_winner": with_exact_winner,
    }
    return selected, stats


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
    try:
        response = await client.get(f"{_CLOB}/prices-history", params=params)
        response.raise_for_status()
        history = response.json().get("history", [])
    except (httpx.RequestError, httpx.TimeoutException, httpx.HTTPStatusError):
        return []

    cleaned: list[dict[str, float | int]] = []
    for row in history:
        try:
            cleaned.append({"t": int(row["t"]), "p": round(float(row["p"]), 6)})
        except (KeyError, TypeError, ValueError):
            continue
    return cleaned


async def _tweets_for_window(
    start: datetime,
    end: datetime,
    csv_rows: list[CsvTweet],
    csv_max_ts: datetime | None,
) -> tuple[list[dict[str, Any]], str]:
    try:
        posts = await fetch_tweet_details(start, end)
        tweets = _normalise_xtracker_tweets(posts)
    except (httpx.RequestError, httpx.TimeoutException, json.JSONDecodeError):
        tweets = []

    if tweets:
        return tweets, "xtracker"

    if csv_rows and csv_max_ts is not None and end <= csv_max_ts:
        csv_tweets = _slice_csv_tweets(csv_rows, start, end)
        if csv_tweets:
            return csv_tweets, "musk_tweets_csv"

    return [], "unavailable"


async def collect() -> dict[str, Any]:
    logger.info("Fetching resolved markets from Gamma...")
    closed_markets = await fetch_closed_markets()
    series_markets = await fetch_closed_event_markets({"series_slug": ELON_TWEETS_SERIES_SLUG})
    raw_markets = [*closed_markets, *series_markets]

    windows, window_stats = _collect_windows(raw_markets)
    logger.info(
        "Windows: total=%d | winner>=1=%d | winner==1=%d",
        window_stats["windows_total"],
        window_stats["windows_with_winner"],
        window_stats["windows_with_exactly_one_winner"],
    )

    csv_rows = _load_csv_tweets()
    csv_max_ts = csv_rows[-1].ts if csv_rows else None

    output_markets: list[dict[str, Any]] = []
    skipped_tweets = 0
    skipped_prices = 0

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        for markets in windows:
            start = markets[0].period_start
            end = markets[0].period_end
            period_label = f"{start.date()}_{end.date()}"
            logger.info("Collecting %s (%d brackets)", period_label, len(markets))

            tweets, tweet_source = await _tweets_for_window(start, end, csv_rows, csv_max_ts)
            if not tweets:
                skipped_tweets += 1
                logger.warning("Skip %s: tweets unavailable", period_label)
                continue

            brackets: list[dict[str, Any]] = []
            for market in markets:
                try:
                    history = await _fetch_price_history(client, market.token_id, start, end)
                except (httpx.RequestError, httpx.TimeoutException, json.JSONDecodeError) as exc:
                    logger.warning("Price fetch failed: %s | %s", market.slug, exc)
                    history = []
                await asyncio.sleep(_SLEEP_SECONDS)

                if not history:
                    continue
                lo, hi = market.bracket
                brackets.append(
                    {
                        "question": market.question,
                        "slug": market.slug,
                        "bracket": [lo, hi],
                        "token_id": market.token_id,
                        "resolved_yes": market.resolved_yes,
                        "outcome_prices": [market.outcome_prices[0], market.outcome_prices[1]],
                        "price_history": history,
                    }
                )

            winner_count = sum(1 for item in brackets if item["resolved_yes"])
            if len(brackets) < 2 or winner_count != 1:
                skipped_prices += 1
                logger.warning(
                    "Skip %s: brackets=%d winner_count=%d after price fetch",
                    period_label,
                    len(brackets),
                    winner_count,
                )
                continue

            output_markets.append(
                {
                    "id": f"{period_label}_{int(start.timestamp())}",
                    "period_start": start.isoformat(),
                    "period_end": end.isoformat(),
                    "tweet_source": tweet_source,
                    "price_source": "clob_prices_history_hourly_yes_p",
                    "tweet_count": len(tweets),
                    "tweets": tweets,
                    "brackets": sorted(
                        brackets,
                        key=lambda item: _bracket_sort_key((item["bracket"][0], item["bracket"][1])),
                    ),
                }
            )

    output_markets.sort(key=lambda item: item["period_start"])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "events": (
                "Gamma /markets tag_slug=elon-musk closed=true + "
                f"/events series_slug={ELON_TWEETS_SERIES_SLUG} closed=true"
            ),
            "prices": "CLOB /prices-history fidelity=60",
            "tweets": "XTracker /users/elonmusk/posts with fallback data/musk_tweets.csv",
        },
        "stats": {
            **window_stats,
            "windows_collected": len(output_markets),
            "windows_skipped_no_tweets": skipped_tweets,
            "windows_skipped_price_or_winner_mismatch": skipped_prices,
            "target_note": "N is the factual number of collected resolved windows",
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
