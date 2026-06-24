# Polymarket Math & Strategy Research Pack

Date: 2026-06-05
Implementation update: 2026-06-06
Owner: Maksym
Scope: Musk tweet-count Polymarket bracket markets, Mode B manual execution
Status: research packet for NotebookLM, Gemini, and future Codex tickets

Docs/code sync note (2026-06-07): runtime facts in this packet still match the
current code facts checked in `docs/audits/2026-06-07-docs-code-sync.md`.
Gemini deepresearch is pending; do not treat pending research questions as
approved implementation changes.

## 1. Direct Answer

The current system should not be optimized by adding complexity first. The next
work must prove whether the existing Gamma-Poisson count model has exploitable
alpha over the market after fees, spread, depth, slippage, and manual execution
delay.

Current evidence says:

- Aggregate calibration can look acceptable, but this is not enough for trading.
- The model must beat `p_market` on the selected trade subset, not only across
  all brackets.
- The current local `alpha_test.py` output is still `FINAL VERDICT: NO-ALPHA`.
- `#78 BT-06` has been aligned to live XTracker correction `1.0`; the stale
  default `0.932` backtest path is removed. The fix improves replay PnL but
  does not make the strategy profitable.
- Keep `p_final = w * p_model + (1 - w) * p_market` as a risk-control baseline,
  but research and test whether linear pooling is calibrated enough for this
  market.

## 2. Current System Snapshot

Primary local sources:

- `AI_CONTEXT.md`
- `SYSTEM_DESCRIPTION_FOR_GEMINI.md`
- `STRATEGY.md`
- `CONTEXT.md`
- `TDD.md`
- `backend/routes/count_signals.py`
- `backend/engine/rate_model.py`
- `backend/data/historical_rates.py`
- `backend/tests/backtest/backtest_count_signals.py`
- `backend/scripts/alpha_test.py`

Facts to preserve:

- Product: local decision-support dashboard for Elon Musk tweet-count bracket
  markets on Polymarket.
- Execution mode: Mode B, manual only. Backend exchange APIs are read-only for
  trading.
- Active model: Gamma-Poisson count model with activity-profile effective hours.
- Live prior from `load_model()` on 2026-06-05:
  `alpha=6.4137`, `beta=4.5933`, `E[lambda]=1.3963` tweets/effective-hour.
- Fallback constants in `rate_model.py` (`5.2082 / 3.8610`) are not the live
  fitted model.
- Live XTracker correction is `1.0`. A flat `0.932` multiplier must not be
  reintroduced without new evidence and explicit approval.
- Current action probability is `p_final`, not raw `p_model`.
- Fee, EV, Kelly, direction, and actionability are evaluated from `p_final`.
- Active gates include: under-6-hour new-position block, `P_FLOOR=0.12`,
  `DELTA_MAX=0.15`, minimum observation, book/spread/depth/liquidity/slippage,
  count quality, and market tradability.

Current validation signals:

```text
Prior check:
alpha=6.4137 beta=4.5933 E[lambda]=1.3963

Alpha test after `#70 ALPHA-02`:
Brier_market = 0.038889
Brier_model  = 0.052782
Brier_final  = 0.043999
actionable subset Brier_market = 0.158009
actionable subset Brier_final  = 0.165234
actionable subset realized edge = -0.0018
FINAL VERDICT: NO-ALPHA

