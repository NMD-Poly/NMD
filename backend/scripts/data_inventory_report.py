"""Build a read-only data inventory and accuracy roadmap report.

The report answers four operational questions:
1. Which data sources currently feed the system?
2. How much local evidence is available?
3. Which data gaps block better accuracy/profit validation?
4. Whether external internet datasets should be searched and how to gate them.

The script never calls external APIs and never mutates trading math or DuckDB.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

from backend.data.historical_rates import (
    excluded_historical_windows,
    included_historical_windows,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "polymarket.duckdb"
DEFAULT_REPORT_PATH = (
    PROJECT_ROOT / "docs" / "audits" / "2026-06-15-data-inventory-and-accuracy-roadmap.md"
)
PAPER_EVIDENCE_TARGET = 50


@dataclass(frozen=True)
class WalkForwardProfile:
    markets: int = 0
    brackets: int = 0
    price_rows: int = 0
    explicit_bid_ask_rows: int = 0
    tweet_sources: dict[str, int] | None = None
    period_start: str | None = None
    period_end: str | None = None
    missing: bool = False


@dataclass(frozen=True)
class SnapshotProfile:
    markets: int = 0
    snapshots_total: int = 0
    snapshots_with_explicit_bid_ask: int = 0
    snapshots_with_single_price_proxy: int = 0
    missing: bool = False


@dataclass(frozen=True)
class CsvProfile:
    rows: int = 0
    date_min: str | None = None
    date_max: str | None = None
    columns: tuple[str, ...] = ()
    missing: bool = False


@dataclass(frozen=True)
class DuckDBProfile:
    status: str
    tables: tuple[str, ...] = ()
    signal_history_rows: int = 0
    signal_history_markets: int = 0
    signal_history_actionable: int = 0
    signal_history_with_top_of_book: int = 0
    signal_history_with_spread: int = 0
    signal_history_with_slippage: int = 0
    signal_history_with_observed_collected: int = 0
    signal_history_with_collection_run_id: int = 0
    quote_snapshots_total: int = 0
    quote_snapshots_ok: int = 0
    quote_snapshots_missing: int = 0
    quote_snapshots_missing_reasons: tuple[tuple[str, int], ...] = ()
    quote_snapshots_with_bid_ask: int = 0
    quote_snapshots_with_collected_at: int = 0
    quote_snapshot_max_source_to_collector_lag_seconds: float | None = None
    quote_snapshots_with_collection_run_id: int = 0
    manual_journal_rows: int = 0
    manual_journal_with_collection_run_id: int = 0
    collection_run_group_count: int = 0
    paper_trades_total: int = 0
    paper_trades_resolved: int = 0
    paper_trades_open: int = 0
    paper_trades_pnl: float = 0.0
    paper_trades_resolved_exact_count: int = 0
    paper_trades_resolved_exact_count_timestamped: int = 0
    decisions_total: int = 0
    decisions_resolved: int = 0
    scheduler_runs: int = 0


def _read_json(path: Path) -> Any | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return None


def _profile_walk_forward(project_root: Path) -> WalkForwardProfile:
    path = (
        project_root
        / "backend"
        / "tests"
        / "backtest"
        / "data"
        / "store"
        / "walk_forward_markets.json"
    )
    payload = _read_json(path)
    if not isinstance(payload, dict):
        return WalkForwardProfile(missing=True)

    markets = [row for row in payload.get("markets", []) if isinstance(row, dict)]
    brackets = [
        bracket
        for market in markets
        for bracket in market.get("brackets", [])
        if isinstance(bracket, dict)
    ]
    price_rows = [
        row
        for bracket in brackets
        for row in bracket.get("price_history", [])
        if isinstance(row, dict)
    ]
    explicit_bid_ask_rows = sum(1 for row in price_rows if "bid" in row and "ask" in row)
    tweet_sources = Counter(str(market.get("tweet_source") or "unknown") for market in markets)
    starts = [str(market["period_start"]) for market in markets if market.get("period_start")]
    ends = [str(market["period_end"]) for market in markets if market.get("period_end")]

    return WalkForwardProfile(
        markets=len(markets),
        brackets=len(brackets),
        price_rows=len(price_rows),
        explicit_bid_ask_rows=explicit_bid_ask_rows,
        tweet_sources=dict(sorted(tweet_sources.items())),
        period_start=min(starts) if starts else None,
        period_end=max(ends) if ends else None,
    )


def _profile_snapshots(project_root: Path) -> SnapshotProfile:
    path = (
        project_root
        / "backend"
        / "tests"
        / "backtest"
        / "data"
        / "store"
        / "clob_price_snapshots.json"
    )
    payload = _read_json(path)
    if not isinstance(payload, dict):
        return SnapshotProfile(missing=True)

    stats = payload.get("stats")
    if not isinstance(stats, dict):
        return SnapshotProfile(missing=True)

    return SnapshotProfile(
        markets=int(stats.get("markets") or 0),
        snapshots_total=int(stats.get("snapshots_total") or 0),
        snapshots_with_explicit_bid_ask=int(stats.get("snapshots_with_explicit_bid_ask") or 0),
        snapshots_with_single_price_proxy=int(stats.get("snapshots_with_single_price_proxy") or 0),
    )


def _profile_csv(project_root: Path) -> CsvProfile:
    path = project_root / "data" / "musk_tweets.csv"
    if not path.exists():
        return CsvProfile(missing=True)

    rows = 0
    date_min: str | None = None
    date_max: str | None = None
    columns: tuple[str, ...] = ()
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        columns = tuple(reader.fieldnames or ())
        for row in reader:
            rows += 1
            created = row.get("createdAt") or row.get("timestamp") or row.get("date")
            if not created:
                continue
            date_min = created if date_min is None or created < date_min else date_min
            date_max = created if date_max is None or created > date_max else date_max

    return CsvProfile(rows=rows, date_min=date_min, date_max=date_max, columns=columns)


def _copy_readonly_db(db_path: Path) -> duckdb.DuckDBPyConnection:
    temp_dir = Path(tempfile.mkdtemp(prefix="data-inventory-db-"))
    tmp_db = temp_dir / db_path.name
    shutil.copy2(db_path, tmp_db)
    wal_path = db_path.with_suffix(db_path.suffix + ".wal")
    if wal_path.exists():
        shutil.copy2(wal_path, temp_dir / wal_path.name)
    return duckdb.connect(str(tmp_db), read_only=True)


def _connect_readonly_db(db_path: Path) -> duckdb.DuckDBPyConnection:
    try:
        return duckdb.connect(str(db_path), read_only=True)
    except duckdb.IOException as exc:
        if "Conflicting lock is held" not in str(exc):
            raise
        return _copy_readonly_db(db_path)


def _table_names(conn: duckdb.DuckDBPyConnection) -> tuple[str, ...]:
    rows = conn.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'main' AND table_type = 'BASE TABLE'
        ORDER BY table_name
        """
    ).fetchall()
    return tuple(str(row[0]) for row in rows)


