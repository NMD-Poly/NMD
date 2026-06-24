# Real-Money Readiness Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first executable Real-Money Readiness Gate foundation so the app and backend always show real-money status as blocked until Process, System, Evidence, Gemini/math review, and Maksym approval all pass.

**Architecture:** Keep the gate read-only and policy-driven. Reuse the existing `/api/admin/trading-readiness` route as the backend owner, add a small pure policy module for deterministic lock evaluation, expose a compact UI panel, and keep Linear mutations as a separate explicit handoff step. Do not add order placement, wallet calls, new production dependencies, or trading-math changes.

**Tech Stack:** FastAPI, DuckDB, Pydantic-style response dictionaries, pytest/TestClient, React 18, TypeScript, TanStack Query, Vitest, Tailwind CSS.

---

## Scope Check

The approved design spans four parallel workstreams: Linear roadmap, backend evidence, manual execution process, and dashboard UI. This plan implements the first shippable foundation across those streams:

1. canonical gate policy in code;
2. backend readiness response aligned to the new lock model;
3. manual dry-run journal schema/completeness primitives;
4. dashboard readiness panel;
5. repository roadmap and Linear handoff template.

This plan does not run the 24h/48h collection windows, does not mutate Linear directly, and does not approve any real-money mode. Those are separate execution steps after this foundation is merged and reviewed.

## Implementation Review Update - 2026-06-24

The review hardening below is authoritative over older illustrative code
snippets later in this plan:

- System Lock must prove scheduler continuity, not just first/last timestamps:
  at least two scheduler rows, max scheduler gap `<= 30` minutes, latest run
  fresh, and zero recorded scheduler errors.
- Quote evidence must be complete per actionable signal. A signal is covered
  only when a matching `signal_quote_snapshots` row exists for
  `(market_id, bracket, signal_recorded_at)` with `status='ok'` or an explicit
  non-empty `missing_reason`; missing rows count as unexplained gaps.
- Evidence Lock A and System Lock must both block on unexplained actionable
  quote gaps.

## Context Snapshot

Linear: not mutated by this plan. Intended future structure is one roadmap document plus three parent tracks: Process Lock, System Lock, Evidence Lock.

Current relevant files:

- `docs/superpowers/specs/2026-06-24-real-money-readiness-gate-design.md` is the approved design source.
- `backend/routes/trading_readiness.py` already owns `/api/admin/trading-readiness`, but its current shape is AUTO-execution oriented and can report `live_trading_allowed=true` under mocked conditions. The new gate must prevent endpoint-only approval.
- `backend/routes/scheduler_health.py` already exposes scheduler freshness and paper-accounting diagnostics.
- `backend/db.py` already has `ensure_signal_quote_snapshots_table()` and `ensure_scheduler_runs_table()`.
- `backend/scripts/data_inventory_report.py` already profiles `signal_history`, `signal_quote_snapshots`, `paper_trades`, and `scheduler_runs`.
- `frontend/src/App.tsx` currently has `Signals` and `Paper` views.
- `frontend/src/api/client.ts` owns API types and client helpers.

Dirty-worktree risk:

- This repository currently has many uncommitted changes. Before executing, run `git status --short` and inspect the exact files touched by this plan.
- Do not revert, reformat, or overwrite unrelated changes.
- Do not commit unless Maksym explicitly asks after green validation.

Stop-points:

- Do not change `backend/engine/rate_model.py`, prior/pooling, Kelly, EV gates, execution formula, or automated order behavior.
- Do not add production dependencies.
- Do not read or print `.env`.
- Do not mutate Linear until Maksym explicitly approves Linear changes.
- Do not make any endpoint return real-money approval solely from local checks.

## File Structure

Create:

- `backend/engine/readiness_policy.py` - pure policy constants and lock evaluation helpers.
- `backend/tests/unit/test_readiness_policy.py` - unit tests for policy evaluation and draft limits.
- `backend/tests/integration/test_readiness_gate.py` - integration tests for the route response shape.
- `frontend/src/components/ReadinessGatePanel.tsx` - compact dashboard panel.
- `frontend/src/components/ReadinessGatePanel.test.tsx` - UI helper tests.
- `docs/tickets/REAL-MONEY-READINESS-ROADMAP.md` - repo-local source for the Linear roadmap.

Modify:

- `backend/routes/trading_readiness.py` - align the existing endpoint with Process/System/Evidence locks and explicit review requirements.
- `backend/main.py` - no route registration should be needed because `trading_readiness.router` is already included; only inspect this file during execution.
- `frontend/src/api/client.ts` - add readiness response types and `getTradingReadiness()`.
- `frontend/src/App.tsx` - add a `Readiness` view to the existing segmented control.
- `TDD.md` - add the readiness gate validation surface after implementation passes.
- `STATE.md` - update only if the implementation changes project status; keep this out of the first code task if not needed.

## Acceptance Contract

Primary signal:

- `GET /api/admin/trading-readiness` returns `real_money_status="BLOCKED"` by default and `live_trading_allowed=false` always until external review/approval is represented as satisfied.

Pass/fail criteria:

1. Backend response has lock rows for `process`, `system`, `evidence_a`, `evidence_b`, `gemini_review`, and `maksym_approval`.
2. The route never treats AUTO execution or mocked executor availability as sufficient real-money approval.
3. Process Lock reports 5 required dry-runs and 100% mandatory-field completeness.
4. System Lock distinguishes 24h internal readiness from 48h unlock readiness and blocks sparse scheduler rows, scheduler errors, and scheduler gaps above 30 minutes.
5. Evidence Lock A reports 20 actionable signals and 10 paper trades as execution-test criteria, and blocks when any actionable signal lacks quote evidence or an explicit missing-data reason.
6. UI panel shows `BLOCKED`, draft limits, lock rows, and blocking reasons without implying real-money is approved.
7. Docs include the Linear roadmap body and parent issue templates.

