# AI_CONTEXT.md - Current Agent Context

Last updated: 2026-06-21
Owner: Maksym
Status: active

This file is the first compact context file for Codex, Gemini, NotebookLM, and
other AI tools working in this repository. It is intentionally short. Use code,
tests, runtime output, and API responses as the final source of truth.

## Active AI Workflow

- Gemini Gem "Polymarket Manager" is the project manager, research/math
  reviewer, and Codex ticket author.
- Codex implements Gemini tickets, validates, updates context docs named in the
  ticket, and creates a focused task commit when validation passes and the ticket
  allows it.
- NotebookLM stores long research/source packs. Keep only compact conclusions in
  this file.
- Claude/Cowork is deprecated for this repository workflow.

## Current Mission

Build a working local decision-support system for Elon Musk tweet-count
Polymarket bracket markets.

The immediate product goal is not more UI polish. It is to resolve the
`NO-ALPHA` / executable-data gap and collect forward paper evidence only through
a scheduler loop that is proven fresh through runtime health checks.

## Current Trading State

- Mode: Mode B, manual execution only.
- Exchange safety: read-only backend. No automated order placement.
- Strategy: Gamma-Poisson tweet-count model with activity-profile effective
  hours, market shrinkage, fee/EV/Kelly/gamma sizing, and tradeability gates.
- Evidence status: `#78/#70` local validation is now aligned to live count
  correction and still shows `NO-ALPHA`. `p_final` improves over raw `p_model`
  but does not beat `p_market` on Brier. Historical PnL replay is now disabled
  unless explicit bid/ask is present; midpoint-only CLOB history is not treated
  as executable quote data.
- Policy-gate status: `backend/scripts/policy_grid_search.py` now runs
  train/validation/OOS grid + market-level bootstrap CI, but the current
  fixture has no explicit historical bid/ask, so policy/PnL validation is
  `INSUFFICIENT_EXECUTION_DATA` rather than a tradable OOS proof.
- Recovery tooling status: the system now has read-only diagnostics for the
  evidence-gated recovery path. `alpha_test.py` prints deep segment
  diagnostics, `policy_grid_search.py` prints selected/default OOS segment
  diagnostics, `offline_candidate_math.py` evaluates prior/pooling candidates
  without changing runtime defaults, and `evaluate_gonogo.py` gates paper
  evidence.

Current live prior from `backend.data.historical_rates.load_model()`:

```text
alpha=6.3464
beta=4.5443
E[lambda]=1.3966 tweets/effective-hour
windows=58 included, 10 excluded metadata
reference_date=2026-06-21
```

The older `5.2082 / 3.8610` values are fallback constants in
`backend/engine/rate_model.py`, not the live fitted model.
The `6.4137 / 4.5933` values are the historical 2026-06-05 fit.

## Runtime Snapshot - 2026-06-21

Read-only audit status:

- `/health`: `ok`.
- `/api/scheduler-health`: `stale`.
- Latest `scheduler_runs.recorded_at`: `2026-06-16T01:09:25.544361+00:00`.
- No fresh continuous `paper_scheduler` loop is proven running in the local
  worktree state. Do not claim all-day collection until `scheduler.fresh=true`.
- `signal_history`: 9744 rows, 194 markets, 156 actionable rows. Fresh
  `signal_history` means count-signal requests are logging; it does not prove
  scheduler continuity by itself.
- Paper trades: 45 total, 43 resolved, 2 open, total PnL `$215.89`.
- Paper accounting is unreconciled:
  `paper_bankroll=1187.09`, `expected_bankroll=1214.79`,
  `bankroll_delta=-27.70`.
- Known timestamp risk: `signal_history.recorded_at` is written with naive
  local `datetime.now()`, while scheduler health treats naive timestamps as UTC.
  This can clamp `signal_history.age_seconds` to `0.0` when local time is ahead
  of UTC. Fix owner layer is backend timestamp persistence/health reporting.

## Source Of Truth Matrix

| Topic | Primary source | Notes |
|---|---|---|
| Runtime behavior | Code, tests, command output | Trust this over stale docs. |
| Current AI context | `AI_CONTEXT.md` | First file to read. |
| Current backlog/status | `STATE.md` plus Linear | Linear is the live planning and status system. Historical Task Master IDs in docs are labels only. |
| Trading policy/math intent | `STRATEGY.md` | If code differs, flag drift before changing math. |
| Code architecture/API map | `CONTEXT.md` | Use for routes, modules, contracts. |
| Validation rules | `TDD.md` | Use for test selection and acceptance. |
| Product requirements | `REQ.md` | Use for scope and invariants. |
| Gemini audit packet | `SYSTEM_DESCRIPTION_FOR_GEMINI.md` | Best current single-file code behavior summary for math review. |
| Gemini manager prompt | `GEM_PROMPT.md` | Defines ticket format, context refresh, and research protocol. |
| AI workflow | `WORKFLOW.md` | Defines Gemini -> Codex -> context/commit loop. |
| UI design | `DESIGN.md` | Read only for frontend/design work. |

