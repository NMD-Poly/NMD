# AI_CONTEXT.md - Current Agent Context

Last updated: 2026-07-08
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

## Runtime Snapshot - 2026-06-26

Closure pass status:

- Local backend was restored in screen `polymarket-backend` on
  `127.0.0.1:8000`; `/health` returns `ok`.
- Local dry-run scheduler loop was restored in screen
  `polymarket-paper-scheduler` with `--record-status` and without `--apply`.
  Latest verified scheduler run: `2026-06-26T17:47:08.769325+00:00`,
  advanced across a 300-second loop interval.
- Latest verified scheduler cycle was dry-run only:
  `markets_seen=72`, `signals_seen=72`, `actionable=1`,
  `paper_trades_written=0`, `errors=[]`.
- `/api/scheduler-health`: `degraded`, but scheduler, signal history, and
  backup are fresh: `scheduler.fresh=true`, `signal_history.fresh=true`,
  `backup.fresh=true`. Degraded status is from paper accounting only.
- `/api/paper-trades/summary` now reports `open_count=5`,
  `resolved_count=53`, `expired_open_count=4`,
  `duplicate_open_group_count=1`, `duplicate_open_trade_count=2`,
  `paper_bankroll=1172.48`, `expected_bankroll=1200.18`,
  `bankroll_delta=-27.70`, and `bankroll_reconciled=false`.
- Read-only auto-resolve preview for the current expired open rows returned
  `dry_run=true`, `resolved_count=4`, `skipped_count=1`, `voided_count=0`.
  No apply was performed because mutating current DuckDB paper rows remains an
  explicit operator decision.
- `paper_accounting_report.py --use-backend-backup` succeeds and still reports
  `status=unreconciled_legacy_delta`; current rows do not explain the residual
  because the schema has no immutable paper ledger or deleted-row history.
- `evaluate_gonogo.py --use-backend-backup` succeeds through a backend-created
  snapshot and returns `NO_GO` on `53` samples with execution completeness
  `0/53 (0.0%)`.
- Backup hardening was added locally after a same-second path-collision
  failure: `create_duckdb_backup()` now suffixes repeated snapshot names, and
  `/api/admin/duckdb-backup` serializes backup creation. The running screen
  backend was started before that code edit, so this hardening requires a
  backend restart before it is active in the current live process.

## Prior Runtime Snapshot - 2026-06-24

Historical snapshot retained for audit context; it is superseded by the
2026-06-26 runtime snapshot above.

TEE-24 local collector recovery status:

- `/health`: `ok`.
- `backend.scripts.local_collector_status` reports a live backend listener on
  `127.0.0.1:8000`, the old `.scratch/collection-backend.pid` as stale, and a
  supervised dry-run scheduler loop in screen
  `polymarket-paper-scheduler`.
- `/api/scheduler-health`: `degraded`, but the scheduler freshness signal is
  recovered: `scheduler.fresh=true`.
- Latest `scheduler.latest_run_at`: `2026-06-24T17:42:27.890049+00:00`.
  This advanced across repeated local 300-second scheduler intervals.
- Latest `signal_history.latest_recorded_at`:
  `2026-06-24T17:42:25.661045+00:00`, row count `12371`,
  `signal_history.fresh=true`.
- The local scheduler loop is dry-run with `--record-status`, so it records
  scheduler and count-signal evidence through the backend but does not write
  paper trades (`paper_trades_written=0`) and does not place exchange orders.
- TEE-26 restored the local backend-owned DuckDB backup path. With
  `DUCKDB_BACKUP_DIR` unset outside production, `POST /api/admin/duckdb-backup`
  writes to `.scratch/backups`; `/api/scheduler-health.backup.fresh=true` after
  a successful backup. Status is still `degraded` because paper accounting
  remains unreconciled (`bankroll_delta=-27.70`), not because backup or
  scheduler freshness is missing.
