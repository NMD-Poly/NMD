"""Auto-discover resolved Musk tweet-count markets and collect price histories.

Combines Gamma API (market discovery + token_ids) with CLOB API (price history).
No manual token_id copy-paste required.

Usage
-----
    # Dry run — show what would be collected
    python3 -m backend.tests.backtest.data.collectors.discover_and_collect

    # Actually fetch and save
    python3 -m backend.tests.backtest.data.collectors.discover_and_collect --run

    # Only post-DOGE regime (Apr 2025 onwards)
    python3 -m backend.tests.backtest.data.collectors.discover_and_collect --run --from 2025-04-01
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_GAMMA = "https://gamma-api.polymarket.com"
_CLOB  = "https://clob.polymarket.com"
_STORE = Path(__file__).parent.parent / "store"
_OUT   = _STORE / "market_prices.json"
_REGISTRY = _STORE / "market_registry.json"

# Only collect 168h (weekly) and 48h/72h windows — skip daily "25+ tweets" markets
_MIN_WINDOW_HOURS = 40
_MAX_WINDOW_HOURS = 200


# ── Gamma API: discover markets ───────────────────────────────────────────────

async def discover_events(
    client: httpx.AsyncClient,
    from_date: str = "2025-04-01",
    max_pages: int = 5,
) -> list[dict]:
    """Fetch all closed Musk tweet-count events from Gamma API."""
    events: list[dict] = []
    offset = 0

    for _ in range(max_pages):
        params = {
            "tag_slug": "elon-musk",
            "closed":   "true",
            "limit":    200,
            "offset":   offset,
        }
        try:
            r = await client.get(f"{_GAMMA}/events", params=params, timeout=20.0)
            r.raise_for_status()
            batch = r.json()
            if not batch:
                break
            events.extend(batch)
            if len(batch) < 200:
                break
            offset += 200
        except Exception as e:
            logger.warning("Gamma API page %d failed: %s", offset, e)
            break

    # Filter: tweet/post count events with reasonable window size
    from_dt = datetime.fromisoformat(from_date).replace(tzinfo=timezone.utc)
    result = []
    for e in events:
        title = e.get("title", "")
        if not ("tweet" in title.lower() or ("post" in title.lower() and "elon" in title.lower())):
            continue
        # Skip single-day and "more than yesterday" markets
        if any(x in title.lower() for x in ["25+ times", "35+ times", "more than day before"]):
            continue

        sd = e.get("startDate", "") or ""
        ed = e.get("endDate",   "") or ""
        if not sd or not ed:
            continue

        try:
            d1 = datetime.fromisoformat(sd.replace("Z", "+00:00"))
            d2 = datetime.fromisoformat(ed.replace("Z", "+00:00"))
        except ValueError:
            continue

        if d1 < from_dt:
            continue

        window_h = (d2 - d1).total_seconds() / 3600
        if not (_MIN_WINDOW_HOURS <= window_h <= _MAX_WINDOW_HOURS):
            continue

        result.append(e)

    logger.info("Discovered %d qualifying events (from %s)", len(result), from_date)
    return result


def extract_markets(events: list[dict]) -> list[dict]:
    """Extract one representative bracket per event (the lowest/clearest bracket).

    For backtesting we want the price curve for each market window.
    We pick one bracket per event to avoid redundancy — specifically the bracket
    that is most likely to show interesting price movement.
    """
    registry: list[dict] = []

    for e in events:
        title     = e.get("title", "")
        sd        = e.get("startDate", "")
        ed        = e.get("endDate", "")
        markets   = e.get("markets", [])

        if not markets:
            continue

        # Prefer "less than N" bracket (usually has most price action early)
        best = None
        for m in markets:
            q = m.get("question", "")
            clob = m.get("clobTokenIds", "[]")
            try:
                tids = json.loads(clob) if isinstance(clob, str) else clob
            except Exception:
                tids = []
            if not tids:
                continue

            # Parse bracket from question
            bracket = _parse_bracket(q)
            if bracket is None:
                continue

            entry = {
                "id":           f"{sd[:10]}_{ed[:10]}_{bracket[0]}-{bracket[1] or 'inf'}",
                "title":        title,
                "question":     q,
                "token_id":     str(tids[0]),
                "window_start": sd,
                "window_end":   ed,
                "bracket":      list(bracket),
            }

            # Prefer lowest-bracket entry as primary
            if best is None:
                best = entry
            elif bracket[0] == 0 and best["bracket"][0] != 0:
                best = entry

        if best:
            registry.append(best)

    logger.info("Extracted %d market entries", len(registry))
    return registry


def _parse_bracket(question: str) -> tuple[int, int | None] | None:
    q = question.lower()
    m = re.search(r"(\d+)[–\-](\d+)\s+times", q)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"less than (\d+)\s+times", q)
    if m:
        return 0, int(m.group(1)) - 1
    m = re.search(r"(\d+) or more times", q)
    if m:
        return int(m.group(1)), None
    m = re.search(r"(\d+)\+\s+times", q)
    if m:
        return int(m.group(1)), None
    return None


# ── CLOB API: fetch price history ─────────────────────────────────────────────

async def fetch_prices(
    client: httpx.AsyncClient,
    market: dict,
    fidelity: int = 60,
) -> list[dict]:
    token = market["token_id"]
    try:
        d1 = datetime.fromisoformat(market["window_start"].replace("Z", "+00:00"))
        d2 = datetime.fromisoformat(market["window_end"].replace("Z", "+00:00"))
    except ValueError:
        return []

    params = {
        "market":  token,
        "startTs": int(d1.timestamp()),
        "endTs":   int(d2.timestamp()),
        "fidelity": fidelity,
    }
    try:
        r = await client.get(f"{_CLOB}/prices-history", params=params, timeout=15.0)
        r.raise_for_status()
        return r.json().get("history", [])
    except Exception as e:
        logger.debug("Price fetch failed for %s: %s", market["id"], e)
        return []


async def collect_prices(registry: list[dict]) -> dict:
    results: dict = {}
    async with httpx.AsyncClient() as client:
        for m in registry:
            history = await fetch_prices(client, m)
            results[m["id"]] = {**m, "history": history}
            status = f"{len(history)} pts" if history else "NO DATA"
            logger.info("  %s: %s", m["id"], status)
            await asyncio.sleep(0.4)
    return results


# ── Save / Load ────────────────────────────────────────────────────────────────

def save_prices(data: dict) -> None:
    _STORE.mkdir(parents=True, exist_ok=True)
    existing: dict = json.loads(_OUT.read_text()) if _OUT.exists() else {}
    # Only update entries that now have price data (don't overwrite with empty)
    for k, v in data.items():
        if v.get("history") or k not in existing:
            existing[k] = v
    _OUT.write_text(json.dumps(existing, indent=2))
    logger.info("market_prices.json: %d entries total", len(existing))


def save_registry(registry: list[dict]) -> None:
    _STORE.mkdir(parents=True, exist_ok=True)
    _REGISTRY.write_text(json.dumps(registry, indent=2))
    logger.info("market_registry.json: %d entries", len(registry))


def load_prices() -> dict:
    return json.loads(_OUT.read_text()) if _OUT.exists() else {}


def price_at(history: list[dict], ts: datetime) -> float | None:
    t = ts.timestamp()
    result = None
    for pt in history:
        if pt["t"] <= t:
            result = pt["p"]
        else:
            break
    return result


# ── Main ───────────────────────────────────────────────────────────────────────

async def _main(run: bool, from_date: str) -> None:
    async with httpx.AsyncClient() as client:
        events   = await discover_events(client, from_date=from_date)

    registry = extract_markets(events)
    save_registry(registry)

    if not run:
        print(f"\nDry run — {len(registry)} markets found. Use --run to fetch prices.")
        for m in registry[:10]:
            pts_info = ""
            print(f"  {m['window_start'][:10]}→{m['window_end'][:10]} | {m['question'][:55]}")
        if len(registry) > 10:
            print(f"  ... and {len(registry)-10} more")
        return

    logger.info("Fetching CLOB price histories for %d markets...", len(registry))
    data = await collect_prices(registry)
    save_prices(data)

    with_data = sum(1 for v in data.values() if v.get("history"))
    total_pts = sum(len(v.get("history", [])) for v in data.values())
    logger.info("Complete: %d/%d markets have price data, %d total points",
                with_data, len(data), total_pts)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--run",  action="store_true", help="Fetch data (default: dry run)")
    parser.add_argument("--from", dest="from_date", default="2025-04-01",
                        help="Collect from this date (default: 2025-04-01)")
    args = parser.parse_args()
    asyncio.run(_main(run=args.run, from_date=args.from_date))


if __name__ == "__main__":
    main()