## Critical Path

Until profitability is proven, prefer this order unless Maksym explicitly
chooses another priority:

1. `#79 CALIB-04` - Gemini prior/calibration decision after `NO-ALPHA`.
2. `SCHED-01` - finish operational live-paper scheduler for forward evidence if
   Maksym chooses data collection over math redesign. Backend API cycle,
   health/freshness endpoints, systemd templates, and 24/7 runbook are
   implemented. Current local runtime is stale; live host installation and
   forward collection are still open.
3. `GONOGO-01` - explicit real-money criteria before any execution mode
   expansion.

Completed local evidence to remember:

```text
BT-06 backtest default: correction=1.000, markets=67,
normalized Brier≈0.0450. Trades/PnL are not reported from the current
midpoint-only CLOB fixture; execution replay requires explicit historical
bid/ask.

Correction comparison: 1.000 -> -$173.45, 0.932 -> -$312.31.

ALPHA-02: samples=4314, Brier_market=0.038889,
Brier_model=0.052782, Brier_final=0.043999,
actionable subset Brier_market=0.158009, Brier_final=0.165234,
realized edge=-0.0018, FINAL VERDICT: NO-ALPHA.

POLICY-GRID: train=40 / validation=13 / OOS=14 markets, but current historical
fixture has midpoint-only CLOB prices. Result: 0 executable historical trades;
policy/PnL grid status is INSUFFICIENT_EXECUTION_DATA until bid/ask snapshots
or live-paper fills exist.
```

Prior critical path was:

1. `#78 BT-06` - rerun honest walk-forward replay after count fixes.
2. `#70 ALPHA-02` - stratified alpha test by window phase on real fixtures.
3. `#79 CALIB-04` - Gemini prior/calibration decision if replay/alpha requires
   math changes.
4. `#71 SCHED-01` - continuous live-paper scheduler once the evidence path is
   clear, or earlier only if the explicit goal is forward data collection.

Use Linear for live priority/status. Old Task Master recommendations in docs are
historical context and do not choose the next profitability-first task.

## Count-Signal Behavior To Remember

`POST /api/count-signals` does not trade directly from raw `p_model`.

The current code computes:

```text
p_final = w * p_model + (1 - w) * p_market
edge = p_final - p_market
```

Then fee, EV, Kelly, and actionability are evaluated from `p_final`.

Important live gates include:

- market prices must come from valid Gamma `outcomePrices`; invalid/missing
  prices are skipped instead of defaulting to synthetic `0.5/0.5`;
- horizon block: no new position under 6 hours remaining;
- `P_FLOOR = 0.12`;
- `DELTA_MAX = 0.15`;
- `MIN_OBSERVED = 0.15` elapsed fraction or at least 1 tweet observed;
- spread, depth/liquidity, book, slippage, count-quality, and market
  tradability gates;
- no automated order execution.
- count-signal responses are explicitly paper-only:
  `execution_mode="paper_only"` and `sizing_mode="simulation"`.
- `signal_history` now stores an evidence snapshot for later analysis:
  direction, edge, fee/EV/Kelly, size, actionability, blocked reasons, book
  prices/spread/slippage, volume, count/window quality, and timing fields.
  It stores top-of-book and derived fields, not raw L2 order-book levels.

## Paper Trading Notes

- 2026-06-13: `ACTUAL-01` implemented for new paper trades. Paper trades now
  store `event_slug`, and auto-resolve can fill `actual_bracket` from the
  resolved Gamma event even when every local position in that period lost.
  Historical gaps were repaired by `REPAIR-01` below.
- 2026-06-13: `REPAIR-01` repair tooling added. Use
  `PYTHONPATH=. python3 backend/scripts/repair_actual_brackets.py` for a
  read-only preview of resolved paper trades missing `actual_bracket`, then
  rerun with `--apply` only after reviewing the proposed updates. The tool
  resolves actuals from stored `event_slug` or, for legacy rows, from a
  `market_id` lookup that yields an event slug.
  Local DB repair was applied on 2026-06-13: 11 resolved rows updated, 0
  resolved rows remain with `actual_bracket IS NULL`; May 22-May 29 now shows
  actual `180-199`.
