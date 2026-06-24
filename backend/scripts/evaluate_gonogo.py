"""Go/No-Go evaluator for paper-only tweet-count strategy evidence.

Read-only report. It never mutates DuckDB or changes execution mode.

Usage:
    PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py
"""
from __future__ import annotations

import argparse
import math
import os
import random
from dataclasses import dataclass
from pathlib import Path

import duckdb

from backend.engine.fees import taker_fee
from backend.scripts.readonly_db_source import ReadOnlyDBSource, resolve_readonly_db_source

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "polymarket.duckdb"
MIN_RESOLVED_TRADES = 50
MAX_NORMALIZED_BRIER = 0.20
MIN_HIT_RATE = 0.55
MIN_EXECUTION_COMPLETENESS = 0.95
SLIPPAGE_PENALTY_RATE = 0.02


@dataclass(frozen=True)
class GoNoGoSample:
    market_id: str
    direction: str
    entry_price: float
    size: float
    p_final: float
    p_market: float
    resolved_yes: bool
    raw_pnl: float
    actual_fill_price: float | None = None
    filled_size: float | None = None
    fill_status: str | None = None
    fill_failure_reason: str | None = None
    manual_submitted_at: object | None = None
    manual_filled_at: object | None = None
    signal_recorded_at: object | None = None
    quote_snapshot_id: str | None = None
    source_linked: bool = False
    quote_best_bid: float | None = None
    quote_best_ask: float | None = None

    @property
    def outcome(self) -> int:
        return 1 if self.resolved_yes else 0

    @property
    def won(self) -> bool:
        return (self.direction == "YES" and self.resolved_yes) or (
            self.direction == "NO" and not self.resolved_yes
        )

    @property
    def simulated_net_pnl(self) -> float:
        fee_cost = self.size * taker_fee(self.entry_price)
        slippage_cost = self.size * SLIPPAGE_PENALTY_RATE
        return self.raw_pnl - fee_cost - slippage_cost

    @property
    def has_source_link(self) -> bool:
        return self.source_linked

    @property
    def has_bid_ask_quote(self) -> bool:
        return (
            bool(self.quote_snapshot_id)
            and self.quote_best_bid is not None
            and self.quote_best_ask is not None
        )

    @property
    def has_actual_fill_metadata(self) -> bool:
        return (
            self.fill_status == "filled"
            and self.actual_fill_price is not None
            and self.filled_size is not None
            and self.filled_size > 0.0
        )

    @property
    def has_explicit_no_fill_reason(self) -> bool:
        return self.fill_status == "no_fill" and bool(
            str(self.fill_failure_reason or "").strip()
        )

    @property
    def has_fill_metadata(self) -> bool:
        return self.has_actual_fill_metadata or self.has_explicit_no_fill_reason

    @property
    def has_latency_metadata(self) -> bool:
        if self.has_explicit_no_fill_reason:
            return True
        return self.manual_submitted_at is not None and self.manual_filled_at is not None

    @property
    def execution_complete(self) -> bool:
        return (
            self.has_source_link
            and self.has_bid_ask_quote
            and self.has_actual_fill_metadata
            and self.has_latency_metadata
        )

    @property
    def execution_net_pnl(self) -> float | None:
        if not self.execution_complete:
            return None
        assert self.actual_fill_price is not None
        assert self.filled_size is not None
        gross_pnl = (
            self.filled_size * (1.0 / self.actual_fill_price - 1.0)
            if self.won
            else -self.filled_size
        )
        fee_cost = self.filled_size * taker_fee(self.actual_fill_price)
        slippage_cost = self.filled_size * SLIPPAGE_PENALTY_RATE
        return gross_pnl - fee_cost - slippage_cost


@dataclass(frozen=True)
class GoNoGoResult:
    status: str
    sample_size: int
    brier_market: float | None
    brier_final: float | None
    brier_delta: float | None
    net_simulated_pnl: float | None
    pnl_ci_low: float | None
    pnl_ci_high: float | None
    hit_rate: float | None
    ece: float | None
    execution_complete_count: int
    execution_completeness: float
    missing_execution_evidence: dict[str, int]
    net_execution_pnl: float | None
    execution_pnl_without_best_market: float | None
    reason: str

    @property
    def is_go(self) -> bool:
        return self.status == "GO"


def _table_columns(conn: duckdb.DuckDBPyConnection, table: str) -> set[str]:
    try:
        rows = conn.execute(f"PRAGMA table_info('{table}')").fetchall()
    except duckdb.Error:
        return set()
    return {str(row[1]) for row in rows}


def load_samples(db_path: str | os.PathLike[str]) -> list[GoNoGoSample]:
    if not Path(db_path).exists():
        return []
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return load_samples_from_connection(conn)
    finally:
        conn.close()


