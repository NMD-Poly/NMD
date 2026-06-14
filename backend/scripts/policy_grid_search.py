"""Out-of-sample validation for count-signal policy gate defaults.

This script is deliberately offline and read-only. It does not update runtime
thresholds. It reuses the walk-forward fixture and math from
``backend.tests.backtest.backtest_count_signals`` to answer one question:

    Do P_FLOOR / DELTA_MAX / MIN_OBSERVED / spread / slippage gates improve
    tradable-subset evidence out of sample after fees, spread, slippage, and
    execution delay?

Selection discipline:
  1. Chronological market split: train / validation / out-of-sample.
  2. Grid is ranked on validation only.
  3. Out-of-sample metrics are reported once for the selected validation config.
  4. PnL confidence intervals bootstrap markets, not bracket rows.
"""

from __future__ import annotations

import argparse
import itertools
import logging
import math
import random
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean
from typing import Callable, Iterable

from backend.engine.ev import compute_ev, kelly_safety_for_horizon
from backend.engine.fees import apply_fees
from backend.engine.gamma_reduction import reduce_size
from backend.engine.kelly import cap_position_size, compute_kelly
from backend.tests.backtest.backtest_count_signals import (
    DEFAULT_CHECKPOINTS,
    INITIAL_BANKROLL,
    LIVE_XTRACKER_CORRECTION,
    BracketFixture,
    MarketFixture,
    PredictionPoint,
    PriceSnapshot,
    Trade,
    _entry_price,
    _price_snapshot,
    _trade_from_point,
    run_backtest,
)

DEFAULT_P_FLOORS: tuple[float, ...] = (0.05, 0.08, 0.10, 0.12, 0.15, 0.20)
DEFAULT_DELTA_MAXES: tuple[float, ...] = (0.08, 0.10, 0.15, 0.20, 0.30)
DEFAULT_MIN_OBSERVED: tuple[float, ...] = (0.00, 0.10, 0.15, 0.25, 0.35)
DEFAULT_MAX_SPREADS: tuple[float, ...] = (0.02, 0.03, 0.05, 0.08, 0.10)
DEFAULT_MAX_SLIPPAGE_EDGE_RATIOS: tuple[float, ...] = (0.25, 0.50, 0.75, 1.00)

DEFAULT_POLICY = None  # populated after PolicyConfig is defined


@dataclass(frozen=True, order=True)
class PolicyConfig:
    p_floor: float
    delta_max: float
    min_observed: float
    max_spread: float
    max_slippage_edge_ratio: float

    def label(self) -> str:
        return (
            f"floor={self.p_floor:.2f}, delta={self.delta_max:.2f}, "
            f"obs={self.min_observed:.2f}, spread={self.max_spread:.2f}, "
            f"slip/edge={self.max_slippage_edge_ratio:.2f}"
        )


DEFAULT_POLICY = PolicyConfig(
    p_floor=0.12,
    delta_max=0.15,
    min_observed=0.15,
    max_spread=0.05,
    max_slippage_edge_ratio=0.50,
)


@dataclass(frozen=True)
class CandidatePoint:
    point: PredictionPoint
    market: MarketFixture
    bracket: BracketFixture
    signal_snapshot: PriceSnapshot
    raw_direction: str
    edge: float
    net_ev_roi: float
    ev_threshold: float
    kelly_fraction: float
    recommended_size: float
    size_final: float
    elapsed_fraction: float
    hours_remaining: float
    spread: float
    slippage: float
    slippage_edge_ratio: float
    executable_trade: Trade | None


@dataclass(frozen=True)
class SplitIds:
    train: frozenset[str]
    validation: frozenset[str]
    oos: frozenset[str]


@dataclass(frozen=True)
class PolicyMetrics:
    config: PolicyConfig
    split: str
    markets: int
    tradable_points: int
    trades: int
    wins: int
    net_pnl: float
    pnl_ci_low: float | None
    pnl_ci_high: float | None
    brier_market: float | None
    brier_final: float | None
    brier_delta: float | None
    hit_rate_points: float | None
    mean_p_market: float | None
    mean_p_final: float | None
    realized_edge_vs_market: float | None

    @property
    def hit_rate_trades(self) -> float | None:
        return self.wins / self.trades if self.trades else None


@dataclass(frozen=True)
class PolicySegmentMetrics:
    segment_type: str
    segment: str
    tradable_points: int
    trades: int
    wins: int
    net_pnl: float
    brier_delta: float | None
    yes_points: int
    no_points: int


