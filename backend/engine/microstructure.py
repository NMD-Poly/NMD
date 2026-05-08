"""Order-book microstructure metrics (STRATEGY.md §1.3).

Computes OBI (order book imbalance) and VAMP (volume-adjusted mid price) from
top-of-book liquidity and produces a slippage estimate. The signal layer uses
these to gate entries: a thin book with `slippage > 0.5 · raw_edge` becomes a
SKIP in manual mode.

Inputs are the typed `OrderBook` from `backend.data.clob`.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.data.clob import BookLevel, OrderBook


@dataclass(frozen=True)
class MicrostructureMetrics:
    obi: float                  # in [-1, +1]
    vamp: float                 # volume-adjusted mid price, in (0, 1)
    best_bid: float
    best_ask: float
    spread: float               # ask - bid
    bid_size: float
    ask_size: float
    is_thin: bool               # True when one side has zero / tiny liquidity


def _top(levels: list[BookLevel]) -> BookLevel | None:
    return levels[0] if levels else None


def compute_obi(book: OrderBook) -> float:
    """Order Book Imbalance.

    OBI = (Q_bid - Q_ask) / (Q_bid + Q_ask)

    Returns 0.0 when both sides are empty (no signal).
    """
    bid = _top(book.bids)
    ask = _top(book.asks)
    q_bid = bid.size if bid else 0.0
    q_ask = ask.size if ask else 0.0
    total = q_bid + q_ask
    if total <= 0.0:
        return 0.0
    return (q_bid - q_ask) / total


def compute_vamp(book: OrderBook) -> float:
    """Volume-Adjusted Mid-Price.

    VAMP = (P_bid · Q_ask + P_ask · Q_bid) / (Q_bid + Q_ask)

    The asymmetric weighting (price on one side multiplied by **opposite**
    side's volume) is the canonical formulation: when ask volume is large, the
    mid leans toward the bid (because there is no resistance below).

    Returns the naive mid as a fallback when one side is missing, and 0.5
    when the book is fully empty.
    """
    bid = _top(book.bids)
    ask = _top(book.asks)
    if bid is None and ask is None:
        return 0.5
    if bid is None:
        return ask.price  # type: ignore[union-attr]
    if ask is None:
        return bid.price
    total = bid.size + ask.size
    if total <= 0.0:
        return (bid.price + ask.price) / 2.0
    return (bid.price * ask.size + ask.price * bid.size) / total


def compute_slippage(book: OrderBook, side: str = "YES") -> float:
    """Estimated slippage cost (in price units) when crossing the spread.

    For YES buys the cost is the gap between best ask and VAMP — that's how
    much we overpay versus the volume-weighted true mid. Returns 0 when the
    relevant side of the book is empty.

    Args:
        side: "YES" or "NO" (case-insensitive). Anything else raises.
    """
    side_u = side.upper()
    if side_u not in ("YES", "NO"):
        raise ValueError(f"side must be YES or NO, got {side!r}")

    vamp = compute_vamp(book)
    if side_u == "YES":
        ask = _top(book.asks)
        if ask is None:
            return 0.0
        return max(0.0, ask.price - vamp)
    # NO: we sell YES (or buy NO at price = 1 - bid). Slippage = vamp - bid.
    bid = _top(book.bids)
    if bid is None:
        return 0.0
    return max(0.0, vamp - bid.price)


# Threshold below which we flag the book as thin and warn the user.
THIN_BOOK_SIZE_USD = 50.0


def compute_metrics(book: OrderBook) -> MicrostructureMetrics:
    """Full snapshot of book metrics in one call. Used by the signals route."""
    bid = _top(book.bids)
    ask = _top(book.asks)
    bid_price = bid.price if bid else 0.0
    ask_price = ask.price if ask else 1.0
    bid_size = bid.size if bid else 0.0
    ask_size = ask.size if ask else 0.0
    spread = max(0.0, ask_price - bid_price)

    # Thinness in USD-equivalent (size × price). Polymarket sizes are shares,
    # priced in dollars in (0, 1), so size × price is the dollar liquidity.
    bid_usd = bid_size * bid_price
    ask_usd = ask_size * ask_price
    is_thin = (bid_usd < THIN_BOOK_SIZE_USD) or (ask_usd < THIN_BOOK_SIZE_USD)

    return MicrostructureMetrics(
        obi=round(compute_obi(book), 6),
        vamp=round(compute_vamp(book), 6),
        best_bid=round(bid_price, 6),
        best_ask=round(ask_price, 6),
        spread=round(spread, 6),
        bid_size=round(bid_size, 4),
        ask_size=round(ask_size, 4),
        is_thin=is_thin,
    )
