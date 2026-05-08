"""Polymarket data connector.

Fetches active markets and current prices from the Gamma API.
No authentication required for read-only market data.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

GAMMA_API = "https://gamma-api.polymarket.com"
REQUEST_TIMEOUT = 10.0
MAX_RETRIES = 3


@dataclass
class PolymarketMarket:
    id: str
    question: str
    yes_price: float
    no_price: float
    volume: float
    close_date: str


def _parse_outcome_prices(raw: object) -> tuple[float, float]:
    """Extract YES and NO prices from the Gamma API outcomePrices field."""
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


def _parse_market(raw: dict) -> PolymarketMarket | None:
    market_id = raw.get("conditionId") or raw.get("id", "")
    question = raw.get("question", "").strip()

    if not market_id or not question:
        return None

    yes_price, no_price = _parse_outcome_prices(raw.get("outcomePrices"))

    volume_raw = raw.get("volume") or raw.get("usdcVolume") or 0
    try:
        volume = float(volume_raw)
    except (ValueError, TypeError):
        volume = 0.0

    close_date = raw.get("endDateIso") or raw.get("endDate") or ""

    return PolymarketMarket(
        id=market_id,
        question=question,
        yes_price=yes_price,
        no_price=no_price,
        volume=volume,
        close_date=close_date,
    )


async def fetch_markets(limit: int = 50) -> list[PolymarketMarket]:
    """Fetch active binary markets from the Gamma API."""
    params = {
        "active": "true",
        "closed": "false",
        "limit": limit,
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
        if market is not None:
            markets.append(market)

    logger.info("Fetched %d active markets from Polymarket", len(markets))
    return markets


async def fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
    """Fetch a single market by its condition ID."""
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        try:
            resp = await client.get(f"{GAMMA_API}/markets/{market_id}")
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return _parse_market(resp.json())
        except httpx.RequestError as e:
            logger.error("Failed to fetch market %s: %s", market_id, e)
            raise
