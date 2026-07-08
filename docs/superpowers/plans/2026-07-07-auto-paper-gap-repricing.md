# Auto Paper Gap Repricing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a paper-only automation track that can test whether model-vs-market gaps can be monetized by entering virtual positions and closing them when the market reprices, before any real-money or order-placement expansion is considered.

**Architecture:** Extend the existing Mode B paper scheduler and paper evidence stack. The new strategy must remain paper-only, write auditable round-trip evidence, and feed a separate Go/No-Go report for repricing exits. It must not introduce wallet, signing, CLOB order placement, or production executor behavior.

**Tech Stack:** FastAPI, DuckDB, Python scheduler scripts, existing Polymarket/XTracker/CLOB connectors, React paper/readiness panels, pytest, frontend TypeScript checks.

## Global Constraints

- Current live status on 2026-07-07 is not profitable-ready: `/api/admin/trading-readiness` returned `real_money_status=BLOCKED`, `go_nogo.status=NO_GO`, `resolved_paper_trades=69`, `fill_metadata_completeness=0.0`, and `execution_completeness=0.0`.
- Current local collection is stale: `backend/scripts/local_collector_status.py` found backend `/health: ok`, but no `screen` scheduler session and stale scheduler/backup health.
- Keep Mode B boundary: no automated exchange order execution, no wallet/signing, no `EXECUTION_MODE=AUTO` promotion.
- Do not change trading formulas, prior/pooling math, Kelly, EV gates, or `backend/engine/rate_model.py` without an explicit owner/Gemini decision.
- Treat this as an experiment until execution-realistic round-trip evidence is positive after fees, spread, slippage, latency, and market-level bootstrap checks.
- No new production dependencies without explicit approval.

## Verdict

The idea is economically plausible but not currently proven profitable.

It can be profitable if the model detects a real, repeated market lag and the market reprices before resolution by more than fees, spread, slippage, and latency. Bracket markets are a reasonable target because many mutually exclusive ranges can create stale relative prices and visible count-driven repricing.

It is not yet safe to treat as profitable because the current evidence shows `NO_GO`: `p_final` underperforms `p_market` on current resolved paper evidence, execution completeness is zero, and idealized PnL is not executable PnL. The right next move is auto-paper round-trip evidence, not live-money automation.

## Acceptance Contract

1. The system can run a paper-only gap/repricing strategy in dry-run mode and record every entry/skip/exit decision with source signal and quote evidence.
2. Apply mode can create virtual paper positions only when readiness preconditions pass and no duplicate open position exists for the same market/direction/strategy.
3. Open virtual positions are monitored for exit triggers: profit target, model edge collapse, stop loss, max hold time, stale quote, or market close.
4. A repricing report computes round-trip paper PnL from entry and exit prices, after fees/spread/slippage assumptions, and fails closed when evidence is incomplete.
5. Dashboard surfaces the strategy status, open exposure, exit reasons, and Go/No-Go blockers without implying live trading is enabled.

## Owner-Layer Map

- Signal owner: `backend/routes/count_signals.py` and `signal_history` / `signal_quote_snapshots`.
- Scheduler owner: `backend/scripts/paper_scheduler.py`.
- Paper position owner: `backend/routes/paper_trades.py` and `backend/models/schemas.py`.
- Readiness owner: `backend/routes/trading_readiness.py`, `backend/engine/readiness_policy.py`, `backend/scripts/evaluate_gonogo.py`, `backend/scripts/execution_realism_report.py`.
- UI owner: `frontend/src/components/PaperTradingPanel.tsx`, `frontend/src/components/ReadinessGatePanel.tsx`, `frontend/src/api/client.ts`.
- Validation owner: `backend/tests/unit/test_paper_scheduler.py`, `backend/tests/integration/test_paper_trades.py`, `backend/tests/integration/test_trading_readiness.py`, related frontend component tests.

---

## Subplan 1: Strategy Policy And Evidence Schema

**Purpose:** Define the round-trip experiment before scheduler behavior changes.

