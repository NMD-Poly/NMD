from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend.data.polymarket import (
    DEFAULT_RECENT_CLOSED_EVENT_DAYS,
    fetch_markets,
    fetch_market_by_id,
)
from backend.models.schemas import MarketResponse

router = APIRouter()


def _to_response(m) -> MarketResponse:
    return MarketResponse(
        id=m.id,
        question=m.question,
        yes_price=m.yes_price,
        no_price=m.no_price,
        volume=m.volume,
        volume_24h=m.volume_24h,
        close_date=m.close_date,
        slug=m.slug,
        token_id=m.token_id,
        polymarket_url=m.polymarket_url,
        last_trade_price=m.last_trade_price,
        start_date=m.start_date,
        fee_rate=m.fee_rate,
        fee_exponent=m.fee_exponent,
        best_bid=m.best_bid,
        best_ask=m.best_ask,
        spread=m.spread,
        active=m.active,
        closed=m.closed,
        accepting_orders=m.accepting_orders,
        uma_resolution_status=m.uma_resolution_status,
        closed_time=m.closed_time,
        is_tradable=m.is_tradable,
    )


@router.get("/markets", response_model=list[MarketResponse])
async def list_markets(
    limit: int = Query(
        50,
        ge=1,
        le=500,
        description=(
            "Maximum market rows. For musk_only=true, the final event group is "
            "kept complete, so the response may exceed this value."
        ),
    ),
    musk_only: bool = Query(False),
    include_recent_closed: bool = Query(
        False,
        description="Include recent closed tweet-count events for musk_only=true.",
    ),
    recent_closed_days: int = Query(
        DEFAULT_RECENT_CLOSED_EVENT_DAYS,
        ge=0,
        le=30,
        description="Lookback window for include_recent_closed when musk_only=true.",
    ),
    q: str | None = Query(None, description="Keyword filter on market question"),
):
    """Return active Polymarket markets ordered by volume.

    Use ?musk_only=true to filter to Elon Musk-related markets.
    Use ?q=tesla to filter by keyword.
    """
    try:
        markets = await fetch_markets(
            limit=limit,
            musk_only=musk_only,
            keyword=q,
            include_recent_closed=include_recent_closed,
            recent_closed_days=recent_closed_days,
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Polymarket API unavailable: {e}")

    return [_to_response(m) for m in markets]


@router.get("/markets/{market_id}", response_model=MarketResponse)
async def get_market(market_id: str):
    """Return a single market by its condition ID."""
    try:
        market = await fetch_market_by_id(market_id)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Polymarket API unavailable: {e}")

    if market is None:
        raise HTTPException(status_code=404, detail=f"Market {market_id!r} not found")

    return _to_response(market)
