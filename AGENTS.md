# AGENTS.md

This file applies to the whole repository unless a deeper `AGENTS.md` overrides
it.

## First Read

Read `AI_CONTEXT.md` first. It is the compact current context for agents.

The active manager is Gemini Gem "Polymarket Manager". Gemini writes Codex
tickets and decides which context docs must be refreshed. Claude/Cowork is
deprecated for this repository workflow.

For non-trivial work, then read only the docs needed for the surface:

1. `REQ.md` - product scope and acceptance criteria.
2. `CONTEXT.md` - architecture, routes, APIs, repository map.
3. `STATE.md` - current backlog/status.
4. `STRATEGY.md` - trading math and risk policy.
5. `TDD.md` - validation strategy.
6. `DESIGN.md` - UI guidance, only for frontend/design work.

Trust code, tests, runtime output, schemas, and API responses over stale docs.
When a doc conflicts with code, flag the drift before changing behavior.

## Operating Standard

- Answer in the user's language.
- Be autonomous by default: inspect, decide, implement, validate, and report.
- Ask only when ambiguity blocks a safe decision, the product choice is open, or
  the action is risky/destructive.
- Preserve unrelated user changes.
- Keep diffs focused and proportional to the task.
- Use repository patterns before adding new abstractions.
- Use `rg`/`rg --files` for search and file discovery.
- In Codex shell sessions, prefer
  `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH"` for node/npm/bun commands.

## Product Invariants

- The active strategy is Musk tweet-count bracket markets, not general LLM
  sentiment trading.
- Current mode is Mode B: manual execution, read-only exchange APIs.
- No automated order placement.
- `0 <= p_model <= 1`, `0 <= p_final <= 1`, and `0 <= p_market <= 1`.
- Kelly sizing must stay within safety caps, including the 10% bankroll final
  position cap.
- New count-signal positions are blocked under 6 hours remaining.
- Live XTracker correction is `1.0`; do not reintroduce a flat multiplier
  without new evidence and explicit approval.

## Current Priority Rule

Task Master can recommend useful but non-critical work. Until profitability is
proven, prefer the profitability-first critical path from `AI_CONTEXT.md`:

`#78 BT-06 -> #70 ALPHA-02 -> #79 CALIB-04 decision -> #71 SCHED-01`

Use `task-master next` at session start as a signal, not as an override of the
current profitability-first context.

## Gemini Ticket Contract

Codex tickets should follow the structure defined in `GEM_PROMPT.md` and
`WORKFLOW.md`:

```text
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
```

Treat `ОБНОВИТЬ КОНТЕКСТ` as part of the task. If implementation changes
runtime behavior, metrics, priorities, or research conclusions, update the named
context docs before the final report.

## Task Mode

- Direct: small local/cosmetic edits. Inspect nearby usage, change the smallest
  coherent surface, run cheap validation.
- Investigation: reproduce or trace first, identify the owning layer, then
  patch the owner layer.
- TDD-first: behavior, contracts, persistence, routing, non-trivial frontend
  flows, model/math, auth, validation, and risk logic. Add or run focused tests
  when practical.

For architecture or model changes, get explicit approval before changing
`backend/engine/rate_model.py` or trading formulas.

## Testing And Validation

Run the smallest meaningful validation for the changed surface.

- Changed `.py`: run `python3 -m py_compile <file>.py`; for backend logic, run
  focused pytest when practical.
- Changed `.ts`/`.tsx`: run `cd frontend && npx tsc --noEmit`.
- Changed `.json`: run `python3 -m json.tool <file>`.
- Changed docs only: run targeted `rg` checks and any JSON/syntax checks for
  referenced machine-readable files.

Report exactly what was checked. No verification means not done.

## Safety And Hygiene

- Never read, print, or commit `.env`.
- Do not add production dependencies without explicit approval.
- Task-based commit policy: after a coherent task is implemented and validated,
  create one focused Conventional Commit when the Gemini ticket allows it.
- Stage only files needed for the task. Never stage unrelated worktree changes,
  secrets, caches, raw data, build artifacts, or generated files unless the task
  explicitly owns them.
- Do not commit if validation failed, the ticket says `no commit`, secrets are
  present, or unrelated overlapping changes cannot be separated safely.
- Do not amend, rebase, reset, stash, push, or delete files unless explicitly
  asked in the current task.
- Do not hand-edit `.taskmaster/tasks/`; use the Task Master CLI.
- Do not stop or kill processes just to free ports.
- Keep temporary artifacts under `.scratch/` or tool-owned temp directories.
- Preserve unrelated user changes.

## Task Master

Use the npx invocation:

```bash
PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" npx -y -p node@22 -p task-master-ai task-master <command>
```

Useful commands:

```bash
task-master next
task-master list
task-master show <id>
task-master set-status --id=<id> --status=done
```

If Task Master needs network and fails, inspect `.taskmaster/tasks/tasks.json`
read-only. Do not edit it manually.

## Completion Report

At the end, report:

- what changed and why;
- affected docs/layers;
- validation performed;
- primary signal status;
- remaining risks or follow-up;
- commit hash/message when a task commit was created, or why no commit was made.