def _columns(conn: duckdb.DuckDBPyConnection, table: str) -> set[str]:
    rows = conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_name = ?
        """,
        [table],
    ).fetchall()
    return {str(row[0]) for row in rows}


def _count(conn: duckdb.DuckDBPyConnection, table: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] or 0)


def _count_where(conn: duckdb.DuckDBPyConnection, table: str, where_sql: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where_sql}').fetchone()[0] or 0)


def _sum_pnl(conn: duckdb.DuckDBPyConnection) -> float:
    return float(
        conn.execute("SELECT COALESCE(SUM(COALESCE(pnl, 0)), 0) FROM paper_trades").fetchone()[0]
        or 0.0
    )


def _as_utc(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _profile_duckdb(db_path: Path) -> DuckDBProfile:
    if not db_path.exists():
        return DuckDBProfile(status=f"missing: {db_path}")

    try:
        conn = _connect_readonly_db(db_path)
    except Exception as exc:
        return DuckDBProfile(status=f"unreadable: {type(exc).__name__}: {exc}")

    try:
        tables = _table_names(conn)
        profile = DuckDBProfile(status="ok", tables=tables)

        signal_rows = signal_markets = actionable = top_of_book = with_spread = with_slippage = 0
        signal_observed_collected = 0
        signal_with_collection_run_id = 0
        collection_run_ids: set[str] = set()
        if "signal_history" in tables:
            signal_cols = _columns(conn, "signal_history")
            signal_rows = _count(conn, "signal_history")
            if "market_id" in signal_cols:
                signal_markets = int(
                    conn.execute("SELECT COUNT(DISTINCT market_id) FROM signal_history").fetchone()[
                        0
                    ]
                    or 0
                )
            if "is_actionable" in signal_cols:
                actionable = _count_where(conn, "signal_history", "is_actionable IS TRUE")
            if {"best_bid", "best_ask"} <= signal_cols:
                top_of_book = _count_where(
                    conn,
                    "signal_history",
                    "best_bid IS NOT NULL AND best_ask IS NOT NULL",
                )
            if "spread" in signal_cols:
                with_spread = _count_where(conn, "signal_history", "spread IS NOT NULL")
            if "slippage" in signal_cols:
                with_slippage = _count_where(conn, "signal_history", "slippage IS NOT NULL")
            if {"observed_at", "collected_at"} <= signal_cols:
                signal_observed_collected = _count_where(
                    conn,
                    "signal_history",
                    "observed_at IS NOT NULL AND collected_at IS NOT NULL",
                )
            if "collection_run_id" in signal_cols:
                signal_with_collection_run_id = _count_where(
                    conn,
                    "signal_history",
                    "collection_run_id IS NOT NULL",
                )
                collection_run_ids.update(
                    str(row[0])
                    for row in conn.execute(
                        """
                        SELECT DISTINCT collection_run_id
                        FROM signal_history
                        WHERE collection_run_id IS NOT NULL
                        """
                    ).fetchall()
                )

        quote_total = quote_ok = quote_missing = quote_with_bid_ask = 0
        quote_with_collected_at = 0
        quote_with_collection_run_id = 0
        quote_lags: list[float] = []
        quote_missing_reasons: tuple[tuple[str, int], ...] = ()
        if "signal_quote_snapshots" in tables:
            quote_cols = _columns(conn, "signal_quote_snapshots")
            quote_total = _count(conn, "signal_quote_snapshots")
            if "status" in quote_cols:
                quote_ok = _count_where(conn, "signal_quote_snapshots", "status = 'ok'")
                quote_missing = _count_where(
                    conn,
                    "signal_quote_snapshots",
                    "status <> 'ok'",
                )
            if {"status", "missing_reason"} <= quote_cols:
                quote_missing_reasons = tuple(
                    (str(reason), int(count or 0))
                    for reason, count in conn.execute(
                        """
                        SELECT COALESCE(NULLIF(missing_reason, ''), '<empty>') AS reason,
                               COUNT(*)
                        FROM signal_quote_snapshots
                        WHERE status <> 'ok'
                        GROUP BY reason
                        ORDER BY COUNT(*) DESC, reason
                        """
                    ).fetchall()
                )
            if {"best_bid", "best_ask"} <= quote_cols:
                quote_with_bid_ask = _count_where(
                    conn,
                    "signal_quote_snapshots",
                    "best_bid IS NOT NULL AND best_ask IS NOT NULL",
                )
            if "collected_at" in quote_cols:
                quote_with_collected_at = _count_where(
                    conn,
                    "signal_quote_snapshots",
                    "collected_at IS NOT NULL",
                )
            if {"book_timestamp", "collected_at"} <= quote_cols:
                for book_timestamp, collected_at in conn.execute(
                    """
                    SELECT book_timestamp, collected_at
                    FROM signal_quote_snapshots
                    WHERE book_timestamp IS NOT NULL
                      AND collected_at IS NOT NULL
                    """
                ).fetchall():
                    observed = _as_utc(book_timestamp)
                    collected = _as_utc(collected_at)
                    if observed is None or collected is None:
                        continue
                    quote_lags.append(max(0.0, (collected - observed).total_seconds()))
            if "collection_run_id" in quote_cols:
                quote_with_collection_run_id = _count_where(
                    conn,
                    "signal_quote_snapshots",
                    "collection_run_id IS NOT NULL",
                )
                collection_run_ids.update(
                    str(row[0])
                    for row in conn.execute(
                        """
                        SELECT DISTINCT collection_run_id
                        FROM signal_quote_snapshots
                        WHERE collection_run_id IS NOT NULL
                        """
                    ).fetchall()
                )

        manual_journal_rows = manual_journal_with_collection_run_id = 0
        if "manual_execution_journal" in tables:
            manual_cols = _columns(conn, "manual_execution_journal")
            manual_journal_rows = _count(conn, "manual_execution_journal")
            if "collection_run_id" in manual_cols:
                manual_journal_with_collection_run_id = _count_where(
                    conn,
                    "manual_execution_journal",
                    "collection_run_id IS NOT NULL",
                )
                collection_run_ids.update(
                    str(row[0])
                    for row in conn.execute(
                        """
                        SELECT DISTINCT collection_run_id
                        FROM manual_execution_journal
                        WHERE collection_run_id IS NOT NULL
                        """
                    ).fetchall()
                )

        paper_total = paper_resolved = paper_open = 0
        paper_pnl = 0.0
        paper_exact_count = paper_exact_count_timestamped = 0
        if "paper_trades" in tables:
            paper_cols = _columns(conn, "paper_trades")
            paper_total = _count(conn, "paper_trades")
            if "status" in paper_cols:
                paper_resolved = _count_where(conn, "paper_trades", "status = 'resolved'")
                paper_open = _count_where(conn, "paper_trades", "status = 'open'")
            if "pnl" in paper_cols:
                paper_pnl = _sum_pnl(conn)
            if {"resolved_count", "resolved_count_source"} <= paper_cols:
                paper_exact_count = _count_where(
                    conn,
                    "paper_trades",
                    "status = 'resolved' "
                    "AND resolved_count IS NOT NULL "
                    "AND resolved_count_source IS NOT NULL",
                )
            if (
                {"resolved_count", "resolved_count_source", "resolved_count_recorded_at"}
                <= paper_cols
            ):
                paper_exact_count_timestamped = _count_where(
                    conn,
                    "paper_trades",
                    "status = 'resolved' "
                    "AND resolved_count IS NOT NULL "
                    "AND resolved_count_source IS NOT NULL "
                    "AND resolved_count_recorded_at IS NOT NULL",
                )

        decisions_total = decisions_resolved = 0
        if "decisions" in tables:
            decisions_cols = _columns(conn, "decisions")
            decisions_total = _count(conn, "decisions")
            if "resolved_yes" in decisions_cols:
                decisions_resolved = _count_where(
                    conn,
                    "decisions",
                    "resolved_yes IS NOT NULL",
                )

        scheduler_runs = _count(conn, "scheduler_runs") if "scheduler_runs" in tables else 0

        return DuckDBProfile(
            status=profile.status,
            tables=tables,
            signal_history_rows=signal_rows,
            signal_history_markets=signal_markets,
            signal_history_actionable=actionable,
            signal_history_with_top_of_book=top_of_book,
            signal_history_with_spread=with_spread,
            signal_history_with_slippage=with_slippage,
            signal_history_with_observed_collected=signal_observed_collected,
            signal_history_with_collection_run_id=signal_with_collection_run_id,
            quote_snapshots_total=quote_total,
            quote_snapshots_ok=quote_ok,
            quote_snapshots_missing=quote_missing,
            quote_snapshots_missing_reasons=quote_missing_reasons,
            quote_snapshots_with_bid_ask=quote_with_bid_ask,
            quote_snapshots_with_collected_at=quote_with_collected_at,
            quote_snapshot_max_source_to_collector_lag_seconds=(
                max(quote_lags) if quote_lags else None
            ),
            quote_snapshots_with_collection_run_id=quote_with_collection_run_id,
            manual_journal_rows=manual_journal_rows,
            manual_journal_with_collection_run_id=manual_journal_with_collection_run_id,
            collection_run_group_count=len(collection_run_ids),
            paper_trades_total=paper_total,
            paper_trades_resolved=paper_resolved,
            paper_trades_open=paper_open,
            paper_trades_pnl=paper_pnl,
            paper_trades_resolved_exact_count=paper_exact_count,
            paper_trades_resolved_exact_count_timestamped=paper_exact_count_timestamped,
            decisions_total=decisions_total,
            decisions_resolved=decisions_resolved,
            scheduler_runs=scheduler_runs,
        )
    finally:
        conn.close()


def _historical_window_summary() -> tuple[dict[str, int], str | None, str | None]:
    windows = included_historical_windows()
    mix: Counter[str] = Counter()
    for window in windows:
        mix[window.source] += 1
        mix[window.count_semantics] += 1
    starts = [window.start.isoformat() for window in windows]
    ends = [window.end.isoformat() for window in windows]
    return dict(sorted(mix.items())), min(starts) if starts else None, max(ends) if ends else None


def _paper_status(resolved: int) -> str:
    if resolved >= PAPER_EVIDENCE_TARGET:
        return "READY_FOR_GONOGO_REVIEW"
    return "INSUFFICIENT_FORWARD_EVIDENCE"


def _paper_status_reason(resolved: int) -> str:
    if resolved >= PAPER_EVIDENCE_TARGET:
        return (
            "resolved paper trades meet the target sample size. "
            "Go/No-Go review still must pass execution, fill, profitability, and safety gates."
        )
    return "resolved paper trades are below the target sample size."


def _paper_sample_size_gap(resolved: int) -> str:
    if resolved >= PAPER_EVIDENCE_TARGET:
        return (
            "2. **Forward paper sample size**: Go/No-Go sample-size threshold is met; "
            "keep collecting forward evidence, but current blockers are execution realism, "
            "fill metadata, profitability, and safety gates."
        )
    return (
        f"2. **Forward paper sample size**: Go/No-Go requires at least "
        f"{PAPER_EVIDENCE_TARGET} resolved paper trades; current local evidence is below "
        "that threshold."
    )


def _format_dict(mapping: dict[str, int] | None) -> str:
    if not mapping:
        return "-"
    return ", ".join(f"{key}={value}" for key, value in sorted(mapping.items()))


def build_report(
    *,
    project_root: Path = PROJECT_ROOT,
    db_path: Path | None = None,
    today: date | None = None,
) -> str:
    """Return the current data inventory report as Markdown."""
    report_date = today or date.today()
    project_root = project_root.resolve()
    db_path = db_path or Path(
        os.getenv("DUCKDB_PATH", str(project_root / "data" / "polymarket.duckdb"))
    )

    included = included_historical_windows()
    excluded = excluded_historical_windows()
    historical_mix, historical_start, historical_end = _historical_window_summary()
    walk_forward = _profile_walk_forward(project_root)
    snapshots = _profile_snapshots(project_root)
    csv_profile = _profile_csv(project_root)
    duckdb_profile = _profile_duckdb(db_path)
    paper_status = _paper_status(duckdb_profile.paper_trades_resolved)

    lines: list[str] = []
    lines.append("# Data Inventory And Accuracy Roadmap")
    lines.append("")
    lines.append(f"Date: {report_date.isoformat()}")
    lines.append("Scope: local data sources, evidence coverage, and accuracy data gaps.")
    lines.append("")
    lines.append("## Executive Summary")
    lines.append("")
    lines.append(
        "- The live system is data-backed for market discovery, tweet counts, "
        "prior calibration, current order-book gates, signal history, and paper trades."
    )
    lines.append(
        "- The largest accuracy/profitability blocker is execution realism: historical "
        "fixtures have midpoint price history but no explicit historical bid/ask/depth."
    )
    lines.append(
        f"- Forward evidence status: **{paper_status}** because "
        f"{_paper_status_reason(duckdb_profile.paper_trades_resolved)}"
    )
    lines.append(
        "- External internet datasets can help with older tweet timestamps, but they are "
        "secondary to official Polymarket/XTracker endpoints and locally collected "
        "bid/ask/fill evidence."
    )
    lines.append("")
    lines.append("## Data Used Now")
    lines.append("")
    lines.append(
        "- **Polymarket Gamma API**: open/closed event discovery, bracket metadata, "
        "current outcome prices, fee schedule, `clobTokenIds`, and resolution fields."
    )
    lines.append(
        "- **XTracker API**: live @elonmusk post counts and historical post timestamps "
        "for market windows."
    )
    lines.append(
        "- **Historical prior windows**: local `backend/data/historical_rates.py` "
        "calibration rows for Gamma-Poisson prior fitting."
    )
    lines.append("- **Activity profile**: hourly effective-time weights used by the count model.")
    lines.append(
        "- **CLOB order book**: current top-of-book/depth/slippage gates during live "
        "`/api/count-signals` calls."
    )
    lines.append(
        "- **DuckDB evidence**: `signal_history`, `paper_trades`, `decisions`, and "
        "`scheduler_runs` when present."
    )
    lines.append(
        "- **Offline fixtures**: walk-forward resolved markets, tweet timestamps, and "
        "CLOB `/prices-history` rows for Brier/alpha diagnostics."
    )
    lines.append("")
    lines.append("## Current Local Coverage")
    lines.append("")
    lines.append("### Historical Prior")
    lines.append("")
    lines.append(
        f"- Included calibration windows: **{len(included)}**; excluded metadata rows: "
        f"**{len(excluded)}**"
    )
    lines.append(f"- Date range: **{historical_start or '-'}** .. **{historical_end or '-'}**")
    lines.append(f"- Source/semantics mix: `{_format_dict(historical_mix)}`")
    lines.append("")
    lines.append("### Offline Backtest Fixtures")
    lines.append("")
    if walk_forward.missing:
        lines.append("- Walk-forward fixture: **missing**")
    else:
        lines.append(
            f"- Walk-forward fixture: **{walk_forward.markets}** markets, "
            f"**{walk_forward.brackets}** brackets, **{walk_forward.price_rows}** price rows"
        )
        lines.append(
            f"- Fixture period range: **{walk_forward.period_start or '-'}** .. "
            f"**{walk_forward.period_end or '-'}**"
        )
        lines.append(f"- Tweet sources: `{_format_dict(walk_forward.tweet_sources)}`")
        lines.append(
            f"- Explicit historical bid/ask rows: "
            f"**{walk_forward.explicit_bid_ask_rows}/{walk_forward.price_rows}**"
        )
    if snapshots.missing:
        lines.append("- Checkpoint bid/ask snapshots: **missing**")
    else:
        lines.append(
            f"- Checkpoint bid/ask snapshots: "
            f"**{snapshots.snapshots_with_explicit_bid_ask}/{snapshots.snapshots_total}** explicit"
        )
        lines.append(
            f"- Single-price checkpoint proxies: "
            f"**{snapshots.snapshots_with_single_price_proxy}**"
        )
    if csv_profile.missing:
        lines.append("- Local tweet CSV: **missing**")
    else:
        lines.append(
            f"- Local tweet CSV: **{csv_profile.rows}** rows, "
            f"date range **{csv_profile.date_min or '-'}** .. **{csv_profile.date_max or '-'}**"
        )
    lines.append("")
    lines.append("### DuckDB Evidence")
    lines.append("")
    lines.append(f"- DuckDB status: **{duckdb_profile.status}**")
    lines.append(
        f"- Tables: `{', '.join(duckdb_profile.tables) if duckdb_profile.tables else '-'}`"
    )
    lines.append(
        f"- Signal history: **{duckdb_profile.signal_history_rows}** rows across "
        f"**{duckdb_profile.signal_history_markets}** markets; actionable rows "
        f"**{duckdb_profile.signal_history_actionable}**"
    )
    lines.append(
        f"- Signal rows with top-of-book: **{duckdb_profile.signal_history_with_top_of_book}**; "
        f"spread **{duckdb_profile.signal_history_with_spread}**; slippage "
        f"**{duckdb_profile.signal_history_with_slippage}**"
    )
    lines.append(
        "- Signal rows with observed/collected timestamps: "
        f"**{duckdb_profile.signal_history_with_observed_collected}/"
        f"{duckdb_profile.signal_history_rows}**"
    )
    lines.append(
        f"- Quote snapshots: **{duckdb_profile.quote_snapshots_total}** total, "
        f"**{duckdb_profile.quote_snapshots_ok}** ok, "
        f"**{duckdb_profile.quote_snapshots_missing}** missing"
    )
    if duckdb_profile.quote_snapshots_missing_reasons:
        reasons = ", ".join(
            f"{reason}={count}"
            for reason, count in duckdb_profile.quote_snapshots_missing_reasons
        )
        lines.append(f"- Quote missing reasons: `{reasons}`")
    lines.append(
        f"- Quote snapshots with explicit bid/ask: "
        f"**{duckdb_profile.quote_snapshots_with_bid_ask}/"
        f"{duckdb_profile.quote_snapshots_total}**"
    )
    lines.append(
        "- Quote snapshots with collected_at: "
        f"**{duckdb_profile.quote_snapshots_with_collected_at}/"
        f"{duckdb_profile.quote_snapshots_total}**"
    )
    if duckdb_profile.quote_snapshot_max_source_to_collector_lag_seconds is not None:
        lines.append(
            "- Quote source-to-collector lag: max "
            f"**{duckdb_profile.quote_snapshot_max_source_to_collector_lag_seconds:.1f}s**"
        )
    lines.append(
        "- Collection run coverage: signal "
        f"**{duckdb_profile.signal_history_with_collection_run_id}/"
        f"{duckdb_profile.signal_history_rows}**, quote "
        f"**{duckdb_profile.quote_snapshots_with_collection_run_id}/"
        f"{duckdb_profile.quote_snapshots_total}**, journal "
        f"**{duckdb_profile.manual_journal_with_collection_run_id}/"
        f"{duckdb_profile.manual_journal_rows}**"
    )
    lines.append(
        f"- Collection run groups: **{duckdb_profile.collection_run_group_count}** linked ids"
    )
    lines.append(
        f"- Paper trades: **{duckdb_profile.paper_trades_total}** total, "
        f"**{duckdb_profile.paper_trades_open}** open"
    )
    lines.append(
        f"- Resolved paper trades: **{duckdb_profile.paper_trades_resolved}** / target "
        f"**{PAPER_EVIDENCE_TARGET}**"
    )
    lines.append(
        "- Resolved exact close counts: "
        f"**{duckdb_profile.paper_trades_resolved_exact_count_timestamped}/"
        f"{duckdb_profile.paper_trades_resolved}** timestamped; count/source rows "
        f"**{duckdb_profile.paper_trades_resolved_exact_count}/"
        f"{duckdb_profile.paper_trades_resolved}**"
    )
    lines.append(f"- Paper PnL recorded: **${duckdb_profile.paper_trades_pnl:,.2f}**")
    lines.append(
        f"- Decisions: **{duckdb_profile.decisions_total}** total, "
        f"**{duckdb_profile.decisions_resolved}** resolved"
    )
    lines.append(f"- Scheduler runs: **{duckdb_profile.scheduler_runs}**")
    lines.append(f"- Forward evidence status: **{paper_status}**")
    lines.append("")
    lines.append("## Data Gaps Blocking Better Accuracy")
    lines.append("")
    lines.append(
        "1. **Historical execution quotes**: CLOB `/prices-history` rows are useful "
        "for market-probability Brier, but they do not provide executable bid/ask/depth. "
        "Historical execution/PnL replay remains blocked until explicit bid/ask snapshots "
        "or live-paper fills exist."
    )
    lines.append(_paper_sample_size_gap(duckdb_profile.paper_trades_resolved))
    lines.append(
        "3. **Fill realism**: the system logs simulated size and paper entry price, but "
        "does not yet store user quote-to-fill latency, actual manual fill price, or "
        "depth-at-size for the intended order."
    )
    lines.append(
        "4. **Exact resolved counts**: interval-censored resolved brackets are useful but "
        "weaker than exact Post Counter/XTracker close counts."
    )
    lines.append(
        "5. **External tweet datasets**: local CSV history can be stale and may not match "
        "Polymarket count semantics for replies/reposts/quotes."
    )
    lines.append("")
    lines.append("## What To Collect Next")
    lines.append("")
    lines.append(
        "1. **Live quote snapshots for every signal**: token_id, side, best bid/ask, "
        "top levels, spread, depth-at-size, slippage estimate, and quote timestamp."
    )
    lines.append(
        "2. **Paper execution evidence**: signal timestamp, manual-open timestamp, "
        "actual entry price, intended size, filled size, and reason for skipped fills."
    )
    lines.append(
        "3. **Resolved exact counts**: at market close, store exact XTracker/Post Counter "
        "count, actual bracket, event slug, and resolution timestamp."
    )
    lines.append(
        "4. **Market-state snapshots**: accepting orders, closed/resolved flags, fees, "
        "volume, and liquidity at signal time."
    )
    lines.append(
        "5. **Weekly promotion dataset**: merge signal_history + paper_trades + exact "
        "resolution counts into a stable validation table for `evaluate_gonogo.py`."
    )
    lines.append("")
    lines.append("## Internet Dataset Verdict")
    lines.append("")
    lines.append("- External internet datasets: **secondary, not primary**.")
    lines.append(
        "- Search the internet for datasets only when they provide exact tweet timestamps "
        "or older resolved windows that official/local sources do not cover."
    )
    lines.append(
        "- Reject a dataset unless it passes count semantics, freshness, timezone, "
        "deduplication, deletion/repost handling, and license checks."
    )
    lines.append(
        "- Prefer official Polymarket/XTracker endpoints for market metadata, current "
        "order book, price history, trackings, and posts."
    )
    lines.append(
        "- Do not use generic Kaggle-style tweet CSVs to validate profitability unless "
        "their exact count semantics match Polymarket's Post Counter for the target window."
    )
    lines.append("")
    lines.append("## Recommended Implementation Tickets")
    lines.append("")
    lines.append(
        "1. `DATA-QUOTE-01`: persist live CLOB book snapshots for every count signal "
        "through the backend writer boundary."
    )
    lines.append(
        "2. `PAPER-FILL-01`: add optional manual fill fields to paper trades and UI "
        "logging so execution delay/slippage can be measured."
    )
    lines.append(
        "3. `RESOLVE-COUNT-01`: persist exact close counts when auto-resolve determines "
        "actual brackets."
    )
    lines.append(
        "4. `EVIDENCE-MART-01`: build a read-only joined evidence view/report that feeds "
        "Go/No-Go and calibration diagnostics."
    )
    lines.append(
        "5. `EXTERNAL-DATA-01`: if needed, research external tweet datasets with a "
        "license/count-semantics checklist before import."
    )
    lines.append("")
    lines.append("## Source Notes")
    lines.append("")
    lines.append(
        "- Polymarket `GET /prices-history` returns historical market price points "
        "as `{t, p}`; this supports Brier but not executable bid/ask replay: "
        "https://docs.polymarket.com/api-reference/markets/get-prices-history"
    )
    lines.append(
        "- Polymarket `GET /book` is the public current order-book endpoint for bid/ask "
        "and depth snapshots: "
        "https://docs.polymarket.com/api-reference/market-data/get-order-book"
    )
    lines.append(
        "- Polymarket's market-data overview lists public CLOB prices/orderbooks "
        "including `/prices-history`, `/book`, `/midpoint`, and `/spread`: "
        "https://docs.polymarket.com/market-data/overview"
    )
    lines.append(
        "- XTracker `/users/[handle]/posts` and `/users/[handle]/trackings` are the "
        "official post and tracking endpoints used for count windows: "
        "https://xtracker.polymarket.com/docs"
    )
    lines.append("")
    return "\n".join(lines)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a data inventory report.")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="DuckDB path. Defaults to DUCKDB_PATH or data/polymarket.duckdb.",
    )
    parser.add_argument(
        "--write",
        nargs="?",
        const=str(DEFAULT_REPORT_PATH),
        default=None,
        help="Optional output path. If no path is supplied, writes the default audit path.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    report = build_report(db_path=args.db_path)
    print(report)
    if args.write:
        output_path = Path(args.write)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report)
        print(f"\nSaved report: {output_path}")


if __name__ == "__main__":
    main()
