"""Pure policy helpers for the real-money readiness gate.

The policy is deliberately independent from FastAPI and DuckDB so the money
gate can be tested without runtime state. It never authorizes automated order
placement.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

LockStatus = Literal["red", "yellow", "green"]
RealMoneyStatus = Literal["BLOCKED", "INTERNAL_READY", "UNLOCK_REVIEW", "APPROVED_TEST"]

PROCESS_DRY_RUN_TARGET = 5
SYSTEM_INTERNAL_READY_HOURS = 24.0
SYSTEM_UNLOCK_READY_HOURS = 48.0
SYSTEM_MAX_SCHEDULER_GAP_MINUTES = 30.0
EVIDENCE_A_ACTIONABLE_SIGNAL_TARGET = 20
EVIDENCE_A_PAPER_TRADE_TARGET = 10
EVIDENCE_B_RESOLVED_TRADE_TARGET = 50
EVIDENCE_B_FILL_METADATA_TARGET = 0.95

DRAFT_EXECUTION_TEST_LIMITS = {
    "max_per_trade": "min($5, 0.25% bankroll)",
    "max_total_exposure": "min($20, 1.0% bankroll)",
    "max_total_loss": "min($10, 0.5% bankroll)",
    "approval_status": "draft_requires_maksym_approval",
}


class LockResult(TypedDict):
    status: LockStatus
    label: str
    required: dict[str, int | float | bool | str]
    observed: dict[str, int | float | bool | str | None]
    blocking_reasons: list[str]


@dataclass(frozen=True)
class ReadinessInputs:
    dry_run_rehearsals: int = 0
    dry_run_required_fields: int = 0
    dry_run_completed_fields: int = 0
    continuous_collection_hours: float = 0.0
    scheduler_fresh: bool = False
    scheduler_run_count: int = 0
    max_scheduler_gap_minutes: float | None = None
    scheduler_error_count: int = 0
    quote_snapshots_total: int = 0
    quote_snapshots_missing_unexplained: int = 0
    actionable_signals: int = 0
    paper_trades: int = 0
    resolved_paper_trades: int = 0
    fill_metadata_completeness: float = 0.0
    evidence_b_positive: bool = False
    gemini_review_approved: bool = False
    maksym_approval_approved: bool = False


def _ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def _process_lock(inputs: ReadinessInputs) -> LockResult:
    completeness = _ratio(inputs.dry_run_completed_fields, inputs.dry_run_required_fields)
    blocking: list[str] = []
    if inputs.dry_run_rehearsals < PROCESS_DRY_RUN_TARGET:
        blocking.append("process_dry_runs_below_5")
    if completeness < 1.0:
        blocking.append("process_journal_fields_incomplete")

    return {
        "status": "green" if not blocking else "red",
        "label": "Process Lock",
        "required": {
            "dry_run_rehearsals": PROCESS_DRY_RUN_TARGET,
            "journal_completeness": 1.0,
        },
        "observed": {
            "dry_run_rehearsals": inputs.dry_run_rehearsals,
            "journal_completeness": round(completeness, 4),
        },
        "blocking_reasons": blocking,
    }


def _system_lock(inputs: ReadinessInputs) -> LockResult:
    blocking: list[str] = []
    if not inputs.scheduler_fresh:
        blocking.append("system_scheduler_not_fresh")
    if inputs.continuous_collection_hours < SYSTEM_UNLOCK_READY_HOURS:
        blocking.append("system_collection_below_48h")
    if inputs.scheduler_run_count < 2:
        blocking.append("system_scheduler_cadence_unproven")
    elif inputs.max_scheduler_gap_minutes is None:
        blocking.append("system_scheduler_cadence_unproven")
    elif inputs.max_scheduler_gap_minutes > SYSTEM_MAX_SCHEDULER_GAP_MINUTES:
        blocking.append("system_scheduler_gap_above_30m")
    if inputs.scheduler_error_count > 0:
        blocking.append("system_scheduler_errors_present")
    if inputs.quote_snapshots_total <= 0:
        blocking.append("system_quote_snapshots_missing")
    if inputs.quote_snapshots_missing_unexplained > 0:
        blocking.append("system_unexplained_quote_snapshot_gaps")

    if not blocking:
        status: LockStatus = "green"
    elif (
        inputs.scheduler_fresh
        and inputs.continuous_collection_hours >= SYSTEM_INTERNAL_READY_HOURS
        and inputs.scheduler_run_count >= 2
        and inputs.max_scheduler_gap_minutes is not None
        and inputs.max_scheduler_gap_minutes <= SYSTEM_MAX_SCHEDULER_GAP_MINUTES
        and inputs.scheduler_error_count == 0
        and inputs.quote_snapshots_total > 0
        and inputs.quote_snapshots_missing_unexplained == 0
    ):
        status = "yellow"
    else:
        status = "red"

    return {
        "status": status,
        "label": "System Lock",
        "required": {
            "internal_ready_hours": SYSTEM_INTERNAL_READY_HOURS,
            "unlock_ready_hours": SYSTEM_UNLOCK_READY_HOURS,
            "scheduler_fresh": True,
            "max_scheduler_gap_minutes": SYSTEM_MAX_SCHEDULER_GAP_MINUTES,
            "scheduler_errors": 0,
            "quote_snapshots_total_min": 1,
            "unexplained_quote_gaps": 0,
        },
        "observed": {
            "continuous_collection_hours": round(inputs.continuous_collection_hours, 4),
            "scheduler_fresh": inputs.scheduler_fresh,
            "scheduler_run_count": inputs.scheduler_run_count,
            "max_scheduler_gap_minutes": (
                round(inputs.max_scheduler_gap_minutes, 4)
                if inputs.max_scheduler_gap_minutes is not None
                else None
            ),
            "scheduler_error_count": inputs.scheduler_error_count,
            "quote_snapshots_total": inputs.quote_snapshots_total,
            "quote_snapshots_missing_unexplained": inputs.quote_snapshots_missing_unexplained,
        },
        "blocking_reasons": blocking,
    }


def _evidence_a_lock(inputs: ReadinessInputs) -> LockResult:
    blocking: list[str] = []
    if inputs.actionable_signals < EVIDENCE_A_ACTIONABLE_SIGNAL_TARGET:
        blocking.append("evidence_a_actionable_signals_below_20")
    if inputs.paper_trades < EVIDENCE_A_PAPER_TRADE_TARGET:
        blocking.append("evidence_a_paper_trades_below_10")
    if inputs.quote_snapshots_missing_unexplained > 0:
        blocking.append("evidence_a_unexplained_quote_snapshot_gaps")

    return {
        "status": "green" if not blocking else "red",
        "label": "Evidence Lock A",
        "required": {
            "actionable_signals": EVIDENCE_A_ACTIONABLE_SIGNAL_TARGET,
            "paper_trades": EVIDENCE_A_PAPER_TRADE_TARGET,
            "unexplained_quote_gaps": 0,
        },
        "observed": {
            "actionable_signals": inputs.actionable_signals,
            "paper_trades": inputs.paper_trades,
            "quote_snapshots_missing_unexplained": inputs.quote_snapshots_missing_unexplained,
        },
        "blocking_reasons": blocking,
    }


def _evidence_b_lock(inputs: ReadinessInputs) -> LockResult:
    blocking: list[str] = []
    if inputs.resolved_paper_trades < EVIDENCE_B_RESOLVED_TRADE_TARGET:
        blocking.append("evidence_b_resolved_paper_trades_below_50")
    if inputs.fill_metadata_completeness < EVIDENCE_B_FILL_METADATA_TARGET:
        blocking.append("evidence_b_fill_metadata_below_95pct")
    if not inputs.evidence_b_positive:
        blocking.append("evidence_b_profitability_not_proven")

    return {
        "status": "green" if not blocking else "red",
        "label": "Evidence Lock B",
        "required": {
            "resolved_paper_trades": EVIDENCE_B_RESOLVED_TRADE_TARGET,
            "fill_metadata_completeness": EVIDENCE_B_FILL_METADATA_TARGET,
            "profitability_evidence_positive": True,
        },
        "observed": {
            "resolved_paper_trades": inputs.resolved_paper_trades,
            "fill_metadata_completeness": round(inputs.fill_metadata_completeness, 4),
            "profitability_evidence_positive": inputs.evidence_b_positive,
        },
        "blocking_reasons": blocking,
    }


def _review_lock(*, approved: bool, label: str, missing_reason: str) -> LockResult:
    return {
        "status": "green" if approved else "red",
        "label": label,
        "required": {"approved": True},
        "observed": {"approved": approved},
        "blocking_reasons": [] if approved else [missing_reason],
    }


def evaluate_readiness(inputs: ReadinessInputs) -> dict:
    locks = {
        "process": _process_lock(inputs),
        "system": _system_lock(inputs),
        "evidence_a": _evidence_a_lock(inputs),
        "evidence_b": _evidence_b_lock(inputs),
        "gemini_review": _review_lock(
            approved=inputs.gemini_review_approved,
            label="Gemini/math review",
            missing_reason="gemini_review_missing",
        ),
        "maksym_approval": _review_lock(
            approved=inputs.maksym_approval_approved,
            label="Maksym approval",
            missing_reason="maksym_approval_missing",
        ),
    }

    blocking_reasons: list[str] = []
    if locks["process"]["status"] != "green":
        blocking_reasons.append("process_lock_incomplete")
    if locks["system"]["status"] != "green":
        blocking_reasons.append("system_lock_incomplete")
    if locks["evidence_a"]["status"] != "green":
        blocking_reasons.append("evidence_lock_a_incomplete")
    if locks["evidence_b"]["status"] != "green":
        blocking_reasons.append("evidence_lock_b_incomplete")
    if locks["gemini_review"]["status"] != "green":
        blocking_reasons.append("gemini_review_missing")
    if locks["maksym_approval"]["status"] != "green":
        blocking_reasons.append("maksym_approval_missing")

    local_locks_green = all(
        locks[key]["status"] == "green"
        for key in ("process", "system", "evidence_a", "evidence_b")
    )
    review_locks_green = all(
        locks[key]["status"] == "green" for key in ("gemini_review", "maksym_approval")
    )

    if local_locks_green and review_locks_green:
        status: RealMoneyStatus = "APPROVED_TEST"
    elif local_locks_green:
        status = "UNLOCK_REVIEW"
    elif locks["system"]["status"] == "yellow":
        status = "INTERNAL_READY"
    else:
        status = "BLOCKED"

    warnings: list[str] = []
    if status == "APPROVED_TEST":
        warnings.append(
            "APPROVED_TEST permits only manual ultra-conservative execution testing; automated order placement remains disabled."
        )

    return {
        "real_money_status": status,
        "approved_mode": (
            "ultra_conservative_execution_test" if status == "APPROVED_TEST" else None
        ),
        "live_trading_allowed": False,
        "locks": locks,
        "draft_limits": DRAFT_EXECUTION_TEST_LIMITS,
        "blocking_reasons": blocking_reasons,
        "warnings": warnings,
    }
