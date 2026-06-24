"""Historical Musk tweet-count windows for Bayesian prior calibration.

The production prior is fitted from the independent subset of
``CALIBRATION_WINDOWS``. ``HISTORICAL_WINDOWS`` remains the legacy midpoint
tuple view consumed by old tests and compatibility helpers; live calibration
uses interval-aware rate observations.

Count semantics matter:
- ``exact`` rows are observed counts from a reviewed count source.
- ``interval_censored`` rows are resolved market brackets. They expose only
  ``count_min``/``count_max``; live fitting treats bounded brackets as discrete
  uniform count intervals, not as exact midpoint counts.

Overlapping candidates are retained as excluded metadata so future audits can
see what was deliberately left out of the prior.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import logging
import re
from typing import Literal, Sequence

import duckdb

from backend.db import get_db
from backend.engine.rate_model import RateObservation

if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

logger = logging.getLogger(__name__)

_BRACKET_RANGE_RE = re.compile(r"^\s*(\d+)\s*[–\-]\s*(\d+)\s*$")
_BRACKET_OPEN_RE = re.compile(r"^\s*(\d+)\s*\+\s*$")
_BRACKET_LESS_THAN_RE = re.compile(r"^\s*(?:less\s+than|<)\s*(\d+)\s*$", re.IGNORECASE)
_PERIOD_HOURS_RE = re.compile(r"\((\d+(?:\.\d+)?)\s*h\)", re.IGNORECASE)
_DEFAULT_WINDOW_HOURS = 168.0

CountSemantics = Literal["exact", "interval_censored"]
WindowSource = Literal[
    "kaggle_csv",
    "polymarket_resolved_bracket",
    "reviewed_exact_count",
    "xtracker_count",
]

SEM_EXACT: CountSemantics = "exact"
SEM_INTERVAL: CountSemantics = "interval_censored"
SOURCE_KAGGLE: WindowSource = "kaggle_csv"
SOURCE_POLYMARKET_BRACKET: WindowSource = "polymarket_resolved_bracket"
SOURCE_REVIEWED_EXACT: WindowSource = "reviewed_exact_count"
SOURCE_XTRACKER: WindowSource = "xtracker_count"


@dataclass(frozen=True)
class HistoricalWindow:
    """One historical count window with explicit source and count semantics."""

    start: date
    end: date
    hours: float
    count_min: int
    count_max: int | None
    source: WindowSource
    count_semantics: CountSemantics
    include_in_prior: bool = True
    exclusion_reason: str = ""
    notes: str = ""

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"{self.label} end must be after start")
        if self.hours <= 0:
            raise ValueError(f"{self.label} hours must be positive")
        if self.count_min < 0:
            raise ValueError(f"{self.label} count_min must be non-negative")
        if self.count_semantics == SEM_EXACT and self.count_max is not None:
            raise ValueError(f"{self.label} exact rows must not set count_max")
        if self.count_semantics == SEM_INTERVAL:
            if self.count_max is None:
                raise ValueError(f"{self.label} interval rows must set count_max")
            if self.count_max < self.count_min:
                raise ValueError(f"{self.label} count_max must be >= count_min")
        if not self.include_in_prior and not self.exclusion_reason:
            raise ValueError(f"{self.label} excluded rows must explain why")

    @property
    def label(self) -> str:
        return f"{self.start.isoformat()}..{self.end.isoformat()}"

    @property
    def representative_count(self) -> int:
        """Legacy midpoint point estimate kept for compatibility views."""
        if self.count_semantics == SEM_EXACT:
            return self.count_min
        if self.count_max is None:
            return int(self.count_min * 1.25)
        return (self.count_min + self.count_max) // 2

    @property
    def rate(self) -> float:
        return self.representative_count / self.hours

    def as_fit_tuple(self) -> tuple[int, float]:
        return self.representative_count, self.hours

    def as_rate_observation(self) -> RateObservation:
        """Return count moments for exact or bounded interval-censored data."""
        if self.count_semantics == SEM_EXACT:
            return RateObservation(
                mean_count=float(self.count_min),
                count_variance=0.0,
                hours=self.hours,
            )

        if self.count_max is None:
            raise ValueError(f"{self.label} open-ended intervals have no finite count variance")

        count_values = self.count_max - self.count_min + 1
        count_mean = (self.count_min + self.count_max) / 2.0
        count_variance = (count_values**2 - 1) / 12.0
        return RateObservation(
            mean_count=count_mean,
            count_variance=count_variance,
            hours=self.hours,
        )


def _d(value: str) -> date:
    return date.fromisoformat(value)


def _exact(
    start: str,
    end: str,
    count: int,
    hours: float,
    source: WindowSource,
    *,
    include_in_prior: bool = True,
    exclusion_reason: str = "",
    notes: str = "",
) -> HistoricalWindow:
    return HistoricalWindow(
        start=_d(start),
        end=_d(end),
        hours=hours,
        count_min=count,
        count_max=None,
        source=source,
        count_semantics=SEM_EXACT,
        include_in_prior=include_in_prior,
        exclusion_reason=exclusion_reason,
        notes=notes,
    )


def _interval(
    start: str,
    end: str,
    bracket_min: int,
    bracket_max: int,
    hours: float,
    source: WindowSource = SOURCE_POLYMARKET_BRACKET,
    *,
    include_in_prior: bool = True,
    exclusion_reason: str = "",
    notes: str = "",
) -> HistoricalWindow:
    return HistoricalWindow(
        start=_d(start),
        end=_d(end),
        hours=hours,
        count_min=bracket_min,
        count_max=bracket_max,
        source=source,
        count_semantics=SEM_INTERVAL,
        include_in_prior=include_in_prior,
        exclusion_reason=exclusion_reason,
        notes=notes,
    )


# ── Historical calibration data ──────────────────────────────────────────────
#
# Dates are stored as [start, end) UTC dates. Interval-censored bracket rows use
# midpoint representative counts only when converted to HISTORICAL_WINDOWS.

CALIBRATION_WINDOWS: list[HistoricalWindow] = [
    # ── 2024 Q4 + 2025 Q1 exact weekly windows (source=kaggle_csv) ───────────
    _exact("2024-09-30", "2024-10-07", 199, 168.0, SOURCE_KAGGLE),
    _exact("2024-10-07", "2024-10-14", 91, 168.0, SOURCE_KAGGLE),
    _exact("2024-10-14", "2024-10-21", 183, 168.0, SOURCE_KAGGLE),
    _exact("2024-10-21", "2024-10-28", 159, 168.0, SOURCE_KAGGLE),
    _exact("2024-10-28", "2024-11-04", 252, 168.0, SOURCE_KAGGLE),
    _exact("2024-11-04", "2024-11-11", 182, 168.0, SOURCE_KAGGLE),
    _exact("2024-11-11", "2024-11-18", 215, 168.0, SOURCE_KAGGLE),
    _exact("2024-11-18", "2024-11-25", 272, 168.0, SOURCE_KAGGLE),
    _exact("2024-11-25", "2024-12-02", 170, 168.0, SOURCE_KAGGLE),
    _exact("2024-12-02", "2024-12-09", 101, 168.0, SOURCE_KAGGLE),
    _exact("2024-12-09", "2024-12-16", 180, 168.0, SOURCE_KAGGLE),
    _exact("2024-12-16", "2024-12-23", 260, 168.0, SOURCE_KAGGLE),
    _exact("2024-12-23", "2024-12-30", 70, 168.0, SOURCE_KAGGLE),
    _exact("2024-12-30", "2025-01-06", 215, 168.0, SOURCE_KAGGLE),
    _exact("2025-01-06", "2025-01-13", 267, 168.0, SOURCE_KAGGLE),
    _exact("2025-01-13", "2025-01-20", 139, 168.0, SOURCE_KAGGLE),
    _exact("2025-01-20", "2025-01-27", 113, 168.0, SOURCE_KAGGLE),
    _exact("2025-01-27", "2025-02-03", 183, 168.0, SOURCE_KAGGLE),
    _exact("2025-02-03", "2025-02-10", 292, 168.0, SOURCE_KAGGLE),
    _exact("2025-02-10", "2025-02-17", 293, 168.0, SOURCE_KAGGLE),
    _exact("2025-02-17", "2025-02-24", 303, 168.0, SOURCE_KAGGLE),
    _exact("2025-02-24", "2025-03-03", 299, 168.0, SOURCE_KAGGLE),
    _exact("2025-03-03", "2025-03-10", 179, 168.0, SOURCE_KAGGLE),
    _exact("2025-03-10", "2025-03-17", 151, 168.0, SOURCE_KAGGLE),
    _exact("2025-03-17", "2025-03-24", 230, 168.0, SOURCE_KAGGLE),
    _exact("2025-03-24", "2025-03-31", 411, 168.0, SOURCE_KAGGLE, notes="burst anomaly retained"),
    _exact("2025-03-31", "2025-04-07", 260, 168.0, SOURCE_KAGGLE),

    # ── 2025 resolved bracket windows (source=polymarket_resolved_bracket) ───
    _interval("2025-04-11", "2025-04-18", 155, 169, 168.0),
    _interval("2025-04-18", "2025-04-25", 205, 219, 168.0),
    _interval("2025-04-25", "2025-05-02", 155, 169, 168.0),
    _interval("2025-05-02", "2025-05-09", 230, 244, 168.0),
    _interval("2025-05-09", "2025-05-16", 255, 269, 168.0),
    _interval("2025-05-16", "2025-05-23", 155, 169, 168.0),
    _interval("2025-05-23", "2025-05-30", 130, 144, 168.0),
    _interval("2025-05-30", "2025-06-06", 280, 294, 168.0),
    _interval(
        "2025-06-03",
        "2025-06-06",
        320,
        334,
        72.0,
        include_in_prior=False,
        exclusion_reason="overlaps included 2025-05-30..2025-06-06 weekly window",
    ),
    _interval(
        "2025-06-05",
        "2025-06-13",
        180,
        194,
        192.0,
        include_in_prior=False,
        exclusion_reason="overlaps included 2025-05-30..2025-06-06 weekly window",
    ),
    _interval("2025-06-13", "2025-06-20", 145, 159, 168.0),
    _interval("2025-06-20", "2025-06-27", 130, 144, 168.0),
    _interval("2025-06-27", "2025-07-04", 165, 179, 168.0),
    _interval("2025-07-04", "2025-07-11", 150, 164, 168.0),
    _interval("2025-07-11", "2025-07-18", 180, 194, 168.0),
    _interval("2025-07-18", "2025-07-25", 195, 209, 168.0),
    _interval("2025-07-25", "2025-08-01", 150, 164, 168.0),
    _interval("2025-08-01", "2025-08-08", 311, 325, 168.0),
    _interval(
        "2025-08-05",
        "2025-08-08",
        360,
        374,
        72.0,
        include_in_prior=False,
        exclusion_reason="overlaps included 2025-08-01..2025-08-08 weekly window",
    ),
    _interval("2025-08-08", "2025-08-15", 580, 594, 168.0),
    _interval(
        "2025-08-12",
        "2025-08-15",
        505,
        519,
        72.0,
        include_in_prior=False,
        exclusion_reason="overlaps included 2025-08-08..2025-08-15 weekly window",
    ),
    _interval("2025-08-15", "2025-08-22", 117, 131, 168.0),
    _interval(
        "2025-08-19",
        "2025-08-22",
        225,
        239,
        72.0,
        include_in_prior=False,
        exclusion_reason="overlaps included 2025-08-15..2025-08-22 weekly window",
    ),
    _interval("2025-08-22", "2025-08-29", 195, 209, 168.0),
    _interval("2025-08-29", "2025-09-05", 493, 507, 168.0),
    _interval("2025-09-05", "2025-09-12", 222, 236, 168.0),
    _interval("2025-10-28", "2025-11-04", 200, 219, 168.0),

    # ── 2025/2026 reviewed resolved windows ─────────────────────────────────
    _interval(
        "2025-12-30",
        "2026-01-07",
        520,
        539,
        192.0,
        notes="post-DOGE-inauguration high-activity period retained",
    ),
    _interval("2026-01-19", "2026-01-21", 90, 114, 48.0),
    _interval("2026-01-30", "2026-02-06", 280, 299, 168.0),
    _interval(
        "2026-01-31",
        "2026-02-03",
        65,
        89,
        72.0,
        include_in_prior=False,
        exclusion_reason="overlaps included 2026-01-30..2026-02-06 weekly window",
    ),
    _interval(
        "2026-02-02",
        "2026-02-04",
        90,
        114,
        48.0,
        include_in_prior=False,
        exclusion_reason="overlaps included 2026-01-30..2026-02-06 weekly window",
    ),
    _interval("2026-03-30", "2026-04-01", 90, 114, 48.0),
    _exact("2026-04-07", "2026-04-14", 324, 168.0, SOURCE_XTRACKER),
    _exact("2026-04-14", "2026-04-21", 216, 168.0, SOURCE_XTRACKER),
    _exact("2026-04-21", "2026-04-28", 235, 168.0, SOURCE_XTRACKER),
    _exact("2026-04-28", "2026-05-05", 158, 168.0, SOURCE_REVIEWED_EXACT),
    _exact(
        "2026-05-01",
        "2026-05-08",
        164,
        168.0,
        SOURCE_REVIEWED_EXACT,
        include_in_prior=False,
        exclusion_reason="overlaps included 2026-04-28..2026-05-05 and 2026-05-05..2026-05-12 windows",
    ),
    _exact(
        "2026-05-04",
        "2026-05-06",
        34,
        48.0,
        SOURCE_REVIEWED_EXACT,
        include_in_prior=False,
        exclusion_reason="overlaps included 2026-04-28..2026-05-05 and 2026-05-05..2026-05-12 windows",
        notes="OpenAI lawsuit trial reduced posting",
    ),
    _exact(
        "2026-05-05",
        "2026-05-12",
        122,
        168.0,
        SOURCE_XTRACKER,
        notes="known XTracker/Polymarket count delta for this period",
    ),

    # ── Excluded structural outlier ──────────────────────────────────────────
    _interval(
        "2025-02-21",
        "2025-02-28",
        750,
        799,
        168.0,
        include_in_prior=False,
        exclusion_reason="structurally different DOGE-era/political transition burst regime",
    ),
]


def included_historical_windows() -> list[HistoricalWindow]:
    """Return source-annotated windows included in the production prior."""
    return [window for window in CALIBRATION_WINDOWS if window.include_in_prior]


def excluded_historical_windows() -> list[HistoricalWindow]:
    """Return retained-but-excluded windows with audit reasons."""
    return [window for window in CALIBRATION_WINDOWS if not window.include_in_prior]


def find_overlapping_windows(
    windows: Sequence[HistoricalWindow],
) -> list[tuple[HistoricalWindow, HistoricalWindow]]:
    """Return overlapping pairs in a set of date-bounded windows."""
    ordered = sorted(windows, key=lambda window: (window.start, window.end, window.label))
    overlaps: list[tuple[HistoricalWindow, HistoricalWindow]] = []
    for index, current in enumerate(ordered):
        for previous in ordered[:index]:
            if current.start < previous.end and previous.start < current.end:
                overlaps.append((previous, current))
    return overlaps


def _source_mix(windows: Sequence[HistoricalWindow]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for window in windows:
        counts[window.source] = counts.get(window.source, 0) + 1
        counts[window.count_semantics] = counts.get(window.count_semantics, 0) + 1
    return counts


HISTORICAL_WINDOWS: list[tuple[int, float]] = [
    window.as_fit_tuple() for window in included_historical_windows()
]


HISTORICAL_WINDOWS_WITH_DATES: list[tuple[int, float, date]] = [
    (window.representative_count, window.hours, window.end)
    for window in included_historical_windows()
]


HISTORICAL_OBSERVATIONS_WITH_DATES: list[tuple[RateObservation, date]] = [
    (window.as_rate_observation(), window.end)
    for window in included_historical_windows()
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
    """Return resolved paper-trade windows suitable for GammaPoissonModel.fit().

    ``actual_bracket`` is interval-censored when it stores a bracket label, so
    this runtime path mirrors historical bracket rows and exports a midpoint
    representative count for the current method-of-moments fit.
    """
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


def _parse_market_close_date(value: str | None) -> date | None:
    if value is None:
        return None

    text = value.strip()
    if not text:
        return None

    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None


def load_paper_trade_windows_with_dates(
    conn: duckdb.DuckDBPyConnection,
) -> list[tuple[int, float, date]]:
    """Return resolved paper-trade windows with close dates for recency fitting."""
    if not _has_paper_trades_table(conn):
        return []

    rows = conn.execute(
        """
        SELECT DISTINCT actual_bracket, period_label, market_close_date
        FROM paper_trades
        WHERE actual_bracket IS NOT NULL
          AND resolved_yes = TRUE
          AND market_close_date IS NOT NULL
        ORDER BY market_close_date, period_label, actual_bracket
        """
    ).fetchall()

    windows: list[tuple[int, float, date]] = []
    for actual_bracket, period_label, market_close_date in rows:
        bracket = _parse_actual_bracket(str(actual_bracket))
        if bracket is None:
            logger.warning("Skipping unparseable paper trade bracket: %r", actual_bracket)
            continue

        window_end = _parse_market_close_date(str(market_close_date))
        if window_end is None:
            logger.warning("Skipping paper trade with unparseable market_close_date: %r", market_close_date)
            continue

        bracket_min, bracket_max = bracket
        windows.append(
            (
                _bracket_midpoint(bracket_min, bracket_max),
                _parse_period_hours(str(period_label) if period_label is not None else None),
                window_end,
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


def load_live_calibration_windows_with_dates() -> list[tuple[int, float, date]]:
    """Load resolved paper-trade windows with close dates for recency fitting."""
    db_dependency = None
    try:
        db_dependency = get_db()
        conn = next(db_dependency)
        return load_paper_trade_windows_with_dates(conn)
    except Exception as exc:
        logger.warning("Live calibration with dates unavailable: %s", exc)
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


def load_model(reference_date: date | None = None, tau_days: float = 45.0):
    """Return a recency-weighted GammaPoissonModel fitted from closed windows.

    Falls back to default priors if fewer than three valid windows are available.
    The method uses only windows with ``end <= reference_date`` to avoid look-ahead.
    """
    from backend.engine.rate_model import GammaPoissonModel

    if reference_date is None:
        reference_date = date.today()

    overlaps = find_overlapping_windows(included_historical_windows())
    if overlaps:
        labels = ", ".join(f"{left.label}/{right.label}" for left, right in overlaps)
        raise ValueError(f"Included historical calibration windows overlap: {labels}")

    historical_mix = _source_mix(included_historical_windows())
    calibration_observations_with_dates = HISTORICAL_OBSERVATIONS_WITH_DATES
    used_windows = [
        observation
        for observation, window_end in calibration_observations_with_dates
        if window_end <= reference_date and observation.hours > 0
    ]
    skipped_lookahead = len(calibration_observations_with_dates) - len(used_windows)
    model = GammaPoissonModel.fit_recency_weighted_observations(
        calibration_observations_with_dates,
        reference_date=reference_date,
        tau_days=tau_days,
    )
    logger.info(
        "Historical calibration: %d included, %d excluded; source/semantics mix=%s",
        len(HISTORICAL_WINDOWS),
        len(excluded_historical_windows()),
        historical_mix,
    )
    logger.info(
        "Live calibration windows are excluded from prior fit; historical-only dated windows=%d",
        len(calibration_observations_with_dates),
    )
    logger.info(
        "GammaPoissonModel recency-weighted fit: α=%.3f β=%.3f E[λ]=%.3f tweets/hr  (n=%d, ref=%s, τ=%.1f, lookahead_skipped=%d)",
        model.alpha,
        model.beta,
        model.alpha / model.beta,
        len(used_windows),
        reference_date.isoformat(),
        tau_days,
        skipped_lookahead,
    )
    logger.info(
        "alpha0=%.3f beta0=%.3f E[lambda]=%.3f tau_days=%.1f ref_date=%s",
        model.alpha,
        model.beta,
        model.alpha / model.beta,
        tau_days,
        reference_date.isoformat(),
    )
    return model
