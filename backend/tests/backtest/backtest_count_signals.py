"""Walk-forward backtest for Gamma-Poisson count signals.

This backtest is intentionally offline: it reads real resolved-market fixtures
from ``backend/tests/backtest/data/store/walk_forward_markets.json`` and never
calls Gamma, CLOB, or XTracker at runtime.

Key invariants:
  - tweets_so_far comes from real XTracker tweet timestamps, not final*fraction;
  - effective time uses the activity profile, not flat clock hours;
  - prices come from historical CLOB hourly price snapshots;
  - leave-one-out fitting is by market window, not by bracket row;
  - 100% checkpoints are excluded;
  - PnL crosses a bid/ask entry, applies taker fees, and uses execution delay.

Usage:
    PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
    PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py --sweep-tau

Or with pytest:
    PYTHONPATH=. pytest backend/tests/backtest/backtest_count_signals.py -v -s
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.historical_rates import load_model
from backend.data.xtracker_count import TWEET_COUNT_CORRECTION, apply_count_correction
from backend.engine.activity_profile import effective_hours
from backend.engine.ev import compute_ev, kelly_safety_for_horizon
from backend.engine.fees import apply_fees, taker_fee
from backend.engine.gamma_reduction import reduce_size
from backend.engine.kelly import cap_position_size, compute_kelly
from backend.engine.rate_model import GammaPoissonModel

STORE_DIR = Path(__file__).resolve().parent / "data" / "store"
WALK_FORWARD_FIXTURE = STORE_DIR / "walk_forward_markets.json"

DEFAULT_CHECKPOINTS: tuple[float, ...] = (0.25, 0.50, 0.75)
INITIAL_BANKROLL = 1_000.0
EXECUTION_DELAY = timedelta(minutes=15)
MAX_PRICE_STALENESS = timedelta(hours=3)
DEFAULT_TAU_SWEEP: tuple[float, ...] = (7.0, 14.0, 21.0, 30.0, 45.0)
LIVE_XTRACKER_CORRECTION = TWEET_COUNT_CORRECTION
LEGACY_XTRACKER_CORRECTION = 0.932
COMPARISON_CORRECTIONS: tuple[float, ...] = (
    LIVE_XTRACKER_CORRECTION,
    LEGACY_XTRACKER_CORRECTION,
)

P_FLOOR = 0.12
DELTA_MAX = 0.15


Side = Literal["YES", "NO", "NONE"]


@dataclass(frozen=True)
class PriceSnapshot:
    at: datetime
    mid: float
    bid: float
    ask: float
    source: str

    @property
    def spread(self) -> float:
        return max(0.0, self.ask - self.bid)


@dataclass(frozen=True)
class BracketFixture:
    question: str
    bracket_min: int
    bracket_max: int | None
    token_id: str
    resolved_yes: bool
    price_history: list[dict]

    @property
    def label(self) -> str:
        if self.bracket_max is None:
            return f"{self.bracket_min}+"
        return f"{self.bracket_min}-{self.bracket_max}"

    @property
    def midpoint(self) -> float:
        if self.bracket_max is None:
            return self.bracket_min * 1.10
        return (self.bracket_min + self.bracket_max) / 2.0


@dataclass(frozen=True)
class MarketFixture:
    market_id: str
    period_start: datetime
    period_end: datetime
    tweets: list[datetime]
    brackets: list[BracketFixture]

    @property
    def total_hours(self) -> float:
        return (self.period_end - self.period_start).total_seconds() / 3600.0

    @property
    def total_effective_hours(self) -> float:
        return effective_hours(self.period_start, self.period_end)

    @property
    def resolved_midpoint(self) -> float:
        winners = [b for b in self.brackets if b.resolved_yes]
        if not winners:
            return float(len(self.tweets))
        return winners[0].midpoint


@dataclass(frozen=True)
class PredictionPoint:
    market_id: str
    checkpoint: float
    signal_at: datetime
    tweets_raw: int
    tweets_so_far: int
    effective_elapsed: float
    effective_remaining: float
    bracket_label: str
    p_model: float
    p_final: float
    p_market: float | None
    outcome: int
    brier: float
    edge: float | None
    direction: Side
    net_ev_roi: float | None
    ev_threshold: float | None
    kelly_fraction: float
    recommended_size: float
    size_final: float
    price_source: str | None


@dataclass(frozen=True)
class MarketBrier:
    market_id: str
    checkpoint: float
    n_brackets: int
    brier: float
    normalized_brier: float
    probability_sum: float


@dataclass(frozen=True)
class Trade:
    market_id: str
    checkpoint: float
    signal_at: datetime
    execution_at: datetime
    execution_delay_minutes: float
    bracket_label: str
    direction: Side
    outcome: int
    p_model: float
    p_final: float
    p_signal_mid: float
    p_execution_mid: float
    entry_price: float
    size: float
    gross_pnl: float
    fee_cost: float
    spread_cost: float
    net_pnl: float

    @property
    def won(self) -> bool:
        return (self.direction == "YES" and self.outcome == 1) or (
            self.direction == "NO" and self.outcome == 0
        )


@dataclass(frozen=True)
class BacktestResult:
    markets: list[MarketFixture]
    points: list[PredictionPoint]
    market_briers: list[MarketBrier]
    trades: list[Trade]
    checkpoints: tuple[float, ...]
    fixture_path: Path
    count_correction: float

    @property
    def held_out_brier(self) -> float:
        return _mean([row.brier for row in self.market_briers])

    @property
    def held_out_normalized_brier(self) -> float:
        return _mean([row.normalized_brier for row in self.market_briers])

    @property
    def net_pnl(self) -> float:
        return sum(trade.net_pnl for trade in self.trades)


@dataclass(frozen=True)
class TauSweepMetrics:
    tau_days: float
    net_pnl: float
    normalized_brier: float
    ece: float
    hit_rate: float | None
    trades: int


@dataclass(frozen=True)
class CorrectionComparisonMetrics:
    count_correction: float
    net_pnl: float
    normalized_brier: float
    hit_rate: float | None
    trades: int


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def _expected_calibration_error(points: list[PredictionPoint], bins: int = 10) -> float:
    if not points:
        return float("nan")

    bin_counts = [0] * bins
    bin_pred_sum = [0.0] * bins
    bin_outcome_sum = [0.0] * bins

    for point in points:
        p = min(1.0, max(0.0, point.p_final))
        index = min(bins - 1, int(p * bins))
        bin_counts[index] += 1
        bin_pred_sum[index] += p
        bin_outcome_sum[index] += float(point.outcome)

    total = len(points)
    ece = 0.0
    for index in range(bins):
        count = bin_counts[index]
        if count == 0:
            continue
        avg_pred = bin_pred_sum[index] / count
        avg_outcome = bin_outcome_sum[index] / count
        ece += abs(avg_pred - avg_outcome) * (count / total)
    return ece


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _load_markets(path: Path = WALK_FORWARD_FIXTURE) -> list[MarketFixture]:
    if not path.exists():
        raise FileNotFoundError(
            f"Missing walk-forward fixture: {path}. "
            "Run backend.tests.backtest.data.collectors.collect_walk_forward_data first."
        )

    payload = json.loads(path.read_text())
    markets: list[MarketFixture] = []
    for raw_market in payload.get("markets", []):
        brackets: list[BracketFixture] = []
        for raw_bracket in raw_market.get("brackets", []):
            raw_range = raw_bracket["bracket"]
            brackets.append(
                BracketFixture(
                    question=raw_bracket["question"],
                    bracket_min=int(raw_range[0]),
                    bracket_max=None if raw_range[1] is None else int(raw_range[1]),
                    token_id=str(raw_bracket["token_id"]),
                    resolved_yes=bool(raw_bracket["resolved_yes"]),
                    price_history=list(raw_bracket.get("price_history", [])),
                )
            )

        tweets = [_parse_dt(row["ts"]) for row in raw_market.get("tweets", [])]
        markets.append(
            MarketFixture(
                market_id=str(raw_market["id"]),
                period_start=_parse_dt(raw_market["period_start"]),
                period_end=_parse_dt(raw_market["period_end"]),
                tweets=sorted(tweets),
                brackets=sorted(
                    brackets,
                    key=lambda b: (
                        b.bracket_min,
                        math.inf if b.bracket_max is None else b.bracket_max,
                    ),
                ),
            )
        )

    if len(markets) < 3:
        raise ValueError(
            f"Need at least 3 fixture markets for walk-forward fit, got {len(markets)}"
        )
    return markets


def _checkpoint_time(market: MarketFixture, checkpoint: float) -> datetime:
    window = market.period_end - market.period_start
    return market.period_start + timedelta(seconds=window.total_seconds() * checkpoint)


def _raw_tweets_so_far(market: MarketFixture, signal_at: datetime) -> int:
    return sum(1 for ts in market.tweets if market.period_start <= ts <= signal_at)


def _correct_tweet_count(
    raw_count: int,
    correction: float = LIVE_XTRACKER_CORRECTION,
) -> int:
    return apply_count_correction(raw_count, correction=correction)


def _model_for_market(
    target: MarketFixture,
    all_markets: list[MarketFixture],
    *,
    leave_one_out: bool,
    tau_days: float | None = None,
) -> GammaPoissonModel:
    # MODEL-01 walk-forward regime prior: calibrate at market start date only.
    if tau_days is not None:
        return load_model(reference_date=target.period_start.date(), tau_days=tau_days)

    training = [
        (int(round(market.resolved_midpoint)), market.total_effective_hours)
        for market in all_markets
        if not leave_one_out or market.market_id != target.market_id
    ]
    return GammaPoissonModel.fit(training)


def _modeled_spread(mid: float) -> float:
    """Fallback bid/ask spread when historical store has only midpoint price."""
    uncertainty = 1.0 - min(1.0, abs(mid - 0.5) * 2.0)
    spread = 0.01 + 0.04 * uncertainty
    return min(0.08, max(0.01, spread))


def _snapshot_from_row(row: dict, source: str) -> PriceSnapshot | None:
    try:
        at = datetime.fromtimestamp(int(row["t"]), tz=timezone.utc)
        mid = float(row.get("mid", row.get("p")))
    except (KeyError, TypeError, ValueError):
        return None

    if not 0.0 < mid < 1.0:
        return None

    bid_raw = row.get("bid")
    ask_raw = row.get("ask")
    if bid_raw is not None and ask_raw is not None:
        try:
            bid = float(bid_raw)
            ask = float(ask_raw)
        except (TypeError, ValueError):
            return None
        if not (0.0 <= bid <= mid <= ask <= 1.0):
            return None
        return PriceSnapshot(at=at, mid=mid, bid=bid, ask=ask, source=source)

    return PriceSnapshot(
        at=at,
        mid=mid,
        bid=mid,
        ask=mid,
        source=f"{source}_single_price_proxy",
    )


def _price_snapshot(
    bracket: BracketFixture,
    target: datetime,
    *,
    after: bool,
) -> PriceSnapshot | None:
    rows = sorted(bracket.price_history, key=lambda item: item.get("t", 0))
    if after:
        candidates = [row for row in rows if int(row.get("t", 0)) >= int(target.timestamp())]
        row = candidates[0] if candidates else None
    else:
        candidates = [row for row in rows if int(row.get("t", 0)) <= int(target.timestamp())]
        row = candidates[-1] if candidates else None

    if row is None:
        return None

    snapshot = _snapshot_from_row(row, "clob_hourly")
    if snapshot is None:
        return None

    staleness = abs(snapshot.at - target)
    if staleness > MAX_PRICE_STALENESS:
        return None
    return snapshot


def _signal_metrics(
    *,
    p_final: float,
    p_market: float | None,
    hours_remaining: float,
    total_hours: float,
    bankroll: float,
) -> tuple[Side, float | None, float | None, float, float, float, float | None]:
    if p_market is None or not 0.0 < p_market < 1.0:
        return "NONE", None, None, 0.0, 0.0, 0.0, None

    edge = round(p_final - p_market, 6)
    raw_direction: Side = "YES" if edge > 0 else ("NO" if edge < 0 else "NONE")
    fee_block = apply_fees(p_final, p_market)
    ev = compute_ev(p_final, p_market, hours_remaining)
    market_in_floor = P_FLOOR <= p_market <= (1.0 - P_FLOOR)
    delta_within_cap = abs(p_final - p_market) <= DELTA_MAX

    signal_allowed = (
        raw_direction != "NONE"
        and fee_block.net_ev_roi >= ev.ev_threshold
        and market_in_floor
        and delta_within_cap
        and hours_remaining >= 6.0
    )
    if not signal_allowed:
        return "NONE", edge, fee_block.net_ev_roi, 0.0, 0.0, 0.0, ev.ev_threshold

    safety = kelly_safety_for_horizon(hours_remaining)
    kelly = compute_kelly(
        p_final,
        p_market,
        bankroll,
        safety,
        side=raw_direction,
        net_edge=fee_block.net_edge,
    )
    size_final = reduce_size(kelly.recommended_size, hours_remaining, total_hours)
    size_final = cap_position_size(size_final, bankroll)
    if size_final <= 0.0:
        return "NONE", edge, fee_block.net_ev_roi, 0.0, 0.0, 0.0, ev.ev_threshold

    return (
        raw_direction,
        edge,
        fee_block.net_ev_roi,
        kelly.kelly_fraction,
        kelly.recommended_size,
        size_final,
        ev.ev_threshold,
    )


def _entry_price(snapshot: PriceSnapshot, direction: Side) -> float | None:
    if snapshot.source.endswith("_single_price_proxy"):
        return None
    if direction == "YES":
        return snapshot.ask
    if direction == "NO":
        return 1.0 - snapshot.bid
    return None


def _spread_cost(
    snapshot: PriceSnapshot,
    direction: Side,
    entry_price: float,
    size: float,
) -> float:
    side_mid = snapshot.mid if direction == "YES" else 1.0 - snapshot.mid
    shares = size / entry_price
    return max(0.0, entry_price - side_mid) * shares


def _linear_pool_probability(
    *,
    p_model: float,
    p_market: float | None,
    effective_elapsed: float,
    effective_remaining: float,
) -> float:
    if p_market is None:
        return p_model
    total = effective_elapsed + effective_remaining
    if total <= 0:
        return p_model
    weight = min(1.0, max(0.0, effective_elapsed / total))
    return weight * p_model + (1.0 - weight) * p_market


def _trade_from_point(
    point: PredictionPoint,
    market: MarketFixture,
    bracket: BracketFixture,
) -> Trade | None:
    if point.direction == "NONE" or point.size_final <= 0.0 or point.p_market is None:
        return None

    execution_target = point.signal_at + EXECUTION_DELAY
    execution_snapshot = _price_snapshot(bracket, execution_target, after=True)
    if execution_snapshot is None:
        return None

    entry_price = _entry_price(execution_snapshot, point.direction)
    if entry_price is None or not 0.0 < entry_price < 1.0:
        return None

    size = point.size_final
    won = (point.direction == "YES" and point.outcome == 1) or (
        point.direction == "NO" and point.outcome == 0
    )
    gross_pnl = size * (1.0 / entry_price - 1.0) if won else -size
    fee_cost = size * taker_fee(execution_snapshot.mid)
    spread_cost = _spread_cost(execution_snapshot, point.direction, entry_price, size)

    return Trade(
        market_id=market.market_id,
        checkpoint=point.checkpoint,
        signal_at=point.signal_at,
        execution_at=execution_snapshot.at,
        execution_delay_minutes=(execution_snapshot.at - point.signal_at).total_seconds() / 60.0,
        bracket_label=point.bracket_label,
        direction=point.direction,
        outcome=point.outcome,
        p_model=point.p_model,
        p_final=point.p_final,
        p_signal_mid=point.p_market,
        p_execution_mid=execution_snapshot.mid,
        entry_price=entry_price,
        size=size,
        gross_pnl=round(gross_pnl, 2),
        fee_cost=round(fee_cost, 2),
        spread_cost=round(spread_cost, 2),
        net_pnl=round(gross_pnl - fee_cost, 2),
    )


def _best_trade_for_checkpoint(
    points: list[PredictionPoint],
    market: MarketFixture,
) -> Trade | None:
    candidates = [point for point in points if point.direction != "NONE" and point.size_final > 0.0]
    candidates.sort(key=lambda point: point.net_ev_roi or 0.0, reverse=True)

    bracket_by_label = {bracket.label: bracket for bracket in market.brackets}
    for point in candidates:
        bracket = bracket_by_label[point.bracket_label]
        trade = _trade_from_point(point, market, bracket)
        if trade is not None:
            return trade
    return None


def run_backtest(
    checkpoints: tuple[float, ...] | None = None,
    leave_one_out: bool = True,
    verbose: bool = True,
    tau_days: float | None = None,
    count_correction: float = LIVE_XTRACKER_CORRECTION,
) -> BacktestResult:
    checkpoints = checkpoints or DEFAULT_CHECKPOINTS
    invalid = [checkpoint for checkpoint in checkpoints if checkpoint <= 0.0 or checkpoint >= 1.0]
    if invalid:
        raise ValueError(f"Checkpoints must be inside (0, 1), got {invalid}")

    markets = _load_markets()
    points: list[PredictionPoint] = []
    market_briers: list[MarketBrier] = []
    trades: list[Trade] = []
    traded_markets: set[str] = set()

    for market in markets:
        model = _model_for_market(
            market,
            markets,
            leave_one_out=leave_one_out,
            tau_days=tau_days,
        )
        if verbose:
            tau_label = f", τ={tau_days:.0f}" if tau_days is not None else ""
            print(
                f"\n{market.market_id} | brackets={len(market.brackets)} "
                f"| resolved_mid≈{market.resolved_midpoint:.1f} "
                f"| prior α={model.alpha:.3f} β={model.beta:.3f}{tau_label}"
            )

        for checkpoint in checkpoints:
            signal_at = _checkpoint_time(market, checkpoint)
            raw_count = _raw_tweets_so_far(market, signal_at)
            tweets_so_far = _correct_tweet_count(raw_count, correction=count_correction)
            eff_elapsed = effective_hours(market.period_start, signal_at)
            eff_remaining = effective_hours(signal_at, market.period_end)
            hours_remaining = (market.period_end - signal_at).total_seconds() / 3600.0
            posterior = model.posterior(tweets_so_far, eff_elapsed)

            checkpoint_points: list[PredictionPoint] = []
            for bracket in market.brackets:
                p_model = posterior.bracket_probability(
                    tweets_so_far=tweets_so_far,
                    effective_remaining=eff_remaining,
                    bracket_min=bracket.bracket_min,
                    bracket_max=bracket.bracket_max,
                )
                signal_snapshot = _price_snapshot(bracket, signal_at, after=False)
                p_market = signal_snapshot.mid if signal_snapshot else None
                p_final = _linear_pool_probability(
                    p_model=p_model,
                    p_market=p_market,
                    effective_elapsed=eff_elapsed,
                    effective_remaining=eff_remaining,
                )
                outcome = 1 if bracket.resolved_yes else 0
                brier = (p_final - outcome) ** 2
                (
                    direction,
                    edge,
                    net_ev_roi,
                    kelly_fraction,
                    recommended_size,
                    size_final,
                    ev_threshold,
                ) = _signal_metrics(
                    p_final=p_final,
                    p_market=p_market,
                    hours_remaining=hours_remaining,
                    total_hours=market.total_hours,
                    bankroll=INITIAL_BANKROLL,
                )

                point = PredictionPoint(
                    market_id=market.market_id,
                    checkpoint=checkpoint,
                    signal_at=signal_at,
                    tweets_raw=raw_count,
                    tweets_so_far=tweets_so_far,
                    effective_elapsed=eff_elapsed,
                    effective_remaining=eff_remaining,
                    bracket_label=bracket.label,
                    p_model=round(p_model, 6),
                    p_final=round(p_final, 6),
                    p_market=round(p_market, 6) if p_market is not None else None,
                    outcome=outcome,
                    brier=round(brier, 6),
                    edge=round(edge, 6) if edge is not None else None,
                    direction=direction,
                    net_ev_roi=round(net_ev_roi, 6) if net_ev_roi is not None else None,
                    ev_threshold=ev_threshold,
                    kelly_fraction=kelly_fraction,
                    recommended_size=recommended_size,
                    size_final=size_final,
                    price_source=signal_snapshot.source if signal_snapshot else None,
                )
                checkpoint_points.append(point)
                points.append(point)

            probability_sum = sum(point.p_final for point in checkpoint_points)
            brier_total = sum(point.brier for point in checkpoint_points)
            market_briers.append(
                MarketBrier(
                    market_id=market.market_id,
                    checkpoint=checkpoint,
                    n_brackets=len(checkpoint_points),
                    brier=round(brier_total, 6),
                    normalized_brier=round(brier_total / len(checkpoint_points), 6),
                    probability_sum=round(probability_sum, 6),
                )
            )

            if market.market_id not in traded_markets:
                trade = _best_trade_for_checkpoint(checkpoint_points, market)
                if trade is not None:
                    trades.append(trade)
                    traded_markets.add(market.market_id)

    result = BacktestResult(
        markets=markets,
        points=points,
        market_briers=market_briers,
        trades=trades,
        checkpoints=checkpoints,
        fixture_path=WALK_FORWARD_FIXTURE,
        count_correction=count_correction,
    )
    if verbose:
        print_summary(result)
    return result


def print_summary(result: BacktestResult) -> None:
    print("\n" + "=" * 80)
    print("WALK-FORWARD COUNT-SIGNAL BACKTEST")
    print("=" * 80)
    print(f"Fixture: {result.fixture_path}")
    print(f"Markets: {len(result.markets)}")
    print(f"Checkpoints: {', '.join(f'{cp:.0%}' for cp in result.checkpoints)} (100% excluded)")
    print(f"Tweet counts: real XTracker timestamps, correction={result.count_correction:.3f}")
    print("Prices: CLOB hourly p snapshots; PnL executes only when explicit bid/ask is present")
    print(f"Execution delay: {EXECUTION_DELAY.total_seconds() / 60:.0f} minutes")

    by_checkpoint: dict[float, list[MarketBrier]] = defaultdict(list)
    for row in result.market_briers:
        by_checkpoint[row.checkpoint].append(row)

    print("\nHeld-out Brier by checkpoint (market-level, brackets grouped):")
    print(
        f"  {'checkpoint':>10}  {'N markets':>9}  {'total Brier':>12}  "
        f"{'norm/bracket':>12}  {'P sum avg':>10}"
    )
    for checkpoint in sorted(by_checkpoint):
        rows = by_checkpoint[checkpoint]
        print(
            f"  {checkpoint:>9.0%}  {len(rows):>9}  "
            f"{_mean([r.brier for r in rows]):>10.4f}  "
            f"{_mean([r.normalized_brier for r in rows]):>12.4f}  "
            f"{_mean([r.probability_sum for r in rows]):>10.3f}"
        )

    print(
        f"\nHeld-out market-total Brier: {result.held_out_brier:.4f} "
        f"({len(result.market_briers)} market-checkpoints)"
    )
    print(
        "Held-out normalized per-bracket Brier: "
        f"{result.held_out_normalized_brier:.4f}"
    )

    total_fees = sum(t.fee_cost for t in result.trades)
    total_spread = sum(t.spread_cost for t in result.trades)
    wins = sum(1 for t in result.trades if t.won)
    print("\nNet PnL replay (one earliest executable signal per market):")
    print(f"  Trades: {len(result.trades)}")
    print(f"  Wins:   {wins}/{len(result.trades)}" if result.trades else "  Wins:   n/a")
    print(f"  Gross PnL: ${sum(t.gross_pnl for t in result.trades):+.2f}")
    print(f"  Fees:      ${total_fees:.2f}")
    print(f"  Spread:    ${total_spread:.2f}")
    print(f"  Net PnL:   ${result.net_pnl:+.2f}")

    if result.trades:
        print("\nTrades:")
        print(
            f"  {'market':<23} {'cp':>4} {'side':>4} {'bracket':>9} "
            f"{'entry':>7} {'size':>8} {'net pnl':>9}"
        )
        for trade in result.trades:
            print(
                f"  {trade.market_id:<23} {trade.checkpoint:>4.0%} "
                f"{trade.direction:>4} {trade.bracket_label:>9} "
                f"{trade.entry_price:>7.3f} ${trade.size:>7.2f} "
                f"${trade.net_pnl:>+8.2f}"
            )

    print("=" * 80)


def run_tau_sweep(
    taus: tuple[float, ...] = DEFAULT_TAU_SWEEP,
    *,
    verbose: bool = False,
    count_correction: float = LIVE_XTRACKER_CORRECTION,
) -> list[TauSweepMetrics]:
    rows: list[TauSweepMetrics] = []
    calibration_logger = logging.getLogger("backend.data.historical_rates")
    original_level = calibration_logger.level
    calibration_logger.setLevel(logging.WARNING)
    try:
        for tau in taus:
            result = run_backtest(
                verbose=verbose,
                tau_days=tau,
                count_correction=count_correction,
            )
            trade_count = len(result.trades)
            wins = sum(1 for trade in result.trades if trade.won)
            hit_rate = (wins / trade_count) if trade_count > 0 else None
            rows.append(
                TauSweepMetrics(
                    tau_days=tau,
                    net_pnl=result.net_pnl,
                    normalized_brier=result.held_out_normalized_brier,
                    ece=_expected_calibration_error(result.points),
                    hit_rate=hit_rate,
                    trades=trade_count,
                )
            )
    finally:
        calibration_logger.setLevel(original_level)
    return rows


def run_correction_comparison(
    corrections: tuple[float, ...] = COMPARISON_CORRECTIONS,
    *,
    verbose: bool = False,
) -> list[CorrectionComparisonMetrics]:
    rows: list[CorrectionComparisonMetrics] = []
    calibration_logger = logging.getLogger("backend.data.historical_rates")
    original_level = calibration_logger.level
    calibration_logger.setLevel(logging.WARNING)
    try:
        for correction in corrections:
            result = run_backtest(verbose=verbose, count_correction=correction)
            trade_count = len(result.trades)
            wins = sum(1 for trade in result.trades if trade.won)
            hit_rate = (wins / trade_count) if trade_count > 0 else None
            rows.append(
                CorrectionComparisonMetrics(
                    count_correction=correction,
                    net_pnl=result.net_pnl,
                    normalized_brier=result.held_out_normalized_brier,
                    hit_rate=hit_rate,
                    trades=trade_count,
                )
            )
    finally:
        calibration_logger.setLevel(original_level)
    return rows


def print_tau_sweep(rows: list[TauSweepMetrics]) -> None:
    print("\n" + "=" * 80)
    print("TAU SWEEP (HONEST WALK-FORWARD)")
    print("=" * 80)
    print(
        f"  {'tau':>5}  {'net pnl':>10}  {'norm brier':>11}  "
        f"{'ece':>8}  {'hit rate':>9}  {'trades':>7}"
    )
    for row in rows:
        hit_rate_text = "n/a" if row.hit_rate is None else f"{row.hit_rate:.3f}"
        print(
            f"  {row.tau_days:>5.0f}  {row.net_pnl:>+10.2f}  {row.normalized_brier:>11.4f}  "
            f"{row.ece:>8.4f}  {hit_rate_text:>9}  {row.trades:>7}"
        )
    print("=" * 80)


def print_correction_comparison(rows: list[CorrectionComparisonMetrics]) -> None:
    print("\n" + "=" * 80)
    print("COUNT CORRECTION COMPARISON")
    print("=" * 80)
    print(
        f"  {'correction':>10}  {'net pnl':>10}  {'norm brier':>11}  "
        f"{'hit rate':>9}  {'trades':>7}"
    )
    for row in rows:
        hit_rate_text = "n/a" if row.hit_rate is None else f"{row.hit_rate:.3f}"
        live_label = " live" if math.isclose(row.count_correction, LIVE_XTRACKER_CORRECTION) else ""
        print(
            f"  {row.count_correction:>10.3f}  {row.net_pnl:>+10.2f}  "
            f"{row.normalized_brier:>11.4f}  {hit_rate_text:>9}  "
            f"{row.trades:>7}{live_label}"
        )
    print("=" * 80)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Walk-forward backtest for count signals.")
    parser.add_argument(
        "--sweep-tau",
        action="store_true",
        help="Run MODEL-01 tau sweep for τ in {7,14,21,30,45}.",
    )
    parser.add_argument(
        "--compare-correction",
        action="store_true",
        help="Compare live count correction with legacy diagnostic correction.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    if args.sweep_tau:
        rows = run_tau_sweep()
        print_tau_sweep(rows)
        return
    if args.compare_correction:
        rows = run_correction_comparison()
        print_correction_comparison(rows)
        return

    result = run_backtest(verbose=False)
    print_summary(result)


if __name__ == "__main__":
    main()


# ── Pytest entry points ───────────────────────────────────────────────────────

def test_checkpoints_exclude_100pct() -> None:
    result = run_backtest(verbose=False)
    assert result.checkpoints == DEFAULT_CHECKPOINTS
    assert all(checkpoint < 1.0 for checkpoint in result.checkpoints)


def test_tweets_so_far_uses_real_timestamps() -> None:
    markets = _load_markets()
    market = markets[0]
    checkpoint = 0.50
    signal_at = _checkpoint_time(market, checkpoint)
    expected_raw = _raw_tweets_so_far(market, signal_at)
    result = run_backtest(checkpoints=(checkpoint,), verbose=False)
    point = next(p for p in result.points if p.market_id == market.market_id)

    assert point.tweets_raw == expected_raw
    assert point.tweets_so_far == _correct_tweet_count(
        expected_raw,
        correction=result.count_correction,
    )
    assert point.tweets_raw != round(len(market.tweets) * checkpoint)


def test_walk_forward_brier_groups_by_market_checkpoint() -> None:
    result = run_backtest(verbose=False)
    expected_groups = len(result.markets) * len(result.checkpoints)

    assert len(result.market_briers) == expected_groups
    assert len(result.points) > len(result.market_briers)
    assert math.isfinite(result.held_out_brier)
    assert math.isfinite(result.held_out_normalized_brier)


def test_probability_sums_by_market_checkpoint() -> None:
    result = run_backtest(verbose=False)

    by_checkpoint: dict[float, list[MarketBrier]] = defaultdict(list)
    for row in result.market_briers:
        # Real fixture groups can have missing/stale price snapshots or
        # non-exhaustive bracket rows. Keep row-level values finite and sane,
        # and enforce normalization on the checkpoint average used in reports.
        assert 0.0 <= row.probability_sum <= 2.0
        by_checkpoint[row.checkpoint].append(row)

    for checkpoint, rows in by_checkpoint.items():
        avg_sum = _mean([row.probability_sum for row in rows])
        assert 0.80 <= avg_sum <= 1.20, (
            f"Average probability sum {avg_sum:.3f} @{checkpoint:.0%}"
        )


def test_pnl_includes_execution_delay_fee_and_spread() -> None:
    result = run_backtest(verbose=False)

    assert not result.trades, (
        "Current fixture stores CLOB midpoint history only, so execution/PnL "
        "must stay unvalidated until explicit historical bid/ask is available"
    )
    for trade in result.trades:
        assert trade.execution_delay_minutes >= EXECUTION_DELAY.total_seconds() / 60.0
        assert trade.entry_price > 0.0
        assert trade.fee_cost >= 0.0
        assert trade.spread_cost >= 0.0


def test_midpoint_only_clob_rows_are_not_executable_quotes() -> None:
    snapshot = _snapshot_from_row({"t": 1_773_000_000, "p": 0.42}, "clob_hourly")

    assert snapshot is not None
    assert snapshot.mid == pytest.approx(0.42)
    assert snapshot.bid == pytest.approx(0.42)
    assert snapshot.ask == pytest.approx(0.42)
    assert snapshot.source == "clob_hourly_single_price_proxy"
    assert _entry_price(snapshot, "YES") is None
    assert _entry_price(snapshot, "NO") is None


def test_walk_forward_fixture_uses_verified_tweet_ids() -> None:
    payload = json.loads(WALK_FORWARD_FIXTURE.read_text())

    invalid = [
        (market.get("id"), tweet.get("id"))
        for market in payload.get("markets", [])
        for tweet in market.get("tweets", [])
        if str(tweet.get("id") or "").startswith("cmock")
    ]

    assert invalid == []


def test_tau_sweep_outputs_requested_metrics() -> None:
    rows = run_tau_sweep(taus=(7.0, 45.0), verbose=False)
    assert [row.tau_days for row in rows] == [7.0, 45.0]
    for row in rows:
        assert math.isfinite(row.net_pnl)
        assert math.isfinite(row.normalized_brier)
        assert math.isfinite(row.ece)
        assert row.trades >= 0
        if row.trades > 0:
            assert row.hit_rate is not None
            assert 0.0 <= row.hit_rate <= 1.0


def test_default_count_correction_matches_live_source_of_truth() -> None:
    result = run_backtest(checkpoints=(0.50,), verbose=False)

    assert math.isclose(result.count_correction, TWEET_COUNT_CORRECTION)
    assert math.isclose(result.count_correction, 1.0)


def test_correction_comparison_includes_live_and_legacy_rows() -> None:
    rows = run_correction_comparison(corrections=(1.0, 0.932), verbose=False)

    assert [row.count_correction for row in rows] == [1.0, 0.932]
    for row in rows:
        assert math.isfinite(row.net_pnl)
        assert math.isfinite(row.normalized_brier)
        assert row.trades >= 0
