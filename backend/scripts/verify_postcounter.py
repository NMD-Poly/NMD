"""Verify whether len(/posts) matches official XTracker Post Counter for resolved markets.

Read-only script:
- loads resolved Elon tweet-count markets from Gamma API;
- maps each resolved event to XTracker tracking period by market slug;
- computes api_count=len(/users/elonmusk/posts data), rt_count, midpoint ratio;
- prints a table for >=10 resolved windows plus summary stats.

Usage:
    python3 backend/scripts/verify_postcounter.py
"""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.xtracker_count import fetch_tweet_details
from backend.scripts.xtracker_ratio import (
    ELON_TWEETS_SERIES_SLUG,
    _candidate_from_market,
    fetch_closed_event_markets,
)

XTRACKER_API = "https://xtracker.polymarket.com/api"
MIN_ROWS = 10
MAX_ROWS = 20
REQUEST_TIMEOUT = 20.0
REPLY_META_FIELDS = {
    "isReply",
    "replyToPostId",
    "reply_to_post_id",
    "inReplyToUserId",
    "in_reply_to_user_id",
}


@dataclass(frozen=True)
class MarketWindow:
    event_slug: str
    period_start: datetime
    period_end: datetime
    bracket_won: str
    midpoint: float


@dataclass(frozen=True)
class VerifyRow:
    event_slug: str
    period: str
    bracket_won: str
    midpoint: float
    api_count: int
    official_count: int | None
    rt_count: int
    probable_reply_like_count: int
    ratio: float


def _parse_utc_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    value = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_period(start: datetime, end: datetime) -> str:
    return (
        f"{start.strftime('%Y-%m-%d %H:%M')} -> "
        f"{end.strftime('%Y-%m-%d %H:%M')} UTC"
    )


def _post_content(post: dict[str, Any]) -> str:
    raw = post.get("content")
    if not isinstance(raw, str):
        raw = post.get("text") if isinstance(post.get("text"), str) else ""
    return raw.strip()


def _is_rt(content: str) -> bool:
    return content.startswith("RT @")


def _is_probable_reply_like(content: str) -> bool:
    # Reply metadata is absent in live /posts payloads; this is a heuristic only.
    return bool(content) and content.lstrip().startswith("@")


def _slug_from_market_link(link: str) -> str | None:
    if "/event/" not in link:
        return None
    return link.rstrip("/").split("/event/")[-1] or None


def _event_slug_from_market(raw_market: dict[str, Any]) -> str | None:
    events = raw_market.get("events")
    if isinstance(events, list) and events:
        event = events[0]
        if isinstance(event, dict):
            slug = event.get("slug")
            if isinstance(slug, str) and slug:
                return slug

    raw_slug = raw_market.get("slug")
    if not isinstance(raw_slug, str) or not raw_slug:
        return None

    # Bracket slug example:
    # elon-musk-of-tweets-may-22-may-29-180-199 -> event slug without bracket tail.
    parts = raw_slug.split("-")
    if len(parts) >= 3 and parts[-1].isdigit() and parts[-2].isdigit():
        return "-".join(parts[:-2])
    return raw_slug


def _dedupe_windows_by_event(windows: list[MarketWindow]) -> list[MarketWindow]:
    by_slug: dict[str, MarketWindow] = {}
    for window in windows:
        current = by_slug.get(window.event_slug)
        if current is None:
            by_slug[window.event_slug] = window
            continue
        if window.period_end > current.period_end:
            by_slug[window.event_slug] = window
    return sorted(by_slug.values(), key=lambda item: item.period_start, reverse=True)


def _build_market_windows(markets: list[dict[str, Any]]) -> list[MarketWindow]:
    windows: list[MarketWindow] = []
    for market in markets:
        candidate = _candidate_from_market(market)
        if candidate is None:
            continue
        event_slug = _event_slug_from_market(market)
        if not event_slug:
            continue
        windows.append(
            MarketWindow(
                event_slug=event_slug,
                period_start=candidate.period_start,
                period_end=candidate.period_end,
                bracket_won=candidate.bracket_won,
                midpoint=float(candidate.midpoint),
            )
        )
    return _dedupe_windows_by_event(windows)


async def _fetch_trackings_by_event_slug() -> dict[str, list[dict[str, Any]]]:
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        response = await client.get(
            f"{XTRACKER_API}/users/elonmusk/trackings",
            params={"activeOnly": "false"},
        )
        response.raise_for_status()
        payload = response.json()

    raw = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        return {}

    grouped: dict[str, list[dict[str, Any]]] = {}
    for tracking in raw:
        if not isinstance(tracking, dict):
            continue
        link = tracking.get("marketLink")
        if not isinstance(link, str) or not link:
            continue
        event_slug = _slug_from_market_link(link)
        if not event_slug:
            continue
        grouped.setdefault(event_slug, []).append(tracking)
    return grouped


async def _fetch_official_total(tracking_id: str) -> int | None:
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        response = await client.get(
            f"{XTRACKER_API}/trackings/{tracking_id}",
            params={"includeStats": "true"},
        )
        response.raise_for_status()
        payload = response.json()

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return None
    stats = data.get("stats")
    if not isinstance(stats, dict):
        return None
    total = stats.get("total")
    try:
        return int(total) if total is not None else None
    except (TypeError, ValueError):
        return None


