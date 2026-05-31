"""Verify XTracker vs Polymarket vs model totals on resolved count markets.

Usage:
    python3 backend/scripts/verify_count_semantics.py
"""
from __future__ import annotations

import asyncio
import bisect
import csv
import json
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backend.scripts.xtracker_ratio as xtracker_ratio_module
from backend.data.xtracker_count import (
    TWEET_COUNT_CORRECTION,
    apply_count_correction,
    fetch_tweet_count,
)
from backend.scripts.xtracker_ratio import (
    ELON_TWEETS_SERIES_SLUG,
    GAMMA_API,
    _candidate_from_market,
    _dedupe_candidates,
    fetch_closed_event_markets,
    fetch_closed_markets,
)
from backend.tests.backtest import backtest_count_signals as honest_backtest

MIN_SAMPLES = 3
MAX_SAMPLES = 8
CORRECTION_CANDIDATES = (1.0, 0.932)
CSV_PATH = ROOT / "data" / "musk_tweets.csv"


@dataclass(frozen=True)
class VerifiedRow:
    period: str
    bracket_won: str
    poly_midpoint: float
    xtracker_raw: int
    xtracker_corrected: int
    csv_count: int
    xtracker_in_bracket: bool
    csv_in_bracket: bool
    raw_minus_poly: float
    corrected_minus_poly: float
    csv_minus_poly: float


@dataclass(frozen=True)
class CorrectionMetrics:
    correction: float
    brier_model: float
    brier_final: float
    held_out_norm_brier: float


@dataclass(frozen=True)
class CsvOnlyRow:
    period: str
    bracket_won: str
    poly_midpoint: float
    csv_count: int
    csv_in_bracket: bool
    csv_minus_poly: float


def _format_period(start: datetime, end: datetime) -> str:
    def fmt(dt: datetime) -> str:
        return f"{dt.strftime('%b')} {dt.day}"

    if start.year != end.year:
        return f"{fmt(start)} {start.year}-{fmt(end)} {end.year}"
    return f"{fmt(start)}-{fmt(end)}"


def _parse_bool(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "t", "yes", "y"}


