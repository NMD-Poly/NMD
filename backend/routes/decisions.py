"""Decisions endpoint: log BUY/SKIP intent and track P&L."""

import logging
import uuid
from datetime import datetime, timezone

import duckdb
from fastapi import APIRouter, Depends, HTTPException

from backend.db import get_db
from backend.models.schemas import DecisionRecord, DecisionRequest, DecisionResolve, DecisionSummary

logger = logging.getLogger(__name__)
router = APIRouter()

CALIBRATION_ALERT_THRESHOLD = 0.55
CALIBRATION_MIN_RESOLVED = 20


def _ensure_table(db: duckdb.DuckDBPyConnection) -> None:
    """Create decisions table if it doesn't exist (migration may not have run yet)."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS decisions (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            question TEXT,
            direction VARCHAR(10),
            p_model FLOAT,
            p_market FLOAT,
            ev_roi FLOAT,
            recommended_size FLOAT,
            actual_size FLOAT,
            decision VARCHAR(10),
            decided_at TIMESTAMP,
            resolved_yes BOOLEAN,
            pnl FLOAT,
            notes TEXT
        )
    """)


def _serialize_decision_row(row: tuple) -> DecisionRecord:
    """Convert a DuckDB decision row to the API response model."""
    decided_at = row[10].isoformat() if hasattr(row[10], "isoformat") else str(row[10])
    return DecisionRecord(
        id=row[0],
        market_id=row[1],
        question=row[2],
        direction=row[3],
        p_model=float(row[4]),
        p_market=float(row[5]),
        ev_roi=float(row[6]) if row[6] is not None else None,
        recommended_size=float(row[7]) if row[7] is not None else None,
        actual_size=float(row[8]) if row[8] is not None else None,
        decision=row[9],
        decided_at=decided_at,
        resolved_yes=row[11],
        pnl=float(row[12]) if row[12] is not None else None,
        notes=row[13],
    )


@router.post("/decisions")
def log_decision(
    body: DecisionRequest,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> dict:
    """Log a BUY or SKIP decision. Never executes any trade."""
    _ensure_table(db)
    decision_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    db.execute(
        """
        INSERT INTO decisions
          (id, market_id, question, direction, p_model, p_market,
           ev_roi, recommended_size, actual_size, decision, decided_at, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            decision_id, body.market_id, body.question, body.direction,
            body.p_model, body.p_market, body.ev_roi, body.recommended_size,
            body.actual_size, body.decision, now, body.notes,
        ],
    )
    return {"id": decision_id, "decision": body.decision, "decided_at": now}


@router.patch("/decisions/{decision_id}/resolve")
def resolve_decision(
    decision_id: str,
    body: DecisionResolve,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> dict:
    """Record the market outcome and actual P&L after a market closes."""
    _ensure_table(db)
    row = db.execute(
        "SELECT id FROM decisions WHERE id = ?", [decision_id]
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Decision {decision_id!r} not found")

    db.execute(
        "UPDATE decisions SET resolved_yes = ?, pnl = ? WHERE id = ?",
        [body.resolved_yes, body.pnl, decision_id],
    )
    return {"id": decision_id, "resolved_yes": body.resolved_yes, "pnl": body.pnl}


@router.get("/decisions/summary", response_model=DecisionSummary)
def get_summary(db: duckdb.DuckDBPyConnection = Depends(get_db)) -> DecisionSummary:
    """Return aggregate P&L stats for all BUY decisions."""
    _ensure_table(db)

    row = db.execute("""
        SELECT
            COUNT(*)                                                         AS total_buys,
            SUM(CASE WHEN resolved_yes IS NOT NULL THEN 1 ELSE 0 END)       AS resolved,
            SUM(CASE WHEN (resolved_yes = TRUE  AND direction IN ('YES', 'BUY'))
                      OR  (resolved_yes = FALSE AND direction = 'NO')
                     THEN 1 ELSE 0 END)                                      AS wins,
            SUM(COALESCE(pnl, 0))                                            AS total_pnl,
            AVG(ev_roi)                                                      AS avg_ev_roi
        FROM decisions
        WHERE decision = 'BUY'
    """).fetchone()

    total_buys = int(row[0] or 0)
    resolved = int(row[1] or 0)
    wins = int(row[2] or 0)
    losses = resolved - wins
    total_pnl = float(row[3] or 0.0)
    avg_ev_roi = float(row[4]) if row[4] is not None else None
    win_rate = (wins / resolved) if resolved > 0 else None

    # Calibration alert: check last 20 resolved BUYs
    calibration_alert = False
    if resolved >= CALIBRATION_MIN_RESOLVED:
        recent = db.execute("""
            SELECT
                SUM(CASE WHEN (resolved_yes = TRUE  AND direction IN ('YES', 'BUY'))
                          OR  (resolved_yes = FALSE AND direction = 'NO')
                         THEN 1 ELSE 0 END) * 1.0 / COUNT(*)
            FROM (
                SELECT resolved_yes, direction
                FROM decisions
                WHERE decision = 'BUY' AND resolved_yes IS NOT NULL
                ORDER BY decided_at DESC
                LIMIT 20
            )
        """).fetchone()
        if recent and recent[0] is not None and recent[0] < CALIBRATION_ALERT_THRESHOLD:
            calibration_alert = True

    recent_rows = db.execute("""
        SELECT
            id, market_id, question, direction, p_model, p_market,
            ev_roi, recommended_size, actual_size, decision, decided_at,
            resolved_yes, pnl, notes
        FROM decisions
        ORDER BY decided_at DESC
        LIMIT 20
    """).fetchall()

    return DecisionSummary(
        total_buys=total_buys,
        resolved=resolved,
        wins=wins,
        losses=losses,
        win_rate=round(win_rate, 3) if win_rate is not None else None,
        total_pnl=round(total_pnl, 2),
        avg_ev_roi=round(avg_ev_roi, 4) if avg_ev_roi is not None else None,
        calibration_alert=calibration_alert,
        recent_decisions=[_serialize_decision_row(row) for row in recent_rows],
    )


@router.get("/decisions/history")
def get_history(
    days: int = 30,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> list[dict]:
    """Return daily P&L series for charting (last N days of BUY decisions)."""
    _ensure_table(db)
    rows = db.execute("""
        SELECT
            CAST(decided_at AS DATE)  AS day,
            SUM(COALESCE(pnl, 0))     AS daily_pnl,
            COUNT(*)                  AS count
        FROM decisions
        WHERE decision = 'BUY'
          AND decided_at >= CURRENT_DATE - INTERVAL (?) DAY
        GROUP BY CAST(decided_at AS DATE)
        ORDER BY day ASC
    """, [days]).fetchall()

    return [{"day": str(r[0]), "pnl": round(float(r[1]), 2), "count": int(r[2])} for r in rows]
