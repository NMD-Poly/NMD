# Polymarket Prediction System

Local research and trading-support dashboard for Polymarket tweet-count bracket markets.

The project estimates the true probability of Elon Musk post-count brackets using a Gamma-Poisson model, compares that probability with Polymarket prices, and helps Maksym make disciplined manual BUY/SKIP decisions. The system is read-only for exchange APIs and does not place orders.

**Status:** active trading support, Mode B manual execution
**Current focus:** validate live profitability through logged decisions, resolved markets, and backtests.

## What This Project Does

- Discovers active Elon Musk tweet-count markets from Polymarket.
- Fetches live post counts from XTracker.
- Computes `p_model` with a calibrated Gamma-Poisson rate model and activity profile.
- Compares `p_model` with `p_market`.
- Applies fees, EV thresholds, horizon safety, Kelly sizing, gamma reduction, and tradeability gates (spread/liquidity/depth proxy).
- Shows bracket-level signals in a React dashboard.
- Logs BUY/SKIP decisions for calibration and PnL tracking.
- Supports paper trading with manual/automatic resolution and a p_model vs p_market history chart.

## Read First

Use these documents as the source of truth:

1. `STATE.md` - current status, priorities, and backlog
2. `STRATEGY.md` - trading logic and mathematical rules
3. `CONTEXT.md` - architecture, APIs, and repository map
4. `REQ.md` - product requirements and acceptance criteria
5. `TDD.md` - validation, regression, and calibration strategy
6. `DESIGN.md` - dashboard UI guidance
7. `AGENTS.md` - AI coding-agent operating rules

## Current Validation Snapshot

Last local verification:

```bash
python3 -m pytest backend/tests/unit backend/tests/integration -q
# 292 passed

PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
# Backtest fixture currently runs on 13 market scenarios
```

Backtest headline results from the current dataset:

- Market-total Brier at 25% / 50% / 75% elapsed: `0.9780 / 1.0938 / 0.9530`
- Normalized per-bracket Brier at 25% / 50% / 75% elapsed: `0.0348 / 0.0394 / 0.0343`
- Replay PnL after crossing spread and fees: `-$115.68` across 13 trades
- Replay win rate: `1/13`

These results do not prove stable profitability. The live validation target remains at least 50 resolved BUY decisions with positive net PnL after fees, spread, slippage, and manual execution delay.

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
