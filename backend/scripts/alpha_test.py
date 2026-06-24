"""Fundamental alpha test on walk-forward fixtures (read-only).

Usage:
    PYTHONPATH=. python3 backend/scripts/alpha_test.py
"""
from __future__ import annotations

import logging
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.tests.backtest.backtest_count_signals import (
    DEFAULT_CHECKPOINTS,
    BacktestResult,
    BracketFixture,
    MarketFixture,
    _entry_price,
    _price_snapshot,
    run_backtest,
)

TAU_DAYS = 45.0
EDGE_BIN_MIN = -0.20
EDGE_BIN_MAX = 0.20
EDGE_BIN_STEP = 0.05


@dataclass(frozen=True)
class Sample:
    market_id: str
    bracket_label: str
    phase: str
    checkpoint: float
    price_bucket: str
    horizon_bucket: str
    bracket_width_bucket: str
    spread_bucket: str
    slippage_bucket: str
    edge_model: float
    edge_final: float
    p_model: float
    p_final: float
    p_market: float
    outcome: float
    direction: str
    net_ev_roi: float | None
    ev_threshold: float | None


@dataclass(frozen=True)
class BinRow:
    left: float
    right: float
    n: int
    mean_edge: float
    hit_rate: float
    mean_p_market: float
    realized_edge: float


@dataclass(frozen=True)
class SegmentRow:
    segment: str
    n: int
    actionable: int
    yes: int
    no: int
    brier_market: float
    brier_model: float
    brier_final: float
    brier_delta: float
    hit_rate: float
    mean_p_market: float
    realized_edge: float


def _phase_label(checkpoint: float) -> str:
    if checkpoint < 0.34:
        return "early"
    if checkpoint < 0.67:
        return "mid"
    return "late"


def _price_bucket(p_market: float) -> str:
    if p_market < 0.05:
        return "00-05c"
    if p_market < 0.12:
        return "05-12c"
    if p_market < 0.25:
        return "12-25c"
    if p_market < 0.50:
        return "25-50c"
    if p_market < 0.75:
        return "50-75c"
    if p_market < 0.88:
        return "75-88c"
    return "88-100c"


def _horizon_bucket(hours_remaining: float) -> str:
    if hours_remaining < 6:
        return "<6h"
    if hours_remaining < 48:
        return "6-48h"
    if hours_remaining < 168:
        return "48-168h"
    return ">=168h"


def _bracket_width_bucket(bracket: BracketFixture) -> str:
    if bracket.bracket_max is None:
        return "open"
    width = bracket.bracket_max - bracket.bracket_min + 1
    if width <= 15:
        return "narrow<=15"
    if width <= 30:
        return "mid<=30"
    if width <= 75:
        return "wide<=75"
    return "very_wide"


def _spread_bucket(spread: float | None) -> str:
    if spread is None:
        return "missing"
    if spread <= 0.02:
        return "<=2c"
    if spread <= 0.05:
        return "2-5c"
    if spread <= 0.10:
        return "5-10c"
    return ">10c"


def _slippage_bucket(slippage: float | None) -> str:
    if slippage is None or not math.isfinite(slippage):
        return "missing"
    if slippage <= 0.01:
        return "<=1c"
    if slippage <= 0.03:
        return "1-3c"
    if slippage <= 0.06:
        return "3-6c"
    return ">6c"


def _slippage_for_sample(
    *,
    market: MarketFixture,
    bracket: BracketFixture,
    signal_at,
    p_final: float,
    p_market: float,
) -> tuple[float | None, float | None]:
    snapshot = _price_snapshot(bracket, signal_at, after=False)
    if snapshot is None:
        return None, None

    edge = p_final - p_market
    side = "YES" if edge > 0 else ("NO" if edge < 0 else "NONE")
    entry = _entry_price(snapshot, side)
    if entry is None:
        return snapshot.spread, None
    side_mid = snapshot.mid if side == "YES" else 1.0 - snapshot.mid
    return snapshot.spread, max(0.0, entry - side_mid)


