"""Gamma reduction — terminal-risk decay for position sizing.

Strategy reference: STRATEGY.md §2.2.

The closer we get to market resolution, the more a single late tweet (or any
late shock) can flip the outcome. We don't want to be holding a full-size
position into that uncertainty. The gamma factor scales the recommended size
by `sqrt(T_remaining / T_initial)`:

    position(t) = initial_size · √(T_remaining / T_initial)

Examples:
- 100 % horizon left   → factor 1.00 (no reduction)
- 50 %  horizon left   → factor ≈ 0.707
- 25 %  horizon left   → factor 0.500
- 1 %   horizon left   → factor 0.100

The hard block at `T_remaining < 6 h` is enforced upstream in `engine/ev.py`
(returns `inf` threshold). This module assumes it has been called, but is
defensive: zero or negative `t_remaining` collapses size to zero.
"""

from __future__ import annotations

import math


def gamma_factor(t_remaining_hours: float, t_initial_hours: float) -> float:
    """Return the sqrt-decay factor in `[0, 1]`.

    Args:
        t_remaining_hours: hours until market resolution (>= 0).
        t_initial_hours: total horizon when we first sized the position.

    Returns:
        `sqrt(t_remaining / t_initial)`, clamped to `[0, 1]`. Returns 0 when
        `t_remaining <= 0`. Returns 1 when `t_remaining >= t_initial`.

    Raises:
        ValueError: if `t_initial_hours <= 0`.
    """
    if t_initial_hours <= 0.0:
        raise ValueError(
            f"t_initial_hours must be > 0, got {t_initial_hours}"
        )

    if t_remaining_hours <= 0.0:
        return 0.0

    ratio = t_remaining_hours / t_initial_hours
    if ratio >= 1.0:
        return 1.0

    return math.sqrt(ratio)


def reduce_size(
    initial_size: float,
    t_remaining_hours: float,
    t_initial_hours: float,
) -> float:
    """Apply gamma decay to a recommended position size.

    Returns the gamma-reduced size in the same currency unit as `initial_size`.
    Negative `initial_size` raises (callers should pass 0 for SKIPs).
    """
    if initial_size < 0.0:
        raise ValueError(f"initial_size must be non-negative, got {initial_size}")

    factor = gamma_factor(t_remaining_hours, t_initial_hours)
    return round(initial_size * factor, 2)
