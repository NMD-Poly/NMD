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
import re

import duckdb

from backend.db import get_db

if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

logger = logging.getLogger(__name__)

_BRACKET_RANGE_RE = re.compile(r"^\s*(\d+)\s*[–\-]\s*(\d+)\s*$")
_BRACKET_OPEN_RE = re.compile(r"^\s*(\d+)\s*\+\s*$")
_BRACKET_LESS_THAN_RE = re.compile(r"^\s*(?:less\s+than|<)\s*(\d+)\s*$", re.IGNORECASE)
_PERIOD_HOURS_RE = re.compile(r"\((\d+(?:\.\d+)?)\s*h\)", re.IGNORECASE)
_DEFAULT_WINDOW_HOURS = 168.0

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
    # ── 2024 Q4 + 2025 Q1 (Kaggle dataset) ───────────────────────────────────

    # ── 2024 Q4 (Oct–Dec) ────────────────────────────────────────────────────
    ( 199, 168.0),  # 2024-09-30 – 2024-10-06
    (  91, 168.0),  # 2024-10-07 – 2024-10-13
    ( 183, 168.0),  # 2024-10-14 – 2024-10-20
    ( 159, 168.0),  # 2024-10-21 – 2024-10-27
    ( 252, 168.0),  # 2024-10-28 – 2024-11-03
    ( 182, 168.0),  # 2024-11-04 – 2024-11-10
    ( 215, 168.0),  # 2024-11-11 – 2024-11-17
    ( 272, 168.0),  # 2024-11-18 – 2024-11-24
    ( 170, 168.0),  # 2024-11-25 – 2024-12-01
    ( 101, 168.0),  # 2024-12-02 – 2024-12-08
    ( 180, 168.0),  # 2024-12-09 – 2024-12-15
    ( 260, 168.0),  # 2024-12-16 – 2024-12-22
    (  70, 168.0),  # 2024-12-23 – 2024-12-29

    # ── 2025 Q1 (Jan–Mar) ────────────────────────────────────────────────────
    ( 215, 168.0),  # 2024-12-30 – 2025-01-05
    ( 267, 168.0),  # 2025-01-06 – 2025-01-12
    ( 139, 168.0),  # 2025-01-13 – 2025-01-19
    ( 113, 168.0),  # 2025-01-20 – 2025-01-26
    ( 183, 168.0),  # 2025-01-27 – 2025-02-02
    ( 292, 168.0),  # 2025-02-03 – 2025-02-09
    ( 293, 168.0),  # 2025-02-10 – 2025-02-16
    ( 303, 168.0),  # 2025-02-17 – 2025-02-23
    ( 299, 168.0),  # 2025-02-24 – 2025-03-02
    ( 179, 168.0),  # 2025-03-03 – 2025-03-09
    ( 151, 168.0),  # 2025-03-10 – 2025-03-16
    ( 230, 168.0),  # 2025-03-17 – 2025-03-23
    ( 411, 168.0),  # 2025-03-24 – 2025-03-30  # ANOMALY: burst
    ( 260, 168.0),  # 2025-03-31 – 2025-04-06

    # ── 2025 Q2 (Apr–Jun) ────────────────────────────────────────────────────
    (162, 168.0),  # 2025-04-11 – 2025-04-17
    (212, 168.0),  # 2025-04-18 – 2025-04-24
    (162, 168.0),  # 2025-04-25 – 2025-05-01
    (237, 168.0),  # 2025-05-02 – 2025-05-08
    (262, 168.0),  # 2025-05-09 – 2025-05-15
    (162, 168.0),  # 2025-05-16 – 2025-05-22
    (137, 168.0),  # 2025-05-23 – 2025-05-29
    (287, 168.0),  # 2025-05-30 – 2025-06-05
    (327, 72.0),  # 2025-06-03 – 2025-06-05
    (187, 192.0),  # 2025-06-05 – 2025-06-12
    (152, 168.0),  # 2025-06-13 – 2025-06-19
    (137, 168.0),  # 2025-06-20 – 2025-06-26
    (172, 168.0),  # 2025-06-27 – 2025-07-03

    # ── 2025 Q3 (Jul–Sep) ────────────────────────────────────────────────────
    (157, 168.0),  # 2025-07-04 – 2025-07-10
    (187, 168.0),  # 2025-07-11 – 2025-07-17
    (202, 168.0),  # 2025-07-18 – 2025-07-24
    (157, 168.0),  # 2025-07-25 – 2025-07-31
    (318, 168.0),  # 2025-08-01 – 2025-08-07
    (367, 72.0),  # 2025-08-05 – 2025-08-07
    (587, 168.0),  # 2025-08-08 – 2025-08-14
    (512, 72.0),  # 2025-08-12 – 2025-08-14
    (124, 168.0),  # 2025-08-15 – 2025-08-21
    (232, 72.0),  # 2025-08-19 – 2025-08-21
    (202, 168.0),  # 2025-08-22 – 2025-08-28
    (500, 168.0),  # 2025-08-29 – 2025-09-04
    (229, 168.0),  # 2025-09-05 – 2025-09-11

    # ── 2025 Q4 (Oct–Dec) ────────────────────────────────────────────────────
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


