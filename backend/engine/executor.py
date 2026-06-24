"""Order execution layer — DISABLED in Mode B.

Strategy reference: STRATEGY.md §3, §4.3.

In the current operating mode (manual signal engine) the backend never holds
a private key, never signs orders, never posts to the CLOB. The user reads
the Trade Alert in the React dashboard, clicks "Open in Polymarket", and
places the order on the official Polymarket UI by hand.

This module exists so that flipping to Mode AUTO is a **one-file change**:
implement `submit_order()` here, set `EXECUTION_MODE=AUTO` in `.env`, and
the existing pipeline (rule pre-screen → bayesian → fees → gamma →
microstructure → /signals) flows straight through to execution without any
upstream rewrites.

Public surface kept intentionally tiny:
    submit_order(signal: SignalPayload) -> OrderReceipt
    is_auto_enabled() -> bool
    is_live_execution_available() -> bool

Importing this module has zero side effects. Nothing else in the codebase
calls `submit_order()` today; if a caller appears it will fail loudly with
NotImplementedError, which is the desired safety behavior.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class SignalPayload:
    """Minimum information an order would need.

    Mirrors the fields the /signals route already returns. Kept independent
    of the Pydantic schema so the executor never accidentally couples to the
    HTTP layer.
    """
    market_id: str
    token_id: str            # CLOB token (YES or NO) we'd be buying
    direction: str           # "YES" or "NO"
    size_usd: float          # gamma-reduced position size in USD
    limit_price: float       # max price we'd pay (use VAMP + slippage cap)


@dataclass(frozen=True)
class OrderReceipt:
    order_id: str
    submitted_at: datetime
    market_id: str
    direction: str
    size_usd: float
    limit_price: float
    status: str              # "PENDING" / "FILLED" / "CANCELLED"


def is_auto_enabled() -> bool:
    """True only when the operator has explicitly turned on Mode AUTO.

    Default is False so a misconfigured deployment can never start trading
    by accident. The check is environment-based; no static config.
    """
    return os.getenv("EXECUTION_MODE", "MANUAL").upper() == "AUTO"


def is_live_execution_available() -> bool:
    """True only after real CLOB signing/submission is implemented.

    This is deliberately hard-coded false while `submit_order()` is a stub.
    Future live execution work must change this in the same patch that wires
    signing and order submission.
    """
    return False


def submit_order(signal: SignalPayload) -> OrderReceipt:
    """Place an order on Polymarket CLOB.

    NOT implemented in Mode B. Activation criteria are listed in STRATEGY.md
    §3 ("Mode AUTO"); until they are met this function must keep raising.

    The caller (a future scheduler / endpoint) must check `is_auto_enabled()`
    first AND have the EIP-712 signing wired here before flipping the flag.
    """
    if not is_auto_enabled():
        raise NotImplementedError(
            "Auto-execution is disabled (Mode B / manual). "
            "Set EXECUTION_MODE=AUTO and implement signing in "
            "engine/executor.py before calling submit_order()."
        )
    # Even if the flag is on, the implementation isn't here yet.
    raise NotImplementedError(
        "submit_order() requires EIP-712 signing + CLOB POST. "
        "See STRATEGY.md §3 (Mode AUTO) for activation criteria. "
        f"Refused to submit {signal.direction} order for "
        f"market={signal.market_id} at limit={signal.limit_price}."
    )


def dry_run_receipt(signal: SignalPayload) -> OrderReceipt:
    """Synthetic receipt for tests / dashboard previews.

    Used by `/api/signals` when the operator wants to see what an order would
    look like without sending it. Never touches the network.
    """
    return OrderReceipt(
        order_id=f"dry-{signal.market_id[:8]}-{int(datetime.now(timezone.utc).timestamp())}",
        submitted_at=datetime.now(timezone.utc),
        market_id=signal.market_id,
        direction=signal.direction,
        size_usd=signal.size_usd,
        limit_price=signal.limit_price,
        status="DRY_RUN",
    )