Validation:

- `PYTHONPATH=. python3 -m pytest backend/tests/unit/test_readiness_policy.py -q`
- `PYTHONPATH=. python3 -m pytest backend/tests/integration/test_readiness_gate.py backend/tests/integration/test_trading_readiness.py -q`
- `cd frontend && npm run test -- ReadinessGatePanel.test.tsx`
- `cd frontend && npm run typecheck`
- `rg -n "Real money status: BLOCKED|Process Lock|System Lock|Evidence Lock" docs/tickets/REAL-MONEY-READINESS-ROADMAP.md`

## Task 1: Add Canonical Readiness Policy

**Files:**

- Create: `backend/engine/readiness_policy.py`
- Create: `backend/tests/unit/test_readiness_policy.py`

- [ ] **Step 1: Write the failing policy tests**

Create `backend/tests/unit/test_readiness_policy.py`:

```python
from backend.engine.readiness_policy import (
    DRAFT_EXECUTION_TEST_LIMITS,
    ReadinessInputs,
    evaluate_readiness,
)


def test_readiness_is_blocked_by_default() -> None:
    result = evaluate_readiness(ReadinessInputs())

    assert result["real_money_status"] == "BLOCKED"
    assert result["live_trading_allowed"] is False
    assert "process_lock_incomplete" in result["blocking_reasons"]
    assert "system_lock_incomplete" in result["blocking_reasons"]
    assert "evidence_lock_a_incomplete" in result["blocking_reasons"]
    assert "gemini_review_missing" in result["blocking_reasons"]
    assert "maksym_approval_missing" in result["blocking_reasons"]


def test_all_local_locks_still_require_reviews_and_approval() -> None:
    result = evaluate_readiness(
        ReadinessInputs(
            dry_run_rehearsals=5,
            dry_run_required_fields=40,
            dry_run_completed_fields=40,
            continuous_collection_hours=48.0,
            scheduler_fresh=True,
            quote_snapshots_total=20,
            quote_snapshots_missing_unexplained=0,
            actionable_signals=20,
            paper_trades=10,
        )
    )

    assert result["real_money_status"] == "UNLOCK_REVIEW"
    assert result["live_trading_allowed"] is False
    assert result["locks"]["process"]["status"] == "green"
    assert result["locks"]["system"]["status"] == "green"
    assert result["locks"]["evidence_a"]["status"] == "green"
    assert result["locks"]["gemini_review"]["status"] == "red"
    assert result["locks"]["maksym_approval"]["status"] == "red"
    assert result["blocking_reasons"] == [
        "gemini_review_missing",
        "maksym_approval_missing",
    ]


def test_explicit_reviews_can_only_approve_execution_test_not_auto_trading() -> None:
    result = evaluate_readiness(
        ReadinessInputs(
            dry_run_rehearsals=5,
            dry_run_required_fields=40,
            dry_run_completed_fields=40,
            continuous_collection_hours=48.0,
            scheduler_fresh=True,
            quote_snapshots_total=20,
            quote_snapshots_missing_unexplained=0,
            actionable_signals=20,
            paper_trades=10,
            gemini_review_approved=True,
            maksym_approval_approved=True,
        )
    )

    assert result["real_money_status"] == "APPROVED_TEST"
    assert result["approved_mode"] == "ultra_conservative_execution_test"
    assert result["live_trading_allowed"] is False
    assert result["blocking_reasons"] == []
    assert result["warnings"] == [
        "APPROVED_TEST permits only manual ultra-conservative execution testing; automated order placement remains disabled."
    ]


def test_draft_limits_are_not_final_approval() -> None:
    assert DRAFT_EXECUTION_TEST_LIMITS == {
        "max_per_trade": "min($5, 0.25% bankroll)",
        "max_total_exposure": "min($20, 1.0% bankroll)",
        "max_total_loss": "min($10, 0.5% bankroll)",
        "approval_status": "draft_requires_maksym_approval",
    }
```

