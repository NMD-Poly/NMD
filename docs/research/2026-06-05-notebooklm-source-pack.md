# NotebookLM Source Pack - Polymarket Math Research

Date: 2026-06-05
Purpose: upload-ready source list and research questions for a deep NotebookLM
workspace on Musk tweet-count Polymarket bracket markets.

## 1. NotebookLM Goal

Build a source-grounded research base that helps answer one question:

```text
Does the current Musk tweet-count system have a tradable edge over Polymarket
prices after fees, spread, slippage, depth, and manual execution delay?
```

The source pack should help separate four issues:

- model calibration;
- market benchmark quality;
- trade-selection adverse selection;
- execution/microstructure costs.

## 2. Local Files To Upload

Minimum upload set:

| File | Why upload |
|---|---|
| `AI_CONTEXT.md` | Compact current facts, critical path, invariants, validation commands. |
| `SYSTEM_DESCRIPTION_FOR_GEMINI.md` | Best current factual description of code behavior and empirical state. |
| `STRATEGY.md` | Intended trading math, risk policy, and current strategy. |
| `CONTEXT.md` | Architecture, APIs, repo map, and runtime contracts. |
| `TDD.md` | Validation rules and profitability gates. |
| `GEM_PROMPT.md` | Gemini manager protocol and research/ticket format. |
| `docs/research/2026-06-05-polymarket-math-strategy-research.md` | This research packet's conclusion layer. |
| `docs/gemini/2026-06-05-profitability-research-brief.md` | Ready Gemini prompt and decision questions. |
| `docs/gemini/2026-05-30-regime-prior-question.md` | Historical prior/shrinkage question and evidence. |
| `docs/gemini/2026-05-30-adverse-selection-followup.md` | Historical adverse-selection diagnosis prompt. |
| `docs/decisions/008-hawkes-process-design.md` | Existing Hawkes design and why it is deferred pending validation. |

Targeted code snippets or files:

| File | Why upload |
|---|---|
| `backend/routes/count_signals.py` | Actual live `p_final`, fee, EV, Kelly, and actionability logic. |
| `backend/engine/rate_model.py` | Gamma-Poisson posterior and NegBin predictive implementation. |
| `backend/engine/tweet_count.py` | Bracket probability wrapper and effective-hours integration. |
| `backend/engine/activity_profile.py` | Effective-hour profile. |
| `backend/data/historical_rates.py` | Prior dataset, interval-censored rows, `load_model()`. |
| `backend/data/xtracker_count.py` | Live count semantics and correction source of truth. |
| `backend/tests/backtest/backtest_count_signals.py` | Honest replay aligned to live correction `1.0`; legacy `0.932` is explicit comparison only. |
| `backend/scripts/alpha_test.py` | Current market-vs-model alpha test. |

Do not upload:

- `.env`
- `node_modules/`
- frontend screenshots or generated cache folders unless the question is UI
  specific
- raw secrets
- unrelated dirty working-tree changes

## 3. External Sources

| Source | URL | Use in NotebookLM | Questions it helps answer |
|---|---|---|---|
| Polymarket API overview | https://docs.polymarket.com/api-reference | Official API map: Gamma, Data, CLOB, auth boundaries. | Which data source owns market discovery, orderbook, fees, and trading? |
| Polymarket market data overview | https://docs.polymarket.com/market-data/overview | Event/market model and probability-price mapping. | How should `p_market` be interpreted and sourced? |
| Polymarket fees | https://docs.polymarket.com/trading/fees | Taker fee formula and fee handling. | Is current fee model in code aligned with platform fee semantics? |
| Polymarket orderbook | https://docs.polymarket.com/trading/orderbook | Public book, bid/ask, price history, fill-price/depth, WebSocket. | What execution fields must be logged for realistic paper trading? |
| XTracker API docs | https://xtracker.polymarket.com/docs | Posts endpoint and date/timezone semantics. | Does the count source match market windows and resolution source? |
| Wolfers and Zitzewitz, Prediction Markets | https://www.aeaweb.org/articles?id=10.1257%2F0895330041371321 | Market prices as information-aggregation baselines. | Should the model be benchmarked against market price rather than raw outcomes only? |
| Combining Probability Forecasts | https://academic.oup.com/jrsssb/article/72/1/71/7076442 | Linear pool limitations and recalibrated pooling. | Is `p_final` linear pooling good enough, or should it be recalibrated? |
| Classifier calibration survey | https://link.springer.com/article/10.1007/s10994-023-06336-7 | Reliability diagrams, ECE/binning cautions, proper scoring. | Which calibration metrics should be used beyond aggregate Brier? |
| Proper score decomposition | https://arxiv.org/abs/0806.0813 | Reliability and resolution decomposition for proper scores. | How to distinguish calibration from sharpness/resolution? |
| Glosten and Milgrom | https://business.columbia.edu/faculty/research/bid-ask-and-transaction-prices-specialist-market-heterogeneously-informed-traders | Adverse selection and bid-ask spread theory. | Why can modeled edge disappear when crossing the spread? |
| Polymarket orderbook microstructure | https://arxiv.org/abs/2604.24366 | Polymarket-specific longshot spread/depth findings. | What microstructure risks affect longshot bracket trades? |
| Hawkes social media tutorial | https://arxiv.org/abs/1708.06401 | Self-exciting process model for social media events. | Is Hawkes a plausible challenger for burst periods? |
| TiDeH | https://ojs.aaai.org/index.php/ICWSM/article/view/14717 | Time-dependent Hawkes with circadian effects for Twitter. | How should burst/circadian models be tested against Gamma-Poisson? |
| Kelly estimation risk | https://arxiv.org/abs/2508.18868 | Kelly sensitivity to probability/payoff estimation error. | How conservative should sizing be before live evidence exists? |

