"""Compare current activity weights with XTracker timestamp distribution.

Fetches recent @elonmusk posts from XTracker, bins parseable createdAt values
by UTC hour, normalises the hourly distribution to mean=1.0, and prints a
review-only replacement dict. This script does not modify activity_profile.py.

Usage:
    python3 backend/scripts/calibrate_activity_profile.py
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.xtracker_count import _is_countable_post
from backend.engine.activity_profile import HOURLY_PROFILE

BASE_URL = "https://xtracker.polymarket.com/api"
DEFAULT_DAYS = 30
DEFAULT_SLUG = "elonmusk"
CHUNK_DAYS = 7
TIMEOUT_SECONDS = 20.0


def parse_timestamp(post: dict[str, Any]) -> tuple[datetime | None, str | None]:
    """Parse XTracker post timestamp and return the field used."""
    for field in ("createdAt", "created_at", "timestamp", "date", "publishedAt", "time"):
        value = post.get(field)
        if value is None or value == "":
            continue
        if isinstance(value, int | float):
            ts = value / 1000 if value > 1e10 else value
            return datetime.fromtimestamp(ts, tz=timezone.utc), field
        if isinstance(value, str):
            try:
                dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None, field
            return dt.astimezone(timezone.utc), field
    return None, None


async def fetch_window(
    client: httpx.AsyncClient,
    slug: str,
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    """Fetch raw XTracker posts for one time window."""
    params = {
        "startDate": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDate": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    response = await client.get(f"{BASE_URL}/users/{slug}/posts", params=params)
    response.raise_for_status()
    payload = response.json()
    if not payload.get("success"):
        print(
            f"WARNING: XTracker success=false for "
            f"{start.isoformat()} -> {end.isoformat()}"
        )
        return []
    posts = payload.get("data", [])
    if not isinstance(posts, list):
        print("WARNING: XTracker response data is not a list")
        return []
    return posts


async def fetch_recent_posts(slug: str, days: int) -> list[dict[str, Any]]:
    """Fetch recent posts in chunks to keep each XTracker request bounded."""
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days)
    windows: list[tuple[datetime, datetime]] = []
    cursor = start

    while cursor < now:
        window_end = min(cursor + timedelta(days=CHUNK_DAYS), now)
        windows.append((cursor, window_end))
        cursor = window_end

    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
        chunks = await asyncio.gather(
            *(fetch_window(client, slug, window_start, window_end)
              for window_start, window_end in windows)
        )

    return [post for chunk in chunks for post in chunk]


def compute_hourly_weights(
    posts: list[dict[str, Any]],
) -> tuple[list[int], list[float], dict[str, Any]]:
    """Build UTC hour counts and normalised weights from XTracker posts."""
    counts = [0 for _ in range(24)]
    field_counts: Counter[str] = Counter()
    unparseable = 0
    excluded = 0

    for post in posts:
        if not _is_countable_post(post):
            excluded += 1
            continue

        timestamp, field = parse_timestamp(post)
        if timestamp is None:
            unparseable += 1
            if field:
                field_counts[field] += 1
            continue
        field_counts[field or "unknown"] += 1
        counts[timestamp.hour] += 1

    total = sum(counts)
    if total == 0:
        raise ValueError("No countable posts with parseable timestamps found.")

    mean_count = total / 24.0
    weights = [round(count / mean_count, 4) for count in counts]
    stats = {
        "raw_posts": len(posts),
        "countable_posts": total,
        "excluded_posts": excluded,
        "unparseable_timestamps": unparseable,
        "timestamp_fields": dict(field_counts),
    }
    return counts, weights, stats


def cdt_label(utc_hour: int) -> str:
    """Return fixed CDT hour label for a UTC hour."""
    cdt_hour = (utc_hour - 5) % 24
    suffix = "am" if cdt_hour < 12 else "pm"
    hour_12 = cdt_hour % 12 or 12
    return f"{hour_12:02d}{suffix}"


def diff_percent(current: float, new: float) -> float:
    """Percent difference from current to new weight."""
    if current == 0:
        return float("inf") if new else 0.0
    return ((new - current) / current) * 100.0


def print_report(
    counts: list[int],
    new_weights: list[float],
    stats: dict[str, Any],
    slug: str,
    days: int,
) -> None:
    """Print calibration diagnostics and replacement dict."""
    print("Activity Profile Calibration")
    print("=" * 80)
    print(f"slug={slug} days={days}")
    print(f"raw_posts={stats['raw_posts']}")
    print(f"countable_posts={stats['countable_posts']}")
    print(f"excluded_posts={stats['excluded_posts']}")
    print(f"unparseable_timestamps={stats['unparseable_timestamps']}")
    print(f"timestamp_fields={stats['timestamp_fields']}")

    if not stats["timestamp_fields"].get("createdAt"):
        print("WARNING: XTracker did not return parseable createdAt timestamps.")
    if stats["unparseable_timestamps"]:
        print("WARNING: Some XTracker timestamps could not be parsed.")

    print("\nUTC | CDT  | count | current_weight | new_weight | diff_%")
    print("-" * 80)
    rows: list[tuple[int, float, float, float]] = []
    for hour in range(24):
        current = HOURLY_PROFILE[hour]
        new = new_weights[hour]
        diff = diff_percent(current, new)
        rows.append((hour, current, new, diff))
        print(
            f"{hour:>3} | {cdt_label(hour):>4} | {counts[hour]:>5} | "
            f"{current:>14.4f} | {new:>10.4f} | {diff:>+7.1f}%"
        )

    print("\nTop-3 hour differences above 20%:")
    large_diffs = [row for row in rows if abs(row[3]) > 20.0]
    for hour, current, new, diff in sorted(
        large_diffs,
        key=lambda row: abs(row[3]),
        reverse=True,
    )[:3]:
        print(
            f"  UTC {hour:02d} ({cdt_label(hour)}): "
            f"current={current:.4f}, new={new:.4f}, diff={diff:+.1f}%"
        )
    if not large_diffs:
        print("  None")

    print("\nReplacement candidate for activity_profile.py:")
    print("HOURLY_WEIGHTS: dict[int, float] = {")
    for hour, weight in enumerate(new_weights):
        print(f"    {hour:2d}: {weight:.4f},  # {cdt_label(hour)}")
    print("}")
    print(f"\n# Verify: mean={sum(new_weights) / 24.0:.4f}, sum={sum(new_weights):.4f}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Calibrate hourly activity weights from XTracker timestamps."
    )
    parser.add_argument("--slug", default=DEFAULT_SLUG, help="XTracker user slug")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="Lookback days")
    args = parser.parse_args()

    posts = asyncio.run(fetch_recent_posts(args.slug, args.days))
    counts, weights, stats = compute_hourly_weights(posts)
    print_report(counts, weights, stats, args.slug, args.days)


if __name__ == "__main__":
    main()
