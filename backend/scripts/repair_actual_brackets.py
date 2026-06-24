"""Repair missing actual brackets for resolved paper trades.

Default mode is read-only preview. Use ``--apply`` to write proposed repairs.

Usage:
    PYTHONPATH=. python3 backend/scripts/repair_actual_brackets.py
    PYTHONPATH=. python3 backend/scripts/repair_actual_brackets.py --apply
"""

from __future__ import annotations

import argparse
import asyncio
import os
from dataclasses import dataclass
from pathlib import Path
import sys

import duckdb

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.polymarket import (  # noqa: E402
    PolymarketMarket,
    fetch_event_actual_bracket,
    fetch_market_by_id,
)

DEFAULT_DB_PATH = ROOT / "data" / "polymarket.duckdb"


@dataclass(frozen=True)
class RepairCandidate:
    id: str
    market_id: str
    event_slug: str | None
    bracket: str
    period_label: str


@dataclass(frozen=True)
class RepairProposal:
    trade_id: str
    market_id: str
    period_label: str
    old_event_slug: str | None
    event_slug: str
    actual_bracket: str
    slug_source: str


@dataclass(frozen=True)
class RepairSkip:
    trade_id: str
    market_id: str
    period_label: str
    reason: str


@dataclass(frozen=True)
class RepairResult:
    candidates: int
    proposed: int
    applied: int
    skipped: int
    proposals: tuple[RepairProposal, ...]
    skips: tuple[RepairSkip, ...]


def _db_path() -> Path:
    configured = os.getenv("DUCKDB_PATH")
    return Path(configured) if configured else DEFAULT_DB_PATH


def _table_columns(conn: duckdb.DuckDBPyConnection, table: str) -> set[str]:
    try:
        rows = conn.execute(f"PRAGMA table_info('{table}')").fetchall()
    except duckdb.Error:
        return set()
    return {str(row[1]) for row in rows}


def _load_candidates(conn: duckdb.DuckDBPyConnection) -> list[RepairCandidate]:
    columns = _table_columns(conn, "paper_trades")
    required = {"id", "market_id", "bracket", "status", "actual_bracket"}
    if not required.issubset(columns):
        return []

    event_slug_expr = "event_slug" if "event_slug" in columns else "NULL"
    period_label_expr = "period_label" if "period_label" in columns else "''"
    rows = conn.execute(
        f"""
        SELECT id, market_id, {event_slug_expr} AS event_slug, bracket,
               {period_label_expr} AS period_label
        FROM paper_trades
        WHERE status = 'resolved'
          AND actual_bracket IS NULL
        ORDER BY period_label, market_id, id
        """
    ).fetchall()

    return [
        RepairCandidate(
            id=str(row[0]),
            market_id=str(row[1]),
            event_slug=str(row[2]) if row[2] else None,
            bracket=str(row[3]),
            period_label=str(row[4] or ""),
        )
        for row in rows
    ]


async def _resolve_slug(
    candidate: RepairCandidate,
    market_cache: dict[str, PolymarketMarket | None],
) -> tuple[str | None, str | None]:
    if candidate.event_slug:
        return candidate.event_slug, "stored"

    if candidate.market_id not in market_cache:
        market_cache[candidate.market_id] = await fetch_market_by_id(candidate.market_id)
    market = market_cache[candidate.market_id]
    if market is None or not market.slug:
        return None, None
    return market.slug, "market_lookup"


