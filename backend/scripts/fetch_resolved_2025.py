"""Print 2025 resolved Musk bracket windows from Polymarket Gamma API.

The script is read-only: it prints ready-to-review ``HISTORICAL_WINDOWS``
entries and does not mutate ``backend/data/historical_rates.py``.

Usage:
    python3 backend/scripts/fetch_resolved_2025.py
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

GAMMA_EVENTS_URL = "https://gamma-api.polymarket.com/events"
TAG_SLUG = "elon-musk"
PAGE_LIMIT = 200
REQUEST_TIMEOUT = 20.0

START_BOUND = datetime(2025, 4, 7, tzinfo=timezone.utc)
END_BOUND = datetime(2026, 1, 1, tzinfo=timezone.utc)
MIN_WINDOW_HOURS = 40.0
MAX_WINDOW_HOURS = 200.0
ALLOWED_WINDOW_HOURS = {48.0, 72.0, 168.0, 192.0}

SKIP_TITLE_PHRASES = (
    "25+ times",
    "35+ times",
    "more than day before",
    "than day before",
)


@dataclass(frozen=True)
class ResolvedWindow:
    midpoint: int
    window_hours: float
    start: datetime
    end: datetime


def _warn(message: str) -> None:
    print(f"WARNING: {message}", file=sys.stderr)


def _parse_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None

    value = raw.strip()
    if value.endswith("Z"):
        value = f"{value[:-1]}+00:00"

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_bracket(question: str) -> tuple[int, int | None] | None:
    q = question.lower()
    match = re.search(r"(\d+)[–\-](\d+)\s+times", q)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"between (\d+) and (\d+)\s+times", q)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"less than (\d+)\s+times", q)
    if match:
        return 0, int(match.group(1)) - 1
    match = re.search(r"(\d+) or more times", q)
    if match:
        return int(match.group(1)), None
    match = re.search(r"(\d+)\+\s+times", q)
    if match:
        return int(match.group(1)), None
    return None


def _is_count_event(title: str) -> bool:
    text = title.lower()
    return "tweet" in text or ("post" in text and ("elon" in text or "musk" in text))


def _should_skip_title(title: str) -> bool:
    text = title.lower()
    return any(phrase in text for phrase in SKIP_TITLE_PHRASES)


def _winner_is_yes(market: dict[str, Any]) -> bool:
    winner = market.get("winner")
    if isinstance(winner, str) and winner.strip().upper() == "YES":
        return True

    return _yes_resolution_price(market.get("outcomePrices")) >= 0.95


def _yes_resolution_price(raw: object) -> float:
    try:
        prices = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(prices, list) or not prices:
            return 0.0
        return float(prices[0])
    except (TypeError, ValueError, json.JSONDecodeError):
        return 0.0


def _midpoint(bracket_min: int, bracket_max: int | None) -> int:
    if bracket_max is None:
        return int(bracket_min * 1.25)
    return (bracket_min + bracket_max) // 2


def _canonical_window_hours(start: datetime, end: datetime) -> float | None:
    date_hours = float((end.date() - start.date()).days * 24)
    if date_hours in ALLOWED_WINDOW_HOURS:
        return date_hours
    return None


def _event_label(event: dict[str, Any]) -> str:
    title = event.get("title")
    slug = event.get("slug")
    if isinstance(title, str) and title:
        return title
    if isinstance(slug, str) and slug:
        return slug
    return "<unknown event>"


def _extract_resolved_window(event: dict[str, Any]) -> ResolvedWindow | None:
    title = str(event.get("title") or "")
    if not _is_count_event(title) or _should_skip_title(title):
        return None

    start = _parse_datetime(event.get("startDate"))
    end = _parse_datetime(event.get("endDate"))
    if start is None or end is None:
        return None
    if start < START_BOUND or end > END_BOUND:
        return None

    window_hours = (end - start).total_seconds() / 3600.0
    if not (MIN_WINDOW_HOURS <= window_hours <= MAX_WINDOW_HOURS):
        return None
    canonical_window_hours = _canonical_window_hours(start, end)
    if canonical_window_hours is None:
        return None

    markets = event.get("markets")
    if not isinstance(markets, list):
        return None

    yes_markets = [
        market
        for market in markets
        if isinstance(market, dict) and _winner_is_yes(market)
    ]
    if not yes_markets:
        _warn(f"no YES winner for {_event_label(event)}")
        return None

    for market in yes_markets:
        question = market.get("question")
        if not isinstance(question, str):
            continue
        bracket = _parse_bracket(question)
        if bracket is None:
            continue
        bracket_min, bracket_max = bracket
        return ResolvedWindow(
            midpoint=_midpoint(bracket_min, bracket_max),
            window_hours=canonical_window_hours,
            start=start,
            end=end,
        )

    _warn(f"YES winner bracket could not be parsed for {_event_label(event)}")
    return None


async def _fetch_events() -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    offset = 0

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        while True:
            response = await client.get(
                GAMMA_EVENTS_URL,
                params={
                    "tag_slug": TAG_SLUG,
                    "closed": "true",
                    "limit": PAGE_LIMIT,
                    "offset": offset,
                },
            )
            response.raise_for_status()
            batch = response.json()
            if not isinstance(batch, list) or not batch:
                break

            events.extend(event for event in batch if isinstance(event, dict))
            # Gamma currently caps this endpoint below the requested limit, so
            # advance by the returned page size and continue until an empty page.
            offset += len(batch)

    return events


def _format_window(window: ResolvedWindow) -> str:
    start_label = window.start.strftime("%Y-%m-%d")
    end_label = (window.end - timedelta(days=1)).strftime("%Y-%m-%d")
    return (
        f"({window.midpoint}, {window.window_hours:.1f}),  "
        f"# {start_label} – {end_label}"
    )


async def main_async() -> None:
    events = await _fetch_events()
    windows = [
        window
        for event in events
        if (window := _extract_resolved_window(event)) is not None
    ]
    windows.sort(key=lambda window: (window.start, window.end, window.midpoint))

    for window in windows:
        print(_format_window(window))


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
