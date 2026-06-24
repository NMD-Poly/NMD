# Linear Notes: Profitability Evidence

Date: 2026-06-20

## Current Conclusion

The system is not ready for real-money trading. The current goal is to prove or
disprove a tradable edge with paper-only, execution-realistic evidence.

Existing model diagnostics are useful, but they are not enough to prove profit:

- `p_final` still does not beat `p_market` on the actionable subset.
- Historical CLOB fixtures contain midpoint/price-history data, not executable
  historical bid/ask/depth.
- Forward paper evidence is still below the Go/No-Go sample target.
- Reported paper PnL can be distorted by one large outlier unless execution
  evidence and segment-level results are tracked.

## Why Manual Fill And Latency Fields Matter

Manual fill and latency fields turn a paper trade from an idealized signal into
execution evidence.

Without them, we know what the system recommended, but not whether the edge was
actually tradable after the user opened Polymarket, waited, submitted an order,
and got filled at a real price.

They let us answer the questions that decide whether the system can make money:

- Did the trade fill near the quoted price, or did the edge disappear?
- How much EV is lost between signal time and fill time?
- Which delays, spreads, quote ages, or thin books turn positive signals into
  losing trades?
- Are profitable paper results repeatable, or only the result of one outlier?
- Should the UI/manual workflow remain Mode B, or is it too slow for this market?

Minimum useful fields:

- `signal_id` or stable join fields to `signal_history`
- `manual_opened_at`
- `manual_submitted_at`
- `manual_filled_at`
- `intended_size`
- `filled_size`
- `actual_fill_price`
- `fill_status`
- `fill_failure_reason`

## Linear Task Candidates

### PAPER-FILL-01: Store Manual Fill Evidence

Add optional manual fill fields to paper trades and expose them in the UI/API.

Done means each paper trade can record intended size, actual fill price, filled
size, fill status, and timestamps for open/submit/fill.

Primary signal: at least 95% of new paper trades have complete fill metadata or
an explicit skip/no-fill reason.

### SIGNAL-TRADE-LINK-01: Link Trades To Signal Snapshots

Make every paper trade traceable back to the signal and quote context that
created it.

Done means a paper trade can be joined to `signal_history` fields such as
`p_model`, `p_final`, `p_market`, best bid/ask, spread, slippage, quote time,
blocked reasons, and window timing.

Primary signal: a read-only query can produce one row per paper trade with both
model context and execution context.

### EXECUTION-REPORT-01: Add Execution Realism Report

Create a read-only report that measures realized execution quality.

Required slices:

- quote-to-fill latency bucket
- spread bucket
- quote age bucket
- direction
- price bucket
- observed-count / elapsed-window bucket

Primary signal: the report shows net PnL, win rate, realized edge, and slippage
attribution by segment.

### GONOGO-EXEC-01: Require Execution Evidence In Go/No-Go

Update the Go/No-Go evaluator so promotion cannot pass on idealized paper entry
prices alone.

Done means Go/No-Go uses `actual_fill_price` when present, requires fill
metadata completeness, and reports whether profit survives fees, spread,
slippage, and manual delay.

Primary signal: evaluator returns `INSUFFICIENT_DATA` or `NO_GO` when fill
evidence is missing or incomplete.

### OPS-COLLECT-01: Keep Continuous Paper Collection Fresh

Ensure paper-only collection is actually running and observable.

Done means backend health, scheduler freshness, signal freshness, scheduler
runs, paper writes, and backup/accounting status are visible from one health
check.

Primary signal: no stale collection gaps during a 7-day paper evidence window,
unless the market universe is genuinely empty.

## Promotion Criteria To Keep In Mind

Do not treat the system as profit-ready until all of these are true:

- at least 50 resolved paper trades;
- actionable `p_final` beats `p_market`;
- net PnL is positive after actual fills and costs;
- bootstrap lower bound is positive;
- win rate is at least 55%;
- fill metadata completeness is at least 95%;
- results are not dominated by one large outlier;
- evidence is stable for at least 4 weeks on frozen rules.