Backtest after `#78 BT-06`:
Markets = 67
Tweet count correction = 1.000
Trades = 64
Wins = 29/64
Normalized Brier = 0.0450
Net PnL = -$173.45
Legacy diagnostic comparison: correction 0.932 -> Net PnL -$312.31
```

The backtest validation drift is now fixed. The primary signal status is no
longer `BROKEN-VALIDATION`; it is `NO-ALPHA` for the current model and selection
rule.

## 3. External Research Findings

### Polymarket data and execution

Polymarket documents three separate APIs: Gamma for market/event discovery, Data
API for positions/trades/analytics, and CLOB for orderbook/pricing/trading.
Gamma and Data are public; CLOB has public market-data endpoints and
authenticated trading endpoints. Source: [Polymarket API overview](https://docs.polymarket.com/api-reference).

For this system, the important split is:

- Gamma is suitable for event/market discovery and metadata.
- CLOB is the source for orderbook, midpoint, spread, price history, fee rate,
  and fill-price estimation.
- Trading endpoints are out of scope for Mode B.

Polymarket market data docs describe events/markets and note that binary outcome
prices map to implied probabilities. Source: [Polymarket market data overview](https://docs.polymarket.com/market-data/overview).

Polymarket fee docs state that fees are taker-side, market/category dependent,
and charged at match time. The documented fee shape is proportional to
`shares * feeRate * p * (1 - p)`, symmetric around 50%. Source:
[Polymarket fees](https://docs.polymarket.com/trading/fees).

Polymarket orderbook docs confirm that orderbook data is public, exposes bid/ask
levels, and that fill-price estimation should walk orderbook depth. They also
recommend WebSocket for live orderbook updates. Source: [Polymarket orderbook](https://docs.polymarket.com/trading/orderbook).

Implication for this project:

- Do not trust midpoint-only backtests for profitability.
- The minimum trade simulation must cross bid/ask, apply taker fees, model fill
  depth, account for slippage, and include delay.
- Live paper scheduler should log observed top-of-book, intended side, expected
  fill, quote age, and decision delay even if it never places orders.

### XTracker count source

XTracker documents `/users/[handle]/posts` with `startDate`, `endDate`, and
`timezone` parameters, and states that dates are stored in UTC while tracking
periods are defined in Eastern time. Source: [XTracker API docs](https://xtracker.polymarket.com/docs).

Implication:

- Continue treating XTracker as the primary count source.
- Keep explicit start/end handling and `count_quality` warnings.
- Continue parity checks against official Post Counter after resolved markets.

### Prediction markets as baseline

Wolfers and Zitzewitz summarize evidence that prediction markets often aggregate
dispersed information and can outperform moderately sophisticated benchmarks.
Source: [Prediction Markets, Journal of Economic Perspectives](https://www.aeaweb.org/articles?id=10.1257%2F0895330041371321).

Implication:

- `p_market` is a serious benchmark, not an obstacle to ignore.
- A model edge should be defined as out-of-sample improvement over market price,
  not merely `p_model - p_market > 0`.

### Forecast pooling and calibration

The forecast-combination literature supports combining forecasts, but the
specific paper on probability forecast aggregation warns that ordinary linear
opinion pools can be uncalibrated and under-sharp even when individual forecasts
are calibrated. It proposes recalibrated transformations such as a beta
transformed linear pool. Source: [Combining Probability Forecasts](https://academic.oup.com/jrsssb/article/72/1/71/7076442).

Implication:

- The current linear `p_final` is acceptable as a conservative mitigation, but
  it is not automatically calibrated.
- Gemini should evaluate whether to keep linear pooling, switch to logit pooling,
  or fit a calibrated post-pool transform after enough out-of-sample samples.

### Calibration metrics

Calibration literature separates reliability/calibration from sharpness or
refinement. Brier score is useful, but reliability diagrams and ECE-like
metrics require careful binning and sample-size treatment. Sources:
[classifier calibration survey](https://link.springer.com/article/10.1007/s10994-023-06336-7) and
[proper score decomposition](https://arxiv.org/abs/0806.0813).

Implication:

- Aggregate normalized Brier is not sufficient.
- Add metrics by phase, price bucket, direction, bracket type, and selected
  trade subset.
- Evaluate `p_market`, `p_model`, and `p_final` side by side using Brier,
  logloss, calibration slope, reliability bins, and realized edge.

### Adverse selection and microstructure

Classic market microstructure shows that the bid-ask spread can reflect informed
trading risk, and observed returns differ from realizable returns once spread is
paid. Source: [Glosten and Milgrom](https://business.columbia.edu/faculty/research/bid-ask-and-transaction-prices-specialist-market-heterogeneously-informed-traders).

A recent Polymarket orderbook paper reports longshot spread premium, meaningful
depth structure, category differences in effective spread, and warns that
microstructure work needs careful treatment of orderbook and trade direction.
Source: [The Anatomy of a Decentralized Prediction Market](https://arxiv.org/abs/2604.24366).

Implication:

- Wide edge on a thin longshot bracket is not automatically tradeable.
- A strategy that buys the largest positive model-vs-market gap may be selecting
  exactly the cases where the model is wrong and the market is right.
- Tradeability gates are part of alpha validation, not only risk management.

### Burst models and Hawkes

Hawkes processes are a natural model class for self-exciting event sequences and
have been used for social-media event/cascade modeling. Source:
[A Tutorial on Hawkes Processes for Events in Social Media](https://arxiv.org/abs/1708.06401).

TiDeH explicitly models Twitter retweet dynamics with time-dependent Hawkes
processes that account for circadian patterns. Source: [TiDeH](https://ojs.aaai.org/index.php/ICWSM/article/view/14717).

Implication:

- Hawkes is plausible for burst detection, but it must be tested as a challenger,
  not added directly to production.
- Required acceptance: held-out improvement over Gamma-Poisson on Brier/logloss
  and replay PnL after costs.

### Kelly sizing under estimation risk

Kelly sizing is highly sensitive to probability and payoff estimation errors.
Source: [Kelly estimation risk](https://arxiv.org/abs/2508.18868).

Implication:

- Fractional Kelly plus hard caps are necessary.
- Do not increase sizing until live resolved BUY evidence supports the edge.
- Brier-adjusted or calibration-adjusted Kelly should wait for enough resolved
  decisions and should be validated on net PnL, not only calibration.

## 4. Math Readout

### Gamma-Poisson baseline

Keep:

- Conjugate posterior update:

```text
lambda ~ Gamma(alpha, beta)
lambda | k,h ~ Gamma(alpha + k, beta + h_eff)
```

- Posterior predictive for remaining count:

```text
X_remaining ~ NegativeBinomial(
  r = alpha_post,
  p = beta_post / (beta_post + effective_remaining)
)
```

Why keep it:

- It is simple, auditable, and already implemented.
- It naturally handles early-window uncertainty.
- It is a strong baseline for any challenger model.

What to improve:

- Interval-censored historical brackets are currently converted to midpoint
  representative counts. This is a known approximation. Gemini should decide
  whether to move toward censored-likelihood fitting, posterior simulation, or a
  simpler conservative adjustment.
- Prior regime handling should not be optimized only by `tau`. Prior evidence
  says `tau` alone did not make PnL positive.

### Effective hours

Keep:

- Activity-profile effective hours are directionally correct because Musk's
  posting has strong time-of-day structure.

What to test:

- Compare flat vs effective hours on the 67-market fixture after correction is
  fixed.
- Evaluate calibration by phase and clock window; do not assume the profile adds
  tradeable alpha without out-of-sample evidence.

### `p_final` pooling

Keep as current risk mitigation:

```text
p_final = w * p_model + (1 - w) * p_market
w = effective_elapsed / (effective_elapsed + effective_remaining)
```

But do not treat it as final math:

- Linear pooling is not guaranteed calibrated.
- Gemini should compare linear, logit, and precision-weighted pooling.
- Any changed pooling formula must preserve `0 <= p_final <= 1` and be tested
  against `p_market` and raw `p_model`.

### Fees, EV, and Kelly

Keep:

- Fee-aware EV before actionability.
- Side-aware Kelly.
- Horizon safety factors.
- Hard `size_final <= 10% bankroll` cap.
- No new positions under 6 hours remaining.

Add:

- Validation that live fee parameters from market/CLOB are being interpreted in
  the same units as the current `apply_fees()` path.
- Explicit quote-to-fill delay and fill-depth logs for paper/live validation.

### Gates

Keep:

- `P_FLOOR=0.12`, `DELTA_MAX=0.15`, minimum observation, spread/depth/liquidity,
  slippage, count quality, market tradability.

Add:

- Subset calibration gate: do not allow new real-money sizing until the selected
  actionable subset shows positive realized edge against `p_market`.
- Direction stratification: measure YES and NO separately. Current failures are
  concentrated in YES/high-bracket selections.

## 5. Keep / Remove / Add / Defer

### Keep

- Gamma-Poisson as baseline model.
- Activity-profile effective hours.
- `p_final` market-aware action probability.
- Fee-aware EV, side-aware Kelly, gamma reduction, and hard caps.
- Mode B manual execution and read-only exchange safety.
- NotebookLM/Gemini workflow for math decisions before production math changes.

### Remove or Fix

- Remove stale default `XTRACKER_CORRECTION=0.932` from the backtest path; live
  default is `1.0`. Keep legacy `0.932` only as an explicitly labelled
  comparison/diagnostic.
- Do not use aggregate Brier as a go/no-go proxy for profitability.
- Do not let Task Master `#71 SCHED-01` override profitability-first validation.
- Do not treat `tau` sweep as the main calibration lever.