async def build_repair_plan(conn: duckdb.DuckDBPyConnection) -> RepairResult:
    candidates = _load_candidates(conn)
    proposals: list[RepairProposal] = []
    skips: list[RepairSkip] = []
    market_cache: dict[str, PolymarketMarket | None] = {}
    actual_cache: dict[str, str | None] = {}

    for candidate in candidates:
        try:
            slug, slug_source = await _resolve_slug(candidate, market_cache)
        except Exception as exc:
            skips.append(
                RepairSkip(
                    trade_id=candidate.id,
                    market_id=candidate.market_id,
                    period_label=candidate.period_label,
                    reason=f"market_lookup_failed:{type(exc).__name__}",
                )
            )
            continue
        if not slug or not slug_source:
            skips.append(
                RepairSkip(
                    trade_id=candidate.id,
                    market_id=candidate.market_id,
                    period_label=candidate.period_label,
                    reason="missing_event_slug",
                )
            )
            continue

        if slug not in actual_cache:
            actual_cache[slug] = await fetch_event_actual_bracket(slug)
        actual_bracket = actual_cache[slug]
        if not actual_bracket:
            skips.append(
                RepairSkip(
                    trade_id=candidate.id,
                    market_id=candidate.market_id,
                    period_label=candidate.period_label,
                    reason="event_actual_not_found",
                )
            )
            continue

        proposals.append(
            RepairProposal(
                trade_id=candidate.id,
                market_id=candidate.market_id,
                period_label=candidate.period_label,
                old_event_slug=candidate.event_slug,
                event_slug=slug,
                actual_bracket=actual_bracket,
                slug_source=slug_source,
            )
        )

    return RepairResult(
        candidates=len(candidates),
        proposed=len(proposals),
        applied=0,
        skipped=len(skips),
        proposals=tuple(proposals),
        skips=tuple(skips),
    )


def apply_repair_plan(
    conn: duckdb.DuckDBPyConnection,
    proposals: tuple[RepairProposal, ...],
) -> int:
    if not proposals:
        return 0

    columns = _table_columns(conn, "paper_trades")
    if "event_slug" not in columns:
        conn.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS event_slug VARCHAR DEFAULT NULL")

    applied = 0
    for proposal in proposals:
        target = conn.execute(
            """
            SELECT 1
            FROM paper_trades
            WHERE id = ?
              AND status = 'resolved'
              AND actual_bracket IS NULL
            """,
            [proposal.trade_id],
        ).fetchone()
        if target is None:
            continue

        conn.execute(
            """
            UPDATE paper_trades
            SET actual_bracket = ?,
                event_slug = COALESCE(event_slug, ?)
            WHERE id = ?
              AND status = 'resolved'
              AND actual_bracket IS NULL
            """,
            [proposal.actual_bracket, proposal.event_slug, proposal.trade_id],
        )
        applied += 1
    return applied


async def repair_actual_brackets(
    conn: duckdb.DuckDBPyConnection,
    *,
    apply: bool = False,
) -> RepairResult:
    plan = await build_repair_plan(conn)
    if not apply:
        return plan

    applied = apply_repair_plan(conn, plan.proposals)
    return RepairResult(
        candidates=plan.candidates,
        proposed=plan.proposed,
        applied=applied,
        skipped=plan.skipped,
        proposals=plan.proposals,
        skips=plan.skips,
    )


def _print_result(result: RepairResult, *, apply: bool) -> None:
    mode = "APPLY" if apply else "DRY RUN"
    print(f"REPAIR-01 actual_brackets {mode}")
    print(
        "candidates={candidates} proposed={proposed} applied={applied} skipped={skipped}".format(
            candidates=result.candidates,
            proposed=result.proposed,
            applied=result.applied,
            skipped=result.skipped,
        )
    )

    if result.proposals:
        print("\nProposals:")
        for proposal in result.proposals:
            print(
                "- trade={trade_id} market={market_id} period={period!r} "
                "actual={actual} event_slug={slug} source={source}".format(
                    trade_id=proposal.trade_id,
                    market_id=proposal.market_id,
                    period=proposal.period_label,
                    actual=proposal.actual_bracket,
                    slug=proposal.event_slug,
                    source=proposal.slug_source,
                )
            )

    if result.skips:
        print("\nSkipped:")
        for skip in result.skips:
            print(
                "- trade={trade_id} market={market_id} period={period!r} reason={reason}".format(
                    trade_id=skip.trade_id,
                    market_id=skip.market_id,
                    period=skip.period_label,
                    reason=skip.reason,
                )
            )

    if not apply and result.proposals:
        print("\nRun again with --apply to write these repairs.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        default=str(_db_path()),
        help="DuckDB path. Defaults to DUCKDB_PATH or data/polymarket.duckdb.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write proposed repairs. Without this flag the script is read-only.",
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return 2

    conn = duckdb.connect(str(db_path), read_only=not args.apply)
    try:
        result = asyncio.run(repair_actual_brackets(conn, apply=args.apply))
        _print_result(result, apply=args.apply)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