@dataclass(frozen=True)
class GridSearchResult:
    splits: SplitIds
    train_metrics: list[PolicyMetrics]
    validation_metrics: list[PolicyMetrics]
    oos_metrics: list[PolicyMetrics]
    train_candidate_configs: frozenset[PolicyConfig]
    selected_validation: PolicyMetrics
    selected_oos: PolicyMetrics
    default_train: PolicyMetrics
    default_validation: PolicyMetrics
    default_oos: PolicyMetrics
    selected_oos_segments: tuple[PolicySegmentMetrics, ...]
    default_oos_segments: tuple[PolicySegmentMetrics, ...]


def _float_grid(raw: str) -> tuple[float, ...]:
    values = tuple(float(part.strip()) for part in raw.split(",") if part.strip())
    if not values:
        raise argparse.ArgumentTypeError("grid cannot be empty")
    return values


def _policy_grid(
    *,
    p_floors: Iterable[float],
    delta_maxes: Iterable[float],
    min_observed_values: Iterable[float],
    max_spreads: Iterable[float],
    max_slippage_edge_ratios: Iterable[float],
) -> list[PolicyConfig]:
    configs = [
        PolicyConfig(
            p_floor=p_floor,
            delta_max=delta_max,
            min_observed=min_observed,
            max_spread=max_spread,
            max_slippage_edge_ratio=max_slippage_edge_ratio,
        )
        for (
            p_floor,
            delta_max,
            min_observed,
            max_spread,
            max_slippage_edge_ratio,
        ) in itertools.product(
            p_floors,
            delta_maxes,
            min_observed_values,
            max_spreads,
            max_slippage_edge_ratios,
        )
    ]
    return sorted(set(configs))


def _chronological_splits(markets: list[MarketFixture]) -> SplitIds:
    ordered = sorted(markets, key=lambda market: (market.period_start, market.market_id))
    total = len(ordered)
    if total < 10:
        raise ValueError(f"Need at least 10 markets for train/validation/OOS split, got {total}")

    train_end = max(1, int(total * 0.60))
    validation_end = max(train_end + 1, int(total * 0.80))
    validation_end = min(validation_end, total - 1)

    return SplitIds(
        train=frozenset(market.market_id for market in ordered[:train_end]),
        validation=frozenset(market.market_id for market in ordered[train_end:validation_end]),
        oos=frozenset(market.market_id for market in ordered[validation_end:]),
    )


def _slippage_for_signal(snapshot: PriceSnapshot, direction: str) -> float:
    entry_price = _entry_price(snapshot, direction)  # type: ignore[arg-type]
    if entry_price is None:
        return math.inf
    side_mid = snapshot.mid if direction == "YES" else 1.0 - snapshot.mid
    return max(0.0, entry_price - side_mid)


def _with_candidate_decision(
    point: PredictionPoint,
    *,
    direction: str,
    edge: float,
    net_ev_roi: float,
    ev_threshold: float,
    kelly_fraction: float,
    recommended_size: float,
    size_final: float,
) -> PredictionPoint:
    return PredictionPoint(
        market_id=point.market_id,
        checkpoint=point.checkpoint,
        signal_at=point.signal_at,
        tweets_raw=point.tweets_raw,
        tweets_so_far=point.tweets_so_far,
        effective_elapsed=point.effective_elapsed,
        effective_remaining=point.effective_remaining,
        bracket_label=point.bracket_label,
        p_model=point.p_model,
        p_final=point.p_final,
        p_market=point.p_market,
        outcome=point.outcome,
        brier=point.brier,
        edge=round(edge, 6),
        direction=direction,  # type: ignore[arg-type]
        net_ev_roi=round(net_ev_roi, 6),
        ev_threshold=ev_threshold,
        kelly_fraction=kelly_fraction,
        recommended_size=recommended_size,
        size_final=size_final,
        price_source=point.price_source,
    )