### Add

- Backtest alignment with live count semantics.
- Alpha test by window phase, price bucket, direction, bracket type, and
  tradeability bucket.
- Market benchmark comparison: `p_market` vs `p_model` vs `p_final`.
- Realized edge regression:

```text
realized_edge = outcome - p_market
model_edge = p_final - p_market
```

  A tradeable model should show a positive relationship on out-of-sample data.

- Reliability tables with minimum bin counts and confidence intervals.
- Post-signal drift: price movement after signal and after manual delay.
- CLOB depth/fill logging for paper scheduler.
- Gemini decision memo for prior and pooling before changing production math.

### Defer

- Hawkes production integration until it beats Gamma-Poisson on held-out
  fixtures after costs.
- Brier-adjusted Kelly until there are at least 50 resolved BUY decisions.
- Real-money sizing increases until Go/No-Go criteria are passed.
- Any automated order placement.

## 6. Profitability-First Roadmap

### Step 1: `#78 BT-06` - align honest replay with live count correction

Owner: Codex

Status: implemented locally on 2026-06-06.

Acceptance:

- Backtest default prints `correction=1.000`; legacy `0.932` exists only in
  `--compare-correction`.
- Replay output records markets, trades, win rate, net PnL, normalized Brier,
  and fixture path.
- Docs are updated with the new post-fix metrics.

