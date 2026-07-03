"""Read-only execution realism report for paper evidence.

The report never mutates DuckDB and does not change trading thresholds or
runtime decisions. It is intended as Go/No-Go input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

from backend.scripts.readonly_db_source import ReadOnlyDBSource, resolve_readonly_db_source

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "polymarket.duckdb"
MIN_EXECUTION_COMPLETENESS = 0.95


def _table_exists(conn: duckdb.DuckDBPyConnection, table: str) -> bool:
    row = conn.execute(
        """
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_name = ?
        """,
        [table],
    ).fetchone()
    return bool(row and row[0])


def _columns(conn: duckdb.DuckDBPyConnection, table: str) -> set[str]:
    if not _table_exists(conn, table):
        return set()
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info('{table}')").fetchall()}


def _select_expr(columns: set[str], column: str) -> str:
    if column in columns:
        return column
    return f"NULL AS {column}"


def _round(value: float | None, digits: int = 2) -> float | None:
    return round(value, digits) if value is not None else None


def _parse_time(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _execution_pnl(*, direction: str, resolved_yes: bool | None, price: float, size: float) -> float | None:
    if resolved_yes is None:
        return None
    won = (direction == "YES" and resolved_yes) or (direction == "NO" and not resolved_yes)
    if won:
        return size * (1.0 / price - 1.0)
    return -size


def _directional_edge(*, direction: str, p_final: float | None, fill_price: float) -> float | None:
    if p_final is None:
        return None
    model_prob = p_final if direction == "YES" else 1.0 - p_final
    return model_prob - fill_price


def _price_bucket(price: float | None) -> str:
    if price is None:
        return "missing"
    if price < 0.4:
        return "<0.40"
    if price <= 0.6:
        return "0.40-0.60"
    return ">0.60"


def _spread_bucket(spread: float | None) -> str:
    if spread is None:
        return "missing"
    if spread < 0.02:
        return "<0.02"
    if spread <= 0.05:
        return "0.02-0.05"
    return ">0.05"


def _empty_slice() -> dict[str, Any]:
    return {
        "count": 0,
        "complete_execution_count": 0,
        "execution_net_pnl": 0.0,
        "win_rate": None,
    }


def _empty_fill_metadata_cohort() -> dict[str, Any]:
    return {
        "count": 0,
        "evidence_count": 0,
        "complete_fill_count": 0,
        "explicit_no_fill_count": 0,
        "missing_count": 0,
        "completeness": 0.0,
    }


def _fill_metadata_cohort_name(trade: dict[str, Any]) -> str:
    if trade.get("signal_recorded_at") is not None or trade.get("quote_snapshot_id"):
        return "forward_linked"
    return "legacy_unlinked"


def _update_fill_metadata_cohort(
    cohort: dict[str, Any],
    *,
    complete: bool,
    explicit_no_fill: bool,
) -> None:
    cohort["count"] += 1
    if complete:
        cohort["complete_fill_count"] += 1
    if explicit_no_fill:
        cohort["explicit_no_fill_count"] += 1
    if complete or explicit_no_fill:
        cohort["evidence_count"] += 1
    else:
        cohort["missing_count"] += 1


def _finalize_fill_metadata_cohorts(
    cohorts: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    for cohort in cohorts.values():
        count = int(cohort["count"])
        cohort["completeness"] = (
            round(float(cohort["evidence_count"]) / count, 6) if count else 0.0
        )
    return cohorts


def _update_slice(bucket: dict[str, Any], *, complete: bool, pnl: float | None, won: bool | None) -> None:
    bucket["count"] += 1
    if not complete:
        return
    bucket["complete_execution_count"] += 1
    if pnl is not None:
        bucket["execution_net_pnl"] += pnl
    wins = bucket.setdefault("_wins", 0)
    resolved = bucket.setdefault("_resolved", 0)
    if won is not None:
        bucket["_resolved"] = resolved + 1
        bucket["_wins"] = wins + (1 if won else 0)


def _finalize_slices(slices: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    finalized: dict[str, dict[str, Any]] = {}
    for name, bucket in slices.items():
        resolved = int(bucket.pop("_resolved", 0))
        wins = int(bucket.pop("_wins", 0))
        bucket["execution_net_pnl"] = _round(float(bucket["execution_net_pnl"]))
        bucket["win_rate"] = round(wins / resolved, 6) if resolved else None
        finalized[name] = bucket
    return finalized


def _load_paper_rows(conn: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    if not _table_exists(conn, "paper_trades"):
        return []
    paper_columns = _columns(conn, "paper_trades")
    wanted = [
        "id",
        "market_id",
        "bracket",
        "direction",
        "entry_price",
        "size",
        "p_final",
        "p_market",
        "status",
        "resolved_yes",
        "pnl",
        "signal_recorded_at",
        "quote_snapshot_id",
        "manual_submitted_at",
        "manual_filled_at",
        "filled_size",
        "actual_fill_price",
        "fill_status",
        "fill_failure_reason",
    ]
    select_list = ", ".join(_select_expr(paper_columns, column) for column in wanted)
    rows = conn.execute(f"SELECT {select_list} FROM paper_trades").fetchall()
    return [dict(zip(wanted, row, strict=True)) for row in rows]


def _legacy_bracket_label_candidates(value: object) -> list[str]:
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    normalized = text.replace("\u2013", "-")
    plus_match = re.match(r"^(\d+)\+$", normalized)
    if plus_match:
        return [f"{int(plus_match.group(1))}+"]
    range_match = re.match(r"^(\d+)-(\d+)$", normalized)
    if not range_match:
        return [normalized]
    low = int(range_match.group(1))
    high = int(range_match.group(2))
    candidates = [f"{low}-{high}"]
    if low == 0:
        candidates.append(f"<{high + 1}")
    return candidates


def _fetch_signal_by_bracket(
    conn: duckdb.DuckDBPyConnection,
    trade: dict[str, Any],
    bracket: str,
) -> dict[str, Any] | None:
    try:
        row = conn.execute(
            """
            SELECT p_final, p_market, edge, window_status
            FROM signal_history
            WHERE market_id = ?
              AND bracket = ?
              AND recorded_at = ?
            LIMIT 1
            """,
            [trade.get("market_id"), bracket, trade.get("signal_recorded_at")],
        ).fetchone()
    except duckdb.Error:
        return None
    if row is None:
        return None
    return {
        "p_final": float(row[0]) if row[0] is not None else None,
        "p_market": float(row[1]) if row[1] is not None else None,
        "edge": float(row[2]) if row[2] is not None else None,
        "window_status": row[3],
    }


def _load_signal(conn: duckdb.DuckDBPyConnection, trade: dict[str, Any]) -> dict[str, Any] | None:
    if not _table_exists(conn, "signal_history") or trade.get("signal_recorded_at") is None:
        return None
    exact = _fetch_signal_by_bracket(conn, trade, str(trade.get("bracket") or ""))
    if exact is not None:
        exact["source_link_match_type"] = "exact"
        return exact
    for candidate in _legacy_bracket_label_candidates(trade.get("bracket")):
        if candidate == trade.get("bracket"):
            continue
        legacy_match = _fetch_signal_by_bracket(conn, trade, candidate)
        if legacy_match is not None:
            legacy_match["source_link_match_type"] = "legacy_label_mismatch"
            return legacy_match
    return None


def _load_quote(conn: duckdb.DuckDBPyConnection, trade: dict[str, Any]) -> dict[str, Any] | None:
    quote_snapshot_id = trade.get("quote_snapshot_id")
    if not _table_exists(conn, "signal_quote_snapshots") or not quote_snapshot_id:
        return None
    try:
        row = conn.execute(
            """
            SELECT status, best_bid, best_ask, spread, slippage, quote_age_ms, missing_reason
            FROM signal_quote_snapshots
            WHERE id = ?
            LIMIT 1
            """,
            [quote_snapshot_id],
        ).fetchone()
    except duckdb.Error:
        return None
    if row is None:
        return None
    return {
        "status": row[0],
        "best_bid": float(row[1]) if row[1] is not None else None,
        "best_ask": float(row[2]) if row[2] is not None else None,
        "spread": float(row[3]) if row[3] is not None else None,
        "slippage": float(row[4]) if row[4] is not None else None,
        "quote_age_ms": int(row[5]) if row[5] is not None else None,
        "missing_reason": row[6],
    }


def build_execution_realism_report(conn: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    trades = _load_paper_rows(conn)
    missing = {
        "source_link": 0,
        "source_link_legacy_label_mismatch": 0,
        "quote_snapshot": 0,
        "fill_metadata": 0,
        "latency": 0,
    }
    direction_slices: dict[str, dict[str, Any]] = {}
    price_slices: dict[str, dict[str, Any]] = {}
    spread_slices: dict[str, dict[str, Any]] = {}
    execution_pnls: list[float] = []
    idealized_pnls: list[float] = []
    wins: list[bool] = []
    realized_edges: list[float] = []
    slippages: list[float] = []
    latencies: list[float] = []
    complete_execution_count = 0
    explicit_no_fill_count = 0
    fill_metadata_cohorts = {
        "legacy_unlinked": _empty_fill_metadata_cohort(),
        "forward_linked": _empty_fill_metadata_cohort(),
    }

    for trade in trades:
        signal = _load_signal(conn, trade)
        quote = _load_quote(conn, trade)
        if signal is None:
            missing["source_link"] += 1
        elif signal.get("source_link_match_type") == "legacy_label_mismatch":
            missing["source_link_legacy_label_mismatch"] += 1
        if quote is None:
            missing["quote_snapshot"] += 1

        fill_status = str(trade.get("fill_status") or "pending")
        actual_fill_price = trade.get("actual_fill_price")
        filled_size = trade.get("filled_size")
        manual_filled_at = trade.get("manual_filled_at")
        complete = (
            fill_status == "filled"
            and actual_fill_price is not None
            and filled_size is not None
            and manual_filled_at is not None
        )
        explicit_no_fill = fill_status == "no_fill" and bool(trade.get("fill_failure_reason"))
        if explicit_no_fill:
            explicit_no_fill_count += 1
        if not complete and not explicit_no_fill:
            missing["fill_metadata"] += 1
        _update_fill_metadata_cohort(
            fill_metadata_cohorts[_fill_metadata_cohort_name(trade)],
            complete=complete,
            explicit_no_fill=explicit_no_fill,
        )

        submitted_at = _parse_time(trade.get("manual_submitted_at"))
        filled_at = _parse_time(manual_filled_at)
        latency = None
        if submitted_at is not None and filled_at is not None:
            latency = max(0.0, (filled_at - submitted_at).total_seconds())
            latencies.append(latency)
        elif complete:
            missing["latency"] += 1

        direction = str(trade.get("direction") or "UNKNOWN")
        resolved_yes = trade.get("resolved_yes")
        won = None
        execution_pnl = None
        if complete:
            complete_execution_count += 1
            execution_pnl = _execution_pnl(
                direction=direction,
                resolved_yes=resolved_yes,
                price=float(actual_fill_price),
                size=float(filled_size),
            )
            if execution_pnl is not None:
                execution_pnls.append(execution_pnl)
            edge = _directional_edge(
                direction=direction,
                p_final=float(trade["p_final"]) if trade.get("p_final") is not None else None,
                fill_price=float(actual_fill_price),
            )
            if edge is not None:
                realized_edges.append(edge)
            if quote and quote.get("slippage") is not None:
                slippages.append(float(quote["slippage"]))
            if resolved_yes is not None:
                won = (direction == "YES" and resolved_yes) or (
                    direction == "NO" and not resolved_yes
                )
                wins.append(won)

        if trade.get("pnl") is not None:
            idealized_pnls.append(float(trade["pnl"]))

        direction_bucket = direction_slices.setdefault(direction, _empty_slice())
        price_bucket = price_slices.setdefault(_price_bucket(actual_fill_price), _empty_slice())
        spread_bucket = spread_slices.setdefault(
            _spread_bucket(quote.get("spread") if quote else None),
            _empty_slice(),
        )
        _update_slice(direction_bucket, complete=complete, pnl=execution_pnl, won=won)
        _update_slice(price_bucket, complete=complete, pnl=execution_pnl, won=won)
        _update_slice(spread_bucket, complete=complete, pnl=execution_pnl, won=won)

    total_trades = len(trades)
    resolved_trades = sum(1 for trade in trades if trade.get("status") == "resolved")
    execution_completeness = (
        complete_execution_count / total_trades if total_trades else 0.0
    )
    fill_metadata_evidence_count = complete_execution_count + explicit_no_fill_count
    fill_metadata_completeness = (
        fill_metadata_evidence_count / total_trades if total_trades else 0.0
    )
    complete_status = (
        total_trades > 0
        and execution_completeness >= MIN_EXECUTION_COMPLETENESS
        and missing["source_link"] == 0
        and missing["quote_snapshot"] == 0
    )
    return {
        "status": "COMPLETE_EXECUTION_EVIDENCE"
        if complete_status
        else "INCOMPLETE_EXECUTION_EVIDENCE",
        "total_trades": total_trades,
        "resolved_trades": resolved_trades,
        "complete_execution_count": complete_execution_count,
        "explicit_no_fill_count": explicit_no_fill_count,
        "execution_completeness": round(execution_completeness, 6),
        "missing": missing,
        "fill_metadata": {
            "evidence_count": fill_metadata_evidence_count,
            "complete_fill_count": complete_execution_count,
            "explicit_no_fill_count": explicit_no_fill_count,
            "missing_count": missing["fill_metadata"],
            "completeness": round(fill_metadata_completeness, 6),
            "cohorts": _finalize_fill_metadata_cohorts(fill_metadata_cohorts),
        },
        "idealized_pnl": _round(sum(idealized_pnls)) if idealized_pnls else None,
        "execution_net_pnl": _round(sum(execution_pnls)) if execution_pnls else None,
        "win_rate": round(sum(1 for won in wins if won) / len(wins), 6) if wins else None,
        "average_realized_edge": _round(
            sum(realized_edges) / len(realized_edges),
            6,
        )
        if realized_edges
        else None,
        "average_slippage": _round(sum(slippages) / len(slippages), 6) if slippages else None,
        "average_latency_seconds": _round(sum(latencies) / len(latencies), 3) if latencies else None,
        "slices": {
            "direction": _finalize_slices(direction_slices),
            "fill_price": _finalize_slices(price_slices),
            "spread": _finalize_slices(spread_slices),
        },
    }


def load_report(db_path: str | os.PathLike[str]) -> dict[str, Any]:
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return build_execution_realism_report(conn)
    finally:
        conn.close()


def format_report(report: dict[str, Any], *, source: ReadOnlyDBSource | None = None) -> str:
    lines = ["EXECUTION REALISM REPORT"]
    if source is not None:
        lines.append(source.report_line)
    lines.extend(
        [
            f"Status: {report['status']}",
            f"Trades: {report['total_trades']} total, {report['resolved_trades']} resolved",
            f"Complete execution evidence: {report['complete_execution_count']} "
            f"({report['execution_completeness']:.1%})",
            f"Explicit no-fill rows: {report['explicit_no_fill_count']}",
            f"Missing source links: {report['missing']['source_link']}",
            "Legacy bracket-label source mismatches: "
            f"{report['missing'].get('source_link_legacy_label_mismatch', 0)}",
            f"Missing quote snapshots: {report['missing']['quote_snapshot']}",
            f"Missing fill metadata: {report['missing']['fill_metadata']}",
            f"Fill metadata evidence: {report['fill_metadata']['evidence_count']} "
            f"({report['fill_metadata']['completeness']:.1%})",
            f"Idealized PnL: {report['idealized_pnl']}",
            f"Execution net PnL: {report['execution_net_pnl']}",
            f"Win rate: {report['win_rate']}",
            f"Average realized edge: {report['average_realized_edge']}",
            f"Average slippage: {report['average_slippage']}",
            f"Average latency seconds: {report['average_latency_seconds']}",
        ]
    )
    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Report execution realism for paper evidence.")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--snapshot-db")
    parser.add_argument("--use-backend-backup", action="store_true")
    parser.add_argument("--backend-base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key", default=os.getenv("API_KEY"))
    parser.add_argument("--backup-timeout", type=float, default=10.0)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    source = resolve_readonly_db_source(
        db_path=args.db,
        snapshot_db=args.snapshot_db,
        use_backend_backup=args.use_backend_backup,
        backend_base_url=args.backend_base_url,
        api_key=args.api_key,
        timeout=args.backup_timeout,
    )
    report = load_report(source.path)
    if args.json:
        print(
            json.dumps(
                {
                    "source": {
                        "kind": source.kind,
                        "path": str(source.path),
                        "report_line": source.report_line,
                    },
                    "report": report,
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(format_report(report, source=source))
    return 0


if __name__ == "__main__":
    sys.exit(main())
