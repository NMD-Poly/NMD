"""Polymarket data connector.

Fetches active markets and current prices from the Gamma API.
No authentication required for read-only market data.

Musk-specific markets are discovered via XTracker's /trackings endpoint
(which knows the exact Polymarket event slugs), then resolved through
the Gamma /events endpoint. This avoids keyword-searching the general
market list where tweet-count markets have too low volume to appear.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

GAMMA_API = "https://gamma-api.polymarket.com"
XTRACKER_API = "https://xtracker.polymarket.com/api"
XTRACKER_MUSK_USER_ID = "c4e2a911-36ec-4453-8a39-1edb5e6b2969"
REQUEST_TIMEOUT = 10.0
MAX_RETRIES = 3

MUSK_KEYWORDS = [
    "elon", "musk", "tesla", "spacex", "doge", "dogecoin",
    "twitter", "grok", "neuralink", "xai",
]


@dataclass
class PolymarketMarket:
    id: str
    question: str
    yes_price: float
    no_price: float
    volume: float
    volume_24h: float
    close_date: str
    slug: str | None = None
    token_id: str | None = None
    polymarket_url: str | None = None
    last_trade_price: float | None = None
    start_date: str | None = None   # event startTime (e.g. "2026-05-07T16:00:00Z")
    resolved: bool = False
    winner: str | None = None


def _parse_outcome_prices(raw: object) -> tuple[float, float]:
    try:
        if isinstance(raw, str):
            prices = json.loads(raw)
        else:
            prices = raw
        yes = float(prices[0])
        no = float(prices[1])
        return yes, no
    except Exception:
        return 0.5, 0.5


def _parse_market(raw: dict, event_slug: str | None = None) -> PolymarketMarket | None:
    condition_id = raw.get("conditionId", "")
    question = raw.get("question", "").strip()

    if not condition_id or not question:
        return None

    yes_price, no_price = _parse_outcome_prices(raw.get("outcomePrices"))

    volume_raw = raw.get("volume") or raw.get("usdcVolume") or 0
    try:
        volume = float(volume_raw)
    except (ValueError, TypeError):
        volume = 0.0

    volume_24h_raw = raw.get("volume24hr") or raw.get("volume24hrClob") or 0
    try:
        volume_24h = float(volume_24h_raw)
    except (ValueError, TypeError):
        volume_24h = 0.0

    close_date = raw.get("endDateIso") or raw.get("endDate") or ""

    slug = raw.get("slug") or event_slug or None

    clob_ids: list = raw.get("clobTokenIds") or []
    token_id = clob_ids[0] if clob_ids else None

    # Prefer event slug for the URL (produces the clean /event/ URL)
    url_slug = event_slug or slug
    polymarket_url = f"https://polymarket.com/event/{url_slug}" if url_slug else None

    last_trade_raw = raw.get("lastTradePrice")
    try:
        last_trade_price = float(last_trade_raw) if last_trade_raw is not None else None
    except (ValueError, TypeError):
        last_trade_price = None

    resolved_raw = raw.get("resolved", False)
    if isinstance(resolved_raw, str):
        resolved = resolved_raw.strip().lower() == "true"
    else:
        resolved = bool(resolved_raw)

    winner_raw = raw.get("winner")
    winner = winner_raw.strip().upper() if isinstance(winner_raw, str) else None
    if winner == "":
        winner = None

    return PolymarketMarket(
        id=condition_id,
        question=question,
        yes_price=yes_price,
        no_price=no_price,
        volume=volume,
        volume_24h=volume_24h,
        close_date=close_date,
        slug=url_slug,
        token_id=token_id,
        polymarket_url=polymarket_url,
        last_trade_price=last_trade_price,
        resolved=resolved,
        winner=winner,
    )


def _is_musk_related(market: PolymarketMarket) -> bool:
    text = market.question.lower()
    return any(kw in text for kw in MUSK_KEYWORDS)


def _slug_from_market_link(link: str) -> str | None:
    """Extract slug from https://polymarket.com/event/<slug>."""
    try:
        return link.rstrip("/").split("/event/")[-1] or None
    except Exception:
        return None


