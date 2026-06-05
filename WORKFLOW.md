# WORKFLOW.md - AI Team Workflow

Last updated: 2026-06-05

## Active Roles

| Agent | Role | Where |
|---|---|---|
| **Gemini Gem** "Polymarket Manager" | Project manager, math/research reviewer, Codex ticket author | Google Gemini -> Gems |
| **Codex** | Implementation agent: code, tests, docs, validation, task commit | Codex desktop/CLI |
| **NotebookLM** | Research memory and long-form source synthesis | NotebookLM |
| **Task Master** | Structured backlog and status tracker | `tm ...` or full `npx` invocation |

Claude/Cowork is no longer part of the active workflow and should not generate
Codex tickets, manage Task Master, or act as an architecture gate.

---

## Daily Start

```bash
tm next
tm show <id>
tm list
```

Then open Gemini Gem and ask it to choose the next task using:

- `AI_CONTEXT.md`
- `STATE.md`
- Task Master output
- latest Codex result or commit, if any
- latest NotebookLM/research findings, if any

`task-master next` is a signal, not an absolute override. Until profitability is
proven, the default order remains:

`#78 BT-06 -> #70 ALPHA-02 -> #79 CALIB-04 decision -> #71 SCHED-01`

---

## One-Task Loop

```text
Maksym
  |
  v
Gemini Gem
  - reads current context and Task Master
  - runs/requests math or research review when needed
  - writes one Codex ticket with acceptance, validation, context-update, commit
  |
  v
Codex
  - reads AGENTS.md + AI_CONTEXT.md + ticket files
  - implements the smallest coherent surface
  - validates
  - updates context docs required by the ticket
  - creates a focused task commit when validation passes and the ticket allows it
  |
  v
Maksym / Task Master
  - review result
  - set task status done/in-progress/blocked
  - feed result back to Gemini and NotebookLM if useful
```

Gemini may do deep research before writing a ticket. Codex may do local
repository research during implementation. NotebookLM is for longer source
collections and synthesis, not for changing code.

---

## Codex Ticket Template

Gemini should generate Codex tickets in this format:

```text
ЗАДАЧА: [one precise outcome]
TASK MASTER: [existing id/status, or "none - do not edit tasks.json manually"]
ФАЙЛЫ: [smallest coherent surface; include tests/docs when required]
КОНТЕКСТ ДЛЯ CODEX:
- [runtime facts, schemas, function signatures, current metrics]
- [links to relevant docs/research, if any]
OWNER LAYER: [route / engine / data connector / frontend / docs / scripts]
ОГРАНИЧЕНИЯ:
- [hard invariant]
- [what not to touch]
ACCEPTANCE:
- [observable result 1]
- [observable result 2]
ВАЛИДАЦИЯ:
- [exact command or manual check]
ОБНОВИТЬ КОНТЕКСТ:
- AI_CONTEXT.md: [yes/no and what fact changes]
- STATE.md: [yes/no and what status/metric changes]
- SYSTEM_DESCRIPTION_FOR_GEMINI.md: [yes/no if actual behavior changes]
- STRATEGY.md/TDD.md/README.md: [yes/no if policy, tests, or onboarding changes]
RESEARCH / NOTEBOOKLM:
- [none, or what research note/source pack to attach]
КОММИТ:
- After green validation, create one focused Conventional Commit:
  `<type>(<scope>): <short imperative summary>`
- Do not commit if validation fails, secrets are present, or unrelated
  overlapping worktree changes cannot be separated safely.
```

The ticket should include a `КОММИТ` section by default. If the task must not be
committed, Gemini must say `КОММИТ: no commit` and explain why.

---

## Context Refresh Rules

Update context when any of these change:

1. A Codex task changes runtime behavior, tests, APIs, schemas, trading math,
   backtest scripts, alpha scripts, collectors, or UI workflow.
2. A Codex task closes or materially changes a Task Master priority.
3. New resolved markets, paper trades, calibration samples, replay results,
   Brier metrics, PnL, or win-rate evidence are collected.
