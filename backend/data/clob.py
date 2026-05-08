"""Polymarket CLOB read-only client.

Strategy reference: STRATEGY.md §1.3, §4.1.

Mode B (manual) only **reads** the book to compute OBI and VAMP. We never
sign or post orders from the backend — that is reserved for Mode AUTO and
gated behind `engine/executor.py`.

Endpoint:
    GET https://clob.polymarket.com/book?token_id=<token_id>

A token_id is the per-outcome ERC-1155 ID. A binary market has two of them
(YES and NO). The Gamma API exposes them inside `clobTokenIds`. Callers pick
the side they want to price (typically YES for our long bias).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

CLOB_API = "https://clob.polymarket.com"
REQUEST_TIMEOUT = 5.0
MAX_RETRIES = 2


@dataclass(frozen=True)
class BookLevel:
    price: float
    size: float


@dataclass(frozen=True)
class OrderBook:
    token_id: str
    bids: list[BookLevel]    # descending price
    asks: list[BookLevel]    # ascending price

    @property
    def best_bid(self) -> BookLevel | None:
        return self.bids[0] if self.bids else None

    @property
    def best_ask(self) -> BookLevel | None:
        return self.asks[0] if self.asks else None

    @property
    def is_empty(self) -> bool:
        return not self.bids or not self.asks


def _parse_levels(raw: list[dict]) -> list[BookLevel]:
    """Parse `[{"price": "0.49", "size": "120"}, ...]` from CLOB payload."""
    levels: list[BookLevel] = []
    for r in raw:
        try:
            price = float(r["price"])
            size = float(r["size"])
        except (KeyError, TypeError, ValueError):
            continue
        if price <= 0.0 or price >= 1.0:
            # Polymarket prices are bounded in (0, 1). Skip garbage.
            continue
        if size <= 0.0:
            continue
        levels.append(BookLevel(price=price, size=size))
    return levels


def _normalize_book(token_id: str, raw: dict) -> OrderBook:
    bids_raw = raw.get("bids") or []
    asks_raw = raw.get("asks") or []
    bids = sorted(_parse_levels(bids_raw), key=lambda l: l.price, reverse=True)
    asks = sorted(_parse_levels(asks_raw), key=lambda l: l.price)
    return OrderBook(token_id=token_id, bids=bids, asks=asks)


async def fetch_book(token_id: str) -> OrderBook:
    """Fetch the order book for a single Polymarket CLOB token.

    Returns an empty `OrderBook` if the API responds 404 (token has no book yet)
    so callers can degrade gracefully instead of crashing the whole signal.

    Raises:
        httpx.HTTPError: on transport / 5xx after all retries.
    """
    if not token_id:
        raise ValueError("token_id must be a non-empty string")

    params = {"token_id": token_id}
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = await client.get(f"{CLOB_API}/book", params=params)
                if resp.status_code == 404:
                    logger.info("CLOB book 404 for token %s", token_id)
                    return OrderBook(token_id=token_id, bids=[], asks=[])
                resp.raise_for_status()
                return _normalize_book(token_id, resp.json())
            except httpx.HTTPError as exc:
                last_exc = exc
                logger.warning(
                    "CLOB book fetch failed (attempt %d): %s", attempt, exc
                )

    assert last_exc is not None
    raise last_exc
