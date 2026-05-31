"""Collect resolved Musk tweet-count markets from Gamma into JSON registry.

This script is read-only against external APIs. It discovers closed Musk events
from Gamma and writes a structured market registry to ``data/raw``.

Usage:
    python3 -m backend.scripts.collect_market_history
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.scripts.fetch_resolved_2025 import (
    _fetch_events,
    _is_count_event,
    _parse_bracket,
    _parse_datetime,
    _winner_is_yes,
)

START_BOUND = datetime(2025, 4, 1, tzinfo=timezone.utc)
OUT_PATH = Path("data/raw/market_registry.json")

logger = logging.getLogger(__name__)


def _parse_outcome_prices(raw: object) -> list[float] | None:
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return None

    if not isinstance(parsed, list) or not parsed:
        return None

    out: list[float] = []
    for item in parsed:
        try:
            out.append(float(item))
        except (TypeError, ValueError):
            return None
    return out


def _parse_yes_token_id(raw: object) -> str | None:
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return None

    if not isinstance(parsed, list) or not parsed:
        return None
    return str(parsed[0])


async def main_async() -> int:
    now_utc = datetime.now(timezone.utc)
    events = await _fetch_events()

    skipped_event_not_count = 0
    skipped_event_no_dates = 0
    skipped_event_outside_range = 0
    skipped_event_no_markets = 0
    skipped_market_no_question = 0
    skipped_market_no_bracket = 0
    skipped_market_no_token = 0
    skipped_market_no_outcome_prices = 0

    records: list[dict[str, Any]] = []

    for event in events:
        title = str(event.get("title") or "")
        if not _is_count_event(title):
            skipped_event_not_count += 1
            continue

        window_start = _parse_datetime(event.get("startDate"))
        window_end = _parse_datetime(event.get("endDate"))
        if window_start is None or window_end is None:
            skipped_event_no_dates += 1
            continue

        if window_start < START_BOUND or window_end > now_utc:
            skipped_event_outside_range += 1
            continue

        markets = event.get("markets")
        if not isinstance(markets, list) or not markets:
            skipped_event_no_markets += 1
            continue

        window_hours = round((window_end - window_start).total_seconds() / 3600.0, 6)
        event_id = event.get("id")

        for market in markets:
            if not isinstance(market, dict):
                continue

            question = market.get("question")
            if not isinstance(question, str) or not question.strip():
                skipped_market_no_question += 1
                continue

            bracket = _parse_bracket(question)
            if bracket is None:
                skipped_market_no_bracket += 1
                continue

            token_id = _parse_yes_token_id(market.get("clobTokenIds"))
            if token_id is None:
                skipped_market_no_token += 1
                continue

            outcome_prices = _parse_outcome_prices(market.get("outcomePrices"))
            if outcome_prices is None:
                skipped_market_no_outcome_prices += 1
                continue

            records.append(
                {
                    "event_id": event_id,
                    "title": title,
                    "question": question,
                    "token_id": token_id,
                    "window_start": window_start.isoformat(),
                    "window_end": window_end.isoformat(),
                    "window_hours": window_hours,
                    "bracket": [bracket[0], bracket[1]],
                    "winner_yes": bool(_winner_is_yes(market)),
                    "outcome_prices": outcome_prices,
                }
            )

    records.sort(
        key=lambda row: (
            row["window_start"],
            str(row["event_id"]),
            row["bracket"][0],
            10**9 if row["bracket"][1] is None else row["bracket"][1],
        )
    )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(records, ensure_ascii=False, indent=2))

    if records:
        first_start = records[0]["window_start"]
        last_end = max(row["window_end"] for row in records)
    else:
        first_start = "-"
        last_end = "-"

    logger.info("Collected market rows: %d", len(records))
    logger.info("Skipped events (not count): %d", skipped_event_not_count)
    logger.info("Skipped events (missing dates): %d", skipped_event_no_dates)
    logger.info("Skipped events (outside range): %d", skipped_event_outside_range)
    logger.info("Skipped events (no markets): %d", skipped_event_no_markets)
    logger.info("Skipped markets (no question): %d", skipped_market_no_question)
    logger.info("Skipped markets (no bracket): %d", skipped_market_no_bracket)
    logger.info("Skipped markets (no token): %d", skipped_market_no_token)
    logger.info("Skipped markets (no outcome prices): %d", skipped_market_no_outcome_prices)
    logger.info("Date bounds requested: %s .. %s", START_BOUND.isoformat(), now_utc.isoformat())
    logger.info("Date range collected: %s .. %s", first_start, last_end)
    logger.info("Wrote: %s", OUT_PATH)
    return len(records)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
