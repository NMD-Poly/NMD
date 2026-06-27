"""Read-only real-money readiness gate endpoint."""

from __future__ import annotations

import os
import json
from dataclasses import asdict
from datetime import datetime, timezone

import duckdb
from fastapi import APIRouter, Depends

from backend.db import (
    ensure_manual_execution_journal_table,
    ensure_scheduler_runs_table,
    ensure_signal_history_table,
    ensure_signal_quote_snapshots_table,
    get_db,
)
from backend.engine import executor
from backend.engine.manual_execution_journal import (
    MANDATORY_DRY_RUN_FIELDS,
    journal_completeness,
)
from backend.engine.readiness_policy import ReadinessInputs, evaluate_readiness
from backend.routes import paper_trades
from backend.scripts.evaluate_gonogo import (
    GoNoGoResult,
    evaluate_samples,
    load_samples_from_connection,
)

router = APIRouter()

LIVE_TRADING_APPROVAL_ENV = "LIVE_TRADING_APPROVED"
GEMINI_REVIEW_ENV = "GEMINI_READINESS_REVIEW_APPROVED"
RISK_LIMIT_ENV_VARS = {
    "max_position_usd": "LIVE_MAX_POSITION_USD",
    "max_daily_loss_usd": "LIVE_MAX_DAILY_LOSS_USD",
    "max_open_exposure_usd": "LIVE_MAX_OPEN_EXPOSURE_USD",
    "max_position_bankroll_fraction": "LIVE_MAX_POSITION_BANKROLL_FRACTION",
}


def _approval_env_enabled(env_var: str) -> bool:
    value = os.getenv(env_var, "").strip().lower()
    return value in {"1", "true", "yes", "approved"}


def _explicit_live_trading_approval() -> bool:
    return _approval_env_enabled(LIVE_TRADING_APPROVAL_ENV)


def _explicit_gemini_review_approval() -> bool:
    return _approval_env_enabled(GEMINI_REVIEW_ENV)


def _load_risk_limits() -> dict[str, bool | float | list[str]]:
    values: dict[str, float] = {}
    missing: list[str] = []
    invalid: list[str] = []

    for field, env_var in RISK_LIMIT_ENV_VARS.items():
        raw_value = os.getenv(env_var, "").strip()
        if not raw_value:
            missing.append(env_var)
            continue
        try:
            value = float(raw_value)
        except ValueError:
            invalid.append(env_var)
            continue
        if value <= 0:
            invalid.append(env_var)
            continue
        values[field] = value

    fraction = values.get("max_position_bankroll_fraction")
    if fraction is not None and not 0.0 < fraction <= 1.0:
        invalid.append(RISK_LIMIT_ENV_VARS["max_position_bankroll_fraction"])

    return {
        "configured": not missing and not invalid,
        "max_position_usd": values.get("max_position_usd"),
        "max_daily_loss_usd": values.get("max_daily_loss_usd"),
        "max_open_exposure_usd": values.get("max_open_exposure_usd"),
        "max_position_bankroll_fraction": values.get("max_position_bankroll_fraction"),
        "missing": missing,
        "invalid": sorted(set(invalid)),
    }


def _as_utc(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _count_table(db: duckdb.DuckDBPyConnection, table: str) -> int:
    try:
        return int(db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] or 0)
    except duckdb.Error:
        return 0


def _count_where(db: duckdb.DuckDBPyConnection, table: str, where_sql: str) -> int:
    try:
        row = db.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where_sql}').fetchone()
    except duckdb.Error:
        return 0
    return int(row[0] or 0)


def _scheduler_error_count(raw: object) -> int:
    if not raw:
        return 0
    try:
        parsed = json.loads(str(raw))
    except json.JSONDecodeError:
        return 1
    if isinstance(parsed, list):
        return len(parsed)
    if isinstance(parsed, dict):
        return len(parsed)
    return 1 if parsed else 0


def _scheduler_collection_profile(db: duckdb.DuckDBPyConnection) -> dict:
    try:
        rows = db.execute(
            """
            SELECT recorded_at, errors
            FROM scheduler_runs
            ORDER BY recorded_at
            """
        ).fetchall()
    except duckdb.Error:
        return {
            "run_count": 0,
            "continuous_collection_hours": 0.0,
            "max_gap_minutes": None,
            "error_count": 0,
        }

    recorded = [_as_utc(row[0]) for row in rows]
    recorded = [value for value in recorded if value is not None]
    if not recorded:
        collection_hours = 0.0
        max_gap_minutes = None
    else:
        collection_hours = max(0.0, (recorded[-1] - recorded[0]).total_seconds() / 3600.0)
        gaps = [
            (current - previous).total_seconds() / 60.0
            for previous, current in zip(recorded, recorded[1:], strict=False)
        ]
        max_gap_minutes = max(gaps) if gaps else None

    return {
        "run_count": len(recorded),
        "continuous_collection_hours": collection_hours,
        "max_gap_minutes": max_gap_minutes,
        "error_count": sum(_scheduler_error_count(row[1]) for row in rows),
    }


