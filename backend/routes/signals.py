"""Signal endpoint — orchestrates the full math pipeline.

Strategy reference: STRATEGY.md §1, §2, §5.

Flow per request:
    1. compute_edge       — gross edge & direction
    2. apply_fees         — subtract Polymarket taker fee curve
    3. compute_kelly      — fractional Kelly with horizon-scaled α
    4. gamma_factor       — √(T_remaining / T_initial) decay
    5. (optional) fetch_book + compute_metrics — OBI, VAMP, slippage
    6. assemble SignalResponse with `polymarket_url` deep link

The endpoint never executes orders — see backend/engine/executor.py for the
Mode AUTO stub.
"""

import logging

from fastapi import APIRouter, HTTPException

from backend.data.clob import fetch_book
from backend.engine.edge import compute_edge
from backend.engine.ev import compute_ev, horizon_label, kelly_safety_for_horizon
from backend.engine.fees import apply_fees
from backend.engine.gamma_reduction import gamma_factor, reduce_size
from backend.engine.kelly import compute_kelly
from backend.engine.microstructure import compute_metrics, compute_slippage
from backend.models.schemas import (
    MicrostructureBlock,
    SignalDirection,
    SignalRequest,
    SignalResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _build_polymarket_url(market_id: str | None, slug: str | None) -> str | None:
    """Compose a Mode-B deep link to the Polymarket UI.

    Slug is preferred (clean URL); condition_id is the fallback. Returns None
    when neither is supplied so the frontend hides the button.
    """
    if slug:
        return f"https://polymarket.com/event/{slug}"
    if market_id:
        return f"https://polymarket.com/market/{market_id}"
    return None


@router.post("/signals", response_model=SignalResponse)
async def calculate_signal(body: SignalRequest):
    """Compute the full trading signal.

    All math (edge, fees, Kelly, gamma, OBI, VAMP) runs in-process and is
    deterministic given the request. The only network call is the optional
    CLOB orderbook fetch when `token_id` is provided.
    """
    # 1. Edge + direction
    try:
        edge_result = compute_edge(body.p_model, body.p_market)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # 2. Fees → net edge
    try:
        fee_block = apply_fees(body.p_model, body.p_market)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # 3. Kelly with horizon-scaled safety
    safety = kelly_safety_for_horizon(body.horizon_hours)
    try:
        kelly_result = compute_kelly(
            body.p_model, body.p_market, body.bankroll, safety
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # 4. Gamma reduction — decay size as we approach resolution
    initial_h = body.initial_horizon_hours or body.horizon_hours
    g_factor = gamma_factor(body.horizon_hours, initial_h)
    size_final = reduce_size(
        kelly_result.recommended_size,
        body.horizon_hours,
        initial_h,
    )

    # 5. EV (legacy gross + threshold)
    try:
        ev = compute_ev(body.p_model, body.p_market, body.horizon_hours)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # 6. Optional microstructure block from CLOB book
    micro_block: MicrostructureBlock | None = None
    blocked_reason: str | None = None
    if body.token_id:
        try:
            book = await fetch_book(body.token_id)
        except Exception as exc:
            logger.warning("CLOB book fetch failed for %s: %s", body.token_id, exc)
            book = None
        if book is not None and not book.is_empty:
            metrics = compute_metrics(book)
            slip_side = "YES" if edge_result.direction == SignalDirection.YES else "NO"
            slippage = compute_slippage(book, side=slip_side)
            micro_block = MicrostructureBlock(
                obi=metrics.obi,
                vamp=metrics.vamp,
                best_bid=metrics.best_bid,
                best_ask=metrics.best_ask,
                spread=metrics.spread,
                bid_size=metrics.bid_size,
                ask_size=metrics.ask_size,
                is_thin=metrics.is_thin,
                slippage=round(slippage, 6),
            )
            # Skip when slippage eats more than half the raw edge ROI
            # (STRATEGY §1.3).
            if abs(edge_result.edge) > 0:
                slippage_ratio = slippage / abs(edge_result.edge)
                if slippage_ratio > 0.5 or metrics.is_thin:
                    blocked_reason = "BOOK_TOO_THIN" if metrics.is_thin else "SLIPPAGE_OVER_50PCT"

    # When blocked, neutralize the direction so the frontend renders SKIP.
    direction = (
        SignalDirection.NONE
        if blocked_reason is not None
        else SignalDirection(edge_result.direction.value)
    )

    return SignalResponse(
        edge=round(edge_result.edge, 4),
        direction=direction,
        full_kelly=kelly_result.full_kelly,
        kelly_fraction=kelly_result.kelly_fraction,
        recommended_size=kelly_result.recommended_size,
        size_final=size_final,
        gamma_factor=round(g_factor, 6),
        p_model=body.p_model,
        p_market=body.p_market,
        bankroll=body.bankroll,
        fee=fee_block.fee,
        net_edge=fee_block.net_edge,
        ev_roi=ev.ev_roi,
        ev_roi_net=fee_block.net_ev_roi,
        ev_threshold=ev.ev_threshold,
        horizon_label=horizon_label(body.horizon_hours),
        horizon_hours=round(body.horizon_hours, 1),
        initial_horizon_hours=round(initial_h, 1),
        microstructure=micro_block,
        polymarket_url=_build_polymarket_url(body.market_id, body.market_slug),
        blocked_reason=blocked_reason,
    )
