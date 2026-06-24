# Docs / Code Synchronization Audit

Date: 2026-06-07
Scope: `docs/` only

## Verdict

The current `docs/` set is usable after labeling old snapshots explicitly. No
runtime/API/schema change is required from this pass. The remaining stale-looking
terms are retained only inside historical snapshots, legacy comparison rows, or
research prompts.

## Code Facts Checked

- `backend.data.historical_rates.load_model()` prints
  `alpha=6.4137`, `beta=4.5933`, `E[lambda]=1.3963` from 58 included and 10
  excluded historical windows.
- `backend/data/xtracker_count.py` sets `TWEET_COUNT_CORRECTION = 1.0`.
- `backend/routes/count_signals.py` computes `p_final`, uses `edge =
  p_final - p_market`, applies EV/Kelly/actionability gates from `p_final`, and
  blocks new count-signal positions when `hours_remaining < 6.0`.
- `backend/scripts/alpha_test.py` emits `FINAL VERDICT: NO-ALPHA` unless the
  actionable subset beats the market.
- `backend/scripts/policy_grid_search.py` reports `NO_VALIDATED_POLICY` and
  `DEFAULT_POLICY_UNVALIDATED` when OOS proof fails.
- `task-master next` currently reports `#71 SCHED-01`, while `AI_CONTEXT.md`
  treats it as a signal rather than an override.

## Changes Made

- Added `docs/README.md` as the freshness map for active vs historical docs.
- Marked old ticket and Gemini prompt files at the top, because bottom-only
  historical banners were easy to miss.
- Marked ADR-006 as superseded by current NO-ALPHA / policy-grid evidence.
- Marked ADR-008 as a deferred design reference, not an implementation order.
- Updated the 2026-05-30 audit risk note so `0.932` is no longer presented as a
  live correction candidate.

## Intentional Historical References

These terms may still appear in `docs/` after this pass:

- `0.932` - allowed only as a legacy diagnostic comparison or in historical
  prompts/tickets.
- `5.208` / `3.861` - allowed only in historical Gemini prompts describing the
  old prior state.
- `BROKEN-VALIDATION` - allowed only as a possible Gemini verdict label or a
  statement that the current status is no longer broken validation.
- `p_model - p_market` - allowed only in historical diagnosis or as a contrast
  with current `p_final - p_market`.
- `#78` / `#70` - allowed only as completed historical evidence steps; current
  work should not restart them unless new data invalidates the evidence.

## Pending External Input

Gemini deepresearch is pending. This audit does not decide CALIB-04, change
prior math, change pooling formulas, or promote any Hawkes design. Update the
active research/strategy context only after Gemini returns a concrete decision
or new evidence standard.