def _collect_samples() -> tuple[list[Sample], BacktestResult]:
    samples: list[Sample] = []

    calibration_logger = logging.getLogger("backend.data.historical_rates")
    original_level = calibration_logger.level
    calibration_logger.setLevel(logging.WARNING)
    try:
        # Honest walk-forward: prior fixed at market start, no look-ahead.
        result = run_backtest(verbose=False, tau_days=TAU_DAYS)
        markets_by_id = {market.market_id: market for market in result.markets}
        bracket_by_key: dict[tuple[str, str], BracketFixture] = {}
        for market in result.markets:
            for bracket in market.brackets:
                bracket_by_key[(market.market_id, bracket.label)] = bracket

        for point in result.points:
            if point.p_market is None:
                continue
            market = markets_by_id[point.market_id]
            bracket = bracket_by_key[(point.market_id, point.bracket_label)]
            hours_remaining = (market.period_end - point.signal_at).total_seconds() / 3600.0
            spread, slippage = _slippage_for_sample(
                market=market,
                bracket=bracket,
                signal_at=point.signal_at,
                p_final=point.p_final,
                p_market=point.p_market,
            )
            samples.append(
                Sample(
                    market_id=point.market_id,
                    bracket_label=point.bracket_label,
                    phase=_phase_label(point.checkpoint),
                    checkpoint=point.checkpoint,
                    price_bucket=_price_bucket(point.p_market),
                    horizon_bucket=_horizon_bucket(hours_remaining),
                    bracket_width_bucket=_bracket_width_bucket(bracket),
                    spread_bucket=_spread_bucket(spread),
                    slippage_bucket=_slippage_bucket(slippage),
                    edge_model=point.p_model - point.p_market,
                    edge_final=point.p_final - point.p_market,
                    p_model=point.p_model,
                    p_final=point.p_final,
                    p_market=point.p_market,
                    outcome=float(point.outcome),
                    direction=point.direction,
                    net_ev_roi=point.net_ev_roi,
                    ev_threshold=point.ev_threshold,
                )
            )
    finally:
        calibration_logger.setLevel(original_level)

    return samples, result


def _brier(values: list[float]) -> float:
    return statistics.mean(values) if values else float("nan")


def _brier_for(samples: list[Sample], forecast: Callable[[Sample], float]) -> float:
    return _brier([(forecast(sample) - sample.outcome) ** 2 for sample in samples])


def _build_bins(
    samples: list[Sample],
    edge: Callable[[Sample], float],
) -> tuple[list[BinRow], int]:
    bin_edges: list[float] = []
    current = EDGE_BIN_MIN
    while current <= EDGE_BIN_MAX + 1e-9:
        bin_edges.append(round(current, 10))
        current += EDGE_BIN_STEP

    bins: list[list[Sample]] = [[] for _ in range(len(bin_edges) - 1)]
    out_of_range = 0

    for sample in samples:
        sample_edge = edge(sample)
        if sample_edge < EDGE_BIN_MIN or sample_edge > EDGE_BIN_MAX:
            out_of_range += 1
            continue
        assigned = False
        for index, left in enumerate(bin_edges[:-1]):
            right = bin_edges[index + 1]
            is_last = index == len(bin_edges) - 2
            if (left <= sample_edge < right) or (is_last and left <= sample_edge <= right):
                bins[index].append(sample)
                assigned = True
                break
        if not assigned:
            out_of_range += 1

    rows: list[BinRow] = []
    for index, items in enumerate(bins):
        if not items:
            continue
        left = bin_edges[index]
        right = bin_edges[index + 1]
        mean_edge = statistics.mean(edge(item) for item in items)
        hit_rate = statistics.mean(item.outcome for item in items)
        mean_p_market = statistics.mean(item.p_market for item in items)
        rows.append(
            BinRow(
                left=left,
                right=right,
                n=len(items),
                mean_edge=mean_edge,
                hit_rate=hit_rate,
                mean_p_market=mean_p_market,
                realized_edge=hit_rate - mean_p_market,
            )
        )

    return rows, out_of_range


def _linear_regression(rows: list[BinRow]) -> tuple[float, float]:
    if len(rows) < 2:
        return float("nan"), float("nan")

    x = [row.mean_edge for row in rows]
    y = [row.realized_edge for row in rows]
    x_mean = statistics.mean(x)
    y_mean = statistics.mean(y)

    ss_x = sum((value - x_mean) ** 2 for value in x)
    if ss_x <= 0:
        return float("nan"), float("nan")

    cov_xy = sum((xv - x_mean) * (yv - y_mean) for xv, yv in zip(x, y))
    beta = cov_xy / ss_x
    intercept = y_mean - beta * x_mean

    y_hat = [intercept + beta * xv for xv in x]
    ss_res = sum((yv - yh) ** 2 for yv, yh in zip(y, y_hat))
    ss_tot = sum((yv - y_mean) ** 2 for yv in y)
    r2 = float("nan") if ss_tot <= 0 else (1.0 - (ss_res / ss_tot))
    return beta, r2