def load_samples_from_connection(conn: duckdb.DuckDBPyConnection) -> list[GoNoGoSample]:
    columns = _table_columns(conn, "paper_trades")
    required = {
        "market_id",
        "direction",
        "entry_price",
        "size",
        "p_model",
        "p_market",
        "status",
        "resolved_yes",
        "pnl",
    }
    if not required.issubset(columns):
        return []
    p_final_expr = "COALESCE(p.p_final, p.p_model)" if "p_final" in columns else "p.p_model"
    optional_columns = [
        "actual_fill_price",
        "filled_size",
        "fill_status",
        "fill_failure_reason",
        "manual_submitted_at",
        "manual_filled_at",
        "signal_recorded_at",
        "quote_snapshot_id",
    ]
    optional_selects = [
        f"p.{column}" if column in columns else f"NULL AS {column}"
        for column in optional_columns
    ]
    quote_columns = _table_columns(conn, "signal_quote_snapshots")
    signal_columns = _table_columns(conn, "signal_history")
    can_join_signal = (
        {"market_id", "bracket", "signal_recorded_at"}.issubset(columns)
        and {"market_id", "bracket", "recorded_at"}.issubset(signal_columns)
    )
    can_join_quotes = (
        "quote_snapshot_id" in columns
        and {"id", "best_bid", "best_ask"}.issubset(quote_columns)
    )
    source_select = (
        "s.recorded_at IS NOT NULL AS source_linked"
        if can_join_signal
        else "FALSE AS source_linked"
    )
    quote_selects = (
        ["q.best_bid AS quote_best_bid", "q.best_ask AS quote_best_ask"]
        if can_join_quotes
        else ["NULL AS quote_best_bid", "NULL AS quote_best_ask"]
    )
    join_clauses = []
    if can_join_signal:
        join_clauses.append(
            """
            LEFT JOIN signal_history s
              ON p.market_id = s.market_id
             AND p.bracket = s.bracket
             AND p.signal_recorded_at = s.recorded_at
            """
        )
    if can_join_quotes:
        join_clauses.append(
            "LEFT JOIN signal_quote_snapshots q ON p.quote_snapshot_id = q.id"
        )
    join_clause = "\n".join(join_clauses)
    rows = conn.execute(
        f"""
        SELECT p.market_id, p.direction, p.entry_price, p.size, {p_final_expr} AS p_final,
               p.p_market, p.resolved_yes, p.pnl,
               {", ".join(optional_selects + [source_select] + quote_selects)}
        FROM paper_trades p
        {join_clause}
        WHERE p.status = 'resolved'
          AND p.resolved_yes IS NOT NULL
          AND p.pnl IS NOT NULL
        """
    ).fetchall()

    samples: list[GoNoGoSample] = []
    for row in rows:
        p_final = float(row[4])
        p_market = float(row[5])
        entry_price = float(row[2])
        size = float(row[3])
        if not (0.0 <= p_final <= 1.0 and 0.0 <= p_market <= 1.0):
            continue
        if not (0.0 < entry_price < 1.0 and size > 0.0):
            continue
        samples.append(
            GoNoGoSample(
                market_id=str(row[0]),
                direction=str(row[1]),
                entry_price=entry_price,
                size=size,
                p_final=p_final,
                p_market=p_market,
                resolved_yes=bool(row[6]),
                raw_pnl=float(row[7]),
                actual_fill_price=float(row[8]) if row[8] is not None else None,
                filled_size=float(row[9]) if row[9] is not None else None,
                fill_status=str(row[10]) if row[10] is not None else None,
                fill_failure_reason=str(row[11]) if row[11] is not None else None,
                manual_submitted_at=row[12],
                manual_filled_at=row[13],
                signal_recorded_at=row[14],
                quote_snapshot_id=str(row[15]) if row[15] is not None else None,
                source_linked=bool(row[16]),
                quote_best_bid=float(row[17]) if row[17] is not None else None,
                quote_best_ask=float(row[18]) if row[18] is not None else None,
            )
        )
    return samples


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def _ece(samples: list[GoNoGoSample], bins: int = 10) -> float:
    counts = [0] * bins
    pred_sum = [0.0] * bins
    outcome_sum = [0.0] * bins
    for sample in samples:
        p = min(0.999, max(0.0, sample.p_final))
        index = min(bins - 1, int(p * bins))
        counts[index] += 1
        pred_sum[index] += p
        outcome_sum[index] += sample.outcome
    total = len(samples)
    if total == 0:
        return float("nan")
    score = 0.0
    for index, count in enumerate(counts):
        if count == 0:
            continue
        score += abs(pred_sum[index] / count - outcome_sum[index] / count) * (count / total)
    return score


