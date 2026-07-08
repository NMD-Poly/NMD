# TDD.md - Testing And Validation Strategy

## Meta

- Last updated: 2026-06-07
- Owner: Maksym
- Status: active
- Current strategy: Gamma-Poisson tweet-count bracket markets

## 1. Testing Philosophy

This project is judged by signal reliability, not only code correctness.

A code bug can break the app. A calibration bug can lose money. Tests must cover both:

- deterministic math and validation;
- API and schema contracts;
- model calibration and historical backtest behavior;
- live decision outcomes over time.

## 2. Validation Layers

| Layer | Purpose | Command / Method |
|---|---|---|
| Unit tests | Pure math and parsing correctness | `python3 -m pytest backend/tests/unit -q` |
| Integration tests | API flow without real network dependency | `python3 -m pytest backend/tests/integration -q` |
| Backtest | Historical model calibration and Brier score | `PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py` |
| Policy grid | Train/validation/OOS validation of policy gates plus bootstrap PnL CI | `PYTHONPATH=. python3 backend/scripts/policy_grid_search.py` |
| Offline candidate math | Prior/pooling candidates without runtime promotion | `PYTHONPATH=. python3 backend/scripts/offline_candidate_math.py` |
| Go/No-Go | Paper-only promotion gate with execution evidence | Offline: `PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py`; while backend is live: `PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py --use-backend-backup` |
| Real-money readiness gate | Blocks real-money mode unless Process, System, Evidence, Gemini review, and Maksym approval statuses are all present | `PYTHONPATH=. python3 -m pytest backend/tests/unit/test_readiness_policy.py backend/tests/integration/test_readiness_gate.py -q`; `cd frontend && npm run test -- ReadinessGatePanel.test.tsx` |
| Gap/repricing paper gate | Separates `gap_repricing` round-trip evidence from ordinary hold-to-resolution paper PnL | Until the report exists: scheduler and paper-trade contract tests plus runbook checks. After TEE-105: `PYTHONPATH=. python3 -m pytest backend/tests/unit/test_repricing_paper_report.py backend/tests/integration/test_trading_readiness.py -q` |
| Frontend typecheck | TypeScript contract safety | `cd frontend && npx tsc --noEmit` |
| Live calibration | Real BUY/SKIP outcomes and PnL | weekly DuckDB / dashboard review |

Current baseline from local verification:

- Backtest fixture runs on 67 market scenarios; model prior calibration uses 58 clean `HISTORICAL_WINDOWS`.
- Current fitted live prior sanity check: `alpha=6.3464`, `beta=4.5443`,
  `E[lambda]=1.3966`, `reference_date=2026-06-21`. Older
  `6.4137 / 4.5933` values are the historical 2026-06-05 fit, not the current
  live-prior snapshot.
- Latest BT-06 headline: correction `1.000`, normalized per-bracket Brier remains the primary historical signal. Current CLOB fixture has midpoint history only, so trade count, win rate, and PnL are `INSUFFICIENT_EXECUTION_DATA` until explicit historical bid/ask or live-paper fills exist.
- Latest ALPHA-02 headline: `p_final` does not beat `p_market`; final verdict `NO-ALPHA`.
- Latest policy-grid headline: train=40 / validation=13 / OOS=14, but executable policy/PnL validation is `INSUFFICIENT_EXECUTION_DATA` because midpoint-only CLOB rows are not executable bid/ask quotes.
- Latest Go/No-Go headline: backend-created snapshot returns `NO_GO` on 53
  resolved samples because execution completeness is `0/53`; all samples are
  missing source signal links, bid/ask quote evidence, fill metadata, and
  latency evidence.

## 3. Core Regression Requirements

### Probability And Count Model

- `GammaPoissonModel.fit()` falls back safely when data is insufficient.
- Posterior update uses `alpha + tweets_so_far` and `beta + effective_elapsed`.
- Bracket probabilities stay in `[0, 1]`.
- Closed windows resolve deterministically.
- Open brackets such as `300+` are handled correctly.
- Negative-binomial CDF remains stable for large parameters.
- Activity-profile effective hours do not produce negative elapsed or remaining time.

### Signal Pipeline

- `p_model` and `p_market` are validated or clamped at the correct boundary.
- `p_final` is the action probability after linear market pooling, and fee/EV/Kelly decisions use `p_final`, not raw `p_model`.
- Count-signal sizing is explicitly simulation evidence:
  `execution_mode="paper_only"` and `sizing_mode="simulation"`.
- Direction is `YES`, `NO`, or `NONE` according to edge and EV rules.
- Fees are applied before net EV decisions.
- Kelly fraction never exceeds configured safety caps.
- `size_final` respects horizon reduction and absolute risk limits.
- No new position is recommended when the horizon rule blocks entry.
- Actionability also respects current anti-adverse-selection and tradeability gates: price floor, delta cap, minimum observation, book availability, spread, liquidity/depth, slippage, count quality, and bracket tradability.

### API Contracts

- `GET /api/markets` returns active Musk tweet-count markets with usable IDs, prices, dates, and URLs.
- `POST /api/count-signals` accepts frontend market data and returns all dashboard fields, including `count_source`, `count_quality`, `degrade_reason`, and `tradeability` gates.
- New live `POST /api/count-signals` calls persist bounded quote/book evidence
  in `signal_quote_snapshots`, or an explicit missing-book status/reason when
  CLOB evidence is unavailable.
