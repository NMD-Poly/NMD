# 2026-05-30 System Audit

> Historical snapshot. Use `AI_CONTEXT.md`, current code/tests, and `STATE.md`
> for live agent context. Numbers below describe the 2026-05-30 audit state and
> may intentionally differ from current fitted prior/test counts.

## Scope

Deep pass over the trading system, math assumptions, signal engine, backtest,
external API assumptions, and root markdown files. The audit used repository
code/tests as the primary source of truth and live Gamma API samples where the
behavior depends on current Polymarket data.

## Fixed Findings

| Priority | Finding | Evidence | Fix |
|---|---|---|---|
| P0 | Gamma discovery missed current tweet-count events. `tag=Elon Musk` returned 0 usable tweet events, while `series_slug=elon-tweets` returned 3 open events including `june-2-june-9`. | Live Gamma curl snapshots on 2026-05-30. | Removed dependency on `active=true`, added robust future-close filtering, `resolved=false` filtering, and `series_slug=elon-tweets` fallback. |
| P1 | Fee max `0.018` was an unsupported hardcoded number for current Musk tweet-count markets. Live Gamma market metadata showed `feeSchedule.rate=0.05`, `exponent=1`, implying max fee `0.0125` at 50/50. | `/tmp/gamma_elon_series.json` live payload fields: `feeSchedule`, `feeType=culture_fees`. | Added market fee schedule parsing, passed it from `/api/markets` to `/api/count-signals`, changed fallback fee model to `rate * (p*(1-p))^exponent`, and updated tests/docs. |
| P1 | Backtest documentation mixed old synthetic/positive replay results with the current walk-forward replay. | Current command reports 13 markets, normalized Brier `0.0362`, replay PnL `-$115.68`, win rate `1/13`. | Renamed backtest output to distinguish market-total vs normalized per-bracket Brier and updated `README.md`, `STATE.md`, `TDD.md`, `STRATEGY.md`. |
| P2 | Docs still said all API endpoints had no auth after `SECURITY-01`. | `backend/main.py` uses optional Bearer auth when `API_KEY` is set; frontend sends `VITE_API_KEY`. | Updated `CONTEXT.md` env/security sections. |
| P2 | Project docs repeated legacy signal rule `direction=NONE if |edge|<0.05`, but count-signals now gates on net EV ROI and horizon. | `backend/routes/count_signals.py` uses `fee_block.net_ev_roi >= ev.ev_threshold` and `hours_remaining >= 6`. | Updated `AGENTS.md`, `CONTEXT.md`, `GEM_PROMPT.md`, and `WORKFLOW.md` to match current owner layer. |
| P2 | `CLAUDE.md` instructed manual `.taskmaster/tasks/tasks.json` edits and mandatory Codex commits, conflicting with current AGENTS rules. | Local file instructions conflicted with repository workflow. | Updated `CLAUDE.md` to use Task Master CLI and commit only on explicit request. |

## Open Risks

- Task Master data is inconsistent: current file has duplicate IDs `47` and `48`; status also conflicts with `STATE.md` for some completed calibration tasks. Do not hand-edit the file; use CLI cleanup when provider/network is available.
- `COUNT_SIGNAL` now uses market fee schedule when frontend passes it, but legacy `/api/signals` still uses the default fallback because it has no market metadata.
- XTracker correction `0.932` is evidence-backed by the existing script/sample, but it remains temporally unstable and should be recalibrated as more resolved markets accumulate.
- Backtest normalized Brier looks good, but replay PnL is negative. Treat model probability calibration and profitability as separate gates.
- Adams Gap remains structurally implemented but unconnected because there is no live volume feed in the count-signal path.

## Verification Snapshot

- `python3 -m pytest backend/tests/unit backend/tests/integration -q` → `292 passed`
- `PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py` → 13 markets; normalized per-bracket Brier `0.0362`; replay PnL `-$115.68`
- `cd frontend && npx tsc --noEmit` → passed
- Live Gamma checks:
  - `events?active=true&closed=false&tag=Elon%20Musk&limit=200` → 0 usable tweet-count events
  - `events?closed=false&tag=Elon%20Musk&limit=200` → 0 usable tweet-count events
  - `events?closed=false&series_slug=elon-tweets&limit=200` → 3 usable open tweet-count events
