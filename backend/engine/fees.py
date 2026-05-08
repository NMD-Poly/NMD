"""Polymarket dynamic taker fees (STRATEGY.md §2.1).

Polymarket charges a fee that peaks near the 50/50 price and drops to zero at
the extremes. This is a defensive design: when the market is uncertain (≈ 0.5),
the protocol earns the most, and small edges (~ 2%) can flip negative once the
fee is netted out.

Conservative model used in this codebase:

    fee(q) = fee_max · 4 · q · (1 − q)

with `fee_max = 0.018` (1.8%). The factor 4 ensures the parabola hits exactly
`fee_max` at `q = 0.5` and zero at the boundaries.

Subtract the fee from gross edge **before** the EV-threshold check so a 2%
nominal edge is correctly classified as a SKIP when the fee eats most of it.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_FEE_MAX = 0.018


@dataclass(frozen=True)
class FeeAdjustedEdge:
    gross_edge: float       # p_model - p_market
    fee: float              # fee at p_market
    net_edge: float         # gross_edge - fee
    net_ev_roi: float       # net_edge / p_market (cost basis for YES buys)


def taker_fee(p: float, fee_max: float = DEFAULT_FEE_MAX) -> float:
    """Return the Polymarket taker fee at probability `p`.

    The fee is symmetric: the same value applies whether you buy YES at price
    `p` or buy NO at price `1 - p`.

    Args:
        p: market price in [0, 1].
        fee_max: maximum fee (at p = 0.5). Defaults to 1.8%.

    Returns:
        Fee fraction (e.g. 0.012 = 1.2%).

    Raises:
        ValueError: if `p` is outside [0, 1] or `fee_max` is negative.
    """
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"p must be in [0, 1], got {p}")
    if fee_max < 0.0:
        raise ValueError(f"fee_max must be non-negative, got {fee_max}")

    return fee_max * 4.0 * p * (1.0 - p)


def apply_fees(
    p_model: float,
    p_market: float,
    fee_max: float = DEFAULT_FEE_MAX,
) -> FeeAdjustedEdge:
    """Compute net edge and net EV ROI after Polymarket taker fee.

    For YES buys the cost basis is `p_market`; the fee is the same for either side.
    A negative `net_edge` means the fee has already eaten the edge — caller
    should treat as SKIP.

    Raises:
        ValueError: probabilities out of range or `p_market = 0`.
    """
    if not 0.0 <= p_model <= 1.0:
        raise ValueError(f"p_model must be in [0, 1], got {p_model}")
    if not 0.0 < p_market < 1.0:
        raise ValueError(f"p_market must be in (0, 1), got {p_market}")

    gross = p_model - p_market
    fee = taker_fee(p_market, fee_max=fee_max)

    if gross >= 0:
        net = gross - fee
        net_roi = net / p_market
    else:
        # Buying NO at price (1 - p_market). Cost basis is (1 - p_market).
        net = (-gross) - fee
        net_roi = net / (1.0 - p_market)

    return FeeAdjustedEdge(
        gross_edge=round(gross, 6),
        fee=round(fee, 6),
        net_edge=round(net, 6),
        net_ev_roi=round(net_roi, 6),
    )
