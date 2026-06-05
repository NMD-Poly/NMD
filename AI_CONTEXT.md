# AI_CONTEXT.md - Current Agent Context

Last updated: 2026-06-05
Owner: Maksym
Status: active

This file is the first compact context file for Codex, Gemini, NotebookLM, and
other AI tools working in this repository. It is intentionally short. Use code,
tests, runtime output, and API responses as the final source of truth.

## Active AI Workflow

- Gemini Gem "Polymarket Manager" is the project manager, research/math
  reviewer, and Codex ticket author.
- Codex implements Gemini tickets, validates, updates context docs named in the
  ticket, and creates a focused task commit when validation passes and the ticket
  allows it.
- NotebookLM stores long research/source packs. Keep only compact conclusions in
  this file.
- Claude/Cowork is deprecated for this repository workflow.

## Current Mission

Build a working local decision-support system for Elon Musk tweet-count
Polymarket bracket markets.

The immediate product goal is not more UI polish. It is to prove or disprove a
tradable edge on real data, then automate live-paper evidence collection.

## Current Trading State

- Mode: Mode B, manual execution only.
- Exchange safety: read-only backend. No automated order placement.
- Strategy: Gamma-Poisson tweet-count model with activity-profile effective
  hours, market shrinkage, fee/EV/Kelly/gamma sizing, and tradeability gates.
- Evidence status: model calibration can look good, but profitability is not
  proven. Current replay PnL is negative.

Current live prior from `backend.data.historical_rates.load_model()`:

```text
alpha=6.4137
beta=4.5933
E[lambda]=1.3963 tweets/effective-hour
windows=58 included, 10 excluded metadata
```

The older `5.2082 / 3.8610` values are fallback constants in
`backend/engine/rate_model.py`, not the live fitted model.

## Source Of Truth Matrix

| Topic | Primary source | Notes |
|---|---|---|
| Runtime behavior | Code, tests, command output | Trust this over stale docs. |
| Current AI context | `AI_CONTEXT.md` | First file to read. |
| Current backlog/status | `STATE.md` plus Task Master | Task Master `next` can pick a useful but non-critical task. |
| Trading policy/math intent | `STRATEGY.md` | If code differs, flag drift before changing math. |
| Code architecture/API map | `CONTEXT.md` | Use for routes, modules, contracts. |
| Validation rules | `TDD.md` | Use for test selection and acceptance. |
| Product requirements | `REQ.md` | Use for scope and invariants. |
| Gemini audit packet | `SYSTEM_DESCRIPTION_FOR_GEMINI.md` | Best current single-file code behavior summary for math review. |
| Gemini manager prompt | `GEM_PROMPT.md` | Defines ticket format, context refresh, and research protocol. |
| AI workflow | `WORKFLOW.md` | Defines Gemini -> Codex -> context/commit loop. |
| UI design | `DESIGN.md` | Read only for frontend/design work. |

## Critical Path

Until profitability is proven, prefer this order unless Maksym explicitly
chooses another priority:

1. `#78 BT-06` - rerun honest walk-forward replay after count fixes.
2. `#70 ALPHA-02` - stratified alpha test by window phase on real fixtures.
3. `#79 CALIB-04` - Gemini prior/calibration decision if replay/alpha requires
   math changes.
4. `#71 SCHED-01` - continuous live-paper scheduler once the evidence path is
   clear, or earlier only if the explicit goal is forward data collection.

Task Master currently recommends `#71`, but that is not automatically the best
profitability-first next step.

## Count-Signal Behavior To Remember

`POST /api/count-signals` does not trade directly from raw `p_model`.

The current code computes:

```text
p_final = w * p_model + (1 - w) * p_market
edge = p_final - p_market
```

Then fee, EV, Kelly, and actionability are evaluated from `p_final`.

Important live gates include:

- horizon block: no new position under 6 hours remaining;
- `P_FLOOR = 0.12`;
- `DELTA_MAX = 0.15`;
- `MIN_OBSERVED = 0.15` elapsed fraction or at least 1 tweet observed;
- spread, depth/liquidity, book, slippage, count-quality, and market
  tradability gates;
- no automated order execution.

## Validation Commands

Use the smallest command that covers the changed surface.

```bash
python3 -m pytest backend/tests/unit backend/tests/integration -q
PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
cd frontend && npx tsc --noEmit
PYTHONPATH=. python3 -c 'from backend.data.historical_rates import load_model; m=load_model(); print(m.alpha, m.beta, m.alpha/m.beta)'
python3 -m json.tool .taskmaster/tasks/tasks.json
PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" npx -y -p node@22 -p task-master-ai task-master list
```

For documentation-only changes, syntax/JSON checks plus targeted `rg` audits
are sufficient.

## Hard Rules

- Never read, print, or commit `.env`.
- Task-based commit policy: after a verified coherent task, Codex may create one
  focused Conventional Commit when the Gemini ticket allows it. Stage only the
  files needed for that task.
- Do not commit if validation failed, secrets are present, the ticket says
  `no commit`, or unrelated overlapping worktree changes cannot be separated
  safely.
- Do not amend, rebase, reset, stash, push, or delete files unless the user
  explicitly asks.
- Do not add production dependencies without explicit approval.
- Use `python3`, not `python`.
- In Codex shell sessions, prefer
  `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH"` for node/npm/bun commands.
- Use `rg`/`rg --files` for repo discovery. Avoid raw `find`/`tree` views that
  include `node_modules`, `dist`, caches, and generated artifacts unless that is
  the explicit task.

## Where To Look

- Main signal endpoint: `backend/routes/count_signals.py`
- Prior data and `load_model()`: `backend/data/historical_rates.py`
- Core model: `backend/engine/rate_model.py`
- XTracker count semantics: `backend/data/xtracker_count.py`
- Market discovery: `backend/data/polymarket.py`
- Backtest: `backend/tests/backtest/backtest_count_signals.py`
- Alpha test: `backend/scripts/alpha_test.py`
- Dashboard: `frontend/src/components/`

## Context Refresh Triggers

Refresh this file after changes to runtime behavior, APIs/schemas, tests,
trading math, collectors, backtest/alpha/calibration outputs, Task Master
priority/status, or Gemini/NotebookLM research decisions that affect strategy.
During active work, refresh it if it is older than the latest meaningful commit
or older than one week.
