# Polymarket Prediction System

Local research and trading-support dashboard for Polymarket tweet-count bracket markets.

The project estimates the true probability of Elon Musk post-count brackets using a Gamma-Poisson model, compares that probability with Polymarket prices, and helps Maksym make disciplined manual BUY/SKIP decisions. The system is read-only for exchange APIs and does not place orders.

**Status:** active trading support, Mode B manual execution
**Current focus:** resolve `NO-ALPHA` / execution-data gaps and restart paper-only forward evidence collection only when the scheduler loop is explicitly supervised.

## What This Project Does

- Discovers active Elon Musk tweet-count markets from Polymarket.
- Fetches live post counts from XTracker.
- Computes `p_model` with a calibrated Gamma-Poisson rate model and activity profile.
- Blends model and market probability into `p_final`, then compares `p_final` with `p_market`.
- Applies fees, EV thresholds, horizon safety, Kelly sizing, gamma reduction, and tradeability gates (spread/liquidity/depth proxy).
- Shows bracket-level signals in a React dashboard.
- Logs BUY/SKIP decisions for calibration and PnL tracking.
- Supports paper trading with manual/automatic resolution and a p_model vs p_market history chart.

## Read First

Use these documents as the source of truth:

1. `AI_CONTEXT.md` - compact current context for AI agents
2. `STATE.md` - current status, priorities, and backlog
3. `STRATEGY.md` - trading logic and mathematical rules
4. `CONTEXT.md` - architecture, APIs, and repository map
5. `REQ.md` - product requirements and acceptance criteria
6. `TDD.md` - validation, regression, and calibration strategy
7. `DESIGN.md` - dashboard UI guidance, only for UI work
8. `GEM_PROMPT.md` and `WORKFLOW.md` - Gemini Manager workflow, Linear planning, and Codex ticket format
9. Global `~/.codex/AGENTS.md` plus local `AGENTS.md` - AI coding-agent
   operating rules and loop-coding defaults
10. `docs/guides/loop-coding-protocol.md` - autonomous multi-agent workflow
    for non-trivial Codex tasks

## AI Workflow

Active workflow:

1. Gemini Gem "Polymarket Manager" reads current context, Linear, and
   research, then writes Codex tickets.
2. Codex implements, validates, updates required context docs, and creates one
   focused task commit when validation passes and the ticket allows it.
3. NotebookLM stores long research/source packs; only compact conclusions belong
   in `AI_CONTEXT.md` or `STATE.md`.

Claude/Cowork is deprecated for this repository workflow and should not generate
Codex tickets.

## Current Validation Snapshot

Last documented code verification (not rerun in this docs-only pass):

```bash
python3 -m pytest backend/tests/unit backend/tests/integration -q
# 316 passed

PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
# Backtest fixture currently runs on 13 market scenarios
```

Backtest headline results from the current dataset:

- Market-total Brier at 25% / 50% / 75% elapsed: `0.9780 / 1.0938 / 0.9530`
- Normalized per-bracket Brier at 25% / 50% / 75% elapsed: `0.0348 / 0.0394 / 0.0343`
- Historical execution replay: `INSUFFICIENT_EXECUTION_DATA` because current
  CLOB fixtures contain midpoint price history only, not explicit bid/ask.
- Historical PnL/win-rate must come from explicit historical bid/ask snapshots
  or live-paper fills; midpoint-only prices are not treated as executable quotes.

These results do not prove stable profitability. The live validation target remains at least 50 resolved BUY decisions with positive net PnL after fees, spread, slippage, and manual execution delay.

Read-only runtime audit on 2026-06-21:

- Backend `/health` is `ok`, but `/api/scheduler-health` is `stale`.
- The continuous `paper_scheduler` loop is not proven running; `signal_history`
  freshness alone is not enough to claim all-day collection.
- Latest recorded scheduler run: `2026-06-16T01:09:25.544361+00:00`.
- `signal_history`: 9744 rows, 194 markets, 156 actionable rows.
- Paper trades: 45 total, 43 resolved, 2 open, PnL `$215.89`; paper accounting
  is not reconciled (`bankroll_delta=-27.70`).

Current fitted live prior from `backend.data.historical_rates.load_model()`:

- `alpha=6.3464`
- `beta=4.5443`
- `E[lambda]=1.3966` tweets/effective-hour
- `reference_date=2026-06-21`

The older `5.2082 / 3.8610` values in `backend/engine/rate_model.py` are fallback constants, not the active fitted model.
The `6.4137 / 4.5933` values are a historical 2026-06-05 fit, not the current 2026-06-21 live-prior snapshot.

Current profitability-first critical path:

1. `#78 BT-06` - honest walk-forward replay after count fixes.
2. `#70 ALPHA-02` - stratified alpha test by window phase on real fixtures.
3. `#79 CALIB-04` - Gemini calibration decision if math changes are needed.
4. `SCHED-01` - continuous live-paper scheduler after the evidence path is clear, or earlier only when forward data collection is explicitly prioritized and `/api/scheduler-health` proves a fresh scheduler run.

Count semantics note (critical for tweet-count markets):

- Resolution source is XTracker `Post Counter`.
- DATA-09 verified parity: `len(/api/users/elonmusk/posts)` matched official `Post Counter` on resolved windows.
- Live default correction is `1.0`; flat multiplicative correction is disabled.

## Run Locally

Backend:

```bash
python3 -m uvicorn backend.main:app --reload --port 8000
```

Frontend:

```bash
cd frontend
npm run dev
```

URLs:

- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000`
- API docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`

## Useful Commands

```bash
# Backend tests
python3 -m pytest backend/tests/unit backend/tests/integration -q

# Count-model backtest
PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py

# Current fitted prior sanity check
PYTHONPATH=. python3 -c 'from backend.data.historical_rates import load_model; m=load_model(); print(m.alpha, m.beta, m.alpha/m.beta)'

# Frontend typecheck
cd frontend
npx tsc --noEmit
```

## Repository Map

```text
backend/
  data/        Polymarket, XTracker, historical calibration data
  engine/      Gamma-Poisson, activity profile, fees, EV, Kelly, risk modules
  routes/      FastAPI endpoints
  tests/       unit, integration, and backtest suites

frontend/
  src/api/     typed client
  src/hooks/   count-signal queries
  src/components/
               EventPicker, EventDetail, BracketTable, LiveCountBar, AnalysisPanel

data/
  migrations/  DuckDB schema

docs/
  decisions/   durable architecture decisions
```

## Trading Safety Rules

- No automated order execution in the current product.
- Use Mode B: inspect signal, open Polymarket manually, place/skip manually, log decision.
- Never trade from an unsupported or restricted jurisdiction.
- Never commit `.env` or API keys.
- Task commits are allowed after green validation when the Gemini ticket includes
  a `КОММИТ` instruction; never push without an explicit request.
- Treat model output as decision support, not a guarantee.
- Do not increase capital until live resolved decisions prove positive net expectancy.

## Path To Profitability

The project becomes investable only after live validation:

- 20+ historical windows added to `historical_rates.py` (current: 58 clean + 10 excluded metadata)
- 50+ resolved BUY decisions logged through `AnalysisPanel`
- Brier score stays `≤ 0.20` out of sample
- BUY win rate stays `≥ 58%`
- net PnL stays positive after fees/spread/slippage
- drawdown stays acceptable under the current bankroll cap

Until those conditions are met, use small-size or paper/live-micro decisions only.
