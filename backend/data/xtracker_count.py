"""Async tweet count fetcher for a specific period from XTracker."""
from __future__ import annotations

import logging
from datetime import datetime, time, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_BASE = "https://xtracker.polymarket.com/api"
_HANDLE = "elonmusk"
_TIMEOUT = 15.0

# DATA-04 (2026-05-31):
# Honest walk-forward replay selected correction=0.932 by lower Brier_model
# vs 1.0 on the same fixture. Keep a single source of truth here.
TWEET_COUNT_CORRECTION: float = 0.932


def _parse_debug_datetime(value: str | datetime, *, is_end: bool) -> datetime:
    """Parse a debug date/datetime into UTC.

    Date-only end values include the whole day so "2026-05-12" becomes
    "2026-05-12T23:59:59Z".
    """
    if isinstance(value, datetime):
        dt = value
    else:
        raw = value.strip()
        if "T" not in raw and len(raw) == 10:
            parsed_date = datetime.fromisoformat(raw).date()
            dt = datetime.combine(
                parsed_date,
                time(23, 59, 59) if is_end else time(0, 0, 0),
            )
        else:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_countable_post(post: dict[str, Any]) -> bool:
    """Return True if this post counts per Polymarket tweet-count rules.

    Polymarket counts: original posts, quote tweets, and reposts shown in feed.
    Does NOT count: direct replies.

    XTracker may already filter these before returning data — this function
    is a defensive layer. When in doubt we include (avoid undercounting).
    """
    # Standard replies: only exclude when fields unambiguously say so.
    # We check multiple possible field names XTracker might use.
    if post.get("isReply") is True:
        return False
    if post.get("replyToPostId") or post.get("reply_to_post_id"):
        return False
    reply_user = post.get("in_reply_to_user_id") or post.get("inReplyToUserId")
    if reply_user is not None:
        return False
    return True


def apply_count_correction(
    raw_count: int,
    correction: float = TWEET_COUNT_CORRECTION,
) -> int:
    """Apply calibrated correction to a non-negative raw tweet count."""
    return max(0, int(round(max(0, raw_count) * correction)))


async def fetch_tweet_count(period_start: datetime, period_end: datetime) -> int:
    """Number of countable @elonmusk posts in [period_start, period_end].

    Caps period_end at now — future tweets cannot be counted.
    Applies _is_countable_post() filter and logs raw vs filtered counts
    so discrepancies (replies slipping through XTracker) are visible.
    """
    now = datetime.now(timezone.utc)
    effective_end = min(period_end, now)
    if effective_end <= period_start:
        return 0

    params = {
        "startDate": period_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDate":   effective_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.get(f"{_BASE}/users/{_HANDLE}/posts", params=params)
        resp.raise_for_status()
        payload = resp.json()

    if not payload.get("success"):
        logger.warning("XTracker count: success=false for period %s – %s", period_start, effective_end)
        return 0

    posts: list[dict[str, Any]] = payload.get("data", [])

    # Log the schema of the first post once at DEBUG so we can verify field names
    if posts and logger.isEnabledFor(logging.DEBUG):
        logger.debug("XTracker post fields: %s", list(posts[0].keys()))

    raw_count = len(posts)
    countable = [p for p in posts if _is_countable_post(p)]
    filtered_count = len(countable)

    if filtered_count != raw_count:
        logger.warning(
            "XTracker filter: %d raw → %d countable (%d replies/RTs excluded) | %s – %s",
            raw_count, filtered_count, raw_count - filtered_count,
            period_start.date(), effective_end.date(),
        )
    else:
        logger.info(
            "XTracker: %d posts (no filter delta) | %s – %s",
            filtered_count, period_start.date(), effective_end.date(),
        )

    return filtered_count


async def debug_count(
    slug: str,
    start_date: str | datetime,
    end_date: str | datetime,
) -> dict[str, Any]:
    """Print debug information for an XTracker post-count request.

    Example:
        await debug_count("elonmusk", "2026-05-05", "2026-05-12")
    """
    start_dt = _parse_debug_datetime(start_date, is_end=False)
    end_dt = _parse_debug_datetime(end_date, is_end=True)
    if end_dt <= start_dt:
        raise ValueError("end_date must be after start_date")

    params = {
        "startDate": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDate": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    url = f"{_BASE}/users/{slug}/posts"

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        request = client.build_request("GET", url, params=params)
        print(f"XTracker URL: {request.url}")
        print("Filter params:")
        print("  tweet_type: not set")
        print(f"  since: {params['startDate']}")
        print(f"  until: {params['endDate']}")

        resp = await client.send(request)
        print(f"HTTP status: {resp.status_code}")
        resp.raise_for_status()
        payload = resp.json()

    posts: list[dict[str, Any]] = payload.get("data", [])
    countable_posts = [post for post in posts if _is_countable_post(post)]
    payload_count = payload.get("count") or payload.get("total") or payload.get("totalCount")

    print(f"API success: {payload.get('success')}")
    print(f"Raw count from response data: {len(posts)}")
    print(f"Raw count field: {payload_count}")
    print(f"Countable after local filter: {len(countable_posts)}")
    print("First 5 tweets:")

    for index, post in enumerate(posts[:5], start=1):
        text = post.get("text", "") or post.get("content", "") or ""
        tweet_id = post.get("id") or post.get("postId") or post.get("tweetId")
        created_at = (
            post.get("created_at")
            or post.get("createdAt")
            or post.get("timestamp")
            or post.get("date")
        )
        is_retweet = (
            post.get("is_retweet")
            or post.get("isRetweet")
            or text.startswith("RT @")
        )
        print(
            f"  {index}. id={tweet_id} created_at={created_at} "
            f"is_retweet={bool(is_retweet)} text={text[:80]!r}"
        )

    return {
        "url": str(request.url),
        "params": params,
        "success": payload.get("success"),
        "raw_count": len(posts),
        "count_field": payload_count,
        "countable_count": len(countable_posts),
        "first_posts": posts[:5],
    }


async def fetch_tweet_details(
    period_start: datetime,
    period_end: datetime,
) -> list[dict[str, Any]]:
    """Return raw post dicts for the period (for calibration scripts).

    Does NOT apply the countability filter — returns everything XTracker gives.
    Caller is responsible for filtering if needed.
    """
    now = datetime.now(timezone.utc)
    effective_end = min(period_end, now)
    if effective_end <= period_start:
        return []

    params = {
        "startDate": period_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDate":   effective_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.get(f"{_BASE}/users/{_HANDLE}/posts", params=params)
        resp.raise_for_status()
        payload = resp.json()

    if not payload.get("success"):
        return []

    return payload.get("data", [])