def _brier_row(label: str, samples: list[Sample]) -> str:
    brier_market = _brier_for(samples, lambda sample: sample.p_market)
    brier_model = _brier_for(samples, lambda sample: sample.p_model)
    brier_final = _brier_for(samples, lambda sample: sample.p_final)
    beta_model, _ = _linear_regression(_build_bins(samples, lambda sample: sample.edge_model)[0])
    beta_final, _ = _linear_regression(_build_bins(samples, lambda sample: sample.edge_final)[0])
    return (
        f"  {label:<8} | {len(samples):>4} | {brier_market:.6f} | "
        f"{brier_model:.6f} | {brier_final:.6f} | "
        f"{beta_model:+.4f} | {beta_final:+.4f}"
    )


def _segment_rows(
    samples: list[Sample],
    key: Callable[[Sample], str],
) -> list[SegmentRow]:
    groups: dict[str, list[Sample]] = defaultdict(list)
    for sample in samples:
        groups[key(sample)].append(sample)

    rows: list[SegmentRow] = []
    for segment, items in sorted(groups.items()):
        actionable = [item for item in items if item.direction in ("YES", "NO")]
        hit_rate = statistics.mean(item.outcome for item in items)
        mean_p_market = statistics.mean(item.p_market for item in items)
        brier_market = _brier_for(items, lambda item: item.p_market)
        brier_model = _brier_for(items, lambda item: item.p_model)
        brier_final = _brier_for(items, lambda item: item.p_final)
        rows.append(
            SegmentRow(
                segment=segment,
                n=len(items),
                actionable=len(actionable),
                yes=sum(1 for item in actionable if item.direction == "YES"),
                no=sum(1 for item in actionable if item.direction == "NO"),
                brier_market=brier_market,
                brier_model=brier_model,
                brier_final=brier_final,
                brier_delta=brier_final - brier_market,
                hit_rate=hit_rate,
                mean_p_market=mean_p_market,
                realized_edge=hit_rate - mean_p_market,
            )
        )
    return rows


def _print_segment_table(
    title: str,
    samples: list[Sample],
    key: Callable[[Sample], str],
) -> None:
    rows = _segment_rows(samples, key)
    print(title)
    print(
        "  segment       |    n | act | YES |  NO | "
        "Brier_mkt | Brier_model | Brier_final | delta_f-m | realized_edge"
    )
    for row in rows:
        print(
            f"  {row.segment:<13} | {row.n:>4} | {row.actionable:>3} | "
            f"{row.yes:>3} | {row.no:>3} | {row.brier_market:.6f} | "
            f"{row.brier_model:.6f} | {row.brier_final:.6f} | "
            f"{row.brier_delta:+.6f} | {row.realized_edge:+.4f}"
        )


def _print_edge_bins(
    title: str,
    samples: list[Sample],
    edge: Callable[[Sample], float],
) -> tuple[float, float]:
    bin_rows, out_of_range = _build_bins(samples, edge)
    beta, r2 = _linear_regression(bin_rows)
    print(title)
    print(f"  bins with data: {len(bin_rows)} / {int((EDGE_BIN_MAX - EDGE_BIN_MIN) / EDGE_BIN_STEP)}")
    print(f"  samples outside edge range [{EDGE_BIN_MIN:+.2f}, {EDGE_BIN_MAX:+.2f}]: {out_of_range}")
    print("  bin | n | mean(E) | hit_rate | mean(p_market) | realized_edge")
    for row in bin_rows:
        print(
            f"  [{row.left:+.2f},{row.right:+.2f}) | {row.n:>3} | {row.mean_edge:+.4f} | "
            f"{row.hit_rate:.4f} | {row.mean_p_market:.4f} | {row.realized_edge:+.4f}"
        )
    print(f"  regression: RealizedEdge ~ E  => beta={beta:+.6f}, R^2={r2:.4f}, n_bins={len(bin_rows)}")
    return beta, r2


