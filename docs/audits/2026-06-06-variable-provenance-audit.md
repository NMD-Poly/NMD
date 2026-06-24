# Variable Provenance Audit - Math And Probability

Date: 2026-06-06
Scope: backend math, market data parsing, signal gates, backtest/alpha evidence,
and active docs for Musk tweet-count bracket markets.

## Verdict

The active count-signal path is mostly defensible:

- `alpha`, `beta`, and `E[lambda]` are fitted from local historical windows, not
  invented constants.
- `p_model` is a Gamma-Poisson / Negative Binomial posterior predictive
  probability.
- fees, EV, side-aware Kelly, gamma reduction, and count correction have explicit
  formulas and tests.
- `p_final` intentionally shrinks `p_model` toward `p_market`, so the market is
  treated as the benchmark rather than ignored.

One live-path issue was found and fixed in this audit: malformed Gamma
`outcomePrices` used to silently become `p_market=0.5`. That was a real
"from thin air" value. Invalid/missing prices now make the market parser return
`None` instead of producing a synthetic probability.

The remaining risky variables are not hallucinations in code, but policy
assumptions. A first train/validation/OOS grid now exists in
`backend/scripts/policy_grid_search.py`; it did not validate the current
defaults or any selected challenger as profitable.

## Source-Backed Variables

| Variable / Block | Status | Provenance | Notes |
|---|---:|---|---|
| `alpha=6.4137`, `beta=4.5933`, `E[lambda]=1.3963` | OK | `backend.data.historical_rates.load_model()` fitted from 58 included windows with recency-weighted method of moments | Data-backed, but interval-censored windows still use midpoint representatives. Needs CALIB-04 decision before treating as final. |
| `TWEET_COUNT_CORRECTION=1.0` | OK | `backend/data/xtracker_count.py`; DATA-09/DATA-10 parity against resolved Post Counter | Keep 0.932 only as legacy comparison, never live default. |
| `p_model` | OK | Gamma-Poisson conjugacy: posterior `Gamma(alpha+k, beta+h_eff)`, future count via Negative Binomial | This is mathematically standard for Poisson rates with Gamma prior. |
| `effective_hours` / hourly weights | Mostly OK | Calibrated activity profile, normalized to mean 1.0 / sum 24 | The profile is data-informed, but smoothing `eta=0.15` remains a calibration assumption. |
| Polymarket fee formula | OK | Official Polymarket docs: `fee = shares * feeRate * p * (1-p)` | Code computes per-share fee as `fee_rate * p * (1-p)` when `feeSchedule` exists. |
| `fee_rate`, `fee_exponent` | OK with caveat | Parsed from Gamma `feeSchedule`; fallback is local conservative default | Official docs now show category-specific rates, so fallback `0.05` must be treated as fallback, not proof of a specific market fee. |
| CLOB bid/ask/spread | OK | Official CLOB orderbook: bids/asks plus best bid/ask and spread | Code fetches read-only orderbook; no order placement. |
| `p_final` | Heuristic, allowed | `w*p_model + (1-w)*p_market`, `w=effective_elapsed/(effective_elapsed+effective_remaining)` | Defensive shrinkage, but not proven calibrated. Must be compared against logit/precision pooling in CALIB-04. |
| EV / side denominator | OK in active count path | YES ROI divides by `p_market`; NO ROI divides by `1-p_market` | Active `count_signals` uses `apply_fees()` + `compute_ev()`. |
| Kelly | OK | Full Kelly simplified for binary shares, then fractional safety and 10% position cap | Formula is correct only if `p_final` is a calibrated probability. Keep conservative caps. |
| Gamma reduction | OK as risk policy | `sqrt(T_remaining/T_initial)` | Not an alpha model; it only reduces terminal-risk size. |

## Policy Assumptions Needing Calibration

These values are documented and conservative. They are now explicitly testable,
but the first OOS grid did not validate them. They must not be described as
"proven optimal" or alpha-producing.