def _bootstrap_market_pnl_ci(
    samples: list[GoNoGoSample],
    *,
    iterations: int,
    seed: int,
    use_execution_pnl: bool = False,
) -> tuple[float | None, float | None]:
    if iterations <= 0 or not samples:
        return None, None
    pnl_by_market: dict[str, float] = {}
    for sample in samples:
        pnl = sample.execution_net_pnl if use_execution_pnl else sample.simulated_net_pnl
        if pnl is None:
            continue
        pnl_by_market[sample.market_id] = pnl_by_market.get(sample.market_id, 0.0) + pnl
    if not pnl_by_market:
        return None, None
    markets = sorted(pnl_by_market)
    rng = random.Random(seed)
    totals: list[float] = []
    for _ in range(iterations):
        total = 0.0
        for _ in markets:
            total += pnl_by_market[rng.choice(markets)]
        totals.append(total)
    totals.sort()
    low = int(0.025 * (iterations - 1))
    high = int(0.975 * (iterations - 1))
    return round(totals[low], 2), round(totals[high], 2)


def _missing_execution_evidence(samples: list[GoNoGoSample]) -> dict[str, int]:
    missing = {
        "source_link": 0,
        "bid_ask_quote": 0,
        "fill_metadata": 0,
        "latency": 0,
    }
    for sample in samples:
        if not sample.has_source_link:
            missing["source_link"] += 1
        if not sample.has_bid_ask_quote:
            missing["bid_ask_quote"] += 1
        if not sample.has_fill_metadata:
            missing["fill_metadata"] += 1
        if not sample.has_latency_metadata:
            missing["latency"] += 1
    return missing


def _pnl_without_best_market(
    samples: list[GoNoGoSample],
    *,
    use_execution_pnl: bool,
) -> float | None:
    pnl_by_market: dict[str, float] = {}
    for sample in samples:
        pnl = sample.execution_net_pnl if use_execution_pnl else sample.simulated_net_pnl
        if pnl is None:
            continue
        pnl_by_market[sample.market_id] = pnl_by_market.get(sample.market_id, 0.0) + pnl
    if not pnl_by_market:
        return None
    total = sum(pnl_by_market.values())
    return round(total - max(pnl_by_market.values()), 2)


def evaluate_samples(
    samples: list[GoNoGoSample],
    *,
    min_samples: int = MIN_RESOLVED_TRADES,
    bootstrap_iterations: int = 2000,
    bootstrap_seed: int = 12345,
) -> GoNoGoResult:
    execution_complete_count = sum(1 for sample in samples if sample.execution_complete)
    execution_completeness = execution_complete_count / len(samples) if samples else 0.0
    missing_execution = _missing_execution_evidence(samples)

    if len(samples) < min_samples:
        return GoNoGoResult(
            status="INSUFFICIENT_DATA",
            sample_size=len(samples),
            brier_market=None,
            brier_final=None,
            brier_delta=None,
            net_simulated_pnl=None,
            pnl_ci_low=None,
            pnl_ci_high=None,
            hit_rate=None,
            ece=None,
            execution_complete_count=execution_complete_count,
            execution_completeness=round(execution_completeness, 6),
            missing_execution_evidence=missing_execution,
            net_execution_pnl=None,
            execution_pnl_without_best_market=None,
            reason=f"Need at least {min_samples} resolved paper trades.",
        )

    brier_market = _mean([(sample.p_market - sample.outcome) ** 2 for sample in samples])
    brier_final = _mean([(sample.p_final - sample.outcome) ** 2 for sample in samples])
    net_pnl = sum(sample.simulated_net_pnl for sample in samples)
    execution_samples = [sample for sample in samples if sample.execution_complete]
    execution_net_pnl = sum(
        sample.execution_net_pnl for sample in execution_samples if sample.execution_net_pnl is not None
    )
    ci_low, ci_high = _bootstrap_market_pnl_ci(
        execution_samples,
        iterations=bootstrap_iterations,
        seed=bootstrap_seed,
        use_execution_pnl=True,
    )
    hit_rate = _mean([1.0 if sample.won else 0.0 for sample in samples])
    ece = _ece(samples)
    execution_pnl_without_best_market = _pnl_without_best_market(
        execution_samples,
        use_execution_pnl=True,
    )
    execution_gate_clear = (
        execution_completeness >= MIN_EXECUTION_COMPLETENESS
        and all(count == 0 for count in missing_execution.values())
        and execution_samples
        and execution_net_pnl > 0.0
        and ci_low is not None
        and ci_low > 0.0
    )

    clears = (
        brier_final <= MAX_NORMALIZED_BRIER
        and brier_final < brier_market
        and hit_rate >= MIN_HIT_RATE
        and execution_gate_clear
    )
    if execution_completeness < MIN_EXECUTION_COMPLETENESS or any(
        count > 0 for count in missing_execution.values()
    ):
        status = "NO_GO"
        reason = (
            f"Execution evidence completeness {execution_completeness:.1%} "
            f"is below required {MIN_EXECUTION_COMPLETENESS:.0%} or evidence is missing."
        )
    elif clears:
        status = "GO"
        reason = "All paper evidence gates passed."
    else:
        status = "NO_GO"
        reason = "One or more profitability/calibration gates failed."

    return GoNoGoResult(
        status=status,
        sample_size=len(samples),
        brier_market=round(brier_market, 6),
        brier_final=round(brier_final, 6),
        brier_delta=round(brier_final - brier_market, 6),
        net_simulated_pnl=round(net_pnl, 2),
        pnl_ci_low=ci_low,
        pnl_ci_high=ci_high,
        hit_rate=round(hit_rate, 6),
        ece=round(ece, 6),
        execution_complete_count=execution_complete_count,
        execution_completeness=round(execution_completeness, 6),
        missing_execution_evidence=missing_execution,
        net_execution_pnl=round(execution_net_pnl, 2) if execution_samples else None,
        execution_pnl_without_best_market=execution_pnl_without_best_market,
        reason=reason,
    )


