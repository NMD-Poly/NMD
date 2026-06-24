"""Read-only paper accounting reconciliation report.

This script explains the current paper bankroll equation from persisted rows. It
does not repair, delete, or mutate paper trading state.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import duckdb

from backend.scripts.readonly_db_source import ReadOnlyDBSource, resolve_readonly_db_source

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "polymarket.duckdb"
DEFAULT_INITIAL_BANKROLL = 1000.0
BANKROLL_KEY = "paper_bankroll"
RECONCILIATION_EPSILON = 0.005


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


def _read_paper_bankroll(
    conn: duckdb.DuckDBPyConnection,
    *,
    initial_bankroll: float,
) -> float:
    if not _table_exists(conn, "paper_config"):
        return initial_bankroll
    row = conn.execute(
        "SELECT value FROM paper_config WHERE key = ?",
        [BANKROLL_KEY],
    ).fetchone()
    if row is None:
        return initial_bankroll
    return float(row[0])


def _paper_trade_aggregates(conn: duckdb.DuckDBPyConnection) -> dict[str, float | int]:
    if not _table_exists(conn, "paper_trades"):
        return {
            "open_count": 0,
            "resolved_count": 0,
            "trade_count": 0,
            "open_stakes": 0.0,
            "total_pnl": 0.0,
        }
    row = conn.execute(
        """
        SELECT
          COUNT(*) AS trade_count,
          COUNT(*) FILTER (WHERE status = 'open') AS open_count,
          COUNT(*) FILTER (WHERE status = 'resolved') AS resolved_count,
          COALESCE(SUM(size) FILTER (WHERE status = 'open'), 0.0) AS open_stakes,
          COALESCE(SUM(pnl) FILTER (WHERE status = 'resolved'), 0.0) AS total_pnl
        FROM paper_trades
        """
    ).fetchone()
    return {
        "trade_count": int(row[0]),
        "open_count": int(row[1]),
        "resolved_count": int(row[2]),
        "open_stakes": float(row[3]),
        "total_pnl": float(row[4]),
    }


def _money(value: float) -> float:
    return round(value, 2)


def build_paper_accounting_report(
    conn: duckdb.DuckDBPyConnection,
    *,
    initial_bankroll: float = DEFAULT_INITIAL_BANKROLL,
) -> dict[str, Any]:
    """Build a read-only reconciliation report from current paper rows."""
    bankroll = _read_paper_bankroll(conn, initial_bankroll=initial_bankroll)
    aggregates = _paper_trade_aggregates(conn)
    total_pnl = float(aggregates["total_pnl"])
    open_stakes = float(aggregates["open_stakes"])
    expected_bankroll = initial_bankroll + total_pnl - open_stakes
    bankroll_delta = bankroll - expected_bankroll
    reconciled = abs(bankroll_delta) < RECONCILIATION_EPSILON

    if reconciled:
        status = "reconciled"
        current_rows_explain_delta = True
        attribution = (
            "paper_bankroll matches initial bankroll + realized paper PnL - open stakes."
        )
    else:
        status = "unreconciled_legacy_delta"
        current_rows_explain_delta = False
        attribution = (
            "Current paper_trades rows imply expected_bankroll from initial bankroll + "
            "realized PnL - open stakes, but paper_config stores a different "
            "paper_bankroll. Because there is no immutable paper ledger or deleted-row "
            "history, the residual delta cannot be assigned to current rows; treat it "
            "as legacy/manual/deleted-row drift unless an explicit repair is approved."
        )

    return {
        "status": status,
        "initial_bankroll": _money(initial_bankroll),
        "paper_bankroll": _money(bankroll),
        "total_pnl": _money(total_pnl),
        "open_stakes": _money(open_stakes),
        "expected_bankroll": _money(expected_bankroll),
        "bankroll_delta": _money(bankroll_delta),
        "unexplained_delta": _money(bankroll_delta),
        "bankroll_reconciled": reconciled,
        "current_rows_explain_delta": current_rows_explain_delta,
        "trade_count": int(aggregates["trade_count"]),
        "open_count": int(aggregates["open_count"]),
        "resolved_count": int(aggregates["resolved_count"]),
        "attribution": attribution,
    }


def load_report(
    db_path: str | os.PathLike[str],
    *,
    initial_bankroll: float = DEFAULT_INITIAL_BANKROLL,
) -> dict[str, Any]:
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return build_paper_accounting_report(conn, initial_bankroll=initial_bankroll)
    finally:
        conn.close()


def format_report(
    report: dict[str, Any],
    *,
    source: ReadOnlyDBSource | None = None,
) -> str:
    lines = ["PAPER ACCOUNTING RECONCILIATION"]
    if source is not None:
        lines.append(source.report_line)
    lines.extend(
        [
            f"Status: {report['status']}",
            f"Paper bankroll: ${report['paper_bankroll']:.2f}",
            f"Expected bankroll: ${report['expected_bankroll']:.2f}",
            f"Bankroll delta: ${report['bankroll_delta']:+.2f}",
            f"Total realized PnL: ${report['total_pnl']:+.2f}",
            f"Open stakes: ${report['open_stakes']:.2f}",
            f"Trades: {report['trade_count']} total, {report['open_count']} open, "
            f"{report['resolved_count']} resolved",
            f"Attribution: {report['attribution']}",
        ]
    )
    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Explain paper bankroll reconciliation from current persisted rows."
    )
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument(
        "--snapshot-db",
        help="Read an existing backend-created DuckDB snapshot/backup instead of --db.",
    )
    parser.add_argument(
        "--use-backend-backup",
        action="store_true",
        help="Ask the running backend to create a DuckDB backup, then read that snapshot.",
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
    parser.add_argument("--initial-bankroll", type=float, default=DEFAULT_INITIAL_BANKROLL)
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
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
    report = load_report(source.path, initial_bankroll=args.initial_bankroll)
    if args.json:
        payload = {
            "source": {
                "kind": source.kind,
                "path": str(source.path),
                "report_line": source.report_line,
            },
            "report": report,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(format_report(report, source=source))
    return 0


if __name__ == "__main__":
    sys.exit(main())
