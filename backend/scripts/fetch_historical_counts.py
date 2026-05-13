"""Fetch historical XTracker counts for resolved Musk bracket periods.

Prints ready-to-review add_resolved_market() calls without mutating
backend.data.historical_rates.RESOLVED_MARKETS.

Usage:
    python3 backend/scripts/fetch_historical_counts.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.xtracker_count import debug_count

SLUG = "elonmusk"
PERIOD_DAYS = 7
PERIODS: tuple[tuple[str, str, str, str], ...] = (
    (
        "2026-04-07",
        "2026-04-14",
        "2026-04-07T00:00:00Z",
        "2026-04-14T00:00:00Z",
    ),
    (
        "2026-04-14",
        "2026-04-21",
        "2026-04-14T00:00:00Z",
        "2026-04-21T00:00:00Z",
    ),
    (
        "2026-04-21",
        "2026-04-28",
        "2026-04-21T00:00:00Z",
        "2026-04-28T00:00:00Z",
    ),
    (
        "2026-04-28",
        "2026-05-05",
        "2026-04-28T00:00:00Z",
        "2026-05-05T00:00:00Z",
    ),
    (
        "2026-05-05",
        "2026-05-12",
        "2026-05-05T00:00:00Z",
        "2026-05-12T00:00:00Z",
    ),
)


async def fetch_period(
    label_start: str,
    label_end: str,
    request_start: str,
    request_end: str,
) -> dict[str, Any]:
    """Run the existing XTracker debug count for one period."""
    result = await debug_count(SLUG, request_start, request_end)
    return {
        "start_date": label_start,
        "end_date": label_end,
        "raw_count": result["raw_count"],
        "countable_count": result["countable_count"],
    }


def print_summary(results: list[dict[str, Any]]) -> None:
    """Print manual historical_rates.py snippets for reviewed periods."""
    print("\nResolved market templates")
    print("=" * 80)
    for result in results:
        period = f"{result['start_date']} -> {result['end_date']}"
        countable_count = result["countable_count"]
        print(
            f"[{period}] raw={result['raw_count']} "
            f"countable={countable_count}"
        )
        print(
            f"-> add_resolved_market("
            f"period_days={PERIOD_DAYS}, "
            f"bracket_min=?, "
            f"bracket_max=?, "
            f"actual_count={countable_count}, "
            f"resolved_yes=???"
            f")"
        )
        print("   # resolved_yes must be set manually after Polymarket check")


async def main_async() -> None:
    results = await asyncio.gather(
        *(fetch_period(*period) for period in PERIODS)
    )
    print_summary(list(results))


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