def _scheduler_fresh(db: duckdb.DuckDBPyConnection, max_age_minutes: int = 30) -> bool:
    try:
        row = db.execute("SELECT MAX(recorded_at) FROM scheduler_runs").fetchone()
    except duckdb.Error:
        return False
    latest = _as_utc(row[0]) if row else None
    if latest is None:
        return False
    return (datetime.now(timezone.utc) - latest).total_seconds() <= max_age_minutes * 60


_ACCEPTABLE_MISSING_QUOTE_REASONS = (
    "book_empty",
    "book_unavailable",
    "market_closed",
    "market_inactive",
    "missing_token_id",
    "not_tradable",
    "orders_closed",
)
_ACCEPTABLE_MISSING_QUOTE_REASONS_SQL = ", ".join(
    f"'{reason}'" for reason in _ACCEPTABLE_MISSING_QUOTE_REASONS
)
_ACCEPTABLE_QUOTE_EVIDENCE_SQL = f"""
(
    quote.status = 'ok'
    OR (
        quote.missing_reason IN ({_ACCEPTABLE_MISSING_QUOTE_REASONS_SQL})
    )
)
"""


def _quote_snapshot_gap_profile(db: duckdb.DuckDBPyConnection) -> dict[str, object]:
    try:
        first_quote_row = db.execute(
            "SELECT MIN(signal_recorded_at) FROM signal_quote_snapshots"
        ).fetchone()
    except duckdb.Error:
        actionable = _count_where(db, "signal_history", "is_actionable IS TRUE")
        return {
            "missing_unexplained": actionable,
            "legacy_uninstrumented": 0,
            "missing_by_reason": {},
        }

    first_quote_at = _as_utc(first_quote_row[0]) if first_quote_row else None
    if first_quote_at is None:
        actionable = _count_where(db, "signal_history", "is_actionable IS TRUE")
        return {
            "missing_unexplained": actionable,
            "legacy_uninstrumented": 0,
            "missing_by_reason": {},
        }

    try:
        gap_row = db.execute(
            f"""
            WITH gaps AS (
                SELECT history.recorded_at
                FROM signal_history AS history
                WHERE history.is_actionable IS TRUE
                  AND NOT EXISTS (
                      SELECT 1
                      FROM signal_quote_snapshots AS quote
                      WHERE quote.market_id = history.market_id
                        AND quote.bracket = history.bracket
                        AND quote.signal_recorded_at = history.recorded_at
                        AND {_ACCEPTABLE_QUOTE_EVIDENCE_SQL}
                  )
            )
            SELECT
                SUM(CASE WHEN recorded_at < ? THEN 1 ELSE 0 END) AS legacy_uninstrumented,
                SUM(CASE WHEN recorded_at >= ? THEN 1 ELSE 0 END) AS missing_unexplained
            FROM gaps
            """,
            [first_quote_at, first_quote_at],
        ).fetchone()
    except duckdb.Error:
        actionable = _count_where(db, "signal_history", "is_actionable IS TRUE")
        return {
            "missing_unexplained": actionable,
            "legacy_uninstrumented": 0,
            "missing_by_reason": {},
        }

    try:
        reason_rows = db.execute(
            """
            SELECT COALESCE(NULLIF(missing_reason, ''), '<empty>') AS reason, COUNT(*)
            FROM signal_quote_snapshots
            WHERE status <> 'ok'
            GROUP BY reason
            ORDER BY COUNT(*) DESC, reason
            """
        ).fetchall()
    except duckdb.Error:
        reason_rows = []

    return {
        "missing_unexplained": int((gap_row[1] if gap_row else 0) or 0),
        "legacy_uninstrumented": int((gap_row[0] if gap_row else 0) or 0),
        "missing_by_reason": {str(reason): int(count or 0) for reason, count in reason_rows},
    }


def _load_dry_run_journal_rows(db: duckdb.DuckDBPyConnection) -> list[dict[str, object]]:
    ensure_manual_execution_journal_table(db)
    rows = db.execute(
        """
        SELECT
            market_id, bracket, direction, signal_time, p_final, p_market, edge,
            quote_snapshot_id, opened_at, submitted_at, simulated_filled_at,
            latency_seconds, intended_price, fill_price, slippage, bankroll,
            per_trade_cap, exposure_cap, loss_limit_status, decision_reason,
            blockers, missing_data_reasons
        FROM manual_execution_journal
        WHERE mode = 'dry_run'
        """
    ).fetchall()
    return [dict(zip(MANDATORY_DRY_RUN_FIELDS, row, strict=True)) for row in rows]