- [ ] **Step 2: Run the failing tests**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_readiness_policy.py -q
```

Expected: fail with `ModuleNotFoundError: No module named 'backend.engine.readiness_policy'`.

- [ ] **Step 3: Add the pure policy implementation**

Create `backend/engine/readiness_policy.py`:

```python
"""Pure policy helpers for the real-money readiness gate.

This module is deliberately independent from FastAPI and DuckDB so the money
gate can be tested without runtime state. It does not authorize automated order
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
    if inputs.quote_snapshots_missing_unexplained > 0:
        blocking.append("system_unexplained_quote_snapshot_gaps")
    if inputs.quote_snapshots_total <= 0:
        blocking.append("system_quote_snapshots_missing")

    if not blocking:
        status: LockStatus = "green"
    elif (
        inputs.scheduler_fresh
        and inputs.continuous_collection_hours >= SYSTEM_INTERNAL_READY_HOURS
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
            "unexplained_quote_gaps": 0,
        },
        "observed": {
            "continuous_collection_hours": round(inputs.continuous_collection_hours, 4),
            "scheduler_fresh": inputs.scheduler_fresh,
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


def _review_lock(
    *,
    approved: bool,
    label: str,
    missing_reason: str,
) -> LockResult:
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
    if locks["gemini_review"]["status"] != "green":
        blocking_reasons.append("gemini_review_missing")
    if locks["maksym_approval"]["status"] != "green":
        blocking_reasons.append("maksym_approval_missing")

    local_locks_green = all(
        locks[key]["status"] == "green" for key in ("process", "system", "evidence_a")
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

    warnings = []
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
```

- [ ] **Step 4: Run the policy tests**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_readiness_policy.py -q
```

Expected: pass.

## Task 2: Align The Backend Readiness Endpoint With The Gate

**Files:**

- Modify: `backend/routes/trading_readiness.py`
- Create: `backend/tests/integration/test_readiness_gate.py`
- Modify: `backend/tests/integration/test_trading_readiness.py`

- [ ] **Step 1: Write integration tests for the new route shape**

Create `backend/tests/integration/test_readiness_gate.py`:

```python
from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.db import get_db, ensure_signal_history_table, init_db
from backend.main import app
from backend.routes import paper_trades


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.delenv("LIVE_TRADING_APPROVED", raising=False)
    monkeypatch.delenv("GEMINI_READINESS_REVIEW_APPROVED", raising=False)
    db = init_db(":memory:")

    def override_get_db() -> duckdb.DuckDBPyConnection:
        return db

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_real_money_gate_is_blocked_by_default(client: TestClient) -> None:
    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["real_money_status"] == "BLOCKED"
    assert body["live_trading_allowed"] is False
    assert body["approved_mode"] is None
    assert body["locks"]["process"]["status"] == "red"
    assert body["locks"]["system"]["status"] == "red"
    assert body["locks"]["evidence_a"]["status"] == "red"
    assert body["locks"]["gemini_review"]["status"] == "red"
    assert body["locks"]["maksym_approval"]["status"] == "red"
    assert body["draft_limits"]["approval_status"] == "draft_requires_maksym_approval"


def test_existing_auto_execution_flags_do_not_authorize_real_money(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXECUTION_MODE", "AUTO")
    monkeypatch.setattr(
        "backend.routes.trading_readiness.executor.is_live_execution_available",
        lambda: True,
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["live_trading_allowed"] is False
    assert "automated_order_placement_disabled" in body["safety"]["invariants"]


def test_route_reports_evidence_counts_from_duckdb(client: TestClient) -> None:
    db = app.dependency_overrides[get_db]()
    ensure_signal_history_table(db)
    paper_trades._ensure_tables(db)
    db.execute(
        """
        INSERT INTO signal_history (
            market_id, bracket, recorded_at, p_model, p_market,
            tweets_so_far, is_actionable
        )
        VALUES
          ('m1', '40-65', '2026-06-24 00:00:00+00', 0.6, 0.4, 12, TRUE),
          ('m2', '66-90', '2026-06-24 00:05:00+00', 0.2, 0.5, 12, TRUE)
        """
    )
    db.execute(
        """
        INSERT INTO paper_trades (
            id, market_id, bracket, direction, entry_price, size,
            p_model, p_market, bankroll_before, status
        )
        VALUES
          ('p1', 'm1', '40-65', 'YES', 0.4, 5, 0.6, 0.4, 1000, 'open')
        """
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["evidence"]["actionable_signals"] == 2
    assert body["evidence"]["paper_trades"] == 1
```

- [ ] **Step 2: Run the failing integration test**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/integration/test_readiness_gate.py -q
```

Expected: fail because the route does not yet return `real_money_status`, `locks`, `draft_limits`, and `safety`.

- [ ] **Step 3: Refactor `backend/routes/trading_readiness.py`**

Replace the existing route body with code that keeps old diagnostic fields but uses `evaluate_readiness()` as the source of truth. Preserve imports already present when possible, then add:

```python
from datetime import datetime, timezone

from backend.db import (
    ensure_scheduler_runs_table,
    ensure_signal_history_table,
    ensure_signal_quote_snapshots_table,
)
from backend.engine.readiness_policy import ReadinessInputs, evaluate_readiness
```

Add helper functions:

```python
GEMINI_REVIEW_ENV = "GEMINI_READINESS_REVIEW_APPROVED"


def _explicit_gemini_review_approval() -> bool:
    value = os.getenv(GEMINI_REVIEW_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "approved"}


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
        return int(
            db.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where_sql}').fetchone()[0] or 0
        )
    except duckdb.Error:
        return 0


def _continuous_collection_hours(db: duckdb.DuckDBPyConnection) -> float:
    try:
        row = db.execute(
            """
            SELECT MIN(recorded_at), MAX(recorded_at)
            FROM scheduler_runs
            """
        ).fetchone()
    except duckdb.Error:
        return 0.0
    start = _as_utc(row[0]) if row else None
    end = _as_utc(row[1]) if row else None
    if start is None or end is None:
        return 0.0
    return max(0.0, (end - start).total_seconds() / 3600.0)


def _scheduler_fresh(db: duckdb.DuckDBPyConnection, max_age_minutes: int = 30) -> bool:
    try:
        row = db.execute("SELECT MAX(recorded_at) FROM scheduler_runs").fetchone()
    except duckdb.Error:
        return False
    latest = _as_utc(row[0]) if row else None
    if latest is None:
        return False
    return (datetime.now(timezone.utc) - latest).total_seconds() <= max_age_minutes * 60


def _load_gate_inputs(db: duckdb.DuckDBPyConnection) -> tuple[ReadinessInputs, dict]:
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    ensure_scheduler_runs_table(db)
    paper_trades._ensure_tables(db)

    actionable_signals = _count_where(db, "signal_history", "is_actionable IS TRUE")
    paper_trade_count = _count_table(db, "paper_trades")
    resolved_paper_trade_count = _count_where(db, "paper_trades", "status = 'resolved'")
    quote_total = _count_table(db, "signal_quote_snapshots")
    quote_missing_unexplained = _count_where(
        db,
        "signal_quote_snapshots",
        "status <> 'ok' AND (missing_reason IS NULL OR missing_reason = '')",
    )
    scheduler_fresh = _scheduler_fresh(db)
    collection_hours = _continuous_collection_hours(db)

    inputs = ReadinessInputs(
        dry_run_rehearsals=0,
        dry_run_required_fields=0,
        dry_run_completed_fields=0,
        continuous_collection_hours=collection_hours,
        scheduler_fresh=scheduler_fresh,
        quote_snapshots_total=quote_total,
        quote_snapshots_missing_unexplained=quote_missing_unexplained,
        actionable_signals=actionable_signals,
        paper_trades=paper_trade_count,
        resolved_paper_trades=resolved_paper_trade_count,
        fill_metadata_completeness=0.0,
        evidence_b_positive=False,
        gemini_review_approved=_explicit_gemini_review_approval(),
        maksym_approval_approved=_explicit_live_trading_approval(),
    )
    evidence = {
        "actionable_signals": actionable_signals,
        "paper_trades": paper_trade_count,
        "resolved_paper_trades": resolved_paper_trade_count,
        "quote_snapshots_total": quote_total,
        "quote_snapshots_missing_unexplained": quote_missing_unexplained,
        "scheduler_fresh": scheduler_fresh,
        "continuous_collection_hours": round(collection_hours, 4),
        "dry_run_journal_completeness": 0.0,
    }
    return inputs, evidence
```

Then rewrite `get_trading_readiness()` to:

```python
@router.get("/admin/trading-readiness")
def get_trading_readiness(db: duckdb.DuckDBPyConnection = Depends(get_db)) -> dict:
    samples = load_samples_from_connection(db)
    go_nogo = evaluate_samples(samples)
    explicit_approval = _explicit_live_trading_approval()
    gemini_review = _explicit_gemini_review_approval()
    risk_limits = _load_risk_limits()
    execution_mode = os.getenv("EXECUTION_MODE", "MANUAL").strip().upper() or "MANUAL"
    executor_available = executor.is_live_execution_available()
    inputs, evidence = _load_gate_inputs(db)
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
```

- [ ] **Step 4: Update old integration expectations**

Open `backend/tests/integration/test_trading_readiness.py` and change tests that expect `live_trading_allowed is True`. The strongest replacement assertion is:

```python
assert body["live_trading_allowed"] is False
assert body["execution"]["auto_order_placement_enabled"] is False
assert "automated_order_placement_disabled" in body["safety"]["invariants"]
```

Keep the old tests that assert blocked states, but update them to check `real_money_status` and `locks` instead of AUTO execution being the unlock condition.

- [ ] **Step 5: Run backend route validation**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/integration/test_readiness_gate.py backend/tests/integration/test_trading_readiness.py -q
```

Expected: pass.

## Task 3: Add Manual Dry-Run Journal Completeness Primitive

**Files:**

- Modify: `backend/db.py`
- Create: `backend/engine/manual_execution_journal.py`
- Create: `backend/tests/unit/test_manual_execution_journal.py`

- [ ] **Step 1: Write completeness tests**

Create `backend/tests/unit/test_manual_execution_journal.py`:

```python
from backend.engine.manual_execution_journal import (
    MANDATORY_DRY_RUN_FIELDS,
    journal_completeness,
)


def test_journal_completeness_requires_all_fields() -> None:
    rows = [
        {field: "filled" for field in MANDATORY_DRY_RUN_FIELDS},
        {field: "filled" for field in MANDATORY_DRY_RUN_FIELDS},
    ]
    rows[1]["fill_price"] = None

    result = journal_completeness(rows)

    assert result == {
        "dry_run_rehearsals": 2,
        "required_fields": len(MANDATORY_DRY_RUN_FIELDS) * 2,
        "completed_fields": len(MANDATORY_DRY_RUN_FIELDS) * 2 - 1,
        "completeness": round((len(MANDATORY_DRY_RUN_FIELDS) * 2 - 1) / (len(MANDATORY_DRY_RUN_FIELDS) * 2), 4),
        "missing_fields": {"fill_price": 1},
    }


def test_empty_journal_is_zero_complete() -> None:
    assert journal_completeness([]) == {
        "dry_run_rehearsals": 0,
        "required_fields": 0,
        "completed_fields": 0,
        "completeness": 0.0,
        "missing_fields": {},
    }
```

- [ ] **Step 2: Run failing test**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_manual_execution_journal.py -q
```

Expected: fail with missing module.

- [ ] **Step 3: Add the journal helper**

Create `backend/engine/manual_execution_journal.py`:

```python
"""Manual execution dry-run journal policy helpers."""

from __future__ import annotations

from collections import Counter
from typing import Mapping

MANDATORY_DRY_RUN_FIELDS = (
    "market_id",
    "bracket",
    "direction",
    "signal_time",
    "p_final",
    "p_market",
    "edge",
    "quote_snapshot_id",
    "opened_at",
    "submitted_at",
    "simulated_filled_at",
    "latency_seconds",
    "intended_price",
    "fill_price",
    "slippage",
    "bankroll",
    "per_trade_cap",
    "exposure_cap",
    "loss_limit_status",
    "decision_reason",
    "blockers",
    "missing_data_reasons",
)


def _field_complete(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return True


def journal_completeness(rows: list[Mapping[str, object]]) -> dict:
    if not rows:
        return {
            "dry_run_rehearsals": 0,
            "required_fields": 0,
            "completed_fields": 0,
            "completeness": 0.0,
            "missing_fields": {},
        }

    missing: Counter[str] = Counter()
    completed = 0
    for row in rows:
        for field in MANDATORY_DRY_RUN_FIELDS:
            if _field_complete(row.get(field)):
                completed += 1
            else:
                missing[field] += 1

    required = len(MANDATORY_DRY_RUN_FIELDS) * len(rows)
    return {
        "dry_run_rehearsals": len(rows),
        "required_fields": required,
        "completed_fields": completed,
        "completeness": round(completed / required, 4),
        "missing_fields": dict(sorted(missing.items())),
    }
```

- [ ] **Step 4: Add table helper for future journal persistence**

In `backend/db.py`, add near the other `ensure_*_table` helpers:

```python
def ensure_manual_execution_journal_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create the dry-run/manual execution journal table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS manual_execution_journal (
            id VARCHAR PRIMARY KEY,
            created_at TIMESTAMPTZ NOT NULL,
            mode TEXT NOT NULL,
            market_id TEXT NOT NULL,
            bracket TEXT NOT NULL,
            direction TEXT NOT NULL,
            signal_time TIMESTAMPTZ,
            p_final FLOAT,
            p_market FLOAT,
            edge FLOAT,
            quote_snapshot_id TEXT,
            opened_at TIMESTAMPTZ,
            submitted_at TIMESTAMPTZ,
            simulated_filled_at TIMESTAMPTZ,
            latency_seconds FLOAT,
            intended_price FLOAT,
            fill_price FLOAT,
            slippage FLOAT,
            bankroll FLOAT,
            per_trade_cap FLOAT,
            exposure_cap FLOAT,
            loss_limit_status TEXT,
            decision_reason TEXT,
            blockers TEXT,
            missing_data_reasons TEXT
        )
        """
    )
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="created_at")
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="signal_time")
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="opened_at")
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="submitted_at")
    _ensure_timestamptz_column(
        conn,
        table="manual_execution_journal",
        column="simulated_filled_at",
    )