- 2026-06-14: `LEDGER-01` first pass implemented. `/paper-trades/summary`
  reports reconciliation diagnostics:
  `open_stakes`, `expected_bankroll`, `bankroll_delta`, and
  `bankroll_reconciled`. Deleting a resolved paper trade now rolls back its
  realized `pnl` from `paper_bankroll`, so future deletes do not create a
  bankroll/statistics mismatch. A full immutable `paper_ledger` is still a
  follow-up candidate before long-running 24/7 collection.
- 2026-06-14: `UI-01` implemented. `PaperTradingPanel` now displays the actual
  resolved bracket neutrally and uses a separate `Result` column for WIN/LOSS
  based on PnL, so profitable NO trades no longer look like actual-bracket
  mismatches.
- 2026-06-14: `SCHED-01` backend API cycle implemented. The paper scheduler
  runs one paper-only cycle through FastAPI, defaults to dry-run, writes only
  with `--apply`, skips duplicate open `(market_id, direction)` entries, and
  returns structured signal/write/auto-resolve errors. `POST /api/scheduler-runs`
  records run status through the backend writer boundary, and
  `GET /api/scheduler-health` reports `healthy` / `degraded` / `stale` from
  `signal_history` freshness plus latest scheduler errors. `deploy/systemd/`
  contains backend/scheduler service and timer templates, and
  `docs/runbooks/24-7-paper-scheduler.md` covers install, health checks,
  rollback, and real-money evidence gates. Live host installation is still open.
- 2026-06-21: read-only runtime/docs audit found backend alive but scheduler
  stale. Treat `/api/scheduler-health.scheduler.fresh` as the primary proof of
  continuous paper collection. Raw CLOB L2 was captured only as an ad-hoc
  `.scratch/clob-book-snapshot-20260621T113946Z.json` artifact; durable
  persistence still stores top-of-book/derived fields only.

## Validation Commands

Use the smallest command that covers the changed surface.

```bash
python3 -m pytest backend/tests/unit backend/tests/integration -q
PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
PYTHONPATH=. python3 backend/scripts/offline_candidate_math.py
PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py
cd frontend && npx tsc --noEmit
PYTHONPATH=. python3 -c 'from backend.data.historical_rates import load_model; m=load_model(); print(m.alpha, m.beta, m.alpha/m.beta)'
```

For documentation-only changes, syntax/JSON checks plus targeted `rg` audits
are sufficient.

## Hard Rules

- Never read, print, or commit `.env`.
- Task-based commit policy: after a verified coherent task, Codex may create one
  focused Conventional Commit when the Gemini ticket allows it. Stage only the
  files needed for that task.
- Do not commit if validation failed, secrets are present, the ticket says
  `no commit`, or unrelated overlapping worktree changes cannot be separated
  safely.
- Do not amend, rebase, reset, stash, push, or delete files unless the user
  explicitly asks.
- Do not add production dependencies without explicit approval.
- Use `python3`, not `python`.
- In Codex shell sessions, prefer
  `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH"` for node/npm/bun commands.
- Use `rg`/`rg --files` for repo discovery. Avoid raw `find`/`tree` views that
  include `node_modules`, `dist`, caches, and generated artifacts unless that is
  the explicit task.

## Where To Look

- Main signal endpoint: `backend/routes/count_signals.py`
- Prior data and `load_model()`: `backend/data/historical_rates.py`
- Core model: `backend/engine/rate_model.py`
- XTracker count semantics: `backend/data/xtracker_count.py`
- Market discovery: `backend/data/polymarket.py`
- Backtest: `backend/tests/backtest/backtest_count_signals.py`
- Alpha test: `backend/scripts/alpha_test.py`
- Offline candidate math: `backend/scripts/offline_candidate_math.py`
- Go/No-Go evaluator: `backend/scripts/evaluate_gonogo.py`
- Paper scheduler primitive: `backend/scripts/paper_scheduler.py`
- Paper scheduler ops: `deploy/systemd/`,
  `docs/runbooks/24-7-paper-scheduler.md`
- Dashboard: `frontend/src/components/`

## Context Refresh Triggers

Refresh this file after changes to runtime behavior, APIs/schemas, tests,
trading math, collectors, backtest/alpha/calibration outputs, Linear
issue/status, or Gemini/NotebookLM research decisions that affect strategy.
During active work, refresh it if it is older than the latest meaningful commit
or older than one week.
