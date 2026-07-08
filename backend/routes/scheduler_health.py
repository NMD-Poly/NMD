"""Scheduler run recording and health endpoints."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import duckdb
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from backend.db import (
    ensure_backup_runs_table,
    ensure_manual_execution_journal_table,
    ensure_scheduler_runs_table,
    ensure_signal_history_table,
    get_db,
)
from backend.routes import paper_trades

router = APIRouter()

HEALTHY = "healthy"
DEGRADED = "degraded"
STALE = "stale"


class SchedulerRunError(BaseModel):
    stage: str
    market_id: str | None = None
    message: str


class SchedulerRunCreate(BaseModel):
    collection_run_id: str | None = None
    dry_run: bool
    markets_seen: int
    signals_seen: int
    actionable: int
    paper_trades_written: int
    skipped_reasons: dict[str, int] = Field(default_factory=dict)
    errors: list[SchedulerRunError] = Field(default_factory=list)


class SchedulerRunRecord(BaseModel):
    status: str
    id: str
    recorded_at: str


class ManualExecutionJournalCreate(BaseModel):
    collection_run_id: str | None = None
    mode: str = "dry_run"
    market_id: str
    strategy_id: str = "count_signal_hold_to_resolution"
    entry_reason: str | None = None
    bracket: str
    direction: str
    signal_time: str
    p_final: float
    p_market: float
    edge: float
    quote_snapshot_id: str
    opened_at: str
    submitted_at: str
    simulated_filled_at: str
    latency_seconds: float
    intended_price: float
    fill_price: float
    slippage: float
    bankroll: float
    per_trade_cap: float
    exposure_cap: float
    loss_limit_status: str
    decision_reason: str
    blockers: str = "[]"
    missing_data_reasons: str = "[]"


class ManualExecutionJournalRecord(BaseModel):
    status: str
    id: str
    created_at: str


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


def _age_seconds(latest: datetime | None, now: datetime) -> float | None:
    if latest is None:
        return None
    return max(0.0, (now - latest).total_seconds())


def _fresh(age: float | None, max_age_seconds: int) -> bool:
    return age is not None and age <= max_age_seconds


def _load_json_dict(raw: object) -> dict[str, int]:
    if not raw:
        return {}
    parsed = json.loads(str(raw))
    return {str(key): int(value) for key, value in dict(parsed).items()}


def _load_errors(raw: object) -> list[dict[str, str | None]]:
    if not raw:
        return []
    parsed = json.loads(str(raw))
    errors: list[dict[str, str | None]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        errors.append(
            {
                "stage": str(item.get("stage") or "unknown"),
                "market_id": str(item["market_id"]) if item.get("market_id") else None,
                "message": str(item.get("message") or ""),
            }
        )
    return errors


def _get_paper_accounting_health(db: duckdb.DuckDBPyConnection) -> dict[str, float | int | bool]:
    paper_trades._ensure_tables(db)
    bankroll = paper_trades._get_bankroll(db)
    row = db.execute(
        """
        SELECT
            COALESCE(SUM(COALESCE(pnl, 0)), 0) AS total_pnl,
            COALESCE(SUM(CASE WHEN status = 'open' THEN size ELSE 0 END), 0) AS open_stakes,
            SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN status = 'resolved' THEN 1 ELSE 0 END) AS resolved_count
        FROM paper_trades
        """
    ).fetchone()
    total_pnl = float(row[0] or 0.0)
    open_stakes = float(row[1] or 0.0)
    open_count = int(row[2] or 0)
    resolved_count = int(row[3] or 0)
    expected_bankroll = paper_trades.DEFAULT_BANKROLL + total_pnl - open_stakes
    bankroll_delta = bankroll - expected_bankroll

    return {
        "bankroll_reconciled": abs(bankroll_delta) < 0.005,
        "paper_bankroll": round(bankroll, 2),
        "expected_bankroll": round(expected_bankroll, 2),
        "bankroll_delta": round(bankroll_delta, 2),
        "total_pnl": round(total_pnl, 2),
        "open_stakes": round(open_stakes, 2),
        "open_count": open_count,
        "resolved_count": resolved_count,
    }


@router.post("/scheduler-runs", response_model=SchedulerRunRecord)
def record_scheduler_run(
    body: SchedulerRunCreate,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> SchedulerRunRecord:
    ensure_scheduler_runs_table(db)
    run_id = body.collection_run_id or str(uuid.uuid4())
    recorded_at = datetime.now(timezone.utc)
    db.execute(
        """
        INSERT INTO scheduler_runs (
            id, recorded_at, dry_run, markets_seen, signals_seen, actionable,
            paper_trades_written, skipped_reasons, errors
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            run_id,
            recorded_at,
            body.dry_run,
            body.markets_seen,
            body.signals_seen,
            body.actionable,
            body.paper_trades_written,
            json.dumps(body.skipped_reasons, separators=(",", ":")),
            json.dumps([error.model_dump() for error in body.errors], separators=(",", ":")),
        ],
    )
    return SchedulerRunRecord(
        status="recorded",
        id=run_id,
        recorded_at=recorded_at.isoformat(),
    )


