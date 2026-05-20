"""Calibrate HOURLY_PROFILE from real XTracker tweet timestamps.

Fetches 90 days of @elonmusk posts from XTracker, bins by UTC hour,
normalises to mean=1.0, and prints the new _RAW array ready to paste
into backend/engine/activity_profile.py.

Usage
-----
    python3 -m backend.scripts.calibrate_activity              # last 90 days
    python3 -m backend.scripts.calibrate_activity --days 60   # last 60 days
    python3 -m backend.scripts.calibrate_activity --write      # overwrite activity_profile.py

The script chunks requests into 7-day windows to avoid XTracker rate limits.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_BASE = "https://xtracker.polymarket.com/api"
_HANDLE = "elonmusk"
_CHUNK_DAYS = 7       # request window per chunk (avoid rate limits)
_SLEEP_BETWEEN = 1.5  # seconds between chunk requests

PROFILE_FILE = Path(__file__).parent.parent / "engine" / "activity_profile.py"


# ── Timestamp parsing ──────────────────────────────────────────────────────────

def _parse_timestamp(post: dict) -> datetime | None:
    """Try common XTracker field names for the post creation timestamp."""
    for field in ("createdAt", "created_at", "timestamp", "date", "publishedAt", "time"):
        val = post.get(field)
        if not val:
            continue
        if isinstance(val, (int, float)):
            # Unix timestamp (seconds or milliseconds)
            ts = val / 1000 if val > 1e10 else val
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        if isinstance(val, str):
            try:
                dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                return dt.astimezone(timezone.utc)
            except ValueError:
                pass
    return None


# ── Countability filter (mirrors xtracker_count.py logic) ─────────────────────

def _is_countable(post: dict) -> bool:
    text: str = post.get("text", "") or post.get("content", "") or ""
    if text.startswith("RT @"):
        return False
    if post.get("isReply") is True:
        return False
    if post.get("replyToPostId") or post.get("reply_to_post_id"):
        return False
    reply_user = post.get("in_reply_to_user_id") or post.get("inReplyToUserId")
    if reply_user and str(reply_user) != post.get("authorId", ""):
        return False
    return True


# ── XTracker fetch ─────────────────────────────────────────────────────────────

async def fetch_chunk(client: httpx.AsyncClient, start: datetime, end: datetime) -> list[dict]:
    params = {
        "startDate": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDate":   end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    try:
        resp = await client.get(f"{_BASE}/users/{_HANDLE}/posts", params=params, timeout=20.0)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        logger.warning("Chunk %s – %s failed: %s", start.date(), end.date(), exc)
        return []

    if not payload.get("success"):
        logger.warning("success=false for %s – %s", start.date(), end.date())
        return []

    posts = payload.get("data", [])
    # Log field names on first successful response
    if posts and not hasattr(fetch_chunk, "_logged_fields"):
        fetch_chunk._logged_fields = True  # type: ignore[attr-defined]
        logger.info("XTracker post fields: %s", list(posts[0].keys()))

    return posts


async def collect_posts(days: int) -> list[dict]:
    """Fetch all posts for the last `days` days in weekly chunks."""
    now = datetime.now(timezone.utc)
    all_posts: list[dict] = []
    chunk_end = now

    async with httpx.AsyncClient() as client:
        while (now - chunk_end).days < days:
            chunk_start = chunk_end - timedelta(days=_CHUNK_DAYS)
            if (now - chunk_start).days > days:
                chunk_start = now - timedelta(days=days)

            posts = await fetch_chunk(client, chunk_start, chunk_end)
            logger.info("  %s – %s: %d posts", chunk_start.date(), chunk_end.date(), len(posts))
            all_posts.extend(posts)

            chunk_end = chunk_start
            if chunk_end <= now - timedelta(days=days):
                break
            await asyncio.sleep(_SLEEP_BETWEEN)

    return all_posts


# ── Calibration ────────────────────────────────────────────────────────────────

def compute_profile(posts: list[dict]) -> tuple[list[float], dict]:
    """Compute normalised hourly weights and diagnostic statistics."""
    hour_counts: dict[int, int] = defaultdict(int)
    no_timestamp = 0
    excluded = 0

    for post in posts:
        if not _is_countable(post):
            excluded += 1
            continue
        dt = _parse_timestamp(post)
        if dt is None:
            no_timestamp += 1
            continue
        hour_counts[dt.hour] += 1

    total = sum(hour_counts.values())
    if total == 0:
        raise ValueError("No countable posts with parseable timestamps found.")

    raw: list[float] = [hour_counts[h] / (total / 24) for h in range(24)]
    # Normalise to mean = 1.0
    mean = sum(raw) / 24
    normalised = [round(v / mean, 4) for v in raw]

    stats = {
        "total_posts_fetched": len(posts),
        "excluded_replies_rts": excluded,
        "no_timestamp": no_timestamp,
        "countable": total,
        "hour_counts": dict(hour_counts),
    }
    return normalised, stats


# ── Output ─────────────────────────────────────────────────────────────────────

_CDT_LABELS = [
    "07pm", "08pm", "09pm", "10pm", "11pm", "12am",
    "01am", "02am", "03am", "04am", "05am", "06am",
    "07am", "08am", "09am", "10am", "11am", "12pm",
    "01pm", "02pm", "03pm", "04pm", "05pm", "06pm",
]

def print_new_profile(profile: list[float], stats: dict, days: int) -> None:
    print("\n" + "=" * 60)
    print(f"CALIBRATED HOURLY_PROFILE  (source: {days} days XTracker data)")
    print(f"  Posts fetched : {stats['total_posts_fetched']}")
    print(f"  Countable     : {stats['countable']}")
    print(f"  Excluded      : {stats['excluded_replies_rts']} replies/RTs")
    print(f"  No timestamp  : {stats['no_timestamp']}")
    print("=" * 60)
    print("\n_RAW: list[float] = [")
    print("    # UTC  CDT        weight")
    for h, (w, cdt) in enumerate(zip(profile, _CDT_LABELS)):
        print(f"    {w:.4f},  # {h:02d}  {cdt}")
    print("]")
    print("\n# Verify: sum =", round(sum(profile), 2), " (should be 24.0)")
    print()


def patch_activity_file(profile: list[float], days: int) -> None:
    """Overwrite _RAW in activity_profile.py with the calibrated values."""
    content = PROFILE_FILE.read_text()

    new_raw_lines = ["_RAW: list[float] = [\n", "    # UTC  CDT        weight\n"]
    for h, (w, cdt) in enumerate(zip(profile, _CDT_LABELS)):
        new_raw_lines.append(f"    {w:.4f},  # {h:02d}  {cdt}\n")
    new_raw_lines.append("]\n")

    # Replace the block between "_RAW: list[float] = [" and the closing "]"
    import re
    pattern = r"_RAW: list\[float\] = \[.*?\]"
    replacement = "".join(new_raw_lines).rstrip()
    new_content = re.sub(pattern, replacement, content, flags=re.DOTALL)

    # Update the docstring date/source line
    new_content = re.sub(
        r"Profile source:.*",
        f"Profile source: XTracker empirical data, last {days} days. Auto-calibrated.",
        new_content,
    )

    PROFILE_FILE.write_text(new_content)
    logger.info("activity_profile.py updated with calibrated profile.")


# ── Entry point ────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Calibrate Musk activity profile from XTracker")
    parser.add_argument("--days", type=int, default=90, help="Days of history to fetch (default: 90)")
    parser.add_argument("--write", action="store_true", help="Overwrite activity_profile.py")
    parser.add_argument("--json", dest="json_out", action="store_true", help="Print stats as JSON")
    args = parser.parse_args()

    logger.info("Fetching last %d days of @elonmusk posts from XTracker...", args.days)
    posts = asyncio.run(collect_posts(args.days))

    if not posts:
        logger.error("No posts collected. Check XTracker connectivity.")
        sys.exit(1)

    profile, stats = compute_profile(posts)
    print_new_profile(profile, stats, args.days)

    if args.json_out:
        print(json.dumps({"profile": profile, "stats": stats}, indent=2))

    if args.write:
        patch_activity_file(profile, args.days)
        logger.info("Done. Re-run backend to pick up the new profile.")
    else:
        logger.info("Dry run — use --write to update activity_profile.py")


if __name__ == "__main__":
    main()