## 4. Source Notes

### Polymarket official docs

Key notes:

- Gamma/Data/CLOB are distinct APIs.
- CLOB public data includes book, prices, midpoints, spreads, price history, and
  fee-rate endpoints.
- Trading endpoints require authentication and remain out of scope for Mode B.
- Taker fees are market/category dependent and charged at match time.
- Orderbook depth must be considered for fill-price estimates.

NotebookLM checks:

- Does the current backend read the right source for fee/depth?
- Which fields should `#71 SCHED-01` log to make paper trading realistic?
- Does the existing backtest use enough orderbook information to estimate
  realizable returns?

### XTracker

Key notes:

- `/users/[handle]/posts` supports `startDate` and `endDate`.
- Docs say dates are stored in UTC and tracking periods are defined in Eastern
  time.
- The local project has already verified Post Counter parity on resolved
  windows and set live correction to `1.0`.

NotebookLM checks:

- Are event `start_date` and `close_date` aligned with XTracker windows?
- What count-quality warnings should block trade recommendations?
- How often should resolved-window parity be rechecked?

### Prediction markets and market benchmark

Key notes:

- Prediction markets are often strong information aggregators.
- The market price should be treated as a serious prior/baseline.
- A model must show incremental predictive value over `p_market`.

NotebookLM checks:

- Is `p_market` better than `p_model` on current fixtures?
- Does `p_final` improve over both?
- Does selected-subset edge have positive realized value?

### Forecast aggregation

Key notes:

- Linear pools are common and useful, but not automatically calibrated.
- Recalibrated transformations can be necessary.

NotebookLM checks:

- Should current `p_final` stay linear?
- Should pooling weight depend on elapsed fraction, posterior precision, or
  observed count quality?
- Is logit pooling safer near 0/1?

### Calibration and scoring

Key notes:

- Brier and logloss should be evaluated against outcome.
- Calibration/reliability and sharpness/resolution are distinct.
- Reliability diagrams need adequate sample handling.

NotebookLM checks:

- Which metrics should be mandatory in `#70 ALPHA-02`?
- Should the project prefer Brier, logloss, calibration slope, or realized edge
  regression for go/no-go?
- How many samples are needed before trusting selected-subset metrics?

### Microstructure and adverse selection

Key notes:

- Spreads can compensate liquidity providers for informed-trader risk.
- Longshot brackets may have spread/depth penalties that erase nominal edge.
- Polymarket-specific microstructure work warns against naive trade-direction
  and top-of-book assumptions.

NotebookLM checks:

- Does the current selection rule prefer longshots where spread premium is most
  damaging?
- Are YES/high-bracket trades systematically worse than NO/lower-bracket trades?
- What depth/slippage fields must be captured before real sizing?

### Hawkes and burst modeling

Key notes:

- Hawkes is plausible for recent-burst dynamics.
- Circadian Hawkes variants are relevant to social-media timing.
- Production integration is not justified until a challenger experiment beats
  Gamma-Poisson out of sample.

NotebookLM checks:

- What simple challenger should be tested first?
- Does Hawkes improve only Brier, or also selected-subset PnL after costs?
- Does Hawkes overfit sparse tweet-window samples?

### Kelly risk

Key notes:

- Kelly is sensitive to probability/payoff estimation error.
- Fractional Kelly and hard caps are appropriate until evidence is strong.

NotebookLM checks:

- Should current Kelly safety be reduced while `NO-ALPHA` remains unresolved?
- Should sizing be disabled for real money until selected-subset edge is
  positive?
- How should Brier/calibration-adjusted Kelly be triggered after enough samples?

## 5. NotebookLM Prompt

Use this prompt after uploading the local files and external sources:

```text
You are auditing a local Polymarket decision-support system for Elon Musk
tweet-count bracket markets.

Goal: determine whether the system has a tradable edge over Polymarket market
prices after fees, spread, depth, slippage, and manual execution delay.

Please answer:
1. What is the current model and signal pipeline, according to the local files?
2. Does the evidence support exploitable alpha, or only aggregate calibration?
3. What does the literature imply about using p_market as a benchmark?
4. Is linear p_final pooling justified, or should it be tested against logit or
   calibrated pooling?
5. What are the highest-risk gaps before live-money sizing?
6. What exact Codex/Gemini tasks should be done next, in order?

Do not recommend automated exchange order placement. Keep Mode B manual /
read-only exchange safety.
```

## 6. Expected NotebookLM Output

Ask NotebookLM for:

- one-page executive answer;
- source-backed evidence table;
- list of contradictions or stale local facts;
- recommended next tasks;
- questions that require Gemini math decision;
- questions that require Codex implementation only.

## 7. Current Working Conclusions

- `#78 BT-06` is now implemented locally: backtest default uses correction
  `1.000`; legacy `0.932` remains an explicitly labelled comparison row.
- Primary signal after BT-06/ALPHA-02 is `NO-ALPHA`: `p_final` improves over
  raw `p_model`, but does not beat `p_market` on Brier or actionable subset.
- `#70 ALPHA-02` is also implemented locally; current alpha evidence is
  negative after phase and actionable-subset checks.
- `#79 CALIB-04` should be a Gemini decision, not a Codex math edit.
- `#71 SCHED-01` should wait until the evidence path is clear or be explicitly
  framed as paper-data collection only.
