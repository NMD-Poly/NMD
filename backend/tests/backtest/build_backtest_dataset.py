"""Build comprehensive backtest dataset for Gamma-Poisson model validation.

Workflow:
  1. Fetch all closed Musk tweet-count events from Gamma API
  2. For each event extract ALL brackets (full market structure)
  3. Fetch CLOB price history for every bracket token
  4. Determine which bracket resolved YES (final price → 1.0)
  5. Derive final_count from resolved bracket midpoint
  6. Save structured JSON dataset → backtest_dataset.json

Usage
-----
    # Dry run — show what would be collected (no API calls for prices)
    python3 -m backend.tests.backtest.build_backtest_dataset

    # Full collection run (makes CLOB API calls)
    python3 -m backend.tests.backtest.build_backtest_dataset --run

    # Extend from earlier date
    python3 -m backend.tests.backtest.build_backtest_dataset --run --from 2025-01-01
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger(__name__)

_GAMMA = "https://gamma-api.polymarket.com"
_CLOB  = "https://clob.polymarket.com"
_STORE = Path(__file__).parent / "data" / "store"
_OUT   = _STORE / "backtest_dataset.json"

# Only collect windows in the "comparable regime" — weekly / 48h / 72h / 8-day
_MIN_WINDOW_H = 40
_MAX_WINDOW_H = 210

# Number of price-history points we request (1 point per 60 min = hourly fidelity)
_FIDELITY = 60


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class BracketData:
    """One bracket within a resolved market event."""
    bracket_min: int
    bracket_max: Optional[int]          # None = open-ended ("200+")
    token_id: str
    question: str
    final_price: Optional[float] = None          # last CLOB price (→1.0 if resolved YES)
    price_at_25pct: Optional[float] = None
    price_at_50pct: Optional[float] = None
    price_at_75pct: Optional[float] = None
    price_history: list[dict] = field(default_factory=list)

    @property
    def label(self) -> str:
        if self.bracket_max is None:
            return f"{self.bracket_min}+"
        return f"{self.bracket_min}-{self.bracket_max}"

    @property
    def midpoint(self) -> int:
        if self.bracket_max is None:
            # Open-ended: assume +25% above min as rough estimate
            return int(self.bracket_min * 1.25)
        return (self.bracket_min + self.bracket_max) // 2


@dataclass
class ResolvedMarketData:
    """Complete data for one resolved market event."""
    name: str
    window_start: str           # ISO UTC
    window_end: str             # ISO UTC
    window_hours: float
    brackets: list[BracketData] = field(default_factory=list)
    resolved_bracket_label: Optional[str] = None
    final_count: Optional[int] = None    # bracket midpoint of resolved bracket
    is_anomaly: bool = False
    notes: str = ""

    def to_backtest_entry(self) -> dict:
        """Convert to the format expected by backtest_count_signals.py."""
        if not self.resolved_bracket_label or self.final_count is None:
            return {}

        all_brackets = [(b.bracket_min, b.bracket_max) for b in self.brackets]

        # Build typical_market_prices from actual CLOB prices at midpoint of window
        prices: dict[str, float] = {}
        n = len(self.brackets)
        for b in self.brackets:
            p = b.price_at_50pct or b.price_at_25pct or (1.0 / n)
            prices[b.label] = round(p, 4)

        return {
            "name": self.name,
            "window_hours": self.window_hours,
            "final_count": self.final_count,
            "resolved_bracket_label": self.resolved_bracket_label,
            "all_brackets": all_brackets,
            "typical_market_prices": prices,
            "is_anomaly": self.is_anomaly,
            "notes": self.notes,
        }


# ── Bracket parsing ───────────────────────────────────────────────────────────

def parse_bracket(question: str) -> tuple[int, Optional[int]] | None:
    """Parse a bracket range from a Polymarket question string.

    Handles formats (case-insensitive):
      - "40-65 tweets"  /  "40–65 times"  /  "post 40-65"
      - "less than 100 times"  →  (0, 99)
      - "100 or more times"    →  (100, None)
      - "100+ times"           →  (100, None)
      - "fewer than 40"        →  (0, 39)
      - "more than 299"        →  (300, None)
    """
    q = question.lower()

    # Range: "40-65" or "40–65" preceding tweets/times/posts
    m = re.search(r"(\d+)\s*[–\-]\s*(\d+)\s+(?:tweets?|times?|posts?)", q)
    if m:
        return int(m.group(1)), int(m.group(2))

    # Range without unit: "post 40-65 tweets" already caught above;
    # also catch bare "40-65" at end of question
    m = re.search(r"\bpost\s+(\d+)\s*[–\-]\s*(\d+)\b", q)
    if m:
        return int(m.group(1)), int(m.group(2))

    # "less than N" / "fewer than N"
    m = re.search(r"(?:less|fewer)\s+than\s+(\d+)\s*(?:times?|tweets?|posts?)?", q)
    if m:
        return 0, int(m.group(1)) - 1

    # "more than N" / "over N"
    m = re.search(r"(?:more|over)\s+than\s+(\d+)\s*(?:times?|tweets?|posts?)?", q)
    if m:
        return int(m.group(1)) + 1, None

    # "N or more"
    m = re.search(r"(\d+)\s+or\s+more\s*(?:times?|tweets?|posts?)?", q)
    if m:
        return int(m.group(1)), None

    # "N+"
    m = re.search(r"(\d+)\+\s*(?:times?|tweets?|posts?)?", q)
    if m:
        return int(m.group(1)), None

    return None


def is_tweet_count_market(title: str, question: str) -> bool:
    """Return True if this looks like a tweet-count bracket market."""
    combined = (title + " " + question).lower()
    if not any(w in combined for w in ["tweet", "post", "times", "elon"]):
        return False
    # Skip "more than yesterday" and similar
    skip = ["yesterday", "day before", "25+ times", "35+ times", "at least once"]
    return not any(s in combined for s in skip)


# ── Gamma API: event discovery ────────────────────────────────────────────────

async def discover_events(
    client: httpx.AsyncClient,
    from_date: str = "2025-04-01",
    max_pages: int = 8,
) -> list[dict]:
    """Fetch all closed Musk events from Gamma API with pagination."""
    events: list[dict] = []
    from_dt = datetime.fromisoformat(from_date).replace(tzinfo=timezone.utc)
    offset = 0

    for page in range(max_pages):
        params = {
            "tag_slug": "elon-musk",
            "closed":   "true",
            "limit":    200,
            "offset":   offset,
        }
        try:
            r = await client.get(f"{_GAMMA}/events", params=params, timeout=25.0)
            r.raise_for_status()
            batch: list[dict] = r.json()
        except Exception as exc:
            logger.warning("Gamma page %d failed: %s", offset, exc)
            break

        if not batch:
            break

        for e in batch:
            sd = (e.get("startDate") or "").replace("Z", "+00:00")
            ed = (e.get("endDate")   or "").replace("Z", "+00:00")
            if not sd or not ed:
                continue
            try:
                d1 = datetime.fromisoformat(sd)
                d2 = datetime.fromisoformat(ed)
            except ValueError:
                continue

            if d1 < from_dt:
                continue

            window_h = (d2 - d1).total_seconds() / 3600
            if not (_MIN_WINDOW_H <= window_h <= _MAX_WINDOW_H):
                continue

            title = e.get("title", "")
            if not any(w in title.lower() for w in ["tweet", "post", "elon"]):
                continue

            events.append(e)

        if len(batch) < 200:
            break
        offset += 200
        await asyncio.sleep(0.3)

    logger.info("Discovered %d qualifying events (from %s)", len(events), from_date)
    return events


def extract_all_brackets(event: dict) -> list[BracketData]:
    """Extract all bracket markets from a Gamma event."""
    markets = event.get("markets", [])
    brackets: list[BracketData] = []

    for m in markets:
        q = m.get("question", "")
        clob_raw = m.get("clobTokenIds", "[]")
        try:
            tids = json.loads(clob_raw) if isinstance(clob_raw, str) else clob_raw
        except Exception:
            tids = []

        if not tids:
            continue

        bracket = parse_bracket(q)
        if bracket is None:
            continue

        brackets.append(BracketData(
            bracket_min=bracket[0],
            bracket_max=bracket[1],
            token_id=str(tids[0]),
            question=q,
        ))

    # Sort brackets by lower bound
    brackets.sort(key=lambda b: b.bracket_min)
    return brackets


def build_market_skeleton(event: dict) -> Optional[ResolvedMarketData]:
    """Build a ResolvedMarketData from a Gamma event (no price data yet)."""
    title = event.get("title", "")
    sd = (event.get("startDate") or "").replace("Z", "+00:00")
    ed = (event.get("endDate")   or "").replace("Z", "+00:00")

    try:
        d1 = datetime.fromisoformat(sd)
        d2 = datetime.fromisoformat(ed)
    except ValueError:
        return None

    window_h = (d2 - d1).total_seconds() / 3600
    brackets = extract_all_brackets(event)

    if len(brackets) < 2:
        return None  # Need at least 2 brackets to be useful

    # Human-readable name: "Apr 11–18 2025 (168h)"
    name = f"{d1.strftime('%b %-d')}–{d2.strftime('%-d %b %Y')} ({window_h:.0f}h)"

    return ResolvedMarketData(
        name=name,
        window_start=d1.isoformat(),
        window_end=d2.isoformat(),
        window_hours=round(window_h, 1),
        brackets=brackets,
    )


# ── CLOB API: price history ───────────────────────────────────────────────────

async def fetch_prices(
    client: httpx.AsyncClient,
    token_id: str,
    start_ts: int,
    end_ts: int,
) -> list[dict]:
    """Fetch hourly price history for a token from CLOB API."""
    params = {
        "market":   token_id,
        "startTs":  start_ts,
        "endTs":    end_ts,
        "fidelity": _FIDELITY,
    }
    try:
        r = await client.get(f"{_CLOB}/prices-history", params=params, timeout=20.0)
        r.raise_for_status()
        return r.json().get("history", [])
    except Exception as exc:
        logger.debug("Price fetch failed for token %s: %s", token_id[:16], exc)
        return []


def _price_at_fraction(history: list[dict], start_ts: int, end_ts: int, frac: float) -> Optional[float]:
    """Return price closest to elapsed fraction of the window."""
    if not history:
        return None
    target = start_ts + (end_ts - start_ts) * frac
    best = min(history, key=lambda pt: abs(pt["t"] - target))
    # Only use if within 3 hours of target
    if abs(best["t"] - target) > 3 * 3600:
        return None
    return best["p"]


async def enrich_market_with_prices(
    client: httpx.AsyncClient,
    market: ResolvedMarketData,
) -> None:
    """Fetch CLOB prices for all brackets and attach to market in-place."""
    d1 = datetime.fromisoformat(market.window_start)
    d2 = datetime.fromisoformat(market.window_end)
    start_ts = int(d1.timestamp())
    end_ts   = int(d2.timestamp())

    for bracket in market.brackets:
        history = await fetch_prices(client, bracket.token_id, start_ts, end_ts)
        bracket.price_history = history

        if history:
            bracket.final_price     = history[-1]["p"]
            bracket.price_at_25pct  = _price_at_fraction(history, start_ts, end_ts, 0.25)
            bracket.price_at_50pct  = _price_at_fraction(history, start_ts, end_ts, 0.50)
            bracket.price_at_75pct  = _price_at_fraction(history, start_ts, end_ts, 0.75)

        await asyncio.sleep(0.35)   # rate limit


# ── Resolution detection ──────────────────────────────────────────────────────

def determine_resolution(market: ResolvedMarketData) -> None:
    """Detect which bracket resolved YES and set final_count."""
    resolved: list[BracketData] = []

    for b in market.brackets:
        if b.final_price is not None and b.final_price >= 0.90:
            resolved.append(b)

    if len(resolved) == 1:
        b = resolved[0]
        market.resolved_bracket_label = b.label
        market.final_count = b.midpoint
        logger.info("  ✓ %s  resolved=%s  final_count≈%d",
                    market.name, b.label, market.final_count)
    elif len(resolved) == 0:
        # No bracket hit 0.90 — pick highest final price
        with_prices = [b for b in market.brackets if b.final_price is not None]
        if with_prices:
            best = max(with_prices, key=lambda b: b.final_price or 0)
            if (best.final_price or 0) >= 0.70:
                market.resolved_bracket_label = best.label
                market.final_count = best.midpoint
                logger.warning("  ⚠ %s  weak resolve (p=%.2f) bracket=%s",
                               market.name, best.final_price, best.label)
            else:
                logger.warning("  ✗ %s  no resolved bracket found", market.name)
        else:
            logger.warning("  ✗ %s  no price data at all", market.name)
    else:
        # Multiple brackets → ambiguous (shouldn't happen in proper markets)
        # Pick the one with highest final price
        best = max(resolved, key=lambda b: b.final_price or 0)
        market.resolved_bracket_label = best.label
        market.final_count = best.midpoint
        logger.warning("  ⚠ %s  multiple brackets resolved, picked %s", market.name, best.label)


# ── Serialisation ─────────────────────────────────────────────────────────────

def market_to_dict(m: ResolvedMarketData) -> dict:
    return {
        "name":           m.name,
        "window_start":   m.window_start,
        "window_end":     m.window_end,
        "window_hours":   m.window_hours,
        "final_count":    m.final_count,
        "resolved_bracket_label": m.resolved_bracket_label,
        "all_brackets":   [[b.bracket_min, b.bracket_max] for b in m.brackets],
        "typical_market_prices": {
            b.label: round(b.price_at_50pct or b.price_at_25pct or (1.0 / len(m.brackets)), 4)
            for b in m.brackets
        },
        "price_coverage": {
            b.label: {
                "p25": b.price_at_25pct,
                "p50": b.price_at_50pct,
                "p75": b.price_at_75pct,
                "final": b.final_price,
                "n_pts": len(b.price_history),
            }
            for b in m.brackets
        },
        "is_anomaly": m.is_anomaly,
        "notes": m.notes,
    }


def save_dataset(markets: list[ResolvedMarketData]) -> None:
    _STORE.mkdir(parents=True, exist_ok=True)
    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "n_markets":    len(markets),
        "markets":      [market_to_dict(m) for m in markets],
    }
    _OUT.write_text(json.dumps(data, indent=2))
    logger.info("Saved dataset → %s  (%d markets)", _OUT, len(markets))


def load_dataset() -> list[dict]:
    if not _OUT.exists():
        return []
    return json.loads(_OUT.read_text()).get("markets", [])


# ── Main orchestration ────────────────────────────────────────────────────────

async def _run(from_date: str, dry_run: bool) -> list[ResolvedMarketData]:
    async with httpx.AsyncClient(
        headers={"User-Agent": "polymarket-backtest-builder/1.0"},
        follow_redirects=True,
    ) as client:

        logger.info("Step 1 — Discovering closed events from Gamma API...")
        events = await discover_events(client, from_date=from_date)

        logger.info("Step 2 — Building market skeletons...")
        markets: list[ResolvedMarketData] = []
        for e in events:
            m = build_market_skeleton(e)
            if m:
                markets.append(m)

        logger.info("  %d markets with ≥2 brackets extracted", len(markets))

        if dry_run:
            print(f"\nDRY RUN — {len(markets)} markets found. Add --run to fetch price data.\n")
            for m in markets:
                bracket_labels = [b.label for b in m.brackets]
                print(f"  {m.name:<45} brackets={bracket_labels}")
            return markets

        logger.info("Step 3 — Fetching CLOB price histories (%d markets)...", len(markets))
        for i, m in enumerate(markets, 1):
            logger.info("  [%d/%d] %s (%d brackets)", i, len(markets), m.name, len(m.brackets))
            await enrich_market_with_prices(client, m)

        logger.info("Step 4 — Determining resolved brackets...")
        for m in markets:
            determine_resolution(m)

        resolved = [m for m in markets if m.final_count is not None]
        logger.info("  %d/%d markets resolved", len(resolved), len(markets))

        save_dataset(markets)
        return markets


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Build Polymarket backtest dataset")
    parser.add_argument("--run",  action="store_true", help="Fetch price data (default: dry run)")
    parser.add_argument("--from", dest="from_date", default="2025-04-01",
                        help="Collect from date (default: 2025-04-01)")
    args = parser.parse_args()

    markets = asyncio.run(_run(from_date=args.from_date, dry_run=not args.run))

    if args.run:
        resolved = [m for m in markets if m.final_count is not None]
        print(f"\n{'='*60}")
        print(f"DATASET SUMMARY")
        print(f"{'='*60}")
        print(f"Total markets:    {len(markets)}")
        print(f"Resolved:         {len(resolved)}")
        print(f"Anomalies:        {sum(1 for m in resolved if m.is_anomaly)}")
        print(f"\nResolved markets:")
        for m in resolved:
            print(f"  {m.name:<45} resolved={m.resolved_bracket_label}  count≈{m.final_count}")
        print(f"\nDataset saved → {_OUT}")


if __name__ == "__main__":
    main()
