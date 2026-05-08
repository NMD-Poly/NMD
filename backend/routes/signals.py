"""Signal endpoint: computes edge, Kelly (horizon-aware), and EV_ROI."""

from fastapi import APIRouter, HTTPException

from backend.engine.edge import compute_edge
from backend.engine.ev import compute_ev, horizon_label, kelly_safety_for_horizon
from backend.engine.kelly import compute_kelly
from backend.models.schemas import SignalDirection, SignalRequest, SignalResponse

router = APIRouter()


@router.post("/signals", response_model=SignalResponse)
def calculate_signal(body: SignalRequest):
    """Compute trading signal from a probability estimate.

    horizon_hours adjusts Kelly safety factor and EV threshold.
    Default is 720h (30 days) which uses standard 0.25 safety factor.
    """
    try:
        edge_result = compute_edge(body.p_model, body.p_market)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    safety = kelly_safety_for_horizon(body.horizon_hours)

    try:
        kelly_result = compute_kelly(body.p_model, body.p_market, body.bankroll, safety)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    try:
        ev = compute_ev(body.p_model, body.p_market, body.horizon_hours)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    return SignalResponse(
        edge=round(edge_result.edge, 4),
        direction=SignalDirection(edge_result.direction.value),
        full_kelly=kelly_result.full_kelly,
        kelly_fraction=kelly_result.kelly_fraction,
        recommended_size=kelly_result.recommended_size,
        p_model=body.p_model,
        p_market=body.p_market,
        bankroll=body.bankroll,
        ev_roi=ev.ev_roi,
        ev_threshold=ev.ev_threshold,
        horizon_label=horizon_label(body.horizon_hours),
        horizon_hours=round(body.horizon_hours, 1),
    )