- TEE-25 paper-state diagnostics are now surfaced by
  `/api/paper-trades/summary`. After the reviewed TEE-25 apply,
  `expired_open_count=0`, `open_count=4`, `resolved_count=53`,
  `duplicate_open_group_count=1`, `duplicate_open_trade_count=2`, and
  `bankroll_reconciled=false`. The remaining duplicate open group is a
  future-period June 19-June 26 market-direction pair; paper accounting remains
  unreconciled with `bankroll_delta=-27.70`.
- TEE-20 attribution is now reproducible with
  `PYTHONPATH=. python3 backend/scripts/paper_accounting_report.py
  --use-backend-backup --backend-base-url http://127.0.0.1:8000 --json`.
  Latest backend-created snapshot reports `paper_bankroll=1173.97`,
  `expected_bankroll=1201.67`, `open_stakes=6.21`, `total_pnl=207.88`,
  `bankroll_delta=-27.70`, `status=unreconciled_legacy_delta`. Current
  `paper_trades` rows do not explain the residual because the schema has no
  immutable paper ledger or deleted-row history. No repair was applied.
- TEE-5 adds paper-only manual fill evidence to `paper_trades`: optional
  `manual_opened_at`, `manual_submitted_at`, `manual_filled_at`,
  `intended_size`, `filled_size`, `actual_fill_price`, `fill_status`, and
  `fill_failure_reason`. `PATCH /api/paper-trades/{id}/fill` updates metadata
  after manual execution; `filled` requires fill timestamp/size/price and
  `no_fill` requires an explicit reason. This changes evidence capture only;
  it does not place orders or change PnL math.
- TEE-6 links new paper trades back to source evidence. `POST
  /api/count-signals` returns `signal_recorded_at` and `quote_snapshot_id` when
  it writes signal/quote evidence. Frontend Paper BUY and the paper scheduler
  pass those fields into `POST /api/paper-trades`; `paper_trades` stores them
  as nullable legacy-safe columns, so read-only reports can join each new trade
  to `signal_history` and `signal_quote_snapshots` without fabricating links for
  old rows.
- TEE-8 adds `backend/scripts/execution_realism_report.py`, a read-only report
  over paper trades, source signal links, quote snapshots, and manual fill
  metadata. Latest backend-created snapshot result:
  `status=INCOMPLETE_EXECUTION_EVIDENCE`, `total_trades=58`,
  `resolved_trades=53`, `complete_execution_count=0`,
  `execution_completeness=0.0`, missing `source_link=58`,
  `quote_snapshot=57`, `fill_metadata=58`, `idealized_pnl=207.88`, and
  `execution_net_pnl=null`. Treat this as a promotion blocker, not as proof of
  executable edge.
- TEE-9 wires execution realism into the read-only Go/No-Go evaluator.
  `evaluate_gonogo.py` can no longer return `GO` from idealized paper entry
  prices alone. Promotion now requires actual fill evidence, source signal and
  bid/ask quote links, fill/latency metadata, execution completeness `>=95%`,
  positive execution PnL after costs, positive market-level bootstrap lower
  bound, and the existing calibration gates. Explicit `no_fill` reasons count
  as evidence for missing-fill reporting but do not contribute execution PnL.
- TEE-27/TEE-28/TEE-29/TEE-30 changed the Musk market discovery and EventPicker
  contract for the dashboard: `/api/markets?musk_only=true` applies `limit`
  without splitting event-slug bracket groups, EventPicker requests
  `include_recent_closed=true&recent_closed_days=14` for readonly recent
  closed periods, and EventPicker groups by `market.slug` before falling back to
  question parsing. EventPicker also resolves stale filter tabs/selected events
  after refetch instead of showing a false empty state. Direct backend/scheduler
  callers remain opt-in for recent closed events.