def _candidate_from_point(
    point: PredictionPoint,
    market: MarketFixture,
    bracket: BracketFixture,
) -> CandidatePoint | None:
    if point.p_market is None or not 0.0 < point.p_market < 1.0:
        return None
    edge = point.p_final - point.p_market
    raw_direction = "YES" if edge > 0 else ("NO" if edge < 0 else "NONE")
    if raw_direction == "NONE":
        return None

    signal_snapshot = _price_snapshot(bracket, point.signal_at, after=False)
    if signal_snapshot is None:
        return None

    hours_remaining = (market.period_end - point.signal_at).total_seconds() / 3600.0
    if hours_remaining <= 0.0:
        return None

    fee_block = apply_fees(point.p_final, point.p_market)
    ev = compute_ev(point.p_final, point.p_market, hours_remaining)
    safety = kelly_safety_for_horizon(hours_remaining)
    kelly = compute_kelly(
        point.p_final,
        point.p_market,
        INITIAL_BANKROLL,
        safety,
        side=raw_direction,
        net_edge=fee_block.net_edge,
    )
    size_final = reduce_size(kelly.recommended_size, hours_remaining, market.total_hours)
    size_final = cap_position_size(size_final, INITIAL_BANKROLL)

    decision_point = _with_candidate_decision(
        point,
        direction=raw_direction,
        edge=edge,
        net_ev_roi=fee_block.net_ev_roi,
        ev_threshold=ev.ev_threshold,
        kelly_fraction=kelly.kelly_fraction,
        recommended_size=kelly.recommended_size,
        size_final=size_final,
    )
    executable_trade = _trade_from_point(decision_point, market, bracket)
    elapsed_total = point.effective_elapsed + point.effective_remaining
    elapsed_fraction = point.effective_elapsed / elapsed_total if elapsed_total > 0 else 1.0
    slippage = _slippage_for_signal(signal_snapshot, raw_direction)
    slippage_edge_ratio = math.inf if abs(edge) <= 0 else slippage / abs(edge)

    return CandidatePoint(
        point=point,
        market=market,
        bracket=bracket,
        signal_snapshot=signal_snapshot,
        raw_direction=raw_direction,
        edge=edge,
        net_ev_roi=fee_block.net_ev_roi,
        ev_threshold=ev.ev_threshold,
        kelly_fraction=kelly.kelly_fraction,
        recommended_size=kelly.recommended_size,
        size_final=size_final,
        elapsed_fraction=elapsed_fraction,
        hours_remaining=hours_remaining,
        spread=signal_snapshot.spread,
        slippage=slippage,
        slippage_edge_ratio=slippage_edge_ratio,
        executable_trade=executable_trade,
    )


def _build_candidates(result_points: list[PredictionPoint], markets: list[MarketFixture]) -> list[CandidatePoint]:
    market_by_id = {market.market_id: market for market in markets}
    bracket_by_key: dict[tuple[str, str], BracketFixture] = {}
    for market in markets:
        for bracket in market.brackets:
            bracket_by_key[(market.market_id, bracket.label)] = bracket

    candidates: list[CandidatePoint] = []
    for point in result_points:
        market = market_by_id[point.market_id]
        bracket = bracket_by_key[(point.market_id, point.bracket_label)]
        candidate = _candidate_from_point(point, market, bracket)
        if candidate is not None:
            candidates.append(candidate)
    return candidates


def _passes_policy(candidate: CandidatePoint, config: PolicyConfig) -> bool:
    p_market = candidate.point.p_market
    if p_market is None:
        return False
    has_observed_data = (
        candidate.elapsed_fraction >= config.min_observed
        or candidate.point.tweets_so_far >= 1
    )
    return (
        candidate.raw_direction in ("YES", "NO")
        and candidate.executable_trade is not None
        and candidate.size_final > 0.0
        and candidate.net_ev_roi >= candidate.ev_threshold
        and config.p_floor <= p_market <= (1.0 - config.p_floor)
        and abs(candidate.edge) <= config.delta_max
        and candidate.hours_remaining >= 6.0
        and has_observed_data
        and candidate.spread <= config.max_spread
        and candidate.slippage_edge_ratio <= config.max_slippage_edge_ratio
    )


def _selected_trades(candidates: list[CandidatePoint]) -> list[Trade]:
    by_market_checkpoint: dict[tuple[str, float], list[CandidatePoint]] = defaultdict(list)
    for candidate in candidates:
        by_market_checkpoint[(candidate.market.market_id, candidate.point.checkpoint)].append(candidate)

    selected: list[Trade] = []
    traded_markets: set[str] = set()
    for market_id, checkpoint in sorted(by_market_checkpoint, key=lambda key: (key[0], key[1])):
        if market_id in traded_markets:
            continue
        rows = by_market_checkpoint[(market_id, checkpoint)]
        rows.sort(key=lambda row: row.net_ev_roi, reverse=True)
        trade = rows[0].executable_trade
        if trade is not None:
            selected.append(trade)
            traded_markets.add(market_id)
    return selected


