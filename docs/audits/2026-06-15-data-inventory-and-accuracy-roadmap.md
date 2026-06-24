# Data Inventory And Accuracy Roadmap

Date: 2026-06-15
Scope: local data sources, evidence coverage, and accuracy data gaps.

## Executive Summary

- The live system is data-backed for market discovery, tweet counts, prior calibration, current order-book gates, signal history, and paper trades.
- The largest accuracy/profitability blocker is execution realism: historical fixtures have midpoint price history but no explicit historical bid/ask/depth.
- Forward evidence status: **INSUFFICIENT_FORWARD_EVIDENCE** because resolved paper trades are below the target sample size.
- External internet datasets can help with older tweet timestamps, but they are secondary to official Polymarket/XTracker endpoints and locally collected bid/ask/fill evidence.

## Data Used Now

- **Polymarket Gamma API**: open/closed event discovery, bracket metadata, current outcome prices, fee schedule, `clobTokenIds`, and resolution fields.
- **XTracker API**: live @elonmusk post counts and historical post timestamps for market windows.
- **Historical prior windows**: local `backend/data/historical_rates.py` calibration rows for Gamma-Poisson prior fitting.
- **Activity profile**: hourly effective-time weights used by the count model.
- **CLOB order book**: current top-of-book/depth/slippage gates during live `/api/count-signals` calls.
- **DuckDB evidence**: `signal_history`, `paper_trades`, `decisions`, and `scheduler_runs` when present.
- **Offline fixtures**: walk-forward resolved markets, tweet timestamps, and CLOB `/prices-history` rows for Brier/alpha diagnostics.

## Current Local Coverage

### Historical Prior

- Included calibration windows: **58**; excluded metadata rows: **10**
- Date range: **2024-09-30** .. **2026-05-12**
- Source/semantics mix: `exact=32, interval_censored=26, kaggle_csv=27, polymarket_resolved_bracket=26, reviewed_exact_count=1, xtracker_count=4`

### Offline Backtest Fixtures

- Walk-forward fixture: **67** markets, **1803** brackets, **246875** price rows
- Fixture period range: **2024-05-31T16:16:17.311648+00:00** .. **2026-05-30T16:00:00+00:00**
- Tweet sources: `musk_tweets_csv=7, xtracker=60`
- Explicit historical bid/ask rows: **0/246875**
- Checkpoint bid/ask snapshots: **0/5409** explicit
- Single-price checkpoint proxies: **5409**
- Local tweet CSV: **55099** rows, date range **2010-06-04 18:31:57+00:00** .. **2025-04-13 21:28:44+00:00**

### DuckDB Evidence

- DuckDB status: **ok**
- Tables: `decisions, markets, paper_config, paper_trades, scheduler_runs, signal_history, tweets`
- Signal history: **2652** rows across **243** markets; actionable rows **71**
- Signal rows with top-of-book: **625**; spread **625**; slippage **600**
- Paper trades: **36** total, **11** open
- Resolved paper trades: **25** / target **50**
- Paper PnL recorded: **$308.31**
- Decisions: **1** total, **0** resolved
- Scheduler runs: **0**
- Forward evidence status: **INSUFFICIENT_FORWARD_EVIDENCE**

## Data Gaps Blocking Better Accuracy

1. **Historical execution quotes**: CLOB `/prices-history` rows are useful for market-probability Brier, but they do not provide executable bid/ask/depth. Historical execution/PnL replay remains blocked until explicit bid/ask snapshots or live-paper fills exist.
2. **Forward paper sample size**: Go/No-Go requires at least 50 resolved paper trades; current local evidence is below that threshold.
3. **Fill realism**: the system logs simulated size and paper entry price, but does not yet store user quote-to-fill latency, actual manual fill price, or depth-at-size for the intended order.
4. **Exact resolved counts**: interval-censored resolved brackets are useful but weaker than exact Post Counter/XTracker close counts.
5. **External tweet datasets**: local CSV history can be stale and may not match Polymarket count semantics for replies/reposts/quotes.

## What To Collect Next

1. **Live quote snapshots for every signal**: token_id, side, best bid/ask, top levels, spread, depth-at-size, slippage estimate, and quote timestamp.
2. **Paper execution evidence**: signal timestamp, manual-open timestamp, actual entry price, intended size, filled size, and reason for skipped fills.
3. **Resolved exact counts**: at market close, store exact XTracker/Post Counter count, actual bracket, event slug, and resolution timestamp.
4. **Market-state snapshots**: accepting orders, closed/resolved flags, fees, volume, and liquidity at signal time.
5. **Weekly promotion dataset**: merge signal_history + paper_trades + exact resolution counts into a stable validation table for `evaluate_gonogo.py`.

## Internet Dataset Verdict

- External internet datasets: **secondary, not primary**.
- Search the internet for datasets only when they provide exact tweet timestamps or older resolved windows that official/local sources do not cover.
- Reject a dataset unless it passes count semantics, freshness, timezone, deduplication, deletion/repost handling, and license checks.
- Prefer official Polymarket/XTracker endpoints for market metadata, current order book, price history, trackings, and posts.
- Do not use generic Kaggle-style tweet CSVs to validate profitability unless their exact count semantics match Polymarket's Post Counter for the target window.

## Recommended Implementation Tickets

1. `DATA-QUOTE-01`: persist live CLOB book snapshots for every count signal through the backend writer boundary.
2. `PAPER-FILL-01`: add optional manual fill fields to paper trades and UI logging so execution delay/slippage can be measured.
3. `RESOLVE-COUNT-01`: persist exact close counts when auto-resolve determines actual brackets.
4. `EVIDENCE-MART-01`: build a read-only joined evidence view/report that feeds Go/No-Go and calibration diagnostics.
5. `EXTERNAL-DATA-01`: if needed, research external tweet datasets with a license/count-semantics checklist before import.

## Source Notes

- Polymarket `GET /prices-history` returns historical market price points as `{t, p}`; this supports Brier but not executable bid/ask replay: https://docs.polymarket.com/api-reference/markets/get-prices-history
- Polymarket `GET /book` is the public current order-book endpoint for bid/ask and depth snapshots: https://docs.polymarket.com/api-reference/market-data/get-order-book
- Polymarket's market-data overview lists public CLOB prices/orderbooks including `/prices-history`, `/book`, `/midpoint`, and `/spread`: https://docs.polymarket.com/market-data/overview
- XTracker `/users/[handle]/posts` and `/users/[handle]/trackings` are the official post and tracking endpoints used for count windows: https://xtracker.polymarket.com/docs
