# REQ.md - Product Requirements

## Meta

- Last updated: 2026-06-05
- Owner: Maksym
- Status: active
- Current mode: Mode B, manual execution

## 1. Product Definition

**Product:** Polymarket Prediction System - a local dashboard for trading-support decisions on Elon Musk tweet-count bracket markets.

**Core value:** turn live observable post-count data into calibrated probability estimates, blend them with market price into an action probability, and enforce disciplined position sizing and decision logging.

**Current thesis:** tweet-count bracket markets can be inefficient because the true count process is observable in real time, while the market may lag or misprice the remaining distribution.

This product no longer centers on general LLM interpretation of tweet content. The active strategy is Gamma-Poisson modeling of count markets.

## 2. Target User

- Primary user: Maksym, solo trader/researcher using the system for manual Polymarket decisions.
- Secondary use: research tool for measuring whether a narrow Polymarket count-market edge exists.
- Operating context: local dashboard, manual trade execution, manual decision logging, weekly calibration review.

## 3. Business Goals

1. Build a repeatable decision process for Musk tweet-count bracket markets.
2. Measure whether the model has positive net expectancy after fees, spread, slippage, and manual delay.
3. Prevent impulsive oversizing through Kelly caps, horizon safety, and explicit BUY/SKIP logging.
4. Grow from small/paper validation to real capital only after live evidence supports it.

## 4. Scope

### In Scope

- Discover active Elon Musk tweet-count markets from Polymarket.
- Fetch current post counts from XTracker.
- Parse bracket ranges and event windows from market metadata.
- Estimate `p_model` with Gamma-Poisson and activity-profile effective hours.
- Compare raw `p_model` and action probability `p_final` with `p_market`.
- Apply fee, EV threshold, horizon safety, Kelly, and gamma-reduction rules.
- Display bracket-level analysis in the React dashboard.
- Log BUY/SKIP decisions and resolved outcomes in DuckDB.
- Track paper trades and paper bankroll for dry-run validation.
- Store recent `p_model`/`p_market` samples for bracket history charts.
- Run historical backtests and weekly calibration checks.

### Out Of Scope

- Automated order execution.
- VPN or location-circumvention workflows.
- SaaS, multi-user accounts, billing, or hosted deployment.
- Large-capital trading before live validation.
- Treating backtest profit as proof of future profit.

### Legacy / Secondary

- LLM estimate endpoints and tweet-content matching are legacy or secondary modules.
- They must not be treated as the current primary trading edge unless explicitly revalidated.

## 5. Functional Requirements

1. **FR-001 Market Discovery**
   Fetch and display active Musk tweet-count Polymarket events and brackets with prices, close dates, start dates, and URLs.

2. **FR-002 Live Count**
   Fetch current Elon Musk post count for the active market period and degrade clearly if XTracker is unavailable.

3. **FR-003 Probability Model**
   Compute bracket probability using Gamma-Poisson posterior updating and activity-profile effective hours.

4. **FR-004 Signal Pipeline**
   Compute `p_final`, edge, fee-adjusted net edge, EV ROI, horizon threshold, direction, Kelly fraction, recommended size, gamma-reduced final size, actionability gates, and signal label.

5. **FR-005 Dashboard**
   Show event selection, live count progress, bracket table, analysis chart, bankroll input, BUY/SKIP controls, and Polymarket link.

6. **FR-006 Decision Logging**
   Log every BUY/SKIP decision with market ID, bracket, prices, `p_model`, decision, timestamp, and later resolution/PnL.

7. **FR-007 Calibration Loop**
   Support adding resolved markets to historical calibration data and reviewing Brier score, hit rate, and PnL.

8. **FR-008 Paper Trading**
   Open, resolve, auto-resolve, void, delete, and summarize virtual positions without changing exchange state.

9. **FR-009 Signal History**
   Persist recent `p_model`, `p_market`, and tweet-count samples per `(market_id, bracket)` and expose them for charting.

## 6. Acceptance Criteria

- Active tweet-count events load in the dashboard without CORS issues.
- For a selected event, each bracket returns a `CountSignalResponse` with `p_model`, `p_final`, `p_market`, edge, direction, EV, Kelly, blocked reasons, tradeability, and final size.
- Input probabilities stay within valid bounds and Kelly sizing stays capped.
- Decisions can be logged and later resolved.
- Paper trades can be opened, resolved, auto-resolved, voided when stale/missing, and deleted with correct bankroll handling.
- Signal history can be queried through `GET /api/signal-history` and charted when at least two points exist.
- Backtest can run from the repository root with `PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py`.
- Backend unit/integration tests pass.
- The system never places orders automatically.

## 7. Success Metrics

### Engineering Readiness

- `backend/tests/unit` and `backend/tests/integration` pass.
- Backtest runs and reports Brier by elapsed fraction.
- Frontend typecheck passes.
- No secrets in source code.

### Trading Validation

- At least 20 historical windows in `historical_rates.py` for prior calibration.
- At least 50 resolved BUY decisions logged.
- Out-of-sample Brier score `≤ 0.20`.
- BUY hit rate `≥ 58%`.
- Positive net PnL after fees, spread, slippage, and manual execution delay.
- No single recommended position exceeds risk caps.

## 8. Key Risks

- Historical sample is currently small and may overstate edge.
- Synthetic or sparse historical prices can create misleading backtest PnL.
- Live liquidity, spread, and execution delay may erase model edge.
- XTracker or Polymarket API changes can break count or market discovery.
- Geographical restrictions and platform terms may affect whether trading is available.
- Musk's activity regime can shift abruptly, invalidating the prior.

## 9. Current Priorities

1. Run the backtest regularly and keep the command working from root.
2. Add newly resolved tweet-count markets to `historical_rates.py`.
3. Log all BUY/SKIP decisions from `AnalysisPanel`.
4. Review weekly Brier, hit rate, and net PnL before increasing capital.