def _bootstrap_pnl_ci(
    market_ids: frozenset[str],
    trades: list[Trade],
    *,
    samples: int,
    seed: int,
) -> tuple[float, float] | tuple[None, None]:
    if samples <= 0 or not market_ids:
        return None, None

    trade_pnl_by_market = {trade.market_id: trade.net_pnl for trade in trades}
    ordered_markets = sorted(market_ids)
    rng = random.Random(seed)
    totals: list[float] = []
    for _ in range(samples):
        total = 0.0
        for _ in ordered_markets:
            market_id = rng.choice(ordered_markets)
            total += trade_pnl_by_market.get(market_id, 0.0)
        totals.append(total)

    totals.sort()
    low_index = int(0.025 * (samples - 1))
    high_index = int(0.975 * (samples - 1))
    return round(totals[low_index], 2), round(totals[high_index], 2)


def _metrics_for_config(
    config: PolicyConfig,
    split_name: str,
    market_ids: frozenset[str],
    candidates: list[CandidatePoint],
    *,
    bootstrap_samples: int = 0,
    bootstrap_seed: int = 12345,
) -> PolicyMetrics:
    split_candidates = [
        candidate
        for candidate in candidates
        if candidate.market.market_id in market_ids and _passes_policy(candidate, config)
    ]
    trades = _selected_trades(split_candidates)
    wins = sum(1 for trade in trades if trade.won)
    net_pnl = round(sum(trade.net_pnl for trade in trades), 2)

    if split_candidates:
        brier_market = mean(
            (candidate.point.p_market - candidate.point.outcome) ** 2  # type: ignore[operator]
            for candidate in split_candidates
        )
        brier_final = mean(
            (candidate.point.p_final - candidate.point.outcome) ** 2
            for candidate in split_candidates
        )
        hit_rate_points = mean(float(candidate.point.outcome) for candidate in split_candidates)
        mean_p_market = mean(candidate.point.p_market for candidate in split_candidates if candidate.point.p_market is not None)
        mean_p_final = mean(candidate.point.p_final for candidate in split_candidates)
    else:
        brier_market = None
        brier_final = None
        hit_rate_points = None
        mean_p_market = None
        mean_p_final = None

    pnl_ci_low, pnl_ci_high = _bootstrap_pnl_ci(
        market_ids,
        trades,
        samples=bootstrap_samples,
        seed=bootstrap_seed,
    )

    return PolicyMetrics(
        config=config,
        split=split_name,
        markets=len(market_ids),
        tradable_points=len(split_candidates),
        trades=len(trades),
        wins=wins,
        net_pnl=net_pnl,
        pnl_ci_low=pnl_ci_low,
        pnl_ci_high=pnl_ci_high,
        brier_market=round(brier_market, 6) if brier_market is not None else None,
        brier_final=round(brier_final, 6) if brier_final is not None else None,
        brier_delta=round(brier_final - brier_market, 6)
        if brier_market is not None and brier_final is not None
        else None,
        hit_rate_points=round(hit_rate_points, 6) if hit_rate_points is not None else None,
        mean_p_market=round(mean_p_market, 6) if mean_p_market is not None else None,
        mean_p_final=round(mean_p_final, 6) if mean_p_final is not None else None,
        realized_edge_vs_market=round(hit_rate_points - mean_p_market, 6)
        if hit_rate_points is not None and mean_p_market is not None
        else None,
    )


def _phase_bucket(candidate: CandidatePoint) -> str:
    checkpoint = candidate.point.checkpoint
    if checkpoint < 0.34:
        return "early"
    if checkpoint < 0.67:
        return "mid"
    return "late"


def _price_bucket(candidate: CandidatePoint) -> str:
    p_market = candidate.point.p_market
    if p_market is None:
        return "missing"
    if p_market < 0.12:
        return "<12c"
    if p_market < 0.25:
        return "12-25c"
    if p_market < 0.50:
        return "25-50c"
    if p_market < 0.75:
        return "50-75c"
    if p_market < 0.88:
        return "75-88c"
    return ">88c"


