from dataclasses import dataclass
from typing import Literal, cast

PositionSide = Literal["YES", "NO"]
MAX_POSITION_FRACTION = 0.10
MAX_SAFETY_FACTOR = 0.25


@dataclass
class KellyResult:
    full_kelly: float  # side-aware full Kelly fraction f*
    kelly_fraction: float  # fractional Kelly applied (full_kelly × safety_factor)
    recommended_size: float  # bankroll × kelly_fraction in currency units


def _normalize_side(side: str) -> PositionSide:
    normalized = side.upper()
    if normalized not in {"YES", "NO"}:
        raise ValueError(f"side must be YES or NO, got {side!r}")
    return cast(PositionSide, normalized)


def cap_position_size(
    size: float,
    bankroll: float,
    cap_fraction: float = MAX_POSITION_FRACTION,
) -> float:
    """Cap a position size to the absolute bankroll risk limit."""
    if size < 0:
        raise ValueError(f"size must be non-negative, got {size}")
    if bankroll < 0:
        raise ValueError(f"bankroll must be non-negative, got {bankroll}")
    if cap_fraction < 0:
        raise ValueError(f"cap_fraction must be non-negative, got {cap_fraction}")

    return round(min(size, bankroll * cap_fraction), 2)


def compute_kelly(
    p_model: float,
    p_market: float,
    bankroll: float,
    safety_factor: float = 0.25,
    side: str = "YES",
    net_edge: float | None = None,
) -> KellyResult:
    """Compute fractional Kelly position size.

    Formula:
        YES: f* = net_edge / (1 - p_market)
        NO:  f* = net_edge / p_market

    When net_edge is omitted, the gross side edge is used for backward
    compatibility. Signal routes should pass fee-adjusted net edge.

    Fractional Kelly: f_frac = f* × safety_factor (default 0.25)
    Returns recommended_size = 0 when edge is zero or negative.

    Raises ValueError for inputs outside valid ranges.
    """
    if not 0 <= p_model <= 1:
        raise ValueError(f"p_model must be in [0, 1], got {p_model}")
    if not 0 < p_market < 1:
        raise ValueError(f"p_market must be in (0, 1), got {p_market}")
    if bankroll < 0:
        raise ValueError(f"bankroll must be non-negative, got {bankroll}")
    if safety_factor < 0:
        raise ValueError(f"safety_factor must be non-negative, got {safety_factor}")
    if net_edge is not None and net_edge < 0:
        return KellyResult(full_kelly=0.0, kelly_fraction=0.0, recommended_size=0.0)

    normalized_side = _normalize_side(side)
    if normalized_side == "YES":
        side_edge = p_model - p_market
        denominator = 1.0 - p_market
    else:
        side_edge = p_market - p_model
        denominator = p_market

    edge_for_sizing = side_edge if net_edge is None else net_edge
    if side_edge <= 0 or edge_for_sizing <= 0:
        return KellyResult(full_kelly=0.0, kelly_fraction=0.0, recommended_size=0.0)

    full_kelly = edge_for_sizing / denominator
    applied_safety = min(safety_factor, MAX_SAFETY_FACTOR)
    kelly_fraction = full_kelly * applied_safety
    recommended_size = bankroll * kelly_fraction

    return KellyResult(
        full_kelly=round(full_kelly, 6),
        kelly_fraction=round(kelly_fraction, 6),
        recommended_size=round(recommended_size, 2),
    )
