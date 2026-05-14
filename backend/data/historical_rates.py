"""Historical Musk tweet-count windows for Bayesian prior calibration.

Data collected from resolved Polymarket tweet-count markets (xtracker source).
Each entry: (tweet_count, window_hours).

Where the market resolved to a bracket (not exact count), we use the bracket
midpoint as the best estimate.

Sources
-------
- polymarket.com event pages (resolved markets, 100% probability bracket)
- xtracker.polymarket.com Post Counter (counts posts + reposts + quotes, excl. replies)
"""
from __future__ import annotations

import logging

if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

logger = logging.getLogger(__name__)

# ── Resolved market data ──────────────────────────────────────────────────────
#
# Format: (tweet_count, window_hours)
#
# Brackets resolved via xtracker.  Where exact count known, we use it.
# Where only bracket is known, we use the bracket midpoint.
# Anomalous events are flagged with a comment.

HISTORICAL_WINDOWS: list[tuple[int, float]] = [

    # ── 48h windows ──────────────────────────────────────────────────────────
    # Jan 19–21 2026  bracket 90-114  →  midpoint 102
    (102, 48.0),
    # Feb 2–4 2026   bracket 90-114  →  midpoint 102
    (102, 48.0),
    # Mar 30–Apr 1 2026  bracket 90-114  →  midpoint 102  (~30-38 posts/day)
    (102, 48.0),
    # May 4–6 2026  ANOMALY: OpenAI lawsuit trial reduced posting to 34 posts
    (34,  48.0),

    # ── 72h windows ──────────────────────────────────────────────────────────
    # Jan 31–Feb 2 2026  bracket 65-89  →  midpoint 77
    (77,  72.0),

    # ── 168h (7-day) windows ─────────────────────────────────────────────────
    # Oct 28–Nov 4 2025   bracket 200-219  →  midpoint 209
    (209, 168.0),
    # Jan 30–Feb 6 2026   bracket 280-299  →  midpoint 289
    (289, 168.0),
    # Apr 28–May 5 2026   exact: 158 posts
    (158, 168.0),
    # May 1–8 2026        exact: 164 posts
    (164, 168.0),
    # Apr 7–14 2026  exact via XTracker: 324 posts
    (324, 168.0),
    # Apr 14–21 2026  exact via XTracker: 216 posts
    (216, 168.0),
    # Apr 21–28 2026  exact via XTracker: 235 posts
    (235, 168.0),
    # May 5–12 2026  XTracker: 122 posts (~14% over Polymarket 99, known)
    (122, 168.0),

    # ── 192h (8-day) windows ─────────────────────────────────────────────────
    # Dec 30 2025–Jan 6 2026  bracket 520-539  →  midpoint 529
    # (post-DOGE-inauguration period, high activity)
    (529, 192.0),

    # ── EXCLUDED OUTLIERS ─────────────────────────────────────────────────────
    # Feb 21–28 2025  bracket 750-799  →  midpoint 775  (168h)
    # Peak DOGE-era + political transition: 4.6 tweets/hr vs ~1.5 recent avg.
    # Excluded: represents a structurally different activity regime.
    # Uncomment if you want to model that era:
    # (775, 168.0),
]


RESOLVED_MARKETS: list[dict[str, int | bool | str]] = []


def _validate_int(name: str, value: int, *, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        comparator = ">= 0" if minimum == 0 else "> 0"
        raise ValueError(f"{name} must be an int {comparator}")


def _validate_bool(name: str, value: bool) -> None:
    if type(value) is not bool:
        raise ValueError(f"{name} must be a bool")


def add_resolved_market(
    period_days: int,
    bracket_min: int,
    bracket_max: int,
    actual_count: int,
    resolved_yes: bool,
    anomaly_flag: bool = False,
    notes: str = "",
) -> dict[str, int | bool | str]:
    """Add a resolved market entry to RESOLVED_MARKETS in memory.

    This function does not persist changes to this file. Use it for runtime
    collection or tests, then manually promote validated records when needed.

    Example:
        add_resolved_market(7, 10, 20, 15, True, notes="Resolved weekly market")
    """
    _validate_int("period_days", period_days, minimum=1)
    _validate_int("bracket_min", bracket_min, minimum=1)
    _validate_int("bracket_max", bracket_max, minimum=1)
    _validate_int("actual_count", actual_count, minimum=0)
    _validate_bool("resolved_yes", resolved_yes)
    _validate_bool("anomaly_flag", anomaly_flag)
    if type(notes) is not str:
        raise ValueError("notes must be a str")

    entry: dict[str, int | bool | str] = {
        "period_days": period_days,
        "bracket_min": bracket_min,
        "bracket_max": bracket_max,
        "actual_count": actual_count,
        "resolved_yes": resolved_yes,
        "anomaly_flag": anomaly_flag,
        "notes": notes,
    }
    RESOLVED_MARKETS.append(entry)
    return entry


def load_model():
    """Return a GammaPoissonModel fitted from HISTORICAL_WINDOWS.

    Falls back to default priors (α=5.1, β=3.2) if HISTORICAL_WINDOWS < 3.
    Those defaults are themselves derived from the 2026 data above.
    """
    from backend.engine.rate_model import GammaPoissonModel

    model = GammaPoissonModel.fit(HISTORICAL_WINDOWS)
    logger.info(
        "GammaPoissonModel fitted: α=%.3f β=%.3f E[λ]=%.3f tweets/hr  (n=%d windows)",
        model.alpha,
        model.beta,
        model.alpha / model.beta,
        len(HISTORICAL_WINDOWS),
    )
    return model