| Variable | Current value | Why it exists | Current validation status |
|---|---:|---|---|
| `P_FLOOR` | `0.12` | Avoid extreme longshots/favorites where fees/spread/adverse selection dominate | Tested in grid; default policy not OOS-validated. |
| `DELTA_MAX` | `0.15` | Prevent overconfident disagreement with market price | Tested in grid; selected challenger tightened to `0.08` but still failed OOS proof. |
| `MIN_OBSERVED` | `0.15` or at least 1 tweet | Avoid trading from raw prior early in window | Tested in grid; selected challenger used `0.00` but did not validate profitability. |
| `MAX_SPREAD_ALLOWED` | `0.05` | Avoid paying too much spread | Tested in grid; selected challenger tightened to `0.03` but OOS CI crossed zero. |
| `MIN_VOLUME_24H_USD` | `1000` | Coarse liquidity gate when L2 book is absent | Not in historical grid; replace with depth-at-size from CLOB when available. |
| `THIN_BOOK_SIZE_USD` | `50` | Top-of-book depth guard | Not in historical grid; calibrate to intended order size. |
| slippage ratio | `slippage <= 0.5 * abs(edge)` | Block trades where microstructure eats edge | Tested in spread/slippage proxy grid; no validated policy found. |
| EV thresholds | `12% / 9% / 7%` | Require larger edge for shorter horizons | Refit from paper/live PnL after costs. |
| Kelly safety | `0.15 / 0.20 / 0.25` | Estimation-risk mitigation | Keep until `p_final` beats `p_market` after costs. |
| `tau_days` | `45` | Recency half-life in prior fit | Tau sweep says tau is not the main lever; do not optimize only tau. |
| backtest execution delay | `15 min` | Manual execution realism | Collect actual decision-to-quote/fill delays in scheduler. |
| backtest max price staleness | `3 h` | Reject stale historical quotes | Validate against available CLOB snapshot density. |
| modeled fallback spread | `0.01 + 0.04*uncertainty`, capped `[0.01,0.08]` | Used only when historical fixture has midpoint but no bid/ask | Replace with real historical spread snapshots where possible. |

## Legacy / Deprecated Variables

These should not drive real or paper profitability conclusions:

- `backend/engine/bayesian.py` weights `0.6 / 1.2 / 0.8` are hand-tuned
  sentiment/entity/volatility weights for the old LLM/sentiment path.
- `backend/models/thesis.py` entity boosts such as `0.08`, `0.07`, etc. are
  manual lexicon heuristics, not calibrated tweet-count variables.
- `backend/routes/estimates.py` confidence interval `p_model +/- 0.10` is a UI
  placeholder, not a probabilistic interval.
- `backend/engine/edge.py` threshold `0.05` belongs to legacy `/api/signals`;
  the active count-signal route uses fee-aware EV gates instead.

Found issue for future approval: legacy `rule_estimate()` computes
`ev_roi = abs(p_model-p_market)/p_market` even when the implied side is NO.
The mathematically correct NO denominator is `1-p_market`. Do not use that
legacy path for live decision-making unless this formula is fixed with an
explicit trading-formula approval.

## Required Next Checks

1. CALIB-04 should decide whether to keep linear `p_final`, move to logit or
   precision pooling, or recalibrate `p_final` by phase/price bucket.
2. SCHED-01 should collect live-paper evidence snapshots before any real-money
   Go/No-Go.
3. Execution modeling should move from midpoint/fallback spread to actual
   bid/ask/depth/fill-price simulation.
4. All reports should separate:
   - data-backed parameters;
   - formula-derived variables;
   - conservative policy gates;
   - legacy/deprecated heuristic variables.

## External References Checked

- Polymarket API overview: https://docs.polymarket.com/api-reference
- Polymarket market data overview: https://docs.polymarket.com/market-data/overview
- Polymarket fees: https://docs.polymarket.com/trading/fees
- Polymarket orderbook: https://docs.polymarket.com/trading/orderbook
- XTracker API docs: https://xtracker.polymarket.com/docs