def _parse_actual_bracket(label: str) -> tuple[int, int | None] | None:
    value = label.strip()
    match = _BRACKET_RANGE_RE.match(value)
    if match:
        return int(match.group(1)), int(match.group(2))

    match = _BRACKET_OPEN_RE.match(value)
    if match:
        return int(match.group(1)), None

    match = _BRACKET_LESS_THAN_RE.match(value)
    if match:
        return 0, int(match.group(1)) - 1

    return None


def _bracket_midpoint(bracket_min: int, bracket_max: int | None) -> int:
    if bracket_max is None:
        return int(bracket_min * 1.25)
    return (bracket_min + bracket_max) // 2


def _parse_period_hours(period_label: str | None) -> float:
    if not period_label:
        return _DEFAULT_WINDOW_HOURS

    match = _PERIOD_HOURS_RE.search(period_label)
    if match is None:
        return _DEFAULT_WINDOW_HOURS

    try:
        return float(match.group(1))
    except ValueError:
        return _DEFAULT_WINDOW_HOURS


def _has_paper_trades_table(conn: duckdb.DuckDBPyConnection) -> bool:
    return (
        conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_name = ?
            """,
            ["paper_trades"],
        ).fetchone()
        is not None
    )


def load_paper_trade_windows(
    conn: duckdb.DuckDBPyConnection,
) -> list[tuple[int, float]]:
    """Return resolved paper-trade windows suitable for GammaPoissonModel.fit()."""
    if not _has_paper_trades_table(conn):
        return []

    rows = conn.execute(
        """
        SELECT DISTINCT actual_bracket, period_label
        FROM paper_trades
        WHERE actual_bracket IS NOT NULL
          AND resolved_yes = TRUE
        ORDER BY period_label, actual_bracket
        """
    ).fetchall()

    windows: list[tuple[int, float]] = []
    for actual_bracket, period_label in rows:
        bracket = _parse_actual_bracket(str(actual_bracket))
        if bracket is None:
            logger.warning("Skipping unparseable paper trade bracket: %r", actual_bracket)
            continue

        bracket_min, bracket_max = bracket
        windows.append(
            (
                _bracket_midpoint(bracket_min, bracket_max),
                _parse_period_hours(str(period_label) if period_label is not None else None),
            )
        )

    return windows


def load_live_calibration_windows() -> list[tuple[int, float]]:
    """Load resolved paper-trade windows, falling back silently if DuckDB is unavailable."""
    db_dependency = None
    try:
        db_dependency = get_db()
        conn = next(db_dependency)
        return load_paper_trade_windows(conn)
    except Exception as exc:
        logger.warning("Live calibration unavailable: %s", exc)
        return []
    finally:
        if db_dependency is not None:
            db_dependency.close()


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

    live_windows = load_live_calibration_windows()
    calibration_windows = HISTORICAL_WINDOWS + live_windows
    model = GammaPoissonModel.fit(calibration_windows)
    logger.info(
        "Live calibration: +%d windows from paper_trades (total %d)",
        len(live_windows),
        len(calibration_windows),
    )
    logger.info(
        "GammaPoissonModel fitted: α=%.3f β=%.3f E[λ]=%.3f tweets/hr  (n=%d windows)",
        model.alpha,
        model.beta,
        model.alpha / model.beta,
        len(calibration_windows),
    )
    logger.info(
        "alpha0=%.3f beta0=%.3f E[lambda]=%.3f",
        model.alpha,
        model.beta,
        model.alpha / model.beta,
    )
    return model