```

- [ ] **Step 5: Run journal validation**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_manual_execution_journal.py -q
python3 -m py_compile backend/engine/manual_execution_journal.py backend/db.py
```

Expected: pass.

## Task 4: Wire Journal Completeness Into The Readiness Route

**Files:**

- Modify: `backend/routes/trading_readiness.py`
- Modify: `backend/tests/integration/test_readiness_gate.py`

- [ ] **Step 1: Add a route test for completed dry-run journal rows**

Append to `backend/tests/integration/test_readiness_gate.py`:

```python
def test_route_counts_complete_dry_run_journal_rows(client: TestClient) -> None:
    db = app.dependency_overrides[get_db]()
    db.execute(
        """
        CREATE TABLE manual_execution_journal (
            id VARCHAR,
            created_at TIMESTAMPTZ,
            mode TEXT,
            market_id TEXT,
            bracket TEXT,
            direction TEXT,
            signal_time TIMESTAMPTZ,
            p_final FLOAT,
            p_market FLOAT,
            edge FLOAT,
            quote_snapshot_id TEXT,
            opened_at TIMESTAMPTZ,
            submitted_at TIMESTAMPTZ,
            simulated_filled_at TIMESTAMPTZ,
            latency_seconds FLOAT,
            intended_price FLOAT,
            fill_price FLOAT,
            slippage FLOAT,
            bankroll FLOAT,
            per_trade_cap FLOAT,
            exposure_cap FLOAT,
            loss_limit_status TEXT,
            decision_reason TEXT,
            blockers TEXT,
            missing_data_reasons TEXT
        )
        """
    )
    for index in range(5):
        db.execute(
            """
            INSERT INTO manual_execution_journal VALUES (
                ?, '2026-06-24 00:00:00+00', 'dry_run', 'm1', '40-65', 'YES',
                '2026-06-24 00:00:00+00', 0.6, 0.4, 0.2, 'snap-1',
                '2026-06-24 00:01:00+00', '2026-06-24 00:02:00+00',
                '2026-06-24 00:03:00+00', 120, 0.4, 0.405, 0.005,
                1000, 5, 20, 'within_limit', 'dry-run rehearsal',
                '[]', '[]'
            )
            """,
            [f"journal-{index}"],
        )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["evidence"]["dry_run_journal_completeness"] == 1.0
    assert body["locks"]["process"]["observed"]["dry_run_rehearsals"] == 5
```

