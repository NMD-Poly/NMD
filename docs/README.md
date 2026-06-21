# Docs Index And Freshness Map

Last reviewed: 2026-06-21

Use code, tests, command output, `AI_CONTEXT.md`, `STATE.md`, `CONTEXT.md`,
`STRATEGY.md`, and Linear as the current source of truth. Files under `docs/`
are supporting evidence, historical decisions, research packets, and ticket
snapshots; they are not automatically live instructions.

## Current / Active

- `docs/guides/loop-coding-protocol.md` - active default operating protocol
  for non-trivial Codex loop-coding work with subagents, Linear, validation,
  failure handling, and context hygiene.
- `docs/guides/agent-git-and-graph-workflow.md` - active Git, task branch,
  commit/PR permission, handoff, and graph workflow for agents.
- `docs/guides/agent-handoff-and-pr-template.md` - active template for final
  Codex reports, draft PR descriptions, blocker reports, and handoff notes.
- `docs/tickets/LINEAR-loop-coding-template.md` - active Linear issue template
  for tasks that should be safe for autonomous loop-coding execution.
- `docs/audits/2026-06-06-variable-provenance-audit.md` - current math and
  variable provenance audit. Still requires CALIB-04 / Gemini decision before
  changing prior or pooling math.
- `docs/audits/2026-06-06-policy-grid-validation.md` - current policy-gate
  grid result. Status is `TESTED BUT NOT OOS-VALIDATED POLICY DEFAULTS`.
- `docs/audits/2026-06-07-docs-code-sync.md` - earlier docs/code
  synchronization pass and accepted intentional historical references. Its
  prior/runtime snapshot is superseded by the 2026-06-21 alignment note.
- `docs/audits/2026-06-21-runtime-docs-alignment-plan.md` - current
  runtime/docs alignment plan. Key status: backend health is ok, but continuous
  paper collection is not proven because scheduler health is stale.
- `docs/research/2026-06-05-polymarket-math-strategy-research.md` - active
  research packet for NotebookLM/Gemini. Treat research-dependent conclusions as
  pending until Gemini deepresearch returns.
- `docs/research/2026-06-05-notebooklm-source-pack.md` - active upload/source
  pack for research.
- `docs/gemini/2026-06-05-profitability-research-brief.md` - active Gemini
  decision brief; not itself a Gemini verdict.

## Historical / Superseded

- `docs/audits/2026-05-30-system-audit.md` - historical audit snapshot. Current
  live correction is `1.0`; any `0.932` reference here is superseded.
- `docs/tickets/*.md` - historical ticket snapshots. Use Linear plus
  `AI_CONTEXT.md` / `STATE.md` for live priority.
- `docs/gemini/2026-05-30-*.md` - historical Gemini prompts from the earlier
  prior/adverse-selection investigation. They retain old numbers for audit
  history only.
- `docs/decisions/001-project-init.md` - accepted historical ADR; still aligned
  on Mode B/manual execution and no automated order placement.
- `docs/decisions/006-accuracy-improvement-architecture.md` - superseded ADR
  reference. Its old positive-backtest framing is no longer current.
- `docs/decisions/007-paper-trading-system-design.md` - implemented design
  reference; current API behavior is in `backend/routes/paper_trades.py`.
- `docs/decisions/008-hawkes-process-design.md` - deferred design reference.
  Do not implement Hawkes from this document without fresh held-out evidence and
  Gemini/product approval.

## Live Facts Verified In This Pass

- `backend.data.historical_rates.load_model()` returns, for the 2026-06-21
  reference date, `alpha=6.3464`, `beta=4.5443`, `E[lambda]=1.3966`.
- `backend/data/xtracker_count.py` live correction default is `1.0`; legacy
  `0.932` may appear only as an explicitly labelled comparison candidate.
- `POST /api/count-signals` uses `p_final = w*p_model + (1-w)*p_market`, then
  evaluates fee, EV, Kelly, actionability, and blocked reasons from `p_final`.
- New count-signal positions are blocked under 6 hours remaining.
- Current local evidence after BT-06 / ALPHA-02 is `NO-ALPHA`.
- Policy-grid status is `NO_VALIDATED_POLICY` /
  `TESTED BUT NOT OOS-VALIDATED POLICY DEFAULTS`.
- Linear is the live planning/status source. Old Task Master IDs are historical
  labels only.
- Runtime status can be stale even when `/health` is `ok`; prove continuous
  paper collection through `/api/scheduler-health.scheduler.fresh`.
- `POST /api/count-signals` uses CLOB `/book` when `token_id` is available and
  folds OBI/VAMP/slippage into tradeability. `signal_history` stores
  top-of-book and derived fields, not raw L2 book levels.
