"""Verify XTracker vs Polymarket vs model totals on resolved count markets.

Usage:
    python3 backend/scripts/verify_count_semantics.py
"""
from __future__ import annotations

import asyncio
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

from backend.data.xtracker_count import fetch_tweet_count
from backend.engine.rate_model import default_model
from backend.engine.tweet_count import compute_bracket_probability
from backend.scripts.xtracker_ratio import (
    ELON_TWEETS_SERIES_SLUG,
    GAMMA_API,
    REQUEST_TIMEOUT,
    _candidate_from_market,
    _dedupe_candidates,
    fetch_closed_event_markets,
    fetch_closed_markets,
)

MIN_SAMPLES = 2
MAX_SAMPLES = 8
XTRACKER_CORRECTION = 0.932
RATE_MODEL = default_model()


@dataclass(frozen=True)
class VerifiedRow:
    period: str
    bracket_won: str
    poly_final_count: float
    xtracker_raw: int
    xtracker_corrected: int
    model_expected_total: float
    raw_minus_poly: float
    corrected_minus_poly: float
    model_minus_poly: float


def _format_period(start: datetime, end: datetime) -> str:
    def fmt(dt: datetime) -> str:
        return f"{dt.strftime('%b')} {dt.day}"

    if start.year != end.year:
        return f"{fmt(start)} {start.year}-{fmt(end)} {end.year}"
    return f"{fmt(start)}-{fmt(end)}"


async def _build_row(candidate) -> VerifiedRow:
    raw_count = await fetch_tweet_count(candidate.period_start, candidate.period_end)
    corrected = max(0, int(round(raw_count * XTRACKER_CORRECTION)))

    # Prior-only model expectation for the full horizon (no observed tweets).
    model_projection = compute_bracket_probability(
        tweets_so_far=0,
        bracket_min=0,
        bracket_max=10_000,
        period_start=candidate.period_start,
        now=candidate.period_start,
        period_end=candidate.period_end,
        model=RATE_MODEL,
    )
    model_expected = float(model_projection.expected_total)
    poly_final = float(candidate.midpoint)

    return VerifiedRow(
        period=_format_period(candidate.period_start, candidate.period_end),
        bracket_won=candidate.bracket_won,
        poly_final_count=poly_final,
        xtracker_raw=raw_count,
        xtracker_corrected=corrected,
        model_expected_total=model_expected,
        raw_minus_poly=raw_count - poly_final,
        corrected_minus_poly=corrected - poly_final,
        model_minus_poly=model_expected - poly_final,
    )


def _format_table(rows: list[VerifiedRow]) -> str:
    lines = [
        (
            "| period | bracket_won | poly_final | x_raw | x_corr | model_exp | "
            "raw-poly | corr-poly | model-poly |"
        ),
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row.period} | {row.bracket_won} | {row.poly_final_count:.1f} | "
            f"{row.xtracker_raw} | {row.xtracker_corrected} | {row.model_expected_total:.1f} | "
            f"{row.raw_minus_poly:+.1f} | {row.corrected_minus_poly:+.1f} | {row.model_minus_poly:+.1f} |"
        )

    raw_deltas = [row.raw_minus_poly for row in rows]
    corr_deltas = [row.corrected_minus_poly for row in rows]
    model_deltas = [row.model_minus_poly for row in rows]
    lines.extend(
        [
            "",
            f"N samples: {len(rows)}",
            (
                "Mean deltas: "
                f"raw={statistics.mean(raw_deltas):+.2f}, "
                f"corrected={statistics.mean(corr_deltas):+.2f}, "
                f"model={statistics.mean(model_deltas):+.2f}"
            ),
        ]
    )
    return "\n".join(lines)


async def main_async() -> None:
    markets = await fetch_closed_markets()
    event_markets = await fetch_closed_event_markets(
        {"series_slug": ELON_TWEETS_SERIES_SLUG}
    )

    candidates = _dedupe_candidates(
        [
            candidate
            for market in [*markets, *event_markets]
            if (candidate := _candidate_from_market(market)) is not None
        ]
    )
    candidates.sort(key=lambda item: item.period_start, reverse=True)

    selected = candidates[:MAX_SAMPLES]
    if len(selected) < MIN_SAMPLES:
        raise RuntimeError(
            f"Insufficient resolved markets: got {len(selected)}, need >= {MIN_SAMPLES}"
        )

    rows: list[VerifiedRow] = []
    for candidate in selected:
        try:
            rows.append(await _build_row(candidate))
        except (httpx.RequestError, httpx.TimeoutException, json.JSONDecodeError):
            continue

    if len(rows) < MIN_SAMPLES:
        raise RuntimeError(
            f"Insufficient verified rows after fetch errors: got {len(rows)}, need >= {MIN_SAMPLES}"
        )

    print(_format_table(rows))
    print(
        "\nNote: `poly_final` uses the midpoint of the winning resolved bracket "
        "(official Polymarket outcome interval proxy)."
    )
    print(f"Source: {GAMMA_API}")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