- [ ] **Step 2: Run the failing route test**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/integration/test_readiness_gate.py::test_route_counts_complete_dry_run_journal_rows -q
```

Expected: fail because `_load_gate_inputs()` still reports journal completeness as `0.0`.

- [ ] **Step 3: Load journal rows in `trading_readiness.py`**

Add imports:

```python
from backend.db import ensure_manual_execution_journal_table
from backend.engine.manual_execution_journal import MANDATORY_DRY_RUN_FIELDS, journal_completeness
```

Add helper:

```python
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
```

Then update `_load_gate_inputs()`:

```python
journal = journal_completeness(_load_dry_run_journal_rows(db))
```

Set these `ReadinessInputs` fields from `journal`:

```python
dry_run_rehearsals=int(journal["dry_run_rehearsals"]),
dry_run_required_fields=int(journal["required_fields"]),
dry_run_completed_fields=int(journal["completed_fields"]),
```

Set evidence:

```python
"dry_run_journal_completeness": journal["completeness"],
"dry_run_rehearsals": journal["dry_run_rehearsals"],
"dry_run_missing_fields": journal["missing_fields"],
```

- [ ] **Step 4: Run backend readiness validation**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_readiness_policy.py backend/tests/unit/test_manual_execution_journal.py backend/tests/integration/test_readiness_gate.py -q
```