def _spread_bucket(candidate: CandidatePoint) -> str:
    if candidate.spread <= 0.02:
        return "<=2c"
    if candidate.spread <= 0.05:
        return "2-5c"
    if candidate.spread <= 0.10:
        return "5-10c"
    return ">10c"


def _segment_metrics_for_config(
    config: PolicyConfig,
    split_name: str,
    market_ids: frozenset[str],
    candidates: list[CandidatePoint],
) -> tuple[PolicySegmentMetrics, ...]:
    del split_name
    segmenters: tuple[tuple[str, Callable[[CandidatePoint], str]], ...] = (
        ("price", _price_bucket),
        ("direction", lambda candidate: candidate.raw_direction),
        ("phase", _phase_bucket),
        ("spread", _spread_bucket),
    )
    rows: list[PolicySegmentMetrics] = []
    for segment_type, segmenter in segmenters:
        grouped: dict[str, list[CandidatePoint]] = defaultdict(list)
        for candidate in candidates:
            if candidate.market.market_id not in market_ids:
                continue
            if not _passes_policy(candidate, config):
                continue
            grouped[str(segmenter(candidate))].append(candidate)

        for segment, segment_candidates in sorted(grouped.items()):
            trades = _selected_trades(segment_candidates)
            wins = sum(1 for trade in trades if trade.won)
            if segment_candidates:
                brier_market = mean(
                    (candidate.point.p_market - candidate.point.outcome) ** 2  # type: ignore[operator]
                    for candidate in segment_candidates
                )
                brier_final = mean(
                    (candidate.point.p_final - candidate.point.outcome) ** 2
                    for candidate in segment_candidates
                )
                brier_delta = round(brier_final - brier_market, 6)
            else:
                brier_delta = None
            rows.append(
                PolicySegmentMetrics(
                    segment_type=segment_type,
                    segment=segment,
                    tradable_points=len(segment_candidates),
                    trades=len(trades),
                    wins=wins,
                    net_pnl=round(sum(trade.net_pnl for trade in trades), 2),
                    brier_delta=brier_delta,
                    yes_points=sum(1 for candidate in segment_candidates if candidate.raw_direction == "YES"),
                    no_points=sum(1 for candidate in segment_candidates if candidate.raw_direction == "NO"),
                )
            )
    return tuple(rows)


def _rank_key(row: PolicyMetrics) -> tuple[float, float, int]:
    brier_bonus = 0.0
    if row.brier_delta is not None:
        brier_bonus = -row.brier_delta
    return (row.net_pnl, brier_bonus, row.trades)


