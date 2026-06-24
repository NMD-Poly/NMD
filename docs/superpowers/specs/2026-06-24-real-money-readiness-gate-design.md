# Real-Money Readiness Gate Design

## Purpose

The project is not ready to use real money by default. The goal of this design
is to make that explicit, visible, and enforceable while preserving momentum on
data collection, paper validation, and manual execution workflow.

The first possible real-money mode is an ultra-conservative execution test. It
is not a profit-seeking trading mode. Its purpose is to measure whether a live
signal can be manually executed near the quoted price without latency, spread,
slippage, missing logs, or process mistakes destroying the expected edge.

## Current Decision

Default status:

```text
Real money status: BLOCKED
```

Unlock requires all of the following:

1. Process Lock is green.
2. System Lock is green.
3. Evidence Lock A is green.
4. Gemini/math review approves the evidence and criteria.
5. Maksym gives explicit final approval.

Codex, the dashboard, tests, or Linear issue status cannot unlock real-money
mode alone.

## Scope

In scope:

- A Linear roadmap document describing the gate and strategy.
- Three Linear parent issues: Process Lock, System Lock, Evidence Lock.
- A repository design/roadmap source that records the same policy.
- A dashboard readiness panel after the written policy is accepted.
- Manual execution checklist and dry-run journal fields.
- Backend evidence reporting for scheduler freshness, quote snapshots, missing
  data reasons, actionable signals, and paper trades.

Out of scope:

- Automated order placement.
- Wallet signing or exchange execution.
- Raising bankroll, Kelly, EV, or risk caps.
- Changing model math, priors, pooling, or trading formula as part of the gate.
- Treating backtest or midpoint-only history as proof of executable profit.

## Linear Structure

Create one Linear roadmap document:

```text
Real-Money Readiness Roadmap
```

The document starts with the current status:

```text
Real money status: BLOCKED
Reason: Process, System, and Evidence locks are not all green.
Unlock authority: Gemini/math review + explicit Maksym approval.
```

Create three parent issue tracks:

1. `Process Lock: Manual execution discipline`
2. `System Lock: Fresh collection and quote evidence`
3. `Evidence Lock: Paper and execution-readiness proof`

Each child issue must map to one lock and include:

- owner layer;
- observable acceptance criteria;
- validation command or runtime signal;
- blocking condition;
- whether it affects unlock readiness.

## Lock Criteria

### Process Lock

Process Lock is green only when all criteria pass:

1. Manual execution checklist exists and is accepted.
2. Dashboard or gate support shows required checks and missing fields.
3. At least 5 dry-run rehearsal trades complete the full manual flow.
4. Mandatory journal fields are 100% complete for those dry-runs.
5. Stop rules are documented and visible before any real-money test.

Mandatory journal fields:

- signal context: market, bracket, direction, signal time, `p_final`,
  `p_market`, edge;
- execution context: quote snapshot, opened-at, submitted-at,
  filled-at or simulated-filled-at, latency, intended price, fill price,
  slippage;
- risk context: bankroll, per-trade cap, exposure cap, loss-limit status;
- decision quality: reason for entering or skipping, blockers, missing-data
  reasons.

### System Lock

System Lock has two levels:

1. Internal ready: 24 hours of fresh continuous collection.
2. Unlock ready: 48 hours of fresh continuous collection.

Unlock ready requires:

- `/api/scheduler-health` proves fresh scheduler cycles, not just fresh
  `signal_history`;
- actionable signals persist quote/book snapshots or explicit missing-data
  reasons;
- a read-only evidence report shows freshness, completeness, blockers, and
  missing-data categories;
- no critical scheduler, API, database, or logging failure during the 48-hour
  window.

### Evidence Lock A

Evidence Lock A allows only the ultra-conservative execution test. It does not
authorize normal real-money trading.

Criteria:

- at least 20 actionable signals;
- at least 10 paper trades;
- quote/book snapshots have no critical unexplained gaps;
- dry-run manual workflow records enough fill, latency, and slippage fields to
  expose execution risk;
