# Gemini Brief - Profitability Research Decision

Date: 2026-06-05
Implementation update: 2026-06-06
Target: Gemini Gem "Polymarket Manager"
Purpose: decide whether the current Musk tweet-count strategy has a tradable
edge, and what math/research task should happen before implementation changes.

Docs/code sync note (2026-06-07): this is an active brief, not a Gemini verdict.
Gemini deepresearch is pending; keep research-dependent strategy changes pending
until Gemini returns a concrete decision or evidence standard.

## Upload Checklist

Upload these local files:

1. `AI_CONTEXT.md`
2. `SYSTEM_DESCRIPTION_FOR_GEMINI.md`
3. `STRATEGY.md`
4. `CONTEXT.md`
5. `TDD.md`
6. `GEM_PROMPT.md`
7. `docs/research/2026-06-05-polymarket-math-strategy-research.md`
8. `docs/research/2026-06-05-notebooklm-source-pack.md`
9. `docs/gemini/2026-05-30-regime-prior-question.md`
10. `docs/gemini/2026-05-30-adverse-selection-followup.md`
11. `docs/decisions/008-hawkes-process-design.md`

Upload or paste targeted code snippets:

1. `backend/routes/count_signals.py`
2. `backend/engine/rate_model.py`
3. `backend/data/historical_rates.py`
4. `backend/data/xtracker_count.py`
5. `backend/tests/backtest/backtest_count_signals.py`
6. `backend/scripts/alpha_test.py`

External source links to include:

- Polymarket API overview: https://docs.polymarket.com/api-reference
- Polymarket market data: https://docs.polymarket.com/market-data/overview
- Polymarket fees: https://docs.polymarket.com/trading/fees
- Polymarket orderbook: https://docs.polymarket.com/trading/orderbook
- XTracker API: https://xtracker.polymarket.com/docs
- Prediction markets baseline: https://www.aeaweb.org/articles?id=10.1257%2F0895330041371321
- Combining probability forecasts: https://academic.oup.com/jrsssb/article/72/1/71/7076442
- Classifier calibration survey: https://link.springer.com/article/10.1007/s10994-023-06336-7
- Proper score decomposition: https://arxiv.org/abs/0806.0813
- Glosten-Milgrom adverse selection/spread: https://business.columbia.edu/faculty/research/bid-ask-and-transaction-prices-specialist-market-heterogeneously-informed-traders
- Polymarket orderbook microstructure: https://arxiv.org/abs/2604.24366
- Hawkes social-media events: https://arxiv.org/abs/1708.06401
- TiDeH Twitter Hawkes/circadian model: https://ojs.aaai.org/index.php/ICWSM/article/view/14717
- Kelly estimation risk: https://arxiv.org/abs/2508.18868

Do not upload `.env`, secrets, `node_modules/`, generated caches, or unrelated
frontend diffs.

## Prompt To Paste Into Gemini