def run_policy_grid_search(
    *,
    p_floors: tuple[float, ...] = DEFAULT_P_FLOORS,
    delta_maxes: tuple[float, ...] = DEFAULT_DELTA_MAXES,
    min_observed_values: tuple[float, ...] = DEFAULT_MIN_OBSERVED,
    max_spreads: tuple[float, ...] = DEFAULT_MAX_SPREADS,
    max_slippage_edge_ratios: tuple[float, ...] = DEFAULT_MAX_SLIPPAGE_EDGE_RATIOS,
    min_train_trades: int = 10,
    min_validation_trades: int = 5,
    train_candidate_count: int = 100,
    bootstrap_samples: int = 2000,
    bootstrap_seed: int = 12345,
) -> GridSearchResult:
    calibration_logger = logging.getLogger("backend.data.historical_rates")
    original_level = calibration_logger.level
    calibration_logger.setLevel(logging.WARNING)
    try:
        backtest = run_backtest(
            checkpoints=DEFAULT_CHECKPOINTS,
            verbose=False,
            tau_days=45.0,
            count_correction=LIVE_XTRACKER_CORRECTION,
        )
    finally:
        calibration_logger.setLevel(original_level)

    candidates = _build_candidates(backtest.points, backtest.markets)
    splits = _chronological_splits(backtest.markets)
    configs = _policy_grid(
        p_floors=p_floors,
        delta_maxes=delta_maxes,
        min_observed_values=min_observed_values,
        max_spreads=max_spreads,
        max_slippage_edge_ratios=max_slippage_edge_ratios,
    )

    train_metrics: list[PolicyMetrics] = []
    validation_metrics: list[PolicyMetrics] = []
    oos_metrics: list[PolicyMetrics] = []
    for config in configs:
        train_metrics.append(
            _metrics_for_config(
                config,
                "train",
                splits.train,
                candidates,
                bootstrap_samples=0,
                bootstrap_seed=bootstrap_seed,
            )
        )
        validation_metrics.append(
            _metrics_for_config(
                config,
                "validation",
                splits.validation,
                candidates,
                bootstrap_samples=0,
                bootstrap_seed=bootstrap_seed,
            )
        )
        oos_metrics.append(
            _metrics_for_config(
                config,
                "oos",
                splits.oos,
                candidates,
                bootstrap_samples=bootstrap_samples,
                bootstrap_seed=bootstrap_seed,
            )
        )

    train_eligible = [row for row in train_metrics if row.trades >= min_train_trades]
    if not train_eligible:
        train_eligible = train_metrics
    train_candidates = sorted(train_eligible, key=_rank_key, reverse=True)[:train_candidate_count]
    train_candidate_configs = frozenset(row.config for row in train_candidates)

    eligible = [
        row
        for row in validation_metrics
        if row.config in train_candidate_configs and row.trades >= min_validation_trades
    ]
    if not eligible:
        eligible = [row for row in validation_metrics if row.config in train_candidate_configs]
    if not eligible:
        eligible = validation_metrics
    selected_validation = max(eligible, key=_rank_key)
    selected_oos = next(row for row in oos_metrics if row.config == selected_validation.config)
    default_train = next(row for row in train_metrics if row.config == DEFAULT_POLICY)
    default_validation = next(row for row in validation_metrics if row.config == DEFAULT_POLICY)
    default_oos = next(row for row in oos_metrics if row.config == DEFAULT_POLICY)
    selected_oos_segments = _segment_metrics_for_config(
        selected_validation.config,
        "oos",
        splits.oos,
        candidates,
    )
    default_oos_segments = _segment_metrics_for_config(
        DEFAULT_POLICY,
        "oos",
        splits.oos,
        candidates,
    )

    return GridSearchResult(
        splits=splits,
        train_metrics=train_metrics,
        validation_metrics=validation_metrics,
        oos_metrics=oos_metrics,
        train_candidate_configs=train_candidate_configs,
        selected_validation=selected_validation,
        selected_oos=selected_oos,
        default_train=default_train,
        default_validation=default_validation,
        default_oos=default_oos,
        selected_oos_segments=selected_oos_segments,
        default_oos_segments=default_oos_segments,
    )


