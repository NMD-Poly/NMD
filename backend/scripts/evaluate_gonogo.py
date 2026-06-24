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
    p_final_expr = "COALESCE(p_final, p_model)" if "p_final" in columns else "p_model"
    rows = conn.execute(
        f"""
        SELECT market_id, direction, entry_price, size, {p_final_expr} AS p_final,
               p_market, resolved_yes, pnl
        FROM paper_trades
        WHERE status = 'resolved'
          AND resolved_yes IS NOT NULL
          AND pnl IS NOT NULL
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
) -> tuple[float | None, float | None]:
    if iterations <= 0 or not samples:
        return None, None
    pnl_by_market: dict[str, float] = {}
    for sample in samples:
        pnl_by_market[sample.market_id] = pnl_by_market.get(sample.market_id, 0.0) + sample.simulated_net_pnl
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


def evaluate_samples(
    samples: list[GoNoGoSample],
    *,
    min_samples: int = MIN_RESOLVED_TRADES,
    bootstrap_iterations: int = 2000,
    bootstrap_seed: int = 12345,
) -> GoNoGoResult:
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
            reason=f"Need at least {min_samples} resolved paper trades.",
        )

    brier_market = _mean([(sample.p_market - sample.outcome) ** 2 for sample in samples])
    brier_final = _mean([(sample.p_final - sample.outcome) ** 2 for sample in samples])
    net_pnl = sum(sample.simulated_net_pnl for sample in samples)
    ci_low, ci_high = _bootstrap_market_pnl_ci(
        samples,
        iterations=bootstrap_iterations,
        seed=bootstrap_seed,
    )
    hit_rate = _mean([1.0 if sample.won else 0.0 for sample in samples])
    ece = _ece(samples)

    clears = (
        brier_final <= MAX_NORMALIZED_BRIER
        and brier_final < brier_market
        and net_pnl > 0.0
        and ci_low is not None
        and ci_low > 0.0
        and hit_rate >= MIN_HIT_RATE
    )
    if clears:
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
            f"Market bootstrap PnL CI: [{result.pnl_ci_low:+.2f}, {result.pnl_ci_high:+.2f}]",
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
