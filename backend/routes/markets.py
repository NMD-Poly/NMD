from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.data.polymarket import fetch_markets, fetch_market_by_id
from backend.models.schemas import MarketResponse

router = APIRouter()


@router.get("/markets", response_model=list[MarketResponse])
async def list_markets(limit: int = 50):
    """Return active Polymarket markets ordered by volume."""
    try:
        markets = await fetch_markets(limit=min(limit, 100))
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Polymarket API unavailable: {e}")

    return [
        MarketResponse(
            id=m.id,
            question=m.question,
            yes_price=m.yes_price,
            no_price=m.no_price,
            volume=m.volume,
            close_date=m.close_date,
        )
        for m in markets
    ]


@router.get("/markets/{market_id}", response_model=MarketResponse)
async def get_market(market_id: str):
    """Return a single market by its condition ID."""
    try:
        market = await fetch_market_by_id(market_id)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Polymarket API unavailable: {e}")

    if market is None:
        raise HTTPException(status_code=404, detail=f"Market {market_id!r} not found")

    return MarketResponse(
        id=market.id,
        question=market.question,
        yes_price=market.yes_price,
        no_price=market.no_price,
        volume=market.volume,
        close_date=market.close_date,
    )