Expected: pass.

## Task 5: Add Frontend API Types And Readiness Panel

**Files:**

- Modify: `frontend/src/api/client.ts`
- Create: `frontend/src/components/ReadinessGatePanel.tsx`
- Create: `frontend/src/components/ReadinessGatePanel.test.tsx`

- [ ] **Step 1: Add frontend type and helper test**

Create `frontend/src/components/ReadinessGatePanel.test.tsx`:

```tsx
import { describe, expect, it } from 'vitest';
import { readinessStatusTone, readinessSummary } from './ReadinessGatePanel';

describe('ReadinessGatePanel helpers', () => {
  it('keeps blocked status visually urgent', () => {
    expect(readinessStatusTone('BLOCKED')).toContain('text-danger');
  });

  it('summarizes lock counts without treating approved test as live trading', () => {
    const summary = readinessSummary({
      process: { status: 'green' },
      system: { status: 'green' },
      evidence_a: { status: 'green' },
      evidence_b: { status: 'red' },
      gemini_review: { status: 'red' },
      maksym_approval: { status: 'red' },
    });

    expect(summary).toBe('3/6 locks green');
  });
});
```

- [ ] **Step 2: Run the failing frontend test**

Run:

```bash
cd frontend && npm run test -- ReadinessGatePanel.test.tsx
```

Expected: fail because the component module does not exist.

- [ ] **Step 3: Add TypeScript API types**

In `frontend/src/api/client.ts`, add near other interfaces:

```ts
export type RealMoneyStatus = 'BLOCKED' | 'INTERNAL_READY' | 'UNLOCK_REVIEW' | 'APPROVED_TEST';
export type ReadinessLockStatus = 'red' | 'yellow' | 'green';

export interface ReadinessLock {
  status: ReadinessLockStatus;
  label: string;
  required: Record<string, number | string | boolean>;
  observed: Record<string, number | string | boolean | null>;
  blocking_reasons: string[];
}

export interface TradingReadiness {
  real_money_status: RealMoneyStatus;
  approved_mode: string | null;
  live_trading_allowed: boolean;
  locks: Record<string, ReadinessLock>;
  draft_limits: Record<string, string>;
  blocking_reasons: string[];
  warnings: string[];
  evidence: Record<string, unknown>;
  safety: {
    invariants: string[];
  };
}
```

Add method inside `PolymarketAPI`:

```ts
async getTradingReadiness(): Promise<TradingReadiness> {
  const response = await this.client.get('/admin/trading-readiness');
  return response.data;
}
```

- [ ] **Step 4: Add the panel component**

Create `frontend/src/components/ReadinessGatePanel.tsx`:

```tsx
import { useQuery } from '@tanstack/react-query';
import { api, RealMoneyStatus, ReadinessLock } from '../api/client';

export function readinessStatusTone(status: RealMoneyStatus): string {
  if (status === 'APPROVED_TEST') return 'text-mint border-mint/40 bg-mint/10';
  if (status === 'UNLOCK_REVIEW') return 'text-ultraviolet border-ultraviolet/40 bg-ultraviolet/10';
  if (status === 'INTERNAL_READY') return 'text-link-blue border-link-blue/40 bg-link-blue/10';
  return 'text-danger border-danger/40 bg-danger/10';
}

export function readinessSummary(locks: Record<string, Pick<ReadinessLock, 'status'>>): string {
  const values = Object.values(locks);
  const green = values.filter((lock) => lock.status === 'green').length;
  return `${green}/${values.length} locks green`;
}

function lockTone(status: ReadinessLock['status']): string {
  if (status === 'green') return 'text-mint';
  if (status === 'yellow') return 'text-link-blue';
  return 'text-danger';
}

function formatReason(reason: string): string {
  return reason.replaceAll('_', ' ');
}

export function ReadinessGatePanel() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['trading-readiness'],
    queryFn: () => api.getTradingReadiness(),
    refetchInterval: 60_000,
  });

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-gray-500">
        Loading readiness gate...
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="flex h-full items-center justify-center px-6 text-center text-sm text-danger">
        Readiness gate unavailable.
      </div>
    );
  }

  const locks = Object.entries(data.locks);

  return (
    <main className="h-full overflow-auto bg-canvas px-4 py-5 sm:px-6">
      <div className="mx-auto flex max-w-5xl flex-col gap-5">
        <section className="border-b border-white/[0.08] pb-4">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-500">
            Real-money readiness
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <span
              className={`rounded-pill border px-3 py-1.5 font-mono text-xs font-semibold uppercase tracking-[0.14em] ${readinessStatusTone(
                data.real_money_status,
              )}`}
            >
              {data.real_money_status}
            </span>
            <span className="font-mono text-xs text-gray-500">
              {readinessSummary(data.locks)}
            </span>
          </div>
          <p className="mt-3 max-w-3xl text-sm leading-6 text-gray-400">
            Real money remains blocked until Process, System, Evidence A, Gemini/math review,
            and Maksym approval are all green. This panel never enables automated order placement.
          </p>
        </section>

        <section className="grid gap-3 md:grid-cols-2">
          {locks.map(([key, lock]) => (
            <div key={key} className="rounded-lg border border-white/[0.08] bg-white/[0.025] p-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-white">{lock.label}</h2>
                  <p className={`mt-1 font-mono text-[10px] uppercase tracking-[0.14em] ${lockTone(lock.status)}`}>
                    {lock.status}
                  </p>
                </div>
              </div>
              {lock.blocking_reasons.length > 0 ? (
                <ul className="mt-3 space-y-1 text-xs leading-5 text-gray-500">
                  {lock.blocking_reasons.map((reason) => (
                    <li key={reason}>{formatReason(reason)}</li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-xs text-gray-500">No local blockers recorded.</p>
              )}
            </div>
          ))}
        </section>

        <section className="rounded-lg border border-white/[0.08] bg-white/[0.025] p-4">
          <h2 className="text-sm font-semibold text-white">Draft execution-test limits</h2>
          <dl className="mt-3 grid gap-2 font-mono text-xs text-gray-400 sm:grid-cols-2">
            {Object.entries(data.draft_limits).map(([key, value]) => (
              <div key={key} className="flex justify-between gap-3 border-b border-white/[0.06] py-2">
                <dt className="text-gray-600">{formatReason(key)}</dt>
                <dd className="text-right text-gray-300">{value}</dd>
              </div>
            ))}
          </dl>
        </section>

        {data.blocking_reasons.length > 0 && (
          <section className="rounded-lg border border-danger/30 bg-danger/10 p-4">
            <h2 className="text-sm font-semibold text-danger">Blocking reasons</h2>
            <ul className="mt-3 space-y-1 text-xs leading-5 text-gray-300">
              {data.blocking_reasons.map((reason) => (
                <li key={reason}>{formatReason(reason)}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </main>
  );
}
```