- `PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py --use-backend-backup
  --backend-base-url http://127.0.0.1:8000` now runs against a backend-created
  snapshot while the backend owns the live DuckDB file. Latest live result:
  `Status: NO_GO`, `Samples: 53`, `Brier_delta=+0.083686`,
  `Net simulated PnL=$+189.82`, `Execution completeness=0/53 (0.0%)`,
  missing source/quote/fill/latency evidence on all 53 samples, and no
  execution PnL/bootstrap CI.
- Timestamp persistence note: new `signal_history`, `scheduler_runs`, and
  `backup_runs` timestamps use DuckDB `TIMESTAMPTZ`; count-signal history writes
  aware UTC instants and scheduler health converts legacy naive rows as local
  process time before UTC age calculations. `signal_history.fresh` still does
  not prove scheduler continuity by itself.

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
   implemented. Current local runtime has a supervised dry-run scheduler loop
   with `scheduler.fresh=true` and `backup.fresh=true`, but health remains
   `degraded` until paper-accounting drift and current expired open paper rows
   are resolved. Live host installation and durable forward collection are
   still open.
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
- `signal_history` stores model/market probability history plus signal
  diagnostics: direction, edge, fee/EV/Kelly, size, actionability, blocked
  reasons, top-of-book prices/spread/slippage, volume, count/window quality,
  and timezone-aware timing fields.
- `signal_quote_snapshots` is the durable execution-evidence table for new
  count-signal calls. It stores bounded CLOB bid/ask levels, best bid/ask,
  spread, slippage, quote timestamp/age, token/side join fields, and explicit
  missing-book status/reason. This is still read-only Mode B evidence; no order
  placement path is introduced.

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
  `.scratch/clob-book-snapshot-20260621T113946Z.json` artifact.
- 2026-06-22: TEE-18 added durable bounded quote/book evidence for new
  count-signal calls via `signal_quote_snapshots`. Forward collection still
  needs a fresh scheduler loop before claiming continuous all-day evidence.
- 2026-06-24: TEE-24 restored local supervised dry-run scheduler collection.
  `backend.scripts.local_collector_status` verifies listener, stale/live PID
  files, screen sessions, `/health`, and `/api/scheduler-health`. Local
  `scheduler.latest_run_at` advanced to `2026-06-24T12:55:29.160256+00:00`
  across repeated 300-second screen-loop intervals. Overall scheduler health
  remains `degraded` until backup freshness and paper-accounting reconciliation
  are resolved.
- 2026-07-07: TEE-102 added additive paper-trade strategy and virtual exit
  evidence fields. `paper_trades` now defaults legacy rows to
  `strategy_id='count_signal_hold_to_resolution'`, can serialize
  `gap_repricing` entry/exit evidence, and rejects duplicate open positions per
  `(market_id, direction, strategy_id)`. This is schema/API evidence only:
  scheduler gap entries, repricing exits, reporting, and UI remain follow-up
  slices, and ordinary hold-to-resolution `status`/`pnl` semantics are unchanged.
- 2026-07-08: TEE-103 added bounded scheduler support for the
  `gap_repricing` paper strategy. Scheduler candidates, dry-run journal rows,
  persisted manual-execution journal rows, and paper-trade apply payloads now
  carry `strategy_id='gap_repricing'` and `entry_reason='gap_entry'`;
  open-position checks now key on
  `(market_id, direction, strategy_id)` and default legacy/missing strategies to
  `count_signal_hold_to_resolution`. This reuses existing count-signal
  actionability, EV/Kelly/book/horizon gates and keeps `EXECUTION_MODE=AUTO`
  refusal; it does not change trading math, enable exchange execution, add
  repricing exits, or prove profitability.

## Validation Commands

Use the smallest command that covers the changed surface.

```bash
python3 -m pytest backend/tests/unit backend/tests/integration -q
PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
PYTHONPATH=. python3 backend/scripts/offline_candidate_math.py
PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py --use-backend-backup  # if backend is live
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