def format_report(result: GoNoGoResult, *, source: ReadOnlyDBSource | None = None) -> str:
    lines = [
        "GO/NO-GO PAPER EVALUATION",
    ]
    if source is not None:
        lines.append(source.report_line)
    lines.extend(
        [
            f"Status: {result.status}",
            f"Samples: {result.sample_size}",
            f"Reason: {result.reason}",
        ]
    )
    if result.status == "INSUFFICIENT_DATA":
        return "\n".join(lines)
    lines.extend(
        [
            f"Brier_market: {result.brier_market:.6f}",
            f"Brier_final: {result.brier_final:.6f}",
            f"Brier_delta: {result.brier_delta:+.6f}",
            f"Net simulated PnL: ${result.net_simulated_pnl:+.2f}",
            f"Execution completeness: {result.execution_complete_count}/{result.sample_size} "
            f"({result.execution_completeness:.1%})",
            "Missing execution evidence: "
            f"source_link={result.missing_execution_evidence['source_link']}, "
            f"bid_ask_quote={result.missing_execution_evidence['bid_ask_quote']}, "
            f"fill_metadata={result.missing_execution_evidence['fill_metadata']}, "
            f"latency={result.missing_execution_evidence['latency']}",
            f"Net execution PnL: ${result.net_execution_pnl:+.2f}"
            if result.net_execution_pnl is not None
            else "Net execution PnL: n/a",
            f"Market bootstrap execution PnL CI: [{result.pnl_ci_low:+.2f}, {result.pnl_ci_high:+.2f}]"
            if result.pnl_ci_low is not None and result.pnl_ci_high is not None
            else "Market bootstrap execution PnL CI: n/a",
            f"Execution PnL without best market: ${result.execution_pnl_without_best_market:+.2f}"
            if result.execution_pnl_without_best_market is not None
            else "Execution PnL without best market: n/a",
            f"Directional hit rate: {result.hit_rate:.3f}",
            f"ECE: {result.ece:.6f}",
        ]
    )
    return "\n".join(lines)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate paper evidence Go/No-Go gates.")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument(
        "--snapshot-db",
        help="Read an existing backend-created DuckDB snapshot/backup instead of --db.",
    )
    parser.add_argument(
        "--use-backend-backup",
        action="store_true",
        help="Ask the running backend to create a DuckDB backup, then evaluate that snapshot.",
    )
    parser.add_argument(
        "--backend-base-url",
        default="http://127.0.0.1:8000",
        help="Backend base URL for --use-backend-backup.",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("API_KEY"),
        help="Backend API key for --use-backend-backup. Defaults to API_KEY.",
    )
    parser.add_argument("--backup-timeout", type=float, default=10.0)
    parser.add_argument("--min-samples", type=int, default=MIN_RESOLVED_TRADES)
    parser.add_argument("--bootstrap-iterations", type=int, default=2000)
    parser.add_argument("--bootstrap-seed", type=int, default=12345)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    source = resolve_readonly_db_source(
        db_path=args.db,
        snapshot_db=args.snapshot_db,
        use_backend_backup=args.use_backend_backup,
        backend_base_url=args.backend_base_url,
        api_key=args.api_key,
        timeout=args.backup_timeout,
    )
    samples = load_samples(source.path)
    result = evaluate_samples(
        samples,
        min_samples=args.min_samples,
        bootstrap_iterations=args.bootstrap_iterations,
        bootstrap_seed=args.bootstrap_seed,
    )
    print(format_report(result, source=source))


if __name__ == "__main__":
    main()
