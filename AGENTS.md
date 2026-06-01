# AGENTS.md

This file applies to the whole repository unless a deeper AGENTS.md overrides it.

## Operating Standard

- Answer in the user's language.
- Read relevant chat history before acting.
- Be autonomous by default: inspect, decide, implement, validate, and report.
- Ask only when ambiguity blocks a safe decision, a product choice is genuinely open, or the action is risky/destructive.
- Do not hallucinate. Verify uncertain claims through code, scripts, docs, tests, runtime output, or repository evidence.
- Preserve unrelated user changes.
- Prefer evidence over ceremony.
- Leave the system clearer, more correct, and easier to trust.

## Repository Grounding

- Start from the repository itself, not assumptions.
- For non-trivial work, read README.md and relevant docs/ early when they exist.
- For this project, before starting any task, read these documents in order:
  1. `REQ.md` — what we're building and why (acceptance criteria, scope)
  2. `CONTEXT.md` — system architecture, tech stack, API contracts, coding rules
  3. `STATE.md` — current task status, backlog, next actions
  4. `TDD.md` — test strategy and test cases for each feature
  5. `DESIGN.md` — UI design system for the dashboard
- Project-specific workflow rules are defined in this file and refined by `STATE.md`, `STRATEGY.md`, `CONTEXT.md`, `REQ.md`, and `TDD.md`.
- Trust current code, scripts, schemas, tests, and runtime output over stale docs.
- Discover structure dynamically with `tree` or `rg --files` when needed.
- Use the repository's existing package manager, scripts, test runner, formatter, linter, build tools, and generators.
- In Codex shell sessions, prefer `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH"` for node, npm, and bun.
- Do not add production dependencies without explicit approval.

## Task Mode

Classify tasks before editing:

- Direct: obvious local/cosmetic edits.
- Investigation: diagnosis when root cause is unclear.
- TDD-first: behavior, logic, contracts, auth, permissions, persistence, validation, routing, state transitions, concurrency, or non-trivial user-facing changes.

Use proportional process:

- Direct: inspect nearby usage, make the smallest coherent change, run cheap validation.
- Investigation: reproduce or trace, research vertically and horizontally, identify owning layer before patching.
- TDD-first: start with the highest-value failing test supported by the repo when practical.

## Acceptance Contract

- For non-trivial work, define done, 3-5 observable criteria, primary user-visible signal, and secondary checks.
- Keep acceptance criteria tied to repository evidence: tests, runtime output, API responses, UI state, or persisted data.

## Vertical And Horizontal Research

- Trace execution paths from UI/caller through owning layers to persistence or external systems.
- Check adjacent surfaces: sibling routes/components, hooks, services, schemas, serializers, tests, docs, loading/empty/error/success states, producer/consumer contracts.
- Do enough research to find the owner layer without wandering.

## Root Cause Discipline

- Do not patch symptoms before understanding the failure path.
- Fix the owner layer, not the nearest visible symptom.
- Reject defensive local compensation that hides upstream mistakes.
- If the smallest diff and correct diff diverge, choose the correct diff with the smallest system-wide footprint.

## Change-Surface Triggers

When touching boundaries, inspect directly coupled code:

- shared contracts/schemas;
- routes, guards, redirects, layouts;
- queries, mutations, cache keys, invalidation, optimistic/stale states;
- persistence/schema/serializers/migrations;
- auth and permissions;
- async workflows;
- user-facing legal, billing, privacy, security, or support copy.

## Minimal Sufficient Change

- Make the smallest coherent change that solves the real problem.
- Prefer flat, simple implementations and existing patterns.
- Add abstractions only when they remove real current complexity.
- Keep diffs focused and avoid unrelated formatting churn.

## Documentation Discipline

- Code is the source of truth for implementation details.
- Update README.md or docs/ only for durable architecture, setup, operations, contracts, user flows, or important engineering decisions.
- Do not create doc churn for trivial refactors.

## Testing And Validation

- Run the smallest meaningful validation covering the changed surface.
- Prefer targeted tests, typecheck, lint, build, focused scripts, then wider suites when needed.
- Treat non-zero exits, runtime errors, failed assertions, type errors, lint/build failures, and timeouts as failed validation.
- Do not declare success on proxy metrics alone if the primary user-visible signal is still broken.
- Report validation failures honestly.
- Changed `.py` → run `python3 -m py_compile <file>.py`.
- Changed `.ts`/`.tsx` → run `npx tsc --noEmit` in `frontend/`.
- Changed `.json` → run `python3 -c "import json; json.load(open('<file>'))"`.
- After verification, list explicitly what was checked, for example: `"Verified: syntax ✓, Kelly cap ✓, no hardcoded secrets ✓"`.
- No verification = not done.
- For any backend engine file (`kelly.py`, `edge.py`, `rate_model.py`, `activity_profile.py`) or backend data connector, run an independent code review after verification when the harness supports subagents.
- Before marking any backend task done, run or add focused pytest coverage when practical.

## Prisma Migration Policy

