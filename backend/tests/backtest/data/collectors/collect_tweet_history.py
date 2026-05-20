"""Collect historical @elonmusk tweet timestamps from XTracker.

Fetches per-tweet data with timestamps for each resolved market window
and saves to backend/tests/backtest/data/store/tweet_history.json

This enables the backtest engine to reconstruct "what count did the model
see at time T?" instead of linearly interpolating from the final count.

Usage
-----
    python3 -m backend.tests.backtest.data.collectors.collect_tweet_history
    python3 -m backend.tests.backtest.data.collectors.collect_tweet_history --market "may7-9"
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_BASE = "https://xtracker.polymarket.com/api"
_HANDLE = "elonmusk"
_STORE = Path(__file__).parent.parent / "store"
_OUT_FILE = _STORE / "tweet_history.json"
_SLEEP_BETWEEN = 1.5

# ── Market windows to collect ─────────────────────────────────────────────────
# Mirrors historical_rates.py — add market windows here.
MARKET_WINDOWS: list[dict] = [
    # ── Apr–Sep 2025 (post-DOGE normalisation, ~100-200 tweets/week) ──────────
    # These match the 29 markets in market_registry.json / market_prices.json
    {"id": "apr4-11-2025",   "start": "2025-04-04T00:00:00Z", "end": "2025-04-11T00:00:00Z"},
    {"id": "apr11-18-2025",  "start": "2025-04-11T00:00:00Z", "end": "2025-04-18T00:00:00Z"},
    {"id": "apr18-25-2025",  "start": "2025-04-18T00:00:00Z", "end": "2025-04-25T00:00:00Z"},
    {"id": "apr25-may2-2025","start": "2025-04-25T00:00:00Z", "end": "2025-05-02T00:00:00Z"},
    {"id": "may2-9-2025",    "start": "2025-05-02T00:00:00Z", "end": "2025-05-09T00:00:00Z"},
    {"id": "may9-16-2025",   "start": "2025-05-09T00:00:00Z", "end": "2025-05-16T00:00:00Z"},
    {"id": "may16-23-2025",  "start": "2025-05-16T00:00:00Z", "end": "2025-05-23T00:00:00Z"},
    {"id": "may23-30-2025",  "start": "2025-05-23T00:00:00Z", "end": "2025-05-30T00:00:00Z"},
    {"id": "may30-jun6-2025","start": "2025-05-30T00:00:00Z", "end": "2025-06-06T00:00:00Z"},
    {"id": "jun6-13-2025",   "start": "2025-06-06T00:00:00Z", "end": "2025-06-13T00:00:00Z"},
    {"id": "jun13-20-2025",  "start": "2025-06-13T00:00:00Z", "end": "2025-06-20T00:00:00Z"},
    {"id": "jun20-27-2025",  "start": "2025-06-20T00:00:00Z", "end": "2025-06-27T00:00:00Z"},
    {"id": "jun27-jul4-2025","start": "2025-06-27T00:00:00Z", "end": "2025-07-04T00:00:00Z"},
    {"id": "jul4-11-2025",   "start": "2025-07-04T00:00:00Z", "end": "2025-07-11T00:00:00Z"},
    {"id": "jul11-18-2025",  "start": "2025-07-11T00:00:00Z", "end": "2025-07-18T00:00:00Z"},
    {"id": "jul18-25-2025",  "start": "2025-07-18T00:00:00Z", "end": "2025-07-25T00:00:00Z"},
    {"id": "jul25-aug1-2025","start": "2025-07-25T00:00:00Z", "end": "2025-08-01T00:00:00Z"},
    {"id": "aug1-8-2025",    "start": "2025-08-01T00:00:00Z", "end": "2025-08-08T00:00:00Z"},
    {"id": "aug8-15-2025",   "start": "2025-08-08T00:00:00Z", "end": "2025-08-15T00:00:00Z"},
    {"id": "aug15-22-2025",  "start": "2025-08-15T00:00:00Z", "end": "2025-08-22T00:00:00Z"},
    {"id": "aug22-29-2025",  "start": "2025-08-22T00:00:00Z", "end": "2025-08-29T00:00:00Z"},
    {"id": "aug29-sep5-2025","start": "2025-08-29T00:00:00Z", "end": "2025-09-05T00:00:00Z"},
    {"id": "sep5-12-2025",   "start": "2025-09-05T00:00:00Z", "end": "2025-09-12T00:00:00Z"},

    # ── 2026 markets from historical_rates.py ────────────────────────────────
    # NOTE: XTracker is the ONLY free source for 2026 tweet timestamps.
    # Kaggle datasets stop at April 2025.
    {"id": "jan19-21-2026",  "start": "2026-01-19T16:00:00Z", "end": "2026-01-21T16:00:00Z"},
    {"id": "jan31-feb2-2026","start": "2026-01-31T16:00:00Z", "end": "2026-02-02T16:00:00Z"},
    {"id": "feb2-4-2026",    "start": "2026-02-02T16:00:00Z", "end": "2026-02-04T16:00:00Z"},
    {"id": "jan30-feb6-2026","start": "2026-01-30T16:00:00Z", "end": "2026-02-06T16:00:00Z"},
    {"id": "mar30-apr1-2026","start": "2026-03-30T16:00:00Z", "end": "2026-04-01T16:00:00Z"},
    {"id": "apr28-may5-2026","start": "2026-04-28T16:00:00Z", "end": "2026-05-05T16:00:00Z"},
    {"id": "may1-8-2026",    "start": "2026-05-01T16:00:00Z", "end": "2026-05-08T16:00:00Z"},
    {"id": "may4-6-2026",    "start": "2026-05-04T16:00:00Z", "end": "2026-05-06T16:00:00Z"},
    {"id": "dec30-jan6-2026","start": "2025-12-30T16:00:00Z", "end": "2026-01-06T16:00:00Z"},
    {"id": "oct28-nov4-2025","start": "2025-10-28T16:00:00Z", "end": "2025-11-04T16:00:00Z"},
]


# ── Timestamp parsing (mirrors calibrate_activity.py) ─────────────────────────

def _parse_timestamp(post: dict) -> datetime | None:
    for field in ("createdAt", "created_at", "timestamp", "date", "publishedAt", "time"):
        val = post.get(field)
        if not val:
            continue
        if isinstance(val, (int, float)):
            ts = val / 1000 if val > 1e10 else val
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        if isinstance(val, str):
            try:
                return datetime.fromisoformat(val.replace("Z", "+00:00")).astimezone(timezone.utc)
            except ValueError:
                pass
    return None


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

async def fetch_window(
    client: httpx.AsyncClient,
    window_start: datetime,
    window_end: datetime,
) -> list[dict]:
    """Fetch all posts in a window. Chunks if > 7 days."""
    all_posts: list[dict] = []
    chunk_end = min(window_end, datetime.now(timezone.utc))
    t = window_start

    while t < chunk_end:
        seg_end = min(t + timedelta(days=7), chunk_end)
        params = {
            "startDate": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endDate":   seg_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        try:
            resp = await client.get(f"{_BASE}/users/{_HANDLE}/posts", params=params, timeout=20.0)
            resp.raise_for_status()
            payload = resp.json()
            posts = payload.get("data", []) if payload.get("success") else []
            all_posts.extend(posts)
            logger.debug("  chunk %s – %s: %d posts", t.date(), seg_end.date(), len(posts))
        except Exception as exc:
            logger.warning("  chunk %s – %s failed: %s", t.date(), seg_end.date(), exc)
        t = seg_end
        if t < chunk_end:
            await asyncio.sleep(_SLEEP_BETWEEN)

    return all_posts


def _summarise(posts: list[dict]) -> dict:
    """Extract countable tweet records with timestamps."""
    records = []
    no_ts = 0
    excluded = 0

    for post in posts:
        if not _is_countable(post):
            excluded += 1
            continue
        dt = _parse_timestamp(post)
        if dt is None:
            no_ts += 1
            continue
        records.append({
            "id":          post.get("id") or post.get("postId") or "",
            "ts":          dt.isoformat(),
            "utc_hour":    dt.hour,
            "text_prefix": (post.get("text") or post.get("content") or "")[:60],
        })

    records.sort(key=lambda r: r["ts"])
    return {
        "countable": records,
        "excluded":  excluded,
        "no_timestamp": no_ts,
        "total_raw": len(posts),
    }


async def collect_all(filter_id: str | None = None) -> dict[str, dict]:
    windows = MARKET_WINDOWS
    if filter_id:
        windows = [w for w in windows if w["id"] == filter_id]
    if not windows:
        logger.error("No windows to collect. Populate MARKET_WINDOWS or check --market id.")
        return {}

    result: dict[str, dict] = {}
    async with httpx.AsyncClient() as client:
        for w in windows:
            logger.info("Collecting window: %s", w["id"])
            start = datetime.fromisoformat(w["start"].replace("Z", "+00:00"))
            end   = datetime.fromisoformat(w["end"].replace("Z", "+00:00"))
            posts = await fetch_window(client, start, end)
            summary = _summarise(posts)
            summary["window_start"] = w["start"]
            summary["window_end"]   = w["end"]
            result[w["id"]] = summary
            logger.info(
                "  → %d countable / %d raw (%d excluded, %d no-ts)",
                len(summary["countable"]), summary["total_raw"],
                summary["excluded"], summary["no_timestamp"],
            )
            await asyncio.sleep(_SLEEP_BETWEEN)

    return result


def save(data: dict) -> None:
    _STORE.mkdir(parents=True, exist_ok=True)
    existing: dict = {}
    if _OUT_FILE.exists():
        existing = json.loads(_OUT_FILE.read_text())
    existing.update(data)
    _OUT_FILE.write_text(json.dumps(existing, indent=2))
    logger.info("Saved tweet history → %s", _OUT_FILE)


def load() -> dict:
    if not _OUT_FILE.exists():
        return {}
    return json.loads(_OUT_FILE.read_text())


def count_at(window_data: dict, t: datetime) -> int:
    """Return countable tweet count up to time t for a given window."""
    ts_str = t.isoformat()
    return sum(1 for r in window_data["countable"] if r["ts"] <= ts_str)


# ── CLI ────────────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Collect XTracker tweet history for backtest")
    parser.add_argument("--market", help="Filter by market ID (default: all in MARKET_WINDOWS)")
    args = parser.parse_args()

    data = asyncio.run(collect_all(filter_id=args.market))
    if data:
        save(data)


if __name__ == "__main__":
    main()