def _load_gate_inputs(
    db: duckdb.DuckDBPyConnection,
    go_nogo: GoNoGoResult,
) -> tuple[ReadinessInputs, dict]:
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    ensure_scheduler_runs_table(db)
    paper_trades._ensure_tables(db)

    journal = journal_completeness(_load_dry_run_journal_rows(db))
    scheduler_profile = _scheduler_collection_profile(db)
    actionable_signals = _count_where(db, "signal_history", "is_actionable IS TRUE")
    paper_trade_count = _count_table(db, "paper_trades")
    resolved_paper_trade_count = _count_where(db, "paper_trades", "status = 'resolved'")
    quote_total = _count_table(db, "signal_quote_snapshots")
    quote_gap_profile = _quote_snapshot_gap_profile(db)
    quote_missing_unexplained = int(quote_gap_profile["missing_unexplained"])
    scheduler_fresh = _scheduler_fresh(db)
    collection_hours = float(scheduler_profile["continuous_collection_hours"])
    max_gap_minutes = scheduler_profile["max_gap_minutes"]

    inputs = ReadinessInputs(
        dry_run_rehearsals=int(journal["dry_run_rehearsals"]),
        dry_run_required_fields=int(journal["required_fields"]),
        dry_run_completed_fields=int(journal["completed_fields"]),
        continuous_collection_hours=collection_hours,
        scheduler_fresh=scheduler_fresh,
        scheduler_run_count=int(scheduler_profile["run_count"]),
        max_scheduler_gap_minutes=(
            float(max_gap_minutes) if max_gap_minutes is not None else None
        ),
        scheduler_error_count=int(scheduler_profile["error_count"]),
        quote_snapshots_total=quote_total,
        quote_snapshots_missing_unexplained=quote_missing_unexplained,
        actionable_signals=actionable_signals,
        paper_trades=paper_trade_count,
        resolved_paper_trades=resolved_paper_trade_count,
        fill_metadata_completeness=float(go_nogo.execution_completeness),
        evidence_b_positive=go_nogo.is_go,
        gemini_review_approved=_explicit_gemini_review_approval(),
        maksym_approval_approved=_explicit_live_trading_approval(),
    )
    evidence = {
        "actionable_signals": actionable_signals,
        "paper_trades": paper_trade_count,
        "resolved_paper_trades": resolved_paper_trade_count,
        "fill_metadata_completeness": go_nogo.execution_completeness,
        "evidence_b_positive": go_nogo.is_go,
        "quote_snapshots_total": quote_total,
        "quote_snapshots_missing_unexplained": quote_missing_unexplained,
        "quote_snapshots_legacy_uninstrumented": quote_gap_profile[
            "legacy_uninstrumented"
        ],
        "quote_snapshots_missing_by_reason": quote_gap_profile["missing_by_reason"],
        "scheduler_fresh": scheduler_fresh,
        "scheduler_run_count": scheduler_profile["run_count"],
        "scheduler_max_gap_minutes": (
            round(float(max_gap_minutes), 4) if max_gap_minutes is not None else None
        ),
        "scheduler_error_count": scheduler_profile["error_count"],
        "continuous_collection_hours": round(collection_hours, 4),
        "dry_run_rehearsals": journal["dry_run_rehearsals"],
        "dry_run_journal_completeness": journal["completeness"],
        "dry_run_missing_fields": journal["missing_fields"],
    }
    return inputs, evidence


@router.get("/admin/trading-readiness")
def get_trading_readiness(db: duckdb.DuckDBPyConnection = Depends(get_db)) -> dict:
    samples = load_samples_from_connection(db)
    go_nogo = evaluate_samples(samples)
    explicit_approval = _explicit_live_trading_approval()
    gemini_review = _explicit_gemini_review_approval()
    risk_limits = _load_risk_limits()
    execution_mode = os.getenv("EXECUTION_MODE", "MANUAL").strip().upper() or "MANUAL"
    executor_available = executor.is_live_execution_available()
    inputs, evidence = _load_gate_inputs(db, go_nogo)
    gate = evaluate_readiness(inputs)

    return {
        **gate,
        "evidence": {
            **evidence,
            "go_nogo": asdict(go_nogo),
        },
        "approval": {
            "maksym_approval": explicit_approval,
            "maksym_approval_env_var": LIVE_TRADING_APPROVAL_ENV,
            "gemini_review": gemini_review,
            "gemini_review_env_var": GEMINI_REVIEW_ENV,
        },
        "risk_limits": risk_limits,
        "execution": {
            "mode": execution_mode,
            "auto_mode": execution_mode == "AUTO",
            "executor_available": executor_available,
            "auto_order_placement_enabled": False,
        },
        "safety": {
            "invariants": [
                "automated_order_placement_disabled",
                "manual_ultra_conservative_execution_test_only",
                "endpoint_cannot_authorize_money_without_external_review",
            ]
        },
    }