- `POST /api/decisions` logs BUY/SKIP decisions.
- Decision resolution updates outcome and PnL summary.
- `GET /api/signal-history` returns the latest p_model/p_market samples for a bracket.
- Paper-trade routes open, resolve, unresolve, delete, summarize, and auto-resolve virtual positions.
- Paper auto-trading evidence must preserve strategy metadata across the full
  dry-run/apply path: scheduler candidate evidence, manual-execution journal
  rows, and `paper_trades` rows must carry `strategy_id` and `entry_reason`
  when testing `gap_repricing`.
- External API failures return clear errors or fallback states.
- Closed or non-accepting Polymarket sub-brackets return read-only status and never produce actionable count signals.
- CLOB book failures, thin books, and high slippage block actionable count signals while preserving model diagnostics.

### Frontend Behavior

- Event picker loads events and shows useful error detail.
- Event detail requests count signals for each bracket.
- Bracket table displays probability, edge, direction, Kelly, and final size.
- Analysis panel can log BUY/SKIP decisions.
- Analysis panel hides the p_model vs p_market chart until at least two history points exist.
- Paper trading table allows deleting open/resolved rows with confirmation.
- Closed or expired periods are visible with clear final/disabled state.

## 4. Calibration And Profitability Gates

The model is not considered profitable until live outcomes pass these gates:

- honest replay and alpha testing support a tradable subset using explicit bid/ask or live-paper fills, preferably before scheduler work is treated as the main path;
- at least 50 resolved BUY decisions;
- normalized per-bracket Brier score `≤ 0.20` out of sample;
- `p_final` must beat `p_market` on the actionable paper subset;
- directional hit rate `≥ 55%`;
- execution evidence completeness `>= 95%`;
- missing bid/ask, fill, or latency evidence blocks promotion;
- net execution PnL positive after actual fill prices, fees, spread/slippage
  costs, and manual execution delay;
- market-level execution PnL bootstrap CI lower bound `> 0`;
- outlier sensitivity remains acceptable when the best market is removed;
- no unacceptable drawdown under the current bankroll cap;
- results remain positive across at least 4 weeks, not one lucky event cluster.

If any gate fails, reduce or pause live sizing and continue paper/live-micro logging.

For the `gap_repricing` auto-paper experiment, ordinary hold-to-resolution
paper PnL is not enough. Promotion discussion requires a separate repricing
round-trip report that:

- counts only `strategy_id="gap_repricing"` rows with explicit entry and exit
  evidence;
- fails closed when entry or exit quote evidence is missing or stale;
- marks midpoint-only fallback evidence as incomplete;
- computes round-trip PnL after fees, spread/slippage assumptions, and manual
  execution delay;
- requires entry and exit quote evidence completeness `>= 95%`;
- requires positive market-level bootstrap lower bound and acceptable outlier
  sensitivity;
- returns at most `GO_FOR_REVIEW`, never live-money approval.

## 5. Backtest Discipline

Backtests must avoid:

- lookahead bias: the model at time `t` cannot use future tweet counts;
- training/test leakage: leave-one-out or held-out evaluation is preferred;
- stale market-price assumptions: synthetic prices must be labelled as such;
- ignoring fees, spread, liquidity, or manual execution delay;
- treating the 100% elapsed checkpoint as tradable signal quality.

Most important checkpoints are 25%, 50%, and 75% elapsed. The 100% checkpoint is a sanity check only.

## 6. Manual Verification Checklist

Before increasing capital:

- [ ] `python3 -m pytest backend/tests/unit backend/tests/integration -q`
- [ ] `PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py`
- [ ] `PYTHONPATH=. python3 backend/scripts/policy_grid_search.py`
- [ ] `PYTHONPATH=. python3 backend/scripts/offline_candidate_math.py`
- [ ] `PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py --use-backend-backup` when the backend is live, or direct `evaluate_gonogo.py` only when no process owns the DuckDB writer lock
- [ ] `cd frontend && npx tsc --noEmit`
- [ ] Active markets load in UI.
- [ ] Count signal works for a live event.
- [ ] BUY/SKIP decision logging works.
- [ ] Recent resolved market was added to historical calibration if available.
- [ ] Weekly PnL and Brier review completed.

## 7. Stop Conditions

Pause live trading or reduce to paper mode if:

- live BUY hit rate falls below 55% after 30+ resolved BUY decisions;
- Brier score exceeds 0.25 over a meaningful sample;
- XTracker count semantics diverge from Polymarket resolution;
- `count_quality="degraded"` appears systematically for live events (window-bound/source integrity issue);
- Polymarket market structure or fees change and the code has not been revalidated;
- manual execution delay repeatedly removes the modeled edge;
- real-money readiness gate loses Process, System, Evidence, Gemini review, or Maksym approval status;
- a bug is found in bracket parsing, date parsing, or Kelly sizing.

## 8. Documentation Updates

When behavior changes:

- update `STRATEGY.md` for trading math or risk policy;
- update `CONTEXT.md` for architecture or API contract changes;
- update `STATE.md` for status, backlog, and current priorities;
- update this file for validation rules or new test surfaces.