- current evidence is reviewed by Gemini/math review before unlock.

### Evidence Lock B

Evidence Lock B is for future profit-seeking trading mode. It is intentionally
stricter and separate from Evidence Lock A.

Baseline criteria:

- at least 50 resolved paper trades;
- positive net PnL after realistic execution costs;
- at least 55% win rate or a stronger approved replacement metric;
- positive bootstrap lower bound;
- at least 95% fill metadata completeness;
- no result dominated by a single outlier;
- explicit approval before any promotion from execution test to trading mode.

## First Real-Money Mode

If every lock is green and unlock is approved, the first mode is:

```text
Mode: Ultra-conservative execution test
Goal: Measure execution realism, not profit.
```

Draft limits, not approved for use until Maksym confirms numeric limits:

- max per trade: `min($5, 0.25% bankroll)`;
- max total exposure: `min($20, 1.0% bankroll)`;
- max total loss: `min($10, 0.5% bankroll)`.

The dashboard and roadmap must label these limits as draft until final approval.

## Stop Rules

Any of these returns the real-money status to `BLOCKED`:

1. Technical failure: stale scheduler, missing quote snapshot without reason,
   API mismatch, database/write failure, or logging failure.
2. Execution failure: unacceptable latency, fill price worse than allowed
   slippage, partial fill without clear handling, or missing fill record.
3. Risk failure: per-trade cap, exposure cap, total loss cap, or stop-loss rule
   is exceeded.
4. Review failure: Gemini/math review rejects the evidence or Maksym withdraws
   approval.

## Dashboard Readiness Panel

The first UI version should be compact and blocking-oriented:

- top status: `BLOCKED`, `INTERNAL_READY`, `UNLOCK_REVIEW`, or `APPROVED_TEST`;
- three lock rows: Process, System, Evidence;
- each lock shows pass/fail criteria and latest evidence timestamp;
- draft limits are visible but marked not approved;
- explicit text states that automated exchange execution is out of scope.

The panel should read from backend readiness evidence where possible and from a
static policy definition for rules that are not yet automated.

## Backend Evidence Report

The report should be read-only and suitable for both dashboard and Linear
updates.

Minimum fields:

- scheduler freshness status and latest run timestamp;
- continuous collection window length;
- actionable signal count;
- paper trade count and resolved count;
- quote snapshot count, completeness, and missing-data reasons;
- dry-run journal completeness;
- current lock statuses with exact failing criteria.

This report should not place orders, mutate exchange state, or infer executable
PnL from midpoint-only historical prices.

## Parallel Workstreams

Work can proceed in parallel, but all streams report back into the same gate.

Recommended streams:

1. Roadmap and Linear structure.
2. Repository policy document and dashboard gate specification.
3. Manual checklist, dry-run journal, and UI support.
4. Backend readiness report, scheduler evidence, and quote snapshot coverage.

Parallel implementation must not weaken the unlock rule. A child task can turn
one criterion green, but only the full review path can change real-money status.

## Validation Strategy

Before any implementation is marked ready:

- docs and Linear roadmap are reviewed for matching lock criteria;
- frontend gate changes pass typecheck and focused tests if UI is touched;
- backend readiness report passes focused pytest and produces a real read-only
  sample report;
- runtime validation checks `/health`, `/api/scheduler-health`, and quote
  snapshot/report freshness when system evidence is touched;
- final report states primary signal, secondary checks, remaining blockers, and
  whether real-money status remains blocked.

## Implementation Order

1. Write and review the roadmap/policy source.
2. Create or update Linear roadmap and three parent issue tracks.
3. Add dashboard readiness panel with static policy plus live evidence hooks.
4. Add manual execution checklist and dry-run journal completeness checks.
5. Add backend readiness evidence report.
6. Run 24-hour internal readiness collection.
7. Run 48-hour unlock readiness collection.
8. Ask for Gemini/math review.
9. Ask Maksym for explicit final approval.

Until step 9 is complete, the only valid status is `BLOCKED` or
`UNLOCK_REVIEW`, never real-money approved.