**Files:**
- Modify: `backend/models/schemas.py`
- Modify: `backend/routes/paper_trades.py`
- Test: `backend/tests/integration/test_paper_trades.py`
- Docs: this plan plus Linear issue description

**Data model direction:**
- Add strategy fields to paper positions:
  - `strategy_id`, default `count_signal_hold_to_resolution`.
  - `entry_reason`, such as `gap_entry`.
  - `exit_status`, such as `open`, `closed`, `expired`.
  - `exit_reason`, such as `profit_target`, `edge_collapse`, `stop_loss`, `max_hold`, `market_closed`, `stale_quote`.
  - `exit_price`, `exit_signal_recorded_at`, `exit_quote_snapshot_id`, `exit_recorded_at`.
  - `round_trip_pnl`, calculated from entry and exit prices for virtual trading.
- Keep legacy paper trades valid and nullable.
- Do not change current resolution PnL semantics until the repricing path has its own report.

**Validation:**
- `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" PYTHONPATH=. pytest backend/tests/integration/test_paper_trades.py -q`
- `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" python3 -m py_compile backend/routes/paper_trades.py backend/models/schemas.py`

## Subplan 2: Entry Classifier For Gap Candidates

**Purpose:** Make entry selection explicit and testable instead of overloading current `is_actionable`.

**Files:**
- Modify: `backend/scripts/paper_scheduler.py`
- Test: `backend/tests/unit/test_paper_scheduler.py`

**Policy direction:**
- Keep current gates: `is_actionable`, positive directed edge, book evidence, spread/depth/liquidity/slippage gates, no short horizon under 6h.
- Add named strategy filter for repricing:
  - minimum directed edge, initially using existing EV/Kelly actionability rather than a new formula;
  - optional max market price bucket to avoid very expensive entries;
  - max open exposure for this strategy;
  - one open paper position per `(market_id, direction, strategy_id)`.
- Dry-run continues to write `manual_execution_journal` style evidence.
- Apply mode writes only paper positions and must keep the existing guard that refuses `EXECUTION_MODE=AUTO`.

**Validation:**
- `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" PYTHONPATH=. pytest backend/tests/unit/test_paper_scheduler.py -q`
- Include tests for dry-run candidate logging, apply payload fields, duplicate strategy open skip, and refusal under `EXECUTION_MODE=AUTO`.

## Subplan 3: Exit Monitor And Virtual Close

**Purpose:** Test the user's core idea: profit can come from market repricing before final resolution.

**Files:**
- Modify: `backend/scripts/paper_scheduler.py`
- Modify: `backend/routes/paper_trades.py`
- Test: `backend/tests/unit/test_paper_scheduler.py`
- Test: `backend/tests/integration/test_paper_trades.py`

**Exit policy direction:**
- On each scheduler cycle, fetch fresh count signals for open gap/repricing paper positions.
- Compute directed exit price from current market side:
  - YES entry exits at current YES bid/mark equivalent.
  - NO entry exits at current NO bid/mark equivalent, using `1 - p_market` only as paper fallback when explicit bid/ask is unavailable and marking evidence incomplete.
- Close virtual position when one trigger fires:
  - `profit_target`: mark-to-market gain clears configured target after fees/slippage.
  - `edge_collapse`: directed model edge falls below minimum hold threshold.
  - `stop_loss`: adverse move clears configured stop.
  - `max_hold`: holding time exceeds policy.
  - `market_closed`: let normal resolution path own final settlement.
  - `stale_quote`: do not close; record blocker.
- Record source signal and quote snapshot for exit.

**Validation:**
- Unit tests for every exit reason.
- Integration test that a paper position can open, receive exit evidence, close virtually, and not be counted as real execution.

## Subplan 4: Repricing Go/No-Go Report

**Purpose:** Separate round-trip repricing evidence from existing hold-to-resolution Go/No-Go.

**Files:**
- Create: `backend/scripts/repricing_paper_report.py`
- Test: `backend/tests/unit/test_repricing_paper_report.py`
- Modify: `backend/routes/trading_readiness.py` only to expose summary blockers, not to approve live trading.