- Do not hand-write Prisma migration SQL unless explicitly asked.
- Express schema changes declaratively in `schema.prisma` and use the repository's Prisma workflow.
- If this repository does not use Prisma, leave this policy inactive.

## UI And Design

- Follow existing design system, component primitives, and styling conventions.
- Preserve visual language unless explicitly asked for redesign.
- Prefer parent padding plus container gap over ad hoc margins.
- Keep spacing on the shared scale.
- Treat shared visual components as closed units.
- For frontend bugs, inspect full flow: route, guard, layout, page, container, query, hook, handler, service, component, client contract, API, and persistence.

## Safety And Workspace Hygiene

- Never stop or kill processes just to free ports.
- Do not add CI/CD, hosted automation, deployment pipelines, or release ceremony unless explicitly asked.
- Do not print or commit secrets.
- Keep temporary artifacts under `.scratch/` or tool-owned artifact directories.
- Do not weaken auth, permissions, validation, encryption, rate limits, or auditability.
- Do not manually edit generated files unless the repo requires it.
- Do not stage, commit, amend, rebase, reset, stash, push, or delete files unless explicitly asked.
- Preserve unrelated user changes. If the worktree is dirty, work around unrelated edits instead of reverting them.

## Decision Rules

- Execute obvious low-risk solutions.
- Present up to two options when material product or architecture tradeoffs exist.
- Proceed with safe assumptions and state them in the final report.
- Ask before destructive, irreversible, security-sensitive, privacy-sensitive, or unrelated-user-affecting actions.

## Completion Protocol

At the end of implementation or investigation, report:

- what changed and why;
- root cause when identified;
- affected layers;
- validation performed;
- primary signal status: met, not met, or partially validated;
- secondary signal status: exact checks run and what they showed;
- documentation status;
- remaining risks or follow-up work;
- migration or rollout implications when relevant;
- concise suggested commit message.

---

# Polymarket Prediction System

## Project Overview

Web application for predicting event probabilities on Polymarket, comparing estimated probability against market prices, and identifying optimal position entry points.

**Workflow split:**
- **Gemini + NotebookLM** — research, documentation structuring, data preparation
- **Codex (this tool)** — web application development, code implementation

---

## Core Features

1. **Count Probability Engine** — estimate tweet-count bracket probabilities with the Gamma-Poisson model
2. **Market Comparison** — compare `p_model` vs current Polymarket price (`p_market`)
3. **Signal Pipeline** — apply edge, fees, EV thresholds, horizon safety, Kelly sizing, and gamma reduction
4. **Decision Logging** — record BUY/SKIP decisions and resolved outcomes for calibration

---

## Tech Stack (decided 2026-04-26)

| Layer | Technology |
|-------|-----------|
| Frontend | React 18 + TypeScript, Vite, TanStack Query, Recharts |
| Backend | Python 3.12, FastAPI, Uvicorn, httpx |
| Database | DuckDB (local dev), PostgreSQL (future production) |
| ML/Stats | NumPy, pandas, scipy.stats (v2: PyMC) |
| APIs | Polymarket CLOB + Gamma, Anthropic Codex API |

---

## Project Structure

```
/                    ← root: all primitive docs live here
├── REQ.md           ← product requirements & acceptance criteria
├── CONTEXT.md       ← architecture, API contracts, domain model
├── STATE.md         ← current tasks, backlog, decisions
├── TDD.md           ← test strategy and test case templates
├── DESIGN.md        ← UI design system
├── AGENTS.md        ← this file
├── frontend/        ← React app (Vite + TypeScript)
│   └── src/
│       ├── components/   ← MarketList, ProbabilityGauge, EdgeBadge, KellyOutput
│       └── api/          ← typed FastAPI client
├── backend/         ← Python FastAPI
│   ├── main.py
│   ├── data/        ← polymarket.py, llm.py (API connectors)
│   ├── models/      ← probability.py (estimation logic)
│   └── engine/      ← edge.py, kelly.py
├── docs/
│   └── decisions/   ← ADR files
└── data/
    ├── raw/         ← gitignored
    └── processed/
```

---

## Key Concepts

### Probability vs Market Price

- `P_market` = Polymarket YES price (e.g. 0.62) = market-implied probability
- `P_model` = model-derived probability estimate from the Gamma-Poisson count engine
- `edge = P_model - P_market`
- Positive edge → consider YES position; negative edge → consider NO position

### Entry Signal Logic

1. Estimate `P_model` via Gamma-Poisson count model
2. Get `P_market` from Polymarket CLOB
3. Apply fees and horizon EV threshold; only then generate a signal
4. Kelly Criterion: YES `f* = net_edge / (1 - P_market)`, NO `f* = net_edge / P_market`, then horizon safety and position cap

### Domain Invariants — Never Break These

- `0 ≤ P_model ≤ 1` and `0 ≤ P_market ≤ 1` — validate at API boundary
- Kelly fraction ≤ 0.25 (fractional Kelly cap) — enforced in `backend/engine/kelly.py`
- Count-signal direction = NONE if net EV ROI is below the horizon threshold or `T_remaining < 6h`
- No automated order execution — backend is read-only in MVP (Mode B)
- `historical_rates.py` entries must have `resolved=True` before being used in prior calibration

