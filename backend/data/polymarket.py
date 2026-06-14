"""Polymarket data connector.

Fetches open markets and current prices from the Gamma API.
No authentication required for read-only market data.

Musk tweet-count markets are discovered via the Gamma /events endpoint
(tag="Elon Musk", filtered to tweet-count questions) plus the
series_slug="elon-tweets" fallback. XTracker is tried as a supplemental slug
source when available.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)

GAMMA_API = "https://gamma-api.polymarket.com"
XTRACKER_API = "https://xtracker.polymarket.com/api"
XTRACKER_MUSK_USER_ID = "c4e2a911-36ec-4453-8a39-1edb5e6b2969"
ELON_TWEETS_SERIES_SLUG = "elon-tweets"
REQUEST_TIMEOUT = 10.0
MAX_RETRIES = 3
MIN_TAG_MARKETS_BEFORE_SERIES_FALLBACK = 3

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
    fee_rate: float | None = None
    fee_exponent: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    spread: float | None = None
    active: bool = True
    closed: bool = False
    accepting_orders: bool | None = None
    uma_resolution_status: str | None = None
    closed_time: str | None = None
    is_tradable: bool = True
    resolved: bool = False
    winner: str | None = None


def _parse_bool(raw: object, *, default: bool = False) -> bool:
    if isinstance(raw, str):
        value = raw.strip().lower()
        if value == "true":
            return True
        if value == "false":
            return False
        return default
    if raw is None:
        return default
    return bool(raw)


def _parse_optional_bool(raw: object) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        value = raw.strip().lower()
        if value == "true":
            return True
        if value == "false":
            return False
        return None
    return bool(raw)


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

    # Prefer endDate (has time, e.g. "2026-05-12T16:00:00Z") over endDateIso (date-only).
    # Date-only strings compare incorrectly against now_iso (datetime string).
    close_date = raw.get("endDate") or raw.get("endDateIso") or ""

    slug = raw.get("slug") or event_slug or None

    clob_ids_raw = raw.get("clobTokenIds") or []
    if isinstance(clob_ids_raw, str):
        try:
            clob_ids_raw = json.loads(clob_ids_raw)
        except Exception:
            clob_ids_raw = []
    clob_ids: list = clob_ids_raw if isinstance(clob_ids_raw, list) else []
    token_id = clob_ids[0] if clob_ids else None

    # Prefer event slug for the URL (produces the clean /event/ URL)
    url_slug = event_slug or slug
    polymarket_url = f"https://polymarket.com/event/{url_slug}" if url_slug else None

    last_trade_raw = raw.get("lastTradePrice")
    try:
        last_trade_price = float(last_trade_raw) if last_trade_raw is not None else None
    except (ValueError, TypeError):
        last_trade_price = None

    best_bid_raw = raw.get("bestBid")
    try:
        best_bid = float(best_bid_raw) if best_bid_raw is not None else None
    except (ValueError, TypeError):
        best_bid = None

    best_ask_raw = raw.get("bestAsk")
    try:
        best_ask = float(best_ask_raw) if best_ask_raw is not None else None
    except (ValueError, TypeError):
        best_ask = None

    spread: float | None = None
    if best_bid is not None and best_ask is not None:
        spread = max(0.0, best_ask - best_bid)

    active = _parse_bool(raw.get("active"), default=True)
    closed = _parse_bool(raw.get("closed"), default=False)
    accepting_orders = _parse_optional_bool(raw.get("acceptingOrders"))
    resolved = _parse_bool(raw.get("resolved"), default=False)
    uma_resolution_raw = raw.get("umaResolutionStatus")
    uma_resolution_status = (
        uma_resolution_raw.strip().lower()
        if isinstance(uma_resolution_raw, str) and uma_resolution_raw.strip()
        else None
    )
    closed_time = raw.get("closedTime") or None

    winner_raw = raw.get("winner")
    winner = winner_raw.strip().upper() if isinstance(winner_raw, str) else None
    if winner == "":
        winner = None

    fee_rate: float | None = None
    fee_exponent: float | None = None
    fee_schedule = raw.get("feeSchedule")
    if isinstance(fee_schedule, dict):
        try:
            fee_rate_raw = fee_schedule.get("rate")
            fee_rate = float(fee_rate_raw) if fee_rate_raw is not None else None
        except (TypeError, ValueError):
            fee_rate = None
        try:
            fee_exponent_raw = fee_schedule.get("exponent")
            fee_exponent = (
                float(fee_exponent_raw) if fee_exponent_raw is not None else None
            )
        except (TypeError, ValueError):
            fee_exponent = None

    is_tradable = (
        active
        and not closed
        and not resolved
        and accepting_orders is not False
        and uma_resolution_status != "resolved"
    )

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
        fee_rate=fee_rate,
        fee_exponent=fee_exponent,
        best_bid=best_bid,
        best_ask=best_ask,
        spread=spread,
        active=active,
        closed=closed,
        accepting_orders=accepting_orders,
        uma_resolution_status=uma_resolution_status,
        closed_time=closed_time,
        is_tradable=is_tradable,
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


def _tracking_is_open(tracking: dict, now: datetime) -> bool:
    """Return whether an XTracker tracking can still map to an open event."""
    end_raw = (
        tracking.get("endDate")
        or tracking.get("endTime")
        or tracking.get("periodEnd")
        or tracking.get("end")
    )
    end_dt = _parse_gamma_datetime(str(end_raw) if end_raw else None)
    return end_dt is None or end_dt > now


async def _fetch_musk_slugs_from_xtracker() -> list[str]:
    """Return current/future event slugs for @elonmusk from XTracker trackings."""
    now = datetime.now(timezone.utc)
    url = f"{XTRACKER_API}/users/elonmusk/trackings"
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            payload = resp.json()
            trackings = payload.get("data", payload) if isinstance(payload, dict) else payload
            slugs: list[str] = []
            seen: set[str] = set()
            for t in trackings:
                if not isinstance(t, dict) or not _tracking_is_open(t, now):
                    continue
                link = t.get("marketLink") or ""
                if not link:
                    continue
                slug = _slug_from_market_link(link)
                if slug and slug not in seen:
                    seen.add(slug)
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
                    m.start_date = event_start or raw.get("gameStartTime") or raw.get("startTime")
                    out.append(m)
            return out
        except Exception as exc:
            logger.warning("Failed to fetch event %s: %s", slug, exc)
            return []


def _is_tweet_count_market(question: str) -> bool:
    """True if the market question is a Musk tweet-count bracket question."""
    q = question.lower()
    return "tweet" in q or ("post" in q and ("musk" in q or "elon" in q or "@" in q))


def _parse_gamma_datetime(value: str | None) -> datetime | None:
    if not value:
        return None

    raw = value.strip()
    if not raw:
        return None

    try:
        if "T" not in raw:
            raw = f"{raw}T16:00:00Z"
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _market_closes_after_now(market: PolymarketMarket, now: datetime) -> bool:
    close_dt = _parse_gamma_datetime(market.close_date)
    return close_dt is not None and close_dt > now


def _markets_from_events(
    events: list[dict],
    *,
    now: datetime,
    seen: set[str] | None = None,
) -> list[PolymarketMarket]:
    out: list[PolymarketMarket] = []
    seen = seen if seen is not None else set()

    for event in events:
        slug = event.get("slug") or None
        event_start = event.get("startTime") or event.get("startDate") or None
        raw_markets: list[dict] = event.get("markets", [])

        for raw in raw_markets:
            m = _parse_market(raw, event_slug=slug)
            if m is None or m.id in seen:
                continue
            if not _market_closes_after_now(m, now):
                continue
            if not _is_tweet_count_market(m.question):
                continue
            m.start_date = event_start or raw.get("gameStartTime") or raw.get("startTime")
            seen.add(m.id)
            out.append(m)

    return out


async def _fetch_musk_markets_from_gamma() -> list[PolymarketMarket]:
    """Discover Musk tweet-count markets via Gamma /events."""
    now = datetime.now(timezone.utc)
    series_params = {
        "closed": "false",
        "series_slug": ELON_TWEETS_SERIES_SLUG,
        "limit": 200,
    }

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        try:
            resp = await client.get(f"{GAMMA_API}/events", params=series_params)
            resp.raise_for_status()
            series_events: list[dict] = resp.json()
        except Exception as exc:
            logger.warning("Gamma series search failed: %s", exc)
            series_events = []

    seen: set[str] = set()
    out = _markets_from_events(series_events, now=now, seen=seen)

    if len(out) < MIN_TAG_MARKETS_BEFORE_SERIES_FALLBACK:
        tag_params = {
            "closed": "false",
            "tag": "Elon Musk",
            "limit": 200,
        }
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            try:
                resp = await client.get(f"{GAMMA_API}/events", params=tag_params)
                resp.raise_for_status()
                tag_events: list[dict] = resp.json()
                out.extend(_markets_from_events(tag_events, now=now, seen=seen))
            except Exception as exc:
                logger.warning("Gamma events tag search failed: %s", exc)

    logger.info("Gamma search found %d open tweet-count markets", len(out))
    return out


async def fetch_musk_markets() -> list[PolymarketMarket]:
    """Fetch all open @elonmusk tweet-count markets.

    Strategy:
    1. Gamma elon-tweets series plus tag fallback (primary — no geo-block)
    2. XTracker current/future slug list for short-window and monthly events
    Results are merged, deduplicated, and sorted by close date.
    """
    now = datetime.now(timezone.utc)

    # Primary: Gamma tag search
    gamma_markets = await _fetch_musk_markets_from_gamma()

    # Supplemental: XTracker slugs (best-effort, may be geo-blocked).
    # Gamma series currently covers weekly events; XTracker is needed for
    # overlapping short-window and monthly slug discovery. The helper filters
    # historical trackings before we fetch event payloads.
    xtracker_slugs = await _fetch_musk_slugs_from_xtracker()

    seen: set[str] = {m.id for m in gamma_markets}
    all_markets: list[PolymarketMarket] = list(gamma_markets)

    if xtracker_slugs:
        # Fetch all slugs in parallel — sequential fetches time out the frontend (35 × 10s).
        slug_results = await asyncio.gather(
            *[_fetch_event_markets(slug) for slug in xtracker_slugs],
            return_exceptions=True,
        )
        for result in slug_results:
            if isinstance(result, Exception):
                continue
            for m in result:
                if m.id in seen:
                    continue
                if not _market_closes_after_now(m, now):
                    continue
                if not _is_tweet_count_market(m.question):
                    continue
                seen.add(m.id)
                all_markets.append(m)

    if not all_markets:
        logger.warning("No open Musk tweet-count markets found via Gamma or XTracker")

    # Sort: soonest closing first (highest urgency for trading)
    all_markets.sort(key=lambda m: m.close_date or "9999")
    logger.info("Fetched %d total open Musk tweet-count markets", len(all_markets))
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

    Gamma API's /markets/{id} path expects a numeric id, not condition ID.
    Use the condition_ids query param to filter by condition ID server-side.
    """
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        try:
            normalized_market_id = market_id.strip().lower()
            base_params = {"condition_ids": market_id, "limit": 100}
            param_sets = [
                base_params,
                {**base_params, "closed": "true"},
            ]

            for params in param_sets:
                resp = await client.get(f"{GAMMA_API}/markets", params=params)
                resp.raise_for_status()
                results = resp.json()
                if not isinstance(results, list) or not results:
                    continue

                for raw in results:
                    condition_id = str(raw.get("conditionId") or "").strip().lower()
                    if condition_id != normalized_market_id:
                        continue
                    market = _parse_market(raw)
                    if market is None:
                        continue
                    if params.get("closed") == "true":
                        logger.info("fetched closed market via param=%s", "closed")
                    return market

                logger.warning(
                    "Gamma returned %d market rows but none matched conditionId=%s",
                    len(results),
                    market_id,
                )

            return None
        except httpx.RequestError as e:
            logger.error("Failed to fetch market %s: %s", market_id, e)
            raise
