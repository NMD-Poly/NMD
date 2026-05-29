"""Compute XTracker/Polymarket count ratios for resolved Musk count markets.

Usage:
    python3 backend/scripts/xtracker_ratio.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from dateutil import parser as dateparser

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Prevent imported project modules from configuring INFO logging; this script's
# stdout should stay as the calibration table.
logging.getLogger().addHandler(logging.NullHandler())

from backend.data.polymarket import GAMMA_API, REQUEST_TIMEOUT
from backend.data.xtracker_count import fetch_tweet_count
from backend.routes.count_signals import _parse_bracket, _parse_period_start

LIMIT = 100
MAX_PAGES = 10
WIN_PRICE_THRESHOLD = 0.98
XTRACKER_TIMEOUT = "XTRACKER_TIMEOUT"
ELON_TWEETS_SERIES_SLUG = "elon-tweets"
SAMPLE_FROM = datetime(2026, 4, 1, tzinfo=timezone.utc)
SAMPLE_TO = datetime(2026, 6, 1, tzinfo=timezone.utc)

MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True)
class RatioCandidate:
    period_start: datetime
    period_end: datetime
    bracket_won: str
    midpoint: float


@dataclass(frozen=True)
class RatioRow:
    period: str
    bracket_won: str
    midpoint: float
    xtracker: int | None
    ratio: float | None
    status: str | None = None


def _parse_prices(raw: object) -> tuple[float, float] | None:
    try:
        prices = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(prices, list) or len(prices) < 2:
            return None
        return float(prices[0]), float(prices[1])
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def _parse_utc_datetime(value: object) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed_dt = dateparser.parse(value)
            if parsed_dt is None:
                return None
            parsed = parsed_dt
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_count_market(question: str) -> bool:
    q = question.lower()
    return "tweet" in q or "post" in q


def _format_bracket(bracket_min: int, bracket_max: int | None) -> str:
    if bracket_max is None:
        return f"{bracket_min}+"
    if bracket_min == 0:
        return f"<{bracket_max + 1}"
    return f"{bracket_min}-{bracket_max}"


def _midpoint(bracket_min: int, bracket_max: int | None) -> float | None:
    if bracket_max is None:
        return None
    return (bracket_min + bracket_max) / 2.0


def _month_pattern() -> str:
    return "|".join(MONTHS)


def _parse_period_range_from_text(text: str, close_dt: datetime) -> datetime | None:
    month = _month_pattern()
    pattern = (
        rf"(?P<start_month>{month})\s+"
        r"(?P<start_day>\d{1,2})\s*"
        r"(?:-|–)\s*"
        rf"(?:(?P<end_month>{month})\s+)?"
        r"(?P<end_day>\d{1,2})"
    )
    import re

    match = re.search(pattern, text, flags=re.IGNORECASE)
    if match is None:
        return None

    year = close_dt.year
    start_month = match.group("start_month")
    start_day = match.group("start_day")
    parsed = dateparser.parse(f"{start_month} {start_day}, {year}")
    if parsed is None:
        return None

    start = parsed.replace(tzinfo=timezone.utc)
    if start > close_dt:
        start = start.replace(year=start.year - 1)
    return start


def _period_start_from_market(raw: dict[str, Any], close_dt: datetime) -> datetime | None:
    question = str(raw.get("question") or "")
    texts = [question]
    events = raw.get("events")
    if isinstance(events, list) and events:
        event = events[0]
        texts.extend(
            str(event.get(key) or "")
            for key in ("title", "slug")
            if event.get(key)
        )

    try:
        return _parse_period_start(question, close_dt)
    except ValueError:
        pass

    for text in texts:
        parsed = _parse_period_range_from_text(text, close_dt)
        if parsed is not None:
            return parsed

    start_raw = raw.get("startDate") or raw.get("startDateIso")
    return _parse_utc_datetime(start_raw)


def _candidate_from_market(raw: dict[str, Any]) -> RatioCandidate | None:
    question = str(raw.get("question") or "")
    if not question or not _is_count_market(question):
        return None

    prices = _parse_prices(raw.get("outcomePrices"))
    if prices is None or prices[0] < WIN_PRICE_THRESHOLD:
        return None

    close_dt = _parse_utc_datetime(raw.get("endDate") or raw.get("endDateIso"))
    if close_dt is None:
        return None

    period_start = _period_start_from_market(raw, close_dt)
    if period_start is None or period_start >= close_dt:
        return None
    if period_start < SAMPLE_FROM or period_start >= SAMPLE_TO:
        return None

    try:
        bracket_min, bracket_max = _parse_bracket(question)
    except ValueError:
        bracket = _legacy_parse_bracket(question)
        if bracket is None:
            return None
        bracket_min, bracket_max = bracket

    midpoint = _midpoint(bracket_min, bracket_max)
    if midpoint is None or midpoint <= 0:
        return None

    return RatioCandidate(
        period_start=period_start,
        period_end=close_dt,
        bracket_won=_format_bracket(bracket_min, bracket_max),
        midpoint=midpoint,
    )


def _legacy_parse_bracket(question: str) -> tuple[int, int | None] | None:
    import re

    q = question.lower()
    match = re.search(r"between\s+(\d+)\s+and\s+(\d+)\s+times", q)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"(\d+)\s*(?:-|–)\s*(\d+)\s+times", q)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"less than\s+(\d+)\s+times", q)
    if match:
        return 0, int(match.group(1)) - 1
    match = re.search(r"(\d+)\s+or more\s+times", q)
    if match:
        return int(match.group(1)), None
    match = re.search(r"(\d+)\+\s+times", q)
    if match:
        return int(match.group(1)), None
    return None


def _dedupe_candidates(candidates: list[RatioCandidate]) -> list[RatioCandidate]:
    seen: set[tuple[str, str]] = set()
    deduped: list[RatioCandidate] = []
    for candidate in candidates:
        key = (candidate.period_start.isoformat(), candidate.bracket_won)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(candidate)
    return deduped


async def fetch_closed_markets() -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        markets: list[dict[str, Any]] = []
        for page in range(MAX_PAGES):
            params = {
                "closed": "true",
                "tag_slug": "elon-musk",
                "limit": LIMIT,
                "offset": page * LIMIT,
                "order": "updatedAt",
                "ascending": "false",
            }
            response = await client.get(f"{GAMMA_API}/markets", params=params)
            response.raise_for_status()
            batch = response.json()
            if not isinstance(batch, list) or not batch:
                break
            markets.extend(batch)
            if len(batch) < LIMIT:
                break
        return markets


def _flatten_event_markets(events: list[Any]) -> list[dict[str, Any]]:
    markets: list[dict[str, Any]] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        raw_markets = event.get("markets")
        if not isinstance(raw_markets, list):
            continue
        event_context = {
            "title": event.get("title"),
            "slug": event.get("slug"),
            "startDate": event.get("startDate"),
            "endDate": event.get("endDate"),
        }
        for market in raw_markets:
            if not isinstance(market, dict):
                continue
            merged = dict(market)
            merged.setdefault("endDate", event.get("endDate"))
            merged.setdefault("startDate", event.get("startDate"))
            merged["events"] = [event_context]
            markets.append(merged)
    return markets


async def fetch_closed_event_markets(
    extra_params: dict[str, str],
) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        markets: list[dict[str, Any]] = []
        for page in range(MAX_PAGES):
            params = {
                "closed": "true",
                "limit": LIMIT,
                "offset": page * LIMIT,
                "order": "updatedAt",
                "ascending": "false",
            }
            params.update(extra_params)
            response = await client.get(f"{GAMMA_API}/events", params=params)
            response.raise_for_status()
            batch = response.json()
            if not isinstance(batch, list) or not batch:
                break

            markets.extend(_flatten_event_markets(batch))

            if len(batch) < LIMIT:
                break
        return markets


async def fetch_ratio_row(candidate: RatioCandidate) -> RatioRow:
    period = _format_period(candidate.period_start, candidate.period_end)
    try:
        xtracker_count = await fetch_tweet_count(
            candidate.period_start,
            candidate.period_end,
        )
    except httpx.TimeoutException:
        return RatioRow(
            period=period,
            bracket_won=candidate.bracket_won,
            midpoint=candidate.midpoint,
            xtracker=None,
            ratio=None,
            status=XTRACKER_TIMEOUT,
        )
    except httpx.RequestError as exc:
        return RatioRow(
            period=period,
            bracket_won=candidate.bracket_won,
            midpoint=candidate.midpoint,
            xtracker=None,
            ratio=None,
            status=f"XTRACKER_ERROR:{exc.__class__.__name__}",
        )

    return RatioRow(
        period=period,
        bracket_won=candidate.bracket_won,
        midpoint=candidate.midpoint,
        xtracker=xtracker_count,
        ratio=xtracker_count / candidate.midpoint,
    )


async def collect_ratio_rows(candidates: list[RatioCandidate]) -> list[RatioRow]:
    rows: list[RatioRow] = []
    for candidate in candidates:
        rows.append(await fetch_ratio_row(candidate))
    return rows


def _format_period(start: datetime, end: datetime) -> str:
    def fmt(dt: datetime) -> str:
        return f"{dt.strftime('%b')} {dt.day}"

    if start.year != end.year:
        return f"{fmt(start)} {start.year}-{fmt(end)} {end.year}"
    return f"{fmt(start)}-{fmt(end)}"


def format_report(rows: list[RatioRow]) -> str:
    lines = [
        "| period | bracket_won | midpoint | xtracker | ratio |",
        "|---|---|---:|---:|---:|",
    ]
    for row in rows:
        xtracker = row.status if row.status else str(row.xtracker)
        ratio = "-" if row.ratio is None else f"{row.ratio:.3f}"
        lines.append(
            f"| {row.period} | {row.bracket_won} | {row.midpoint:.1f} | "
            f"{xtracker} | {ratio} |"
        )

    ratios = [row.ratio for row in rows if row.ratio is not None]
    if not ratios:
        lines.extend(
            [
                "",
                "Median ratio:  n/a",
                "Mean ratio:    n/a",
                "Suggested XTRACKER_CORRECTION = 1/median = n/a",
                "N samples: 0",
            ]
        )
        return "\n".join(lines)

    median_ratio = statistics.median(ratios)
    mean_ratio = statistics.mean(ratios)
    correction = f"{1 / median_ratio:.3f}" if median_ratio > 0 else "n/a"
    lines.extend(
        [
            "",
            f"Median ratio:  {median_ratio:.3f}",
            f"Mean ratio:    {mean_ratio:.3f}",
            f"Suggested XTRACKER_CORRECTION = 1/median = {correction}",
            f"N samples: {len(ratios)}",
        ]
    )
    return "\n".join(lines)


async def main_async() -> None:
    markets = await fetch_closed_markets()
    event_markets = await fetch_closed_event_markets(
        {"series_slug": ELON_TWEETS_SERIES_SLUG}
    )
    candidates = _dedupe_candidates(
        [
            candidate
            for market in [*markets, *event_markets]
            if (candidate := _candidate_from_market(market)) is not None
        ]
    )
    candidates.sort(key=lambda item: item.period_start)
    rows = await collect_ratio_rows(candidates)
    print(format_report(rows))


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