**Report direction:**
- Count only `strategy_id='gap_repricing'` round trips with entry and exit quote links.
- Require:
  - minimum closed round trips, initially 30 for internal review and 50 for Go/No-Go comparison;
  - entry and exit quote evidence completeness >= 95%;
  - positive net round-trip PnL after fees/spread/slippage assumptions;
  - market-level bootstrap lower bound > 0;
  - no single-market/outlier dominance;
  - p_final still compared against p_market for calibration, but profitability decision uses actual round-trip prices.
- Return `INSUFFICIENT_DATA`, `NO_GO`, or `GO_FOR_REVIEW`; never return live approval.

**Validation:**
- `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" PYTHONPATH=. pytest backend/tests/unit/test_repricing_paper_report.py backend/tests/integration/test_trading_readiness.py -q`
- `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" python3 -m py_compile backend/scripts/repricing_paper_report.py backend/routes/trading_readiness.py`

## Subplan 5: Dashboard Surface

**Purpose:** Make the strategy observable without suggesting real automation is active.

**Files:**
- Modify: `frontend/src/api/client.ts`
- Modify: `frontend/src/components/PaperTradingPanel.tsx`
- Modify: `frontend/src/components/ReadinessGatePanel.tsx`
- Test: relevant frontend component tests

**UI direction:**
- Add a paper strategy filter or badge for `gap_repricing`.
- Show open repricing positions with entry price, current virtual exit price, directed edge, unrealized paper PnL, max hold clock, and blocker.
- Show closed round trips with `exit_reason` and round-trip PnL.
- Keep Mode B/read-only language visible.

**Validation:**
- `cd frontend && PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" npx tsc --noEmit`
- Run targeted component tests if available for touched components.

## Subplan 6: Operating Runbook And Promotion Gate

**Purpose:** Prevent the experiment from being confused with real-money readiness.

**Files:**
- Modify: `docs/runbooks/24-7-paper-scheduler.md`
- Modify: `TDD.md`
- Modify: `STATE.md` only after actual implementation changes behavior.

**Runbook direction:**
- Define dry-run first, then controlled paper apply.
- Do not restart/kill processes just to free ports.
- Do not enable scheduler apply while scheduler health is stale or paper accounting/readiness blockers are unresolved.
- Document promotion gates:
  - scheduler fresh;
  - quote evidence complete;
  - repricing report positive;
  - Gemini/math review;
  - Maksym approval;
  - still no exchange order placement.

**Validation:**
- `rg -n "gap_repricing|repricing|auto-paper|Mode B|no automated" docs/runbooks/24-7-paper-scheduler.md TDD.md`
- Inspect final diff for docs-only consistency.

## Linear Issue Map

Create a parent issue and six child issues in Linear under `Polymarket / Profitability Recovery`.

Parent:
- `AUTO-PAPER-GAP-00: Plan gap/repricing auto-paper strategy`

Children:
- `AUTO-PAPER-GAP-01: Add gap/repricing paper evidence schema`
- `AUTO-PAPER-GAP-02: Add paper scheduler gap-entry classifier`
- `AUTO-PAPER-GAP-03: Add paper-only repricing exit monitor`
- `AUTO-PAPER-GAP-04: Add repricing round-trip Go/No-Go report`
- `AUTO-PAPER-GAP-05: Surface repricing auto-paper state in dashboard`
- `AUTO-PAPER-GAP-06: Document auto-paper operating gate`

Recommended dependencies:
- All child issues should be related to or blocked by `TEE-87` until Gemini/math review decides whether the current model should be used unchanged for new strategy evidence.
- Apply-mode work should be blocked by `TEE-35` until controlled paper apply mode is accepted.
- Reporting should mention `TEE-20` and current `NO_GO` evidence so idealized paper PnL is not treated as live proof.

## Suggested Execution Order

1. `AUTO-PAPER-GAP-01`
2. `AUTO-PAPER-GAP-02`
3. `AUTO-PAPER-GAP-03`
4. `AUTO-PAPER-GAP-04`
5. `AUTO-PAPER-GAP-05`
6. `AUTO-PAPER-GAP-06`

Do not start real-money automation after this plan. The highest safe autonomy step is controlled auto-paper only.