def main() -> None:
    samples, result = _collect_samples()
    if not samples:
        raise RuntimeError("No comparable bracket samples with p_market snapshots.")

    brier_market = _brier_for(samples, lambda sample: sample.p_market)
    brier_model = _brier_for(samples, lambda sample: sample.p_model)
    brier_final = _brier_for(samples, lambda sample: sample.p_final)
    beta_final, _ = _linear_regression(_build_bins(samples, lambda sample: sample.edge_final)[0])

    print("ALPHA TEST (walk_forward_markets.json, all brackets)")
    print(
        f"samples={len(samples)} tau_days={TAU_DAYS} "
        f"checkpoints={tuple(int(cp * 100) for cp in DEFAULT_CHECKPOINTS)}% "
        f"count_correction={result.count_correction:.3f}"
    )

    print("")
    print("TEST 1 - Forecast Brier")
    print(f"  Brier_market = {brier_market:.6f}")
    print(f"  Brier_model  = {brier_model:.6f}")
    print(f"  Brier_final  = {brier_final:.6f}")
    if brier_model < brier_market:
        print("  p_model verdict: alpha (model beats market on Brier)")
    else:
        print("  p_model verdict: no-alpha (model does not beat market on Brier)")
    if brier_final < brier_market:
        print("  p_final verdict: alpha (pooled action probability beats market on Brier)")
    else:
        print("  p_final verdict: no-alpha (pooled action probability does not beat market)")

    print("")
    print("TEST 2 - Stratified by window phase")
    print("  phase    |    n | Brier_market | Brier_model | Brier_final | beta_model | beta_final")
    print(_brier_row("all", samples))
    for phase in ("early", "mid", "late"):
        print(_brier_row(phase, [sample for sample in samples if sample.phase == phase]))

    print("")
    print("TEST 3 - Edge calibration regression")
    print("  raw p_model edge:")
    _print_edge_bins("  Edge = p_model - p_market", samples, lambda sample: sample.edge_model)
    print("  pooled p_final edge:")
    _print_edge_bins("  Edge = p_final - p_market", samples, lambda sample: sample.edge_final)
    if math.isfinite(beta_final) and beta_final > 0:
        print("  verdict: alpha candidate (p_final beta > 0)")
    else:
        print("  verdict: no-alpha (p_final beta <= 0 or insufficient bins)")

    actionable = [sample for sample in samples if sample.direction in ("YES", "NO")]
    yes_count = sum(1 for sample in actionable if sample.direction == "YES")
    no_count = sum(1 for sample in actionable if sample.direction == "NO")
    trade_count = len(result.trades)
    wins = sum(1 for trade in result.trades if trade.won)
    total_fees = sum(trade.fee_cost for trade in result.trades)
    total_spread = sum(trade.spread_cost for trade in result.trades)

    print("")
    print("TEST 4 - Tradable subset after fees/gates/spread/delay")
    print(f"  actionable bracket-points: {len(actionable)} (YES={yes_count}, NO={no_count})")
    if actionable:
        subset_hit_rate = statistics.mean(sample.outcome for sample in actionable)
        subset_market = statistics.mean(sample.p_market for sample in actionable)
        subset_ev = statistics.mean(sample.net_ev_roi or 0.0 for sample in actionable)
        print(f"  subset Brier_market = {_brier_for(actionable, lambda sample: sample.p_market):.6f}")
        print(f"  subset Brier_model  = {_brier_for(actionable, lambda sample: sample.p_model):.6f}")
        print(f"  subset Brier_final  = {_brier_for(actionable, lambda sample: sample.p_final):.6f}")
        print(
            f"  subset hit_rate={subset_hit_rate:.4f} "
            f"mean_p_market={subset_market:.4f} "
            f"realized_edge={subset_hit_rate - subset_market:+.4f}"
        )
        print(f"  subset mean net EV ROI={subset_ev:.4f}")
    print(f"  replay trades: {trade_count}")
    print(f"  replay wins:   {wins}/{trade_count}" if trade_count else "  replay wins:   n/a")
    print(f"  replay fees:   ${total_fees:.2f}")
    print(f"  replay spread: ${total_spread:.2f}")
    print(f"  replay net PnL:${result.net_pnl:+.2f}")

    print("")
    print("TEST 5 - Deep stratification diagnostics")
    _print_segment_table("  By price bucket", samples, lambda sample: sample.price_bucket)
    _print_segment_table("  By signal direction", samples, lambda sample: sample.direction)
    _print_segment_table("  By horizon bucket", samples, lambda sample: sample.horizon_bucket)
    _print_segment_table("  By bracket width", samples, lambda sample: sample.bracket_width_bucket)
    _print_segment_table("  By spread bucket", samples, lambda sample: sample.spread_bucket)
    _print_segment_table("  By slippage bucket", samples, lambda sample: sample.slippage_bucket)

    print("")
    if (
        brier_final < brier_market
        and math.isfinite(beta_final)
        and beta_final > 0
        and result.net_pnl > 0
    ):
        print("FINAL VERDICT: ALPHA")
    else:
        print("FINAL VERDICT: NO-ALPHA")


if __name__ == "__main__":
    main()
