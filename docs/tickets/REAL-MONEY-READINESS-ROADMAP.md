# Real-Money Readiness Roadmap

Status: repo-local handoff source for later Linear work
Updated: 2026-06-24

This document defines the readiness gate before any real-money expansion. It is
not an approval to trade, create automation, place orders, or mutate Linear.

## Status

```text
Real money status: BLOCKED
```

Real-money execution is blocked by default.

Unlock requires all of the following:

- Process Lock accepted.
- System Lock accepted.
- Evidence Lock A accepted.
- Gemini/math review complete with no unresolved blocking objections.
- Explicit Maksym approval after final limits are confirmed.

## First Allowed Mode

The first possible real-money mode is an ultra-conservative manual execution
test only.

- Purpose: prove process discipline and execution-readiness, not profit-seeking
  trading.
- Execution: manual only; no automated order placement, wallet automation, or
  CLOB order submission path in the app.
- Operator posture: preplanned ticket, explicit quote snapshot, explicit
  skip/execute decision, and immediate post-trade evidence capture.
- Default state after the test: stop and review before any repeat, scale-up, or
  policy promotion.

Draft limits, not approved until Maksym confirms final numbers:

- Max per trade: `min($5, 0.25% bankroll)`.
- Max total exposure: `min($20, 1.0% bankroll)`.
- Max total loss: `min($10, 0.5% bankroll)`.

## Parent Linear Tracks

These tracks are the intended parent handoff structure for later Linear work.
This document does not create or update Linear issues.

### Process Lock - Manual Execution Discipline

Acceptance criteria:

- A written manual-execution checklist exists for the ultra-conservative test.
- Dashboard or gate support shows required checks and missing fields.
- At least 5 dry-run rehearsal trades complete the full manual flow.
- Mandatory dry-run journal fields are 100% complete.
- Stop rules are documented and visible before any real-money test.
- The checklist explicitly blocks ad hoc profit-seeking trades, impulse trades,
  unreviewed trades, and any automated order placement.

### System Lock - Fresh Collection And Quote Evidence

Acceptance criteria:

- Scheduler and count-signal collection are fresh through runtime health checks,
  not inferred from stale files or isolated rows.
- 24h internal-ready continuous collection completed.
- 48h unlock-ready continuous collection completed.
- Fresh count-signal calls persist bounded quote/book evidence in
  `signal_quote_snapshots`, including best bid/ask, spread, quote age, and
  explicit missing-book status when unavailable.
- A read-only evidence report shows freshness, completeness, blockers, and
  missing-data categories.
- The readiness gate remains blocked when fresh collection, quote evidence, or
  accounting evidence is missing, stale, degraded, or internally inconsistent.

### Evidence Lock A - Execution-Test Evidence

Acceptance criteria:

- At least 20 actionable signals are recorded.
- At least 10 paper trades are recorded.
- Quote/book snapshots have no critical unexplained gaps.
- Dry-run manual workflow records enough fill, latency, and slippage fields to
  expose execution risk.
- Current evidence is reviewed by Gemini/math review before unlock.

### Evidence Lock B - Profit-Seeking Trading Proof

Acceptance criteria:

- At least 50 resolved paper trades are recorded.
- Net PnL is positive after realistic execution costs.
- Directional win rate is at least 55%, or a stronger replacement metric is
  explicitly approved.
- Market-level paper PnL bootstrap lower bound is positive.
- Fill metadata completeness is at least 95%.
- Results are not dominated by one event cluster, one bracket, or one outlier.
- Promotion from execution test to profit-seeking trading has explicit approval.

## Stop Rules

Stop real-money readiness or revert to paper-only mode if any of these are true:

- Real-money status is not explicitly approved; default is `BLOCKED`.
- Process Lock, System Lock, Evidence Lock A, Gemini/math review, or Maksym
  approval is missing, stale, revoked, or disputed.
- Evidence Lock B is missing before any repeat, scale-up, or mode expansion after
  the first ultra-conservative manual execution test.
- Draft or final exposure/loss limits would be exceeded.
- Any automated order placement, wallet automation, or exchange-write path is
  introduced without explicit approval.
- Fresh collection, quote evidence, or paper accounting cannot be trusted.
- The Go/No-Go evidence returns `NO_GO`, `NO_ALPHA`, `INSUFFICIENT_DATA`,
  `INSUFFICIENT_EXECUTION_DATA`, or an equivalent blocker.
- Gemini/math review identifies unresolved model, calibration, sizing,
  execution, or risk objections.
- Manual execution delay, spread, slippage, liquidity, market structure, or fees
  invalidate the modeled edge.
- Any bug is found in market parsing, bracket parsing, probability bounds,
  sizing, bankroll caps, quote capture, readiness status, or evidence logging.