def _fmt(value: float | None, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def _fmt_ci(row: PolicyMetrics) -> str:
    if row.pnl_ci_low is None or row.pnl_ci_high is None:
        return "n/a"
    return f"[{row.pnl_ci_low:+.2f}, {row.pnl_ci_high:+.2f}]"


def _print_metrics(row: PolicyMetrics) -> None:
    hit_rate = "n/a" if row.hit_rate_trades is None else f"{row.hit_rate_trades:.3f}"
    print(
        f"{row.split:<10} markets={row.markets:>2} points={row.tradable_points:>4} "
        f"trades={row.trades:>3} wins={row.wins:>3} hit={hit_rate:>5} "
        f"pnl={row.net_pnl:+8.2f} ci={_fmt_ci(row):>18} "
        f"brier_m={_fmt(row.brier_market)} brier_f={_fmt(row.brier_final)} "
        f"delta={_fmt(row.brier_delta)} edge_vs_mkt={_fmt(row.realized_edge_vs_market)}"
    )


def _print_segment_metrics(title: str, rows: tuple[PolicySegmentMetrics, ...]) -> None:
    print(title)
    if not rows:
        print("  no OOS segment trades")
        return
    print("  type      segment   points trades wins  pnl      brier_delta yes no")
    for row in rows:
        print(
            f"  {row.segment_type:<9} {row.segment:<8} {row.tradable_points:>6} "
            f"{row.trades:>6} {row.wins:>4} {row.net_pnl:+8.2f} "
            f"{_fmt(row.brier_delta, 6):>11} {row.yes_points:>3} {row.no_points:>3}"
        )


def print_report(result: GridSearchResult, *, top_n: int = 10) -> None:
    print("\n" + "=" * 96)
    print("POLICY GRID SEARCH - WALK-FORWARD VALIDATION")
    print("=" * 96)
    print(
        f"Split markets: train={len(result.splits.train)}, "
        f"validation={len(result.splits.validation)}, oos={len(result.splits.oos)}"
    )
    print(f"Grid configs: {len(result.validation_metrics)}")
    print(
        "Selection objective: screen on train, maximize validation net PnL among "
        "train-screened configs; OOS is untouched until final report."
    )
    print("Bootstrap CI: market-level resampling of selected OOS split.")

    print("\nCurrent default policy:")
    print(f"  {DEFAULT_POLICY.label()}")
    _print_metrics(result.default_train)
    _print_metrics(result.default_validation)
    _print_metrics(result.default_oos)

    ranked_validation = sorted(result.validation_metrics, key=_rank_key, reverse=True)
    print(
        f"\nTop {top_n} validation configs among {len(result.train_candidate_configs)} "
        "train-screened candidates:"
    )
    ranked_validation = [
        row for row in ranked_validation if row.config in result.train_candidate_configs
    ]
    for index, row in enumerate(ranked_validation[:top_n], start=1):
        print(f"{index:>2}. {row.config.label()}")
        _print_metrics(row)

    selected_train = next(
        row for row in result.train_metrics if row.config == result.selected_validation.config
    )
    print("\nSelected on validation:")
    print(f"  {result.selected_validation.config.label()}")
    _print_metrics(selected_train)
    _print_metrics(result.selected_validation)
    _print_metrics(result.selected_oos)
    print("")
    _print_segment_metrics("Selected OOS segment diagnostics:", result.selected_oos_segments)
    print("")
    _print_segment_metrics("Default OOS segment diagnostics:", result.default_oos_segments)

    oos = result.selected_oos
    default_oos = result.default_oos
    selected_passes_profit = (
        oos.pnl_ci_low is not None
        and oos.pnl_ci_low > 0.0
        and oos.brier_delta is not None
        and oos.brier_delta < 0.0
    )
    default_passes_profit = (
        default_oos.pnl_ci_low is not None
        and default_oos.pnl_ci_low > 0.0
        and default_oos.brier_delta is not None
        and default_oos.brier_delta < 0.0
    )
    print("\nVerdict:")
    if oos.trades == 0 and default_oos.trades == 0:
        print(
            "  INSUFFICIENT_EXECUTION_DATA: no historical trades have explicit "
            "bid/ask-backed execution quotes."
        )
        print("  POLICY_PNL_UNVALIDATED: collect bid/ask snapshots or live-paper fills.")
        print("=" * 96)
        return
    if selected_passes_profit:
        print("  SELECTED_POLICY_VALIDATED: OOS PnL CI lower bound > 0 and p_final beats p_market.")
    else:
        print("  NO_VALIDATED_POLICY: selected validation config does not clear OOS profit/calibration proof.")
    if default_passes_profit:
        print("  DEFAULT_POLICY_VALIDATED: current defaults clear OOS proof.")
    else:
        print("  DEFAULT_POLICY_UNVALIDATED: current defaults do not clear OOS proof.")
    print("=" * 96)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Grid-search policy gates with train/validation/OOS and bootstrap PnL CI."
    )
    parser.add_argument("--p-floors", type=_float_grid, default=DEFAULT_P_FLOORS)
    parser.add_argument("--delta-maxes", type=_float_grid, default=DEFAULT_DELTA_MAXES)
    parser.add_argument("--min-observed", type=_float_grid, default=DEFAULT_MIN_OBSERVED)
    parser.add_argument("--max-spreads", type=_float_grid, default=DEFAULT_MAX_SPREADS)
    parser.add_argument(
        "--max-slippage-edge-ratios",
        type=_float_grid,
        default=DEFAULT_MAX_SLIPPAGE_EDGE_RATIOS,
    )
    parser.add_argument("--min-validation-trades", type=int, default=5)
    parser.add_argument("--min-train-trades", type=int, default=10)
    parser.add_argument("--train-candidates", type=int, default=100)
    parser.add_argument("--bootstrap-samples", type=int, default=2000)
    parser.add_argument("--bootstrap-seed", type=int, default=12345)
    parser.add_argument("--top", type=int, default=10)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = run_policy_grid_search(
        p_floors=args.p_floors,
        delta_maxes=args.delta_maxes,
        min_observed_values=args.min_observed,
        max_spreads=args.max_spreads,
        max_slippage_edge_ratios=args.max_slippage_edge_ratios,
        min_train_trades=args.min_train_trades,
        min_validation_trades=args.min_validation_trades,
        train_candidate_count=args.train_candidates,
        bootstrap_samples=args.bootstrap_samples,
        bootstrap_seed=args.bootstrap_seed,
    )
    print_report(result, top_n=args.top)


if __name__ == "__main__":
    main()