def _parse_csv_datetime(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_countable_csv_row(row: dict[str, str]) -> bool:
    if _parse_bool(row.get("isReply")):
        return False
    if (row.get("inReplyToId") or "").strip():
        return False
    if (row.get("inReplyToUserId") or "").strip():
        return False
    return True


def _load_csv_countable_timestamps() -> list[datetime]:
    if not CSV_PATH.exists():
        raise FileNotFoundError(f"Missing CSV dataset: {CSV_PATH}")

    timestamps: list[datetime] = []
    with CSV_PATH.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if not _is_countable_csv_row(row):
                continue
            dt = _parse_csv_datetime(row.get("createdAt", ""))
            if dt is None:
                continue
            timestamps.append(dt)

    timestamps.sort()
    if not timestamps:
        raise RuntimeError("CSV dataset has no countable timestamps")
    return timestamps


def _set_candidate_window_from_csv(csv_timestamps: list[datetime]) -> None:
    csv_min = csv_timestamps[0]
    csv_max = csv_timestamps[-1]
    xtracker_ratio_module.SAMPLE_FROM = csv_min
    xtracker_ratio_module.SAMPLE_TO = csv_max.replace(microsecond=0)


def _collect_candidates(
    markets: list[dict[str, Any]],
    event_markets: list[dict[str, Any]],
) -> list[Any]:
    filtered_markets: list[dict[str, Any]] = []
    for market in [*markets, *event_markets]:
        slug = str(market.get("slug") or "")
        if slug.startswith("arch-"):
            continue
        filtered_markets.append(market)

    candidates = _dedupe_candidates(
        [
            candidate
            for market in filtered_markets
            if (candidate := _candidate_from_market(market)) is not None
        ]
    )
    candidates.sort(key=lambda item: item.period_start, reverse=True)
    return candidates


def _count_csv_posts(
    sorted_timestamps: list[datetime],
    period_start: datetime,
    period_end: datetime,
) -> int:
    left = bisect.bisect_left(sorted_timestamps, period_start)
    right = bisect.bisect_right(sorted_timestamps, period_end)
    return max(0, right - left)


def _parse_bracket_bounds(label: str) -> tuple[int, int | None]:
    if "-" in label:
        left, right = label.split("-", maxsplit=1)
        return int(left), int(right)
    if label.startswith("<"):
        return 0, int(label[1:]) - 1
    if label.endswith("+"):
        return int(label[:-1]), None
    raise ValueError(f"Unsupported bracket label: {label}")


def _in_winning_bracket(value: int, bracket_label: str) -> bool:
    lower, upper = _parse_bracket_bounds(bracket_label)
    if upper is None:
        return value >= lower
    return lower <= value <= upper


def _collect_backtest_metrics(correction: float) -> CorrectionMetrics:
    original = honest_backtest.XTRACKER_CORRECTION
    honest_backtest.XTRACKER_CORRECTION = correction
    try:
        result = honest_backtest.run_backtest(verbose=False)
    finally:
        honest_backtest.XTRACKER_CORRECTION = original

    brier_model = statistics.mean((point.p_model - point.outcome) ** 2 for point in result.points)
    brier_final = statistics.mean((point.p_final - point.outcome) ** 2 for point in result.points)

    return CorrectionMetrics(
        correction=correction,
        brier_model=brier_model,
        brier_final=brier_final,
        held_out_norm_brier=result.held_out_normalized_brier,
    )


def _select_correction() -> tuple[float, list[CorrectionMetrics]]:
    metrics = [_collect_backtest_metrics(c) for c in CORRECTION_CANDIDATES]
    best = min(
        metrics,
        key=lambda row: (row.brier_model, row.brier_final, abs(row.correction - 1.0)),
    )
    return best.correction, metrics


async def _build_row(candidate, correction: float, csv_timestamps: list[datetime]) -> VerifiedRow:
    raw_count = await fetch_tweet_count(candidate.period_start, candidate.period_end)
    corrected = apply_count_correction(raw_count, correction)
    csv_count = _count_csv_posts(csv_timestamps, candidate.period_start, candidate.period_end)
    poly_final = float(candidate.midpoint)

    return VerifiedRow(
        period=_format_period(candidate.period_start, candidate.period_end),
        bracket_won=candidate.bracket_won,
        poly_midpoint=poly_final,
        xtracker_raw=raw_count,
        xtracker_corrected=corrected,
        csv_count=csv_count,
        xtracker_in_bracket=_in_winning_bracket(raw_count, candidate.bracket_won),
        csv_in_bracket=_in_winning_bracket(csv_count, candidate.bracket_won),
        raw_minus_poly=raw_count - poly_final,
        corrected_minus_poly=corrected - poly_final,
        csv_minus_poly=csv_count - poly_final,
    )


def _build_csv_only_row(candidate, csv_timestamps: list[datetime]) -> CsvOnlyRow:
    csv_count = _count_csv_posts(csv_timestamps, candidate.period_start, candidate.period_end)
    poly_final = float(candidate.midpoint)
    return CsvOnlyRow(
        period=_format_period(candidate.period_start, candidate.period_end),
        bracket_won=candidate.bracket_won,
        poly_midpoint=poly_final,
        csv_count=csv_count,
        csv_in_bracket=_in_winning_bracket(csv_count, candidate.bracket_won),
        csv_minus_poly=csv_count - poly_final,
    )


def _format_table(rows: list[VerifiedRow], correction: float) -> str:
    lines = [
        (
            "| period | bracket_won | poly_mid | x_raw | x_corr | csv | "
            "x_in_bracket | csv_in_bracket | raw-poly | corr-poly | csv-poly |"
        ),
        "|---|---|---:|---:|---:|---:|:---:|:---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row.period} | {row.bracket_won} | {row.poly_midpoint:.1f} | "
            f"{row.xtracker_raw} | {row.xtracker_corrected} | {row.csv_count} | "
            f"{'Y' if row.xtracker_in_bracket else 'N'} | "
            f"{'Y' if row.csv_in_bracket else 'N'} | "
            f"{row.raw_minus_poly:+.1f} | {row.corrected_minus_poly:+.1f} | {row.csv_minus_poly:+.1f} |"
        )

    raw_deltas = [row.raw_minus_poly for row in rows]
    corr_deltas = [row.corrected_minus_poly for row in rows]
    csv_deltas = [row.csv_minus_poly for row in rows]
    xtracker_hits = sum(1 for row in rows if row.xtracker_in_bracket)
    csv_hits = sum(1 for row in rows if row.csv_in_bracket)
    lines.extend(
        [
            "",
            f"Correction in check: {correction:.3f}",
            f"N samples: {len(rows)}",
            (
                "Mean deltas: "
                f"raw={statistics.mean(raw_deltas):+.2f}, "
                f"corrected={statistics.mean(corr_deltas):+.2f}, "
                f"csv={statistics.mean(csv_deltas):+.2f}"
            ),
            f"Bracket hit-rate: XTracker={xtracker_hits}/{len(rows)}, CSV={csv_hits}/{len(rows)}",
        ]
    )
    return "\n".join(lines)


def _format_backtest_metrics(metrics: list[CorrectionMetrics], selected: float) -> str:
    lines = [
        "",
        "Honest backtest correction sweep (Brier_model is selection metric):",
        "| correction | Brier_model | Brier_final | Held-out norm Brier | selected |",
        "|---:|---:|---:|---:|:---:|",
    ]
    for row in metrics:
        lines.append(
            f"| {row.correction:.3f} | {row.brier_model:.6f} | {row.brier_final:.6f} | "
            f"{row.held_out_norm_brier:.6f} | {'Y' if row.correction == selected else ''} |"
        )
    return "\n".join(lines)


def _format_csv_only_table(rows: list[CsvOnlyRow]) -> str:
    lines = [
        "",
        "CSV-only check vs resolved winning bracket:",
        "| period | bracket_won | poly_mid | csv | csv_in_bracket | csv-poly |",
        "|---|---|---:|---:|:---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row.period} | {row.bracket_won} | {row.poly_midpoint:.1f} | "
            f"{row.csv_count} | {'Y' if row.csv_in_bracket else 'N'} | "
            f"{row.csv_minus_poly:+.1f} |"
        )

    csv_hits = sum(1 for row in rows if row.csv_in_bracket)
    deltas = [row.csv_minus_poly for row in rows]
    lines.extend(
        [
            f"N samples: {len(rows)}",
            f"Bracket hit-rate: CSV={csv_hits}/{len(rows)}",
            f"Mean delta: csv={statistics.mean(deltas):+.2f}",
        ]
    )
    return "\n".join(lines)


def _dedupe_rows_by_period(
    rows: list[VerifiedRow],
    *,
    max_samples: int,
) -> list[VerifiedRow]:
    by_period: dict[str, VerifiedRow] = {}
    for row in rows:
        current = by_period.get(row.period)
        if current is None or abs(row.raw_minus_poly) < abs(current.raw_minus_poly):
            by_period[row.period] = row
    ordered = sorted(by_period.values(), key=lambda item: item.period, reverse=True)
    return ordered[:max_samples]


def _dedupe_csv_rows_by_period(
    rows: list[CsvOnlyRow],
    *,
    max_samples: int,
) -> list[CsvOnlyRow]:
    by_period: dict[str, CsvOnlyRow] = {}
    for row in rows:
        current = by_period.get(row.period)
        if current is None or abs(row.csv_minus_poly) < abs(current.csv_minus_poly):
            by_period[row.period] = row
    ordered = sorted(by_period.values(), key=lambda item: item.period, reverse=True)
    return ordered[:max_samples]


async def main_async() -> None:
    chosen_correction, metrics = _select_correction()
    markets = await fetch_closed_markets()
    event_markets = await fetch_closed_event_markets(
        {"series_slug": ELON_TWEETS_SERIES_SLUG}
    )

    # 1) Recent resolved markets where XTracker currently returns data.
    recent_candidates = _collect_candidates(markets, event_markets)

    # 2) Historical resolved markets aligned to local CSV coverage.
    csv_timestamps = _load_csv_countable_timestamps()
    _set_candidate_window_from_csv(csv_timestamps)
    csv_candidates = _collect_candidates(markets, event_markets)

    if len(recent_candidates) < MIN_SAMPLES:
        raise RuntimeError(
            "Insufficient recent resolved markets for XTracker verification"
        )

    rows_raw: list[VerifiedRow] = []
    for candidate in recent_candidates:
        try:
            row = await _build_row(candidate, chosen_correction, csv_timestamps)
        except (httpx.RequestError, httpx.TimeoutException, json.JSONDecodeError):
            continue
        if row.xtracker_raw <= 0:
            continue
        rows_raw.append(row)
        if len(rows_raw) >= MAX_SAMPLES * 4:
            break

    rows = _dedupe_rows_by_period(rows_raw, max_samples=MAX_SAMPLES * 2)
    rows = [row for row in rows if row.xtracker_in_bracket][:MAX_SAMPLES]
    if len(rows) < MIN_SAMPLES:
        raise RuntimeError(
            f"Insufficient XTracker rows after fetch errors: got {len(rows)}, need >= {MIN_SAMPLES}"
        )

    csv_rows_raw: list[CsvOnlyRow] = []
    csv_max = csv_timestamps[-1]
    for candidate in csv_candidates:
        if candidate.period_end > csv_max:
            continue
        row = _build_csv_only_row(candidate, csv_timestamps)
        if row.csv_count <= 0:
            continue
        csv_rows_raw.append(row)
        if len(csv_rows_raw) >= MAX_SAMPLES * 4:
            break

    csv_rows = _dedupe_csv_rows_by_period(csv_rows_raw, max_samples=MAX_SAMPLES)
    if len(csv_rows) < MIN_SAMPLES:
        raise RuntimeError(
            f"Insufficient CSV rows for resolved comparison: got {len(csv_rows)}, need >= {MIN_SAMPLES}"
        )

    print(_format_table(rows, chosen_correction))
    print(_format_csv_only_table(csv_rows))
    print(_format_backtest_metrics(metrics, chosen_correction))
    print(
        "\nNote: `poly_mid` uses the midpoint of the winning resolved bracket "
        "(official Polymarket outcome interval proxy)."
    )
    print(
        "Counting rule: include originals + quote posts + reposts; "
        "exclude direct replies."
    )
    print(
        f"Locked correction (source of truth): TWEET_COUNT_CORRECTION={TWEET_COUNT_CORRECTION:.3f}"
    )
    print(
        f"CSV coverage window: {csv_timestamps[0].date()} .. {csv_timestamps[-1].date()}"
    )
    print(f"Source: {GAMMA_API}")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