def _pick_tracking_for_window(
    window: MarketWindow,
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not candidates:
        return None

    best: dict[str, Any] | None = None
    best_score: float | None = None
    for tracking in candidates:
        end = _parse_utc_datetime(tracking.get("endDate"))
        if end is None:
            continue
        score = abs((end - window.period_end).total_seconds())
        if best is None or best_score is None or score < best_score:
            best = tracking
            best_score = score

    if best is None:
        return None
    if best_score is not None and best_score > 2 * 24 * 3600:
        return None
    return best


async def _build_row(
    window: MarketWindow,
    tracking: dict[str, Any],
) -> tuple[VerifyRow | None, set[str], bool]:
    tracking_start = _parse_utc_datetime(tracking.get("startDate"))
    tracking_end = _parse_utc_datetime(tracking.get("endDate"))
    if tracking_start is None or tracking_end is None:
        return None, set(), False

    posts = await fetch_tweet_details(tracking_start, tracking_end)
    if not posts:
        return None, set(), False

    keys_seen: set[str] = set()
    reply_metadata_seen = False
    rt_count = 0
    probable_reply_like_count = 0

    for post in posts:
        keys_seen.update(str(key) for key in post.keys())
        if any(field in post for field in REPLY_META_FIELDS):
            reply_metadata_seen = True

        content = _post_content(post)
        if _is_rt(content):
            rt_count += 1
            continue
        if _is_probable_reply_like(content):
            probable_reply_like_count += 1

    api_count = len(posts)
    midpoint = window.midpoint
    ratio = api_count / midpoint if midpoint > 0 else 0.0
    tracking_id = tracking.get("id")
    official_count = None
    if isinstance(tracking_id, str) and tracking_id:
        try:
            official_count = await _fetch_official_total(tracking_id)
        except (httpx.RequestError, httpx.TimeoutException):
            official_count = None

    return (
        VerifyRow(
            event_slug=window.event_slug,
            period=_format_period(tracking_start, tracking_end),
            bracket_won=window.bracket_won,
            midpoint=midpoint,
            api_count=api_count,
            official_count=official_count,
            rt_count=rt_count,
            probable_reply_like_count=probable_reply_like_count,
            ratio=ratio,
        ),
        keys_seen,
        reply_metadata_seen,
    )


def _format_table(rows: list[VerifyRow]) -> str:
    lines = [
        "| event_slug | period | bracket_won | midpoint | api_count | rt_count | official_counter | api_eq_official | ratio | probable_reply_like |",
        "|---|---|---|---:|---:|---:|---:|:---:|---:|---:|",
    ]
    for row in rows:
        official = "-" if row.official_count is None else str(row.official_count)
        equal = "-"
        if row.official_count is not None:
            equal = "Y" if row.official_count == row.api_count else "N"
        lines.append(
            f"| {row.event_slug} | {row.period} | {row.bracket_won} | {row.midpoint:.1f} | "
            f"{row.api_count} | {row.rt_count} | {official} | {equal} | {row.ratio:.3f} | "
            f"{row.probable_reply_like_count} |"
        )
    return "\n".join(lines)


async def main_async() -> None:
    resolved_markets = await fetch_closed_event_markets(
        {"series_slug": ELON_TWEETS_SERIES_SLUG}
    )
    windows = _build_market_windows(resolved_markets)
    trackings_by_slug = await _fetch_trackings_by_event_slug()

    rows: list[VerifyRow] = []
    all_keys: set[str] = set()
    reply_metadata_present = False

    for window in windows:
        tracking = _pick_tracking_for_window(
            window,
            trackings_by_slug.get(window.event_slug, []),
        )
        if tracking is None:
            continue

        try:
            row, keys_seen, metadata_seen = await _build_row(window, tracking)
        except (httpx.RequestError, httpx.TimeoutException, json.JSONDecodeError):
            continue
        if row is None:
            continue

        rows.append(row)
        all_keys.update(keys_seen)
        reply_metadata_present = reply_metadata_present or metadata_seen
        if len(rows) >= MAX_ROWS:
            break

    if len(rows) < MIN_ROWS:
        raise RuntimeError(
            f"Not enough resolved windows with tracking matches: {len(rows)} < {MIN_ROWS}"
        )

    ratios = [row.ratio for row in rows]
    median_ratio = statistics.median(ratios)
    mean_ratio = statistics.mean(ratios)
    probable_reply_like_total = sum(row.probable_reply_like_count for row in rows)
    probable_reply_like_windows = sum(
        1 for row in rows if row.probable_reply_like_count > 0
    )
    eq_checks = [row for row in rows if row.official_count is not None]
    eq_hits = sum(1 for row in eq_checks if row.official_count == row.api_count)

    print(_format_table(rows))
    print("")
    print(f"Rows: {len(rows)}")
    print(f"Median ratio (api_count / midpoint): {median_ratio:.3f}")
    print(f"Mean ratio (api_count / midpoint): {mean_ratio:.3f}")
    print(f"RT total: {sum(row.rt_count for row in rows)}")
    print(
        "Reply metadata fields present in payload: "
        f"{'yes' if reply_metadata_present else 'no'}"
    )
    print(
        "Probable reply-like non-RT posts (heuristic content.startswith('@')): "
        f"{probable_reply_like_total} across {probable_reply_like_windows}/{len(rows)} windows"
    )
    print(
        "Official Post Counter checks (stats.total vs len(posts)): "
        f"{eq_hits}/{len(eq_checks)} exact matches"
    )
    print(f"Observed post keys: {', '.join(sorted(all_keys))}")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