- [ ] **Step 5: Run the focused frontend test**

Run:

```bash
cd frontend && npm run test -- ReadinessGatePanel.test.tsx
```

Expected: pass.

## Task 6: Add The Readiness View To The Dashboard

**Files:**

- Modify: `frontend/src/App.tsx`

- [ ] **Step 1: Import the panel**

In `frontend/src/App.tsx`, add:

```ts
import { ReadinessGatePanel } from './components/ReadinessGatePanel';
```

- [ ] **Step 2: Extend the active view type**

Change:

```ts
const [activeView, setActiveView] = useState<'signals' | 'paper'>('signals');
```

to:

```ts
const [activeView, setActiveView] = useState<'signals' | 'paper' | 'readiness'>('signals');
```

- [ ] **Step 3: Add the segmented button**

Add this button after the `Paper` button:

```tsx
<button
  type="button"
  onClick={() => setActiveView('readiness')}
  className={`rounded-pill px-2.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] transition-colors sm:px-3 ${
    activeView === 'readiness'
      ? 'bg-danger text-canvas'
      : 'text-gray-500 hover:text-gray-200'
  }`}
>
  Gate
</button>
```

- [ ] **Step 4: Hide the event rail outside Signals**

Change:

```tsx
className={`${activeView === 'paper' ? 'hidden' : 'flex'} h-64 w-full shrink-0 flex-col overflow-hidden border-b border-white/[0.08] bg-white/[0.015] md:h-auto md:w-60 md:border-b-0 md:border-r`}
```

to:

```tsx
className={`${activeView !== 'signals' ? 'hidden' : 'flex'} h-64 w-full shrink-0 flex-col overflow-hidden border-b border-white/[0.08] bg-white/[0.015] md:h-auto md:w-60 md:border-b-0 md:border-r`}
```

- [ ] **Step 5: Render the panel**

Change the main view conditional to:

```tsx
{activeView === 'paper' ? (
  <PaperTradingPanel />
) : activeView === 'readiness' ? (
  <ReadinessGatePanel />
) : selectedEvent ? (
  <EventDetail
    key={selectedEvent.periodKey}
    periodLabel={selectedEvent.periodLabel}
    markets={selectedEvent.markets}
    bankroll={bankroll}
  />
) : (
  <EmptyState />
)}
```

- [ ] **Step 6: Run frontend validation**

Run:

```bash
cd frontend && npm run test -- ReadinessGatePanel.test.tsx
cd frontend && npm run typecheck
```

Expected: pass.

## Task 7: Add Repository Roadmap And Linear Handoff Text

**Files:**

- Create: `docs/tickets/REAL-MONEY-READINESS-ROADMAP.md`
- Modify: `TDD.md`

- [ ] **Step 1: Create the roadmap file**

Create `docs/tickets/REAL-MONEY-READINESS-ROADMAP.md`:

```markdown
# Real-Money Readiness Roadmap

## Status

```text
Real money status: BLOCKED
```

Reason: Process, System, Evidence, Gemini/math review, and Maksym approval are
not all green.

Unlock authority: Gemini/math review plus explicit Maksym approval. Codex,
Linear, tests, or the dashboard cannot unlock real-money mode alone.

## First Allowed Mode

The first possible mode is an ultra-conservative manual execution test. It is
not profit-seeking trading and it does not allow automated order placement.

Draft limits, not approved until Maksym confirms final numbers:

- max per trade: `min($5, 0.25% bankroll)`
- max total exposure: `min($20, 1.0% bankroll)`
- max total loss: `min($10, 0.5% bankroll)`

## Parent Linear Tracks

### Process Lock: Manual execution discipline

Acceptance:

- manual execution checklist accepted;
- dashboard/gate support shows missing checks and fields;
- 5 dry-run rehearsal trades completed;
- mandatory journal fields are 100% complete;
- stop rules are visible before any real-money test.

### System Lock: Fresh collection and quote evidence

Acceptance:

- `/api/scheduler-health` proves fresh scheduler cycles;
- 24h internal-ready continuous collection completed;
- 48h unlock-ready continuous collection completed;
- actionable signals store quote/book snapshots or explicit missing-data reasons;
- read-only evidence report shows freshness, completeness, and blockers.

### Evidence Lock: Paper and execution-readiness proof

Evidence Lock A acceptance:

- 20 actionable signals;
- 10 paper trades;
- no critical unexplained quote/book snapshot gaps;
- dry-run manual workflow records enough fill, latency, and slippage data;
- Gemini/math review approves the current evidence.

Evidence Lock B acceptance for future profit-seeking mode:

- 50 resolved paper trades;
- positive net PnL after realistic execution costs;
- at least 55% win rate or stronger approved metric;
- positive bootstrap lower bound;
- at least 95% fill metadata completeness;
- no single outlier dominates the result.

## Stop Rules

Return status to `BLOCKED` when any of these occur:

- stale scheduler, missing quote snapshot without reason, API mismatch, database/write failure, or logging failure;
- unacceptable latency, fill price worse than allowed slippage, partial fill without clear handling, or missing fill record;
- per-trade cap, exposure cap, total loss cap, or stop-loss rule exceeded;
- Gemini/math review rejects the evidence or Maksym withdraws approval.
```

- [ ] **Step 2: Add TDD validation entry**

In `TDD.md`, add under `## 2. Validation Layers` table:

```markdown
| Real-money readiness gate | Block money mode until process/system/evidence/review approval passes | `PYTHONPATH=. python3 -m pytest backend/tests/unit/test_readiness_policy.py backend/tests/integration/test_readiness_gate.py -q`; `cd frontend && npm run test -- ReadinessGatePanel.test.tsx` |
```

Add under `## 7. Stop Conditions`:

```markdown
- real-money readiness gate loses Process, System, Evidence, Gemini review, or Maksym approval status;
```

- [ ] **Step 3: Validate docs**

Run:

```bash
rg -n "Real money status: BLOCKED|Process Lock|System Lock|Evidence Lock" docs/tickets/REAL-MONEY-READINESS-ROADMAP.md
rg -n "Real-money readiness gate|readiness gate loses" TDD.md
```

Expected: both commands find the new lines.

## Task 8: Final Verification And Handoff

**Files:**

- Inspect: all files changed by Tasks 1-7

- [ ] **Step 1: Run backend focused tests**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_readiness_policy.py backend/tests/unit/test_manual_execution_journal.py backend/tests/integration/test_readiness_gate.py backend/tests/integration/test_trading_readiness.py -q
```

Expected: pass.

- [ ] **Step 2: Run frontend focused tests and typecheck**

Run:

```bash
cd frontend && npm run test -- ReadinessGatePanel.test.tsx
cd frontend && npm run typecheck
```

Expected: pass.

- [ ] **Step 3: Check route manually if backend can be started safely**

If no backend is already bound to the chosen port, run:

```bash
python3 -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

Then in a separate shell:

```bash
curl -s http://127.0.0.1:8001/api/admin/trading-readiness | head -c 1200
```

Expected: JSON includes `"real_money_status":"BLOCKED"` and `"live_trading_allowed":false`.

If a backend is already running on the default port, do not kill it. Use an alternate port or skip this manual check and report that focused tests were the primary signal.

- [ ] **Step 4: Inspect diff for scope**

Run:

```bash
git diff -- backend/engine/readiness_policy.py backend/engine/manual_execution_journal.py backend/routes/trading_readiness.py backend/db.py backend/tests/unit/test_readiness_policy.py backend/tests/unit/test_manual_execution_journal.py backend/tests/integration/test_readiness_gate.py backend/tests/integration/test_trading_readiness.py frontend/src/api/client.ts frontend/src/components/ReadinessGatePanel.tsx frontend/src/components/ReadinessGatePanel.test.tsx frontend/src/App.tsx docs/tickets/REAL-MONEY-READINESS-ROADMAP.md TDD.md
```

Expected: diff contains only readiness-gate changes.

- [ ] **Step 5: Report completion**

Final report must include:

- root cause: previous readiness surface could be interpreted as AUTO/live-trading readiness, while the approved strategy requires real-money blocked until explicit multi-party unlock;
- affected layers: backend policy/route, DB helper, frontend panel, docs/TDD;
- primary signal status: route and UI show money blocked;
- secondary checks: exact tests/typecheck run;
- docs status: roadmap and TDD updated;
- Linear status: not mutated unless Maksym explicitly approved it;
- suggested commit: `feat(readiness): add real-money gate foundation`.

## Parallel Execution Guidance

Recommended parallel split:

1. Backend policy and route: Tasks 1, 2, 4.
2. Manual journal primitive: Task 3.
3. Frontend panel: Tasks 5, 6 after Task 2 defines response shape.
4. Docs/roadmap: Task 7.

Integration owner should run Task 8 after all streams are merged.