Validation:

```bash
PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
python3 -m pytest backend/tests/unit backend/tests/integration -q
```

### Step 2: `#70 ALPHA-02` - stratified alpha test

Owner: Codex

Status: implemented locally on 2026-06-06; verdict is `NO-ALPHA`.

Acceptance:

- Compare `p_market`, raw `p_model`, and `p_final`.
- Stratify by phase: 25%, 50%, 75%; optionally early/mid/late labels.
- Stratify by direction, price bucket, bracket family, elapsed observation, and
  tradeability.
- Produce final verdict: `ALPHA`, `NO-ALPHA`, or `INSUFFICIENT-DATA`.

Validation:

```bash
PYTHONPATH=. python3 backend/scripts/alpha_test.py
```

### Step 3: `#79 CALIB-04` - Gemini prior/pooling decision

Owner: Gemini

Acceptance:

- Written decision on whether prior, pooling, gates, or trade selection should
  change.
- Explicit formula if any math changes.
- Explicit acceptance metrics for Codex implementation.
- No code changes until Gemini decision is written.

### Step 4: `#71 SCHED-01` - paper evidence scheduler

Owner: Codex

Acceptance:

- Read-only scheduler periodically discovers markets, computes signals, logs
  paper candidates, and auto-resolves when possible.
- Logs quote/depth/delay fields needed to test execution realism.
- Does not place exchange orders.

### Step 5: `#72 GONOGO-01` - real-money criteria

Owner: Codex or Gemini manager

Acceptance:

- Written Go/No-Go thresholds for real money.
- Minimum evidence should include positive out-of-sample selected-subset edge,
  positive net PnL after costs, adequate sample size, and no count-source drift.

## 7. Open Questions For Gemini

1. Does current `alpha_test.py` result confirm no exploitable alpha, or is it
   only a sign that the current selection rule is wrong?
2. Should interval-censored historical bracket rows stay as midpoints, or should
   the prior fit move to a censored-data likelihood?
3. Is the current linear `p_final` pooling acceptable, or should the system use
   logit/precision pooling or a calibrated transform?
4. Should `DELTA_MAX`, `P_FLOOR`, and minimum observation become learned gates,
   fixed conservative defaults, or phase-specific thresholds?
5. What is the minimum sample size for treating selected-subset realized edge as
   decision-relevant?
6. Should Hawkes be tested now as a challenger, or deferred until `#78` and
   `#70` finish?

## 8. Context Update Guidance

After this research packet becomes active:

- Update `AI_CONTEXT.md` only with compact decision-relevant conclusions.
- Update `STATE.md` when `#78`, `#70`, or `#79` metrics/decisions change.
- Update `SYSTEM_DESCRIPTION_FOR_GEMINI.md` only when actual code behavior or
  validated metrics change.
- Keep long source notes in `docs/research/` and NotebookLM, not in
  `AI_CONTEXT.md`.