---

## Development Conventions

- All code comments and docstrings in **English**.
- Git commits in English, imperative mood (`Add`, `Fix`, `Refactor`).
- API keys in `.env` only — never committed.
- Never read `.env` directly — it contains live API keys (`ANTHROPIC_API_KEY`, etc.).
- Use API keys via `os.getenv()` or `pydantic-settings` only; never hardcode or log them.
- Always use `python3` (not `python`).
- Install deps via `pip` only when needed; get explicit approval before adding production dependencies.
- Python: PEP 8, type hints required, Black formatter.
- TypeScript: ESLint + Prettier, strict mode.

---

## Polymarket API Reference

- **CLOB API**: `https://clob.polymarket.com` — order book, prices, markets
- **Gamma API**: `https://gamma-api.polymarket.com` — markets metadata, categories
- **py-clob-client**: official Python SDK
- Docs: https://docs.polymarket.com

---

## Current Status

See `STATE.md` for the source of truth. As of 2026-05-20:

- System is live in Mode B (manual execution).
- Current priorities:
  - LOG-01: accumulate and resolve ≥50 BUY/SKIP decisions through `AnalysisPanel`
  - HAWK-01: evaluate whether Hawkes Process improves held-out Brier enough to justify production complexity
  - DEPLOY-01: prepare Docker/Cloudflare Tunnel deployment path
- When in doubt about priorities, read `STATE.md` first.

---

## Project-Specific Plan → Do → Verify

This project keeps a stricter working loop than the generic operating standard. For non-trivial code, architecture, model, backend, frontend, or data changes, use this loop.

### 1. PLAN

- Start with `STATE.md` to confirm the task is still the right priority.
- Load only the files you need; follow the context budget in the `polymarket-context` skill when available.
- For architecture or model changes, ask 5-10 clarifying questions before writing a plan.
- Write the plan and state clearly how you'll verify the result.
- Say: "Plan ready — review it and tell me if anything should change. I won't write code until you approve."

### 2. DO

- Work by the approved plan.
- Do not drift into unrelated refactors.
- If you hit a blocker mid-task, stop, describe the blocker, update the plan, and get approval.

### 3. VERIFY

- Run the validation required by the changed surface.
- If verification fails, diagnose, adjust the plan, and retry. Max 3 iterations, then escalate to Maksym.
- After verification, list exactly what was checked.

---

## DO NOT INVENT

**CRITICAL:** If you don't know something, say so. Never invent API behavior, market data, or model parameters. The Polymarket API, XTracker API, and Anthropic SDK change; always confirm from docs or source code.

Specific things to never assume:

- XTracker endpoint structure or rate limits
- Polymarket `clobTokenIds` format; it is a JSON string, not a list
- Anthropic SDK method names; the old `anthropic.complete()` is gone — use `client.messages.create()`

---

## Subagents Available

Use these when the current harness supports subagents:

| Agent | When to use |
|-------|-------------|
| `code-reviewer` | After finishing any engine file (`kelly.py`, `edge.py`, `rate_model.py`, `activity_profile.py`) or backend data connector |
| `qa` | Before marking any backend task done — generates pytest tests and runs them |
| `research` | XTracker/Polymarket API investigation, library docs, any web search |
| `reviewer` | Independent check of `STATE.md` updates, plans, architecture decisions, configs |

## Skills Available

Use these when the current harness supports skills:

| Skill | When to use |
|-------|-------------|
| `commit` | After every logical work block, but do not stage or commit unless the user explicitly asks in the current task |
| `docker` | When setting up containerisation for backend + frontend deployment |

## Task Master Integration

This project uses `task-master-ai` for structured task management.

- Task list lives in `.taskmaster/tasks/`
- Use the Claude-compatible npx invocation in Codex shells:
  `npx -y -p node@22 -p task-master-ai task-master <command>`
- `npx -y -p node@22 -p task-master-ai task-master next` → shows the next highest-priority task
- `npx -y -p node@22 -p task-master-ai task-master list` → shows all tasks with status
- Before starting any session, run `npx -y -p node@22 -p task-master-ai task-master next` to confirm what to work on
- After completing a task, update its status via `npx -y -p node@22 -p task-master-ai task-master set-status --id=<id> --status=done`
- The current Task Master CLI does not support `task-master add`; use `add-task --prompt="..."` only when the AI provider is configured and working.
- If `add-task` fails because of provider/API-key/tooling errors, do not edit `.taskmaster/tasks/tasks.json` manually. Reuse an existing matching task ID when one exists; otherwise complete the requested code work and report that Task Master task creation failed.
- `PreToolUse hook returned unsupported updatedInput` is a harness-level warning, not a repository git hook. Treat it as non-authoritative until the actual command exit code/output is checked.
- Do not edit `.taskmaster/tasks/` files manually — use CLI commands

## Imported Claude Cowork project instructions