@router.post("/manual-execution-journal", response_model=ManualExecutionJournalRecord)
def record_manual_execution_journal(
    body: ManualExecutionJournalCreate,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> ManualExecutionJournalRecord:
    ensure_manual_execution_journal_table(db)
    journal_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc)
    db.execute(
        """
        INSERT INTO manual_execution_journal (
            id, collection_run_id, created_at, mode, market_id, strategy_id,
            entry_reason, bracket, direction, signal_time, p_final, p_market,
            edge, quote_snapshot_id, opened_at, submitted_at, simulated_filled_at,
            latency_seconds, intended_price, fill_price, slippage, bankroll,
            per_trade_cap, exposure_cap, loss_limit_status, decision_reason,
            blockers, missing_data_reasons
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            journal_id,
            body.collection_run_id,
            created_at,
            body.mode,
            body.market_id,
            body.strategy_id,
            body.entry_reason,
            body.bracket,
            body.direction,
            body.signal_time,
            body.p_final,
            body.p_market,
            body.edge,
            body.quote_snapshot_id,
            body.opened_at,
            body.submitted_at,
            body.simulated_filled_at,
            body.latency_seconds,
            body.intended_price,
            body.fill_price,
            body.slippage,
            body.bankroll,
            body.per_trade_cap,
            body.exposure_cap,
            body.loss_limit_status,
            body.decision_reason,
            body.blockers,
            body.missing_data_reasons,
        ],
    )
    return ManualExecutionJournalRecord(
        status="recorded",
        id=journal_id,
        created_at=created_at.isoformat(),
    )


@router.get("/scheduler-health")
def get_scheduler_health(
    max_signal_age_minutes: int = Query(30, ge=1, le=1440),
    max_scheduler_age_minutes: int = Query(30, ge=1, le=1440),
    max_backup_age_minutes: int = Query(1440, ge=1, le=10080),
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> dict:
    ensure_signal_history_table(db)
    ensure_scheduler_runs_table(db)
    ensure_backup_runs_table(db)
    now = datetime.now(timezone.utc)
    max_signal_age_seconds = max_signal_age_minutes * 60
    max_scheduler_age_seconds = max_scheduler_age_minutes * 60
    max_backup_age_seconds = max_backup_age_minutes * 60

    signal_latest_row = db.execute(
        "SELECT MAX(recorded_at), COUNT(*) FROM signal_history"
    ).fetchone()
    latest_signal_at = _as_utc(signal_latest_row[0]) if signal_latest_row else None
    signal_age = _age_seconds(latest_signal_at, now)
    signal_fresh = _fresh(signal_age, max_signal_age_seconds)
    paper_accounting = _get_paper_accounting_health(db)
    paper_accounting_reconciled = bool(paper_accounting["bankroll_reconciled"])

    scheduler_row = db.execute(
        """
        SELECT recorded_at, dry_run, markets_seen, signals_seen, actionable,
               paper_trades_written, skipped_reasons, errors
        FROM scheduler_runs
        ORDER BY recorded_at DESC
        LIMIT 1
        """
    ).fetchone()

    latest_run_at = _as_utc(scheduler_row[0]) if scheduler_row else None
    scheduler_age = _age_seconds(latest_run_at, now)
    scheduler_fresh = _fresh(scheduler_age, max_scheduler_age_seconds)
    skipped_reasons = _load_json_dict(scheduler_row[6]) if scheduler_row else {}
    errors = _load_errors(scheduler_row[7]) if scheduler_row else []

    backup_row = db.execute(
        """
        SELECT recorded_at, path, size_bytes
        FROM backup_runs
        ORDER BY recorded_at DESC
        LIMIT 1
        """
    ).fetchone()
    latest_backup_at = _as_utc(backup_row[0]) if backup_row else None
    backup_age = _age_seconds(latest_backup_at, now)
    backup_fresh = _fresh(backup_age, max_backup_age_seconds)

    if scheduler_fresh and signal_fresh and backup_fresh and not errors and paper_accounting_reconciled:
        status = HEALTHY
    elif scheduler_row is None or not scheduler_fresh:
        status = STALE
    else:
        status = DEGRADED

    return {
        "status": status,
        "signal_history": {
            "latest_recorded_at": latest_signal_at.isoformat() if latest_signal_at else None,
            "age_seconds": signal_age,
            "fresh": signal_fresh,
            "row_count": int(signal_latest_row[1]) if signal_latest_row else 0,
            "max_age_seconds": max_signal_age_seconds,
        },
        "scheduler": {
            "latest_run_at": latest_run_at.isoformat() if latest_run_at else None,
            "age_seconds": scheduler_age,
            "fresh": scheduler_fresh,
            "max_age_seconds": max_scheduler_age_seconds,
            "dry_run": bool(scheduler_row[1]) if scheduler_row else None,
            "markets_seen": int(scheduler_row[2]) if scheduler_row else 0,
            "signals_seen": int(scheduler_row[3]) if scheduler_row else 0,
            "actionable": int(scheduler_row[4]) if scheduler_row else 0,
            "paper_trades_written": int(scheduler_row[5]) if scheduler_row else 0,
            "skipped_reasons": skipped_reasons,
            "error_count": len(errors),
            "errors": errors,
        },
        "backup": {
            "latest_recorded_at": latest_backup_at.isoformat() if latest_backup_at else None,
            "age_seconds": backup_age,
            "fresh": backup_fresh,
            "max_age_seconds": max_backup_age_seconds,
            "path": str(backup_row[1]) if backup_row else None,
            "size_bytes": int(backup_row[2]) if backup_row else 0,
        },
        "paper_accounting": paper_accounting,
    }
