# 2026-06-21 Runtime And Docs Alignment Plan

This is a docs-only alignment note based on the read-only audit from
2026-06-21 plus targeted re-checks of current runtime/docs.

No system process, strategy code, database row, Linear issue, or scratch
artifact was changed by this pass.

## Executive Status

The backend and frontend can be alive while continuous collection is still not
operational. The current local state is therefore not sufficient for an
unsupervised all-day evidence run.

Verified runtime signals:

- `GET /health` returns `ok`.
- `GET /api/scheduler-health` returns `stale`.
- The latest `scheduler_runs.recorded_at` is `2026-06-16T01:09:25.544361+00:00`.
- `signal_history` has recent rows, but that only proves count-signal calls are
  being logged; it does not prove the paper scheduler loop is running.
- `paper_accounting.bankroll_reconciled=false` with `bankroll_delta=-27.70`.

Current fitted prior from `backend.data.historical_rates.load_model()` on
2026-06-21:

```text
alpha=6.3464
beta=4.5443
E[lambda]=1.3966 tweets/effective-hour
windows=58 included, 10 excluded metadata
reference_date=2026-06-21
```

The older `alpha=6.4137`, `beta=4.5933`, `E[lambda]=1.3963` values were valid
for the 2026-06-05 reference date, but they should no longer be described as
the current live prior.

## Alignment Plan

### 1. Runtime Status Docs

Update front-door context so agents do not infer continuous collection from a
healthy backend process.

Acceptance:

- `AI_CONTEXT.md` and `STATE.md` state that current continuous paper collection
  is not running unless `/api/scheduler-health` has a fresh scheduler run.
- The docs distinguish `signal_history.fresh` from `scheduler.fresh`.
- Paper accounting unreconciled state is documented as a data-quality warning.

### 2. Prior And Model Snapshot Docs

Replace current-prior references in live context docs with the 2026-06-21
`load_model()` values.

Acceptance:

- README/context docs no longer call `6.4137 / 4.5933` the current live prior.
- Historical docs may retain old values only when clearly dated as historical
  evidence.
- Commands for checking the current prior remain in the docs.

### 3. CLOB And Microstructure Docs

Clarify that `/api/count-signals` now fetches CLOB `/book` when `token_id` is
available and folds OBI/VAMP/slippage into response and actionability gates.

Acceptance:

- Docs no longer say microstructure is fully disconnected.
- Docs state that `signal_history` stores top-of-book and derived fields, not
  raw L2 levels.
- The raw CLOB snapshot at
  `.scratch/clob-book-snapshot-20260621T113946Z.json` is described as an
  ad-hoc artifact, not durable evidence storage.

### 4. Workflow Source Of Truth

Finish documentation migration away from Task Master.

Acceptance:

- `docs/README.md` names Linear, not Task Master, as the live planning/status
  source.
- Old Task Master IDs are described as historical labels only.
- Because local `AGENTS.md` is currently deleted in this worktree, docs should
  not require it as an always-present local file.

### 5. Remaining Code Follow-Up, Not In This Pass

The timestamp handling issue is documented but not fixed here:

- `_log_signal_history()` writes `recorded_at` with naive local
  `datetime.now()`.
- `/api/scheduler-health` treats naive timestamps as UTC.
- This can make `signal_history.age_seconds` clamp to `0.0` when local time is
  ahead of UTC.

Owner layer for a future fix: backend timestamp persistence/health reporting,
not documentation.

## What To Watch Next

- Do not start real-money or live auto-execution work from this state.
- If the goal is forward evidence, first start a supervised paper scheduler loop
  and prove `scheduler.fresh=true` through `/api/scheduler-health`.
- If the goal is math recovery, treat current evidence as `NO-ALPHA /
  INSUFFICIENT_EXECUTION_DATA` until executable bid/ask/fill evidence improves.
- Raw L2 book retention is a separate data-design decision. It should not be
  hidden inside the existing `signal_history` chart table without an explicit
  storage/retention plan.