```text
You are Polymarket Manager, the quantitative research and project-management
Gem for Maksym's local Polymarket Prediction System.

Your task is to make a source-backed profitability decision for the current
Elon Musk tweet-count bracket-market strategy.

Do not write production code. Decide the math/research path and produce Codex
tickets only if implementation is justified.

## Current System Facts

- Product: local dashboard for Musk tweet-count Polymarket bracket markets.
- Mode: Mode B, manual execution only.
- Exchange APIs: read-only for trading; no automated order placement.
- Model: Gamma-Poisson tweet-count model with activity-profile effective hours.
- Live prior on 2026-06-05:
  alpha=6.4137, beta=4.5933, E[lambda]=1.3963 tweets/effective-hour.
- Count source: XTracker. Live correction is 1.0. Do not reintroduce a flat
  0.932 multiplier without new evidence and explicit approval.
- Signal action probability:
  p_final = w * p_model + (1 - w) * p_market.
- Fees, EV, Kelly, direction, and actionability are evaluated from p_final, not
  raw p_model.
- Live gates: under-6h horizon block, P_FLOOR=0.12, DELTA_MAX=0.15,
  MIN_OBSERVED=0.15 elapsed fraction or >=1 tweet, book/spread/depth/liquidity,
  slippage, count quality, market tradability.

## Current Evidence

Local prior check:
alpha=6.4137 beta=4.5933 E[lambda]=1.3963

Current alpha_test.py output after ALPHA-02:
- samples=4314
- Brier_market = 0.038889
- Brier_model  = 0.052782
- Brier_final  = 0.043999
- actionable subset Brier_market = 0.158009
- actionable subset Brier_final = 0.165234
- actionable subset realized_edge = -0.0018
- FINAL VERDICT: NO-ALPHA

Current backtest output after BT-06:
- Markets = 67
- Tweet count correction = 1.000
- Trades = 64
- Wins = 29/64
- Normalized Brier = 0.0450
- Net PnL = -$173.45
- Correction comparison: 1.000 -> -$173.45; 0.932 legacy diagnostic -> -$312.31.
- Validation drift is fixed. Current status is NO-ALPHA, not BROKEN-VALIDATION.

## External Research Context

- Polymarket official docs split Gamma/Data/CLOB. CLOB owns orderbook, prices,
  midpoint, spread, price history, fee rate, and trading endpoints. Trading
  endpoints require auth and are out of scope for Mode B.
- Polymarket fees are taker-side and proportional to shares * feeRate * p *
  (1-p), with market/category-dependent fee parameters.
- Polymarket orderbook docs support full book, price history, and fill-price
  estimation by walking depth.
- XTracker posts endpoint supports handle/date-range queries; local parity
  checks currently support live correction=1.0.
- Prediction-market literature implies market prices are a strong information
  aggregation baseline.
- Forecast-combination literature warns linear opinion pools can be
  uncalibrated; calibrated/logit/precision alternatives may be needed.
- Calibration literature says aggregate Brier is not enough; reliability and
  resolution/sharpness should be separated.
- Microstructure literature says spread/depth/adverse selection can erase
  nominal edge. A Polymarket-specific orderbook paper reports longshot spread
  premium and meaningful depth structure.
- Hawkes processes are plausible for burst dynamics, but should be tested as a
  challenger, not added to production unless held-out metrics improve after
  costs.
- Kelly sizing is highly sensitive to probability/payoff estimation error.

## Questions To Answer

1. Given the current evidence, is this a no-alpha result, a broken-selection-rule
   result, or insufficient evidence?
2. Is the main problem prior overprojection, adverse selection in selecting
   max positive model edge, execution/microstructure costs, or a combination?
3. Given BT-06 is now aligned to correction=1.000 but still negative, should the
   next move be math redesign, stop/pause, or live-paper data collection?
4. Given ALPHA-02 already includes phase, p_final, and tradable subset checks,
   which additional stratifications are decision-critical before changing math?
   Consider direction, price bucket, bracket family, elapsed observation,
   p_market bucket, p_model-p_market bucket, and tradeability.
5. Should the prior fit move away from midpoint treatment of interval-censored
   bracket rows? If yes, recommend the least-complex statistically defensible
   method.
6. Is current linear p_final pooling acceptable? Compare:
   - current linear elapsed/effective-time weight,
   - logit pooling,
   - posterior-precision weighting,
   - calibrated transform such as beta-transformed pool.
7. Should P_FLOOR, DELTA_MAX, and MIN_OBSERVED stay fixed, become phase-specific,
   or be learned only after more resolved samples?
8. Should real-money sizing be disabled or capped more tightly while the current
   alpha test is negative?
9. Should Hawkes be tested now as a measured challenger, or deferred until the
   prior/pooling decision is complete?
10. What exact Go/No-Go thresholds should gate real-money escalation?

## Required Output Format

1. Direct verdict: ALPHA / NO-ALPHA / INSUFFICIENT-DATA / BROKEN-VALIDATION.
2. Evidence table with source references.
3. Diagnosis by layer:
   - data/count semantics,
   - prior/calibration,
   - market pooling,
   - trade selection,
   - execution/microstructure,
   - Kelly/risk.
4. Ordered next tasks. Use the current preferred order unless you explicitly
   justify changing it:
   #79 CALIB-04 -> #71 SCHED-01 -> #72 GONOGO-01.
5. For each next task, provide Codex ticket text in the repository ticket
   format:
   ЗАДАЧА
   TASK MASTER
   ФАЙЛЫ
   КОНТЕКСТ ДЛЯ CODEX
   OWNER LAYER
   ОГРАНИЧЕНИЯ
   ACCEPTANCE
   ВАЛИДАЦИЯ
   ОБНОВИТЬ КОНТЕКСТ
   RESEARCH / NOTEBOOKLM
   КОММИТ
6. Math changes, if any, must include formulas, defaults, and validation
   thresholds. Do not ask Codex to edit rate_model.py or trading formulas unless
   your decision explicitly approves the math.
```

## Expected Gemini Decision

Gemini should return one of these top-level verdicts:

| Verdict | Meaning | Next action |
|---|---|---|
| `BROKEN-VALIDATION` | Backtest/alpha evidence cannot be trusted because fixture logic is still broken. | Specify the remaining validation fix. |
| `NO-ALPHA` | Current model and selection rule do not beat market price. | Keep Mode B/paper only; decide whether to stop, redesign, or collect forward evidence. |
| `INSUFFICIENT-DATA` | Evidence is too sparse or biased for final decision. | Start scheduler only as paper evidence collection with no auto orders. |
| `ALPHA` | Model beats market on selected subset after costs. | Define Go/No-Go and cautious sizing path. |

Expected default from current evidence:

```text
NO-ALPHA for the current model and selection rule. BT-06 fixed the stale
correction path; ALPHA-02 still shows p_final does not beat p_market.
```

## Acceptance For This Brief

This brief is complete when Gemini can answer without asking for missing
context:

- It has current system facts.
- It has local metrics.
- It has external source links.
- It has exact questions.
- It has an output format that can become Codex tickets.
