"""Expected Value calculation with market-horizon-aware thresholds.

EV_ROI = edge / cost_of_position
- For YES position: cost = yes_price = p_market → EV_ROI = (p_model - p_market) / p_market
- For NO position:  cost = no_price = (1-p_market) → EV_ROI = (p_market - p_model) / (1-p_market)

Thresholds scale with market horizon to require higher confidence on expiring markets.
Kelly safety factor also scales with horizon.
"""

from dataclasses import dataclass


@dataclass
class EVResult:
    ev_yes: float           # p_model - p_market (raw edge for YES)
    ev_no: float            # p_market - p_model (raw edge for NO)
    ev_roi: float           # ROI on the relevant position (positive = opportunity)
    ev_threshold: float     # minimum ROI required for this market horizon
    exceeds_threshold: bool
    horizon_hours: float
    horizon_label: str


def horizon_label(hours: float) -> str:
    if hours < 24:
        return "EXPIRES TODAY"
    elif hours < 72:
        return "SHORT"
    elif hours < 336:  # 14 days
        return "MEDIUM"
    else:
        return "LONG"


def ev_threshold_for_horizon(horizon_hours: float) -> float:
    """Minimum |EV_ROI| required to escalate to LLM / surface a signal.

    Expiring markets need a bigger edge because there's no time for
    mispricing to correct — resolution uncertainty is highest.
    """
    if horizon_hours < 6:
        return float("inf")   # never trade markets about to expire
    elif horizon_hours < 48:
        return 0.12           # < 2 days: need 12% ROI
    elif horizon_hours < 168:
        return 0.09           # < 1 week: need 9% ROI
    else:
        return 0.07           # 1+ week: standard 7% ROI


def kelly_safety_for_horizon(horizon_hours: float) -> float:
    """Quarter-Kelly safety factor, reduced for short-horizon markets."""
    if horizon_hours < 48:
        return 0.15
    elif horizon_hours < 168:
        return 0.20
    else:
        return 0.25


def compute_ev(
    p_model: float,
    p_market: float,
    horizon_hours: float,
) -> EVResult:
    """Compute EV metrics for a given probability estimate and market horizon.

    Raises ValueError if probabilities are outside [0, 1] or market is expired.
    """
    if not 0 <= p_model <= 1:
        raise ValueError(f"p_model must be in [0, 1], got {p_model}")
    if not 0 < p_market < 1:
        raise ValueError(f"p_market must be in (0, 1), got {p_market}")

    ev_yes = p_model - p_market
    ev_no = p_market - p_model  # = -ev_yes

    # ROI on the better side
    if ev_yes >= 0:
        ev_roi = ev_yes / p_market
    else:
        ev_roi = ev_no / (1.0 - p_market)

    threshold = ev_threshold_for_horizon(horizon_hours)
    label = horizon_label(horizon_hours)

    return EVResult(
        ev_yes=round(ev_yes, 4),
        ev_no=round(ev_no, 4),
        ev_roi=round(ev_roi, 4),
        ev_threshold=threshold,
        exceeds_threshold=ev_roi >= threshold,
        horizon_hours=round(horizon_hours, 1),
        horizon_label=label,
    )