async def _fetch_musk_slugs_from_xtracker() -> list[str]:
    """Return active event slugs for @elonmusk from XTracker trackings."""
    url = f"{XTRACKER_API}/users/elonmusk/trackings"
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            payload = resp.json()
            trackings = payload.get("data", payload) if isinstance(payload, dict) else payload
            slugs: list[str] = []
            for t in trackings:
                link = t.get("marketLink") or ""
                if not link:
                    continue
                slug = _slug_from_market_link(link)
                if slug:
                    slugs.append(slug)
            return slugs
    except Exception as exc:
        logger.warning("XTracker trackings fetch failed: %s", exc)
        return []


async def _fetch_event_markets(slug: str) -> list[PolymarketMarket]:
    """Fetch all markets inside a Polymarket event by slug."""
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        try:
            resp = await client.get(f"{GAMMA_API}/events", params={"slug": slug})
            resp.raise_for_status()
            events = resp.json()
            if not events:
                return []
            event = events[0] if isinstance(events, list) else events
            event_start = event.get("startTime") or event.get("startDate") or None
            raw_markets: list[dict] = event.get("markets", [])
            out: list[PolymarketMarket] = []
            for raw in raw_markets:
                m = _parse_market(raw, event_slug=slug)
                if m is not None:
                    m.start_date = event_start
                    out.append(m)
            return out
        except Exception as exc:
            logger.warning("Failed to fetch event %s: %s", slug, exc)
            return []


async def fetch_musk_markets() -> list[PolymarketMarket]:
    """Fetch @elonmusk tweet-count markets via XTracker → Gamma events API."""
    from datetime import datetime, timezone

    slugs = await _fetch_musk_slugs_from_xtracker()
    if not slugs:
        logger.warning("No Musk slugs found from XTracker, falling back to keyword search")
        return []

    now_iso = datetime.now(timezone.utc).isoformat()

    all_markets: list[PolymarketMarket] = []
    seen: set[str] = set()
    for slug in slugs:
        for m in await _fetch_event_markets(slug):
            if m.id in seen:
                continue
            # Drop markets that have already closed
            if m.close_date and m.close_date < now_iso:
                continue
            seen.add(m.id)
            all_markets.append(m)

    # Sort: soonest closing first (highest urgency for trading)
    all_markets.sort(key=lambda m: m.close_date or "9999")
    logger.info("Fetched %d active Musk markets via XTracker", len(all_markets))
    return all_markets


async def fetch_markets(
    limit: int = 50,
    musk_only: bool = False,
    keyword: str | None = None,
) -> list[PolymarketMarket]:
    """Fetch active Polymarket markets.

    When musk_only=True, uses XTracker to find the exact tweet-count markets
    instead of keyword-searching the general volume-sorted list.
    """
    if musk_only:
        markets = await fetch_musk_markets()
        if keyword:
            markets = [m for m in markets if keyword.lower() in m.question.lower()]
        return markets[:limit]

    fetch_limit = min(limit, 100)
    params: dict = {
        "active": "true",
        "closed": "false",
        "limit": fetch_limit,
        "order": "volume",
        "ascending": "false",
    }

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = await client.get(f"{GAMMA_API}/markets", params=params)
                resp.raise_for_status()
                raw_list: list[dict] = resp.json()
                break
            except httpx.HTTPStatusError as e:
                logger.warning("Polymarket API HTTP error (attempt %d): %s", attempt, e)
                if attempt == MAX_RETRIES:
                    raise
            except httpx.RequestError as e:
                logger.warning("Polymarket API request error (attempt %d): %s", attempt, e)
                if attempt == MAX_RETRIES:
                    raise

    markets: list[PolymarketMarket] = []
    for raw in raw_list:
        market = _parse_market(raw)
        if market is None:
            continue
        if keyword and keyword.lower() not in market.question.lower():
            continue
        markets.append(market)

    logger.info("Fetched %d active markets from Polymarket", len(markets))
    return markets[:limit]


async def fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
    """Fetch a single market by its condition ID.

    Gamma API's /markets/{id} path expects a numeric id, not conditionId.
    Using query param conditionId avoids the 422 error.
    """
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        try:
            resp = await client.get(
                f"{GAMMA_API}/markets",
                params={"conditionId": market_id, "limit": 1},
            )
            resp.raise_for_status()
            results = resp.json()
            if not results:
                return None
            return _parse_market(results[0])
        except httpx.RequestError as e:
            logger.error("Failed to fetch market %s: %s", market_id, e)
            raise