4. Gemini makes a math/policy decision that affects prior, pooling, gates,
   Kelly, calibration, or trade selection.
5. External research changes assumptions about Polymarket, XTracker, fees,
   bracket semantics, API behavior, or market microstructure.
6. `AI_CONTEXT.md` is older than the latest meaningful commit or older than one
   week during active work.
7. A NotebookLM source pack becomes the new reference for a research question.

Update order:

1. `AI_CONTEXT.md` - compact current facts and critical path.
2. `STATE.md` - task status, evidence, risks, next actions.
3. `SYSTEM_DESCRIPTION_FOR_GEMINI.md` - only when actual code behavior changes.
4. `STRATEGY.md` - only when intended trading policy changes.
5. `TDD.md` - when validation strategy or acceptance tests change.
6. `.taskmaster/docs/prd.txt` - when Task Master generation context changes.
7. `README.md` - only for durable onboarding or high-level status changes.

Do not duplicate long research into every doc. Store long research as a dated
note under `docs/` and link it from `AI_CONTEXT.md` or `STATE.md`.

---

## What To Give Each Tool

### Gemini Gem

Give:

- `AI_CONTEXT.md`, `STATE.md`, `SYSTEM_DESCRIPTION_FOR_GEMINI.md`
- `STRATEGY.md`, `CONTEXT.md`, `TDD.md` when the task touches math, contracts,
  validation, or architecture
- Task Master `next/list/show` output
- relevant Codex diff/result
- NotebookLM/research summaries when they are decision-relevant

Ask Gemini for:

- next task selection
- math and policy decisions
- research synthesis
- Codex ticket generation
- context refresh instructions

### Codex

Give:

- the Gemini-generated ticket
- `AGENTS.md` and `AI_CONTEXT.md`
- relevant source files and docs named in `ФАЙЛЫ`

Codex can read additional repository files when needed to find the owning layer.
Do not give Codex `.env`, `node_modules`, generated build artifacts, or
unrelated files.

### NotebookLM

Use for:

- long external research packets
- comparing multiple source documents
- preserving deep research that should not live in compact agent context

NotebookLM output should feed back into Gemini as a short decision memo, not as
unbounded context for Codex.

---

## Task Master Commands

```bash
# Optional alias:
echo 'alias tm="PATH=\"/opt/homebrew/bin:$HOME/.bun/bin:$PATH\" npx -y -p node@22 -p task-master-ai task-master"' >> ~/.zshrc

tm list
tm next
tm show <id>
tm set-status --id=<id> --status=in-progress
tm set-status --id=<id> --status=done
```

Important:

- Do not use `tm add` in tickets; this command is not available.
- `tm add-task --prompt="..."` requires a working AI provider and may fail.
- Do not hand-edit `.taskmaster/tasks/tasks.json`.
- If a new task cannot be created, reuse an existing matching ID or finish the
  work and report that Task Master was not updated.

---

## Hard Invariants

- `0 <= p_model <= 1`, `0 <= p_final <= 1`, `0 <= p_market <= 1`.
- `kelly_fraction <= 0.25 * full_kelly`.
- `size_final <= 10% bankroll`.
- `direction = NONE` if net EV ROI is below the horizon threshold or there are
  less than 6 hours remaining.
- No automated exchange order execution in the MVP.
- Never read, print, or commit `.env`.
- Do not change `backend/engine/rate_model.py` or trading formulas without an
  explicit owner/Gemini decision.

---

## Orchestration Files

```text
Prediction system for Polymarket/
├── GEM_PROMPT.md      <- Gemini Manager Gem instructions
├── AGENTS.md          <- Codex operating rules
├── AI_CONTEXT.md      <- compact current context router
├── WORKFLOW.md        <- active AI workflow
├── CLAUDE.md          <- deprecated stub; not active workflow
├── STATE.md           <- current status and backlog
├── CONTEXT.md         <- architecture and API contracts
├── STRATEGY.md        <- intended trading policy
└── .taskmaster/
    ├── tasks/tasks.json
    └── docs/prd.txt
```
