# AGENTS.md

This file applies to the whole repository unless a deeper `AGENTS.md` overrides
it. Global `~/.codex/AGENTS.md` still applies; this file adds repository-specific
rules for the Polymarket Prediction System.

## First Read

Read `AI_CONTEXT.md` first. It is the compact current context for agents.

Then read only the docs needed for the task surface:

1. `WORKFLOW.md` - active Gemini, Codex, Linear workflow.
2. `STATE.md` - current status, priorities, risks, and backlog.
3. `REQ.md` - product scope and acceptance criteria.
4. `CONTEXT.md` - architecture, routes, APIs, repository map.
5. `STRATEGY.md` - trading math and risk policy.
6. `TDD.md` - validation strategy.
7. `DESIGN.md` - UI guidance, only for frontend/design work.
8. `docs/guides/agent-git-and-graph-workflow.md` - required for branch,
   commit, PR, or graph work.
9. `docs/guides/loop-coding-protocol.md` - required for non-trivial loop coding.

Trust code, tests, runtime output, schemas, and API responses over stale docs.
When a doc conflicts with code, flag the drift before changing behavior.

## Loop Coding Default

For non-trivial tasks, use loop coding as the default operating mode:

- Codex owns the task end to end: context, plan, delegation, implementation,
  validation, review, docs/context updates, and final report.
- Start from the Linear issue when one exists. Linear is the live backlog and
  status source.
- Keep a short rolling context instead of rereading everything. Track goal,
  done criteria, stop-points, current stage, decisions, changed files,
  validation evidence, risks, what not to touch, and subagent ledger.
- Use Superpowers-first workflows for implementation, review, and verification
  when available. Add project-specific Linear/docs handling around them.
- Do not disappear during long loops: provide concise status updates at stage
  boundaries, blockers, material decisions, and long-running intervals.

For small direct tasks, keep the process lightweight: inspect the affected file,
make the smallest coherent change, run narrow validation, and report.

## Context Snapshot

Before non-trivial edits, write a short internal or task-local context snapshot:

- Linear issue or "none".
- Goal and definition of done.
- Owner layer and likely affected files.
- Stop-points and what not to touch.
- Primary validation signal.
- Branch/worktree status and any dirty-worktree risk.
- Planned subagent roles, if any.

Do not load broad context just because it exists. Pull only the files needed to
identify the owner layer and validate the changed surface.

## Subagents

Use subagents for independent work domains, not for shared-state thrash.

Default roles:

- Orchestrator: main Codex agent; owns scope, context, Linear, integration, and
  final result.
- Implementer: handles a narrow layer or file scope with a clear brief.
- Spec reviewer: checks that the implementation matches the requested behavior.
- Code quality reviewer: checks maintainability, architecture, tests, and risk.
- QA/verification: independently verifies runtime behavior or command evidence.
- Debugger: joins only when a blocker, failing validation, or unclear root cause
  needs a fresh investigation.
- Researcher: investigates independent options, docs, runtime facts, or
  external constraints.
- Linear/docs operator: updates Linear, handoff, docs, and context records when
  the task requires it.

Each subagent brief must state:

- exact task and expected output;
- allowed files/layers and forbidden scope;
- acceptance criteria;
- validation evidence expected;
- when to stop and escalate.

Parallel code work is allowed only for independent zones. Prefer separate
branches/worktrees for parallel implementers. If scopes overlap or conflicts
appear, stop parallel work, make an integration report, and continue through the
safe single-owner path.

## Stop-Points

Ask Maksym before:

- production, deploy, CI/CD, server, or infrastructure changes;
- reading, printing, changing, or using secrets, `.env`, credentials, tokens, or
  private data;
- adding production dependencies or paid external services;
- broad architecture changes or changes that alter multiple system contracts;
- irreversible, remote, or externally visible actions unless the current ticket
  explicitly authorizes them;
- trading formula, prior, pooling, Kelly, EV gate, execution mode, or
  `backend/engine/rate_model.py` changes without an explicit owner/Gemini
  decision.

Production, money, security, and secret-related uncertainty should stop faster
than ordinary test or docs issues.

## Linear

Linear is the live source of truth for project status.

- Start major work from the relevant Linear issue when available.
- Agent may create or propose sub-issues when decomposition helps.
- Keep Linear updates concise: stage, what changed, validation evidence,
  blocker/risk, and next step.
- Use blocker updates for stuck loops: what was tried, what did not work,
  current hypothesis, next experiment.
- Do not silently mutate Linear for local-only docs/code work when the ticket
  says not to.
- If Linear is unavailable, finish local work and report that status was not
  updated.

## Git And PR

Follow `docs/guides/agent-git-and-graph-workflow.md` and
`.agents/skills/commit/SKILL.md`.

Repository policy:

- Prefer one Linear issue per short-lived task branch when the worktree is safe
  enough to branch.
- Create focused local commits only after validation passes and the ticket/user
  explicitly allows a commit.
- Stage exact files or hunks only. Never use `git add .` or `git add -A`.
- Do not push, open a PR, merge, amend, rebase, reset, stash, delete files, or
  mutate remote state unless Maksym or the current ticket explicitly authorizes
  that action.
- Permission to commit is not permission to push, open a PR, or merge.
- If unrelated worktree changes overlap with the task, stop before staging and
  report what blocks safe isolation.

## Scope Control

Default to the original task.

- Fix adjacent issues only when they are required for the correct solution or
  clearly reduce risk without expanding the task.
- If the systemic fix is larger than the current task, create or propose a
  follow-up Linear issue instead of silently expanding scope.
- Final reports must separate main task, adjacent changes, and observed but
  untouched follow-ups.

## Testing And Validation

Run the smallest meaningful validation for the changed surface.

- Changed `.py`: run `python3 -m py_compile <file>.py`; for backend logic, run
  focused pytest when practical.
- Changed `.ts`/`.tsx`: run `cd frontend && npx tsc --noEmit`.
- Changed `.json`: run `python3 -m json.tool <file>`.
- Changed docs only: run targeted `rg` checks and inspect the final diff.

Completion requires fresh evidence. Do not claim tests, build, runtime behavior,
or docs alignment passed unless that command or check was run in this task and
the output was read.

For non-trivial code tasks, add review and verification gates before "ready":

- spec compliance review;
- code quality review;
- QA/runtime or command evidence;
- documented gaps if a primary signal cannot be checked.

If the same failure does not improve after 3 attempts, or after 30-60 minutes
without primary-signal progress, stop the loop, write a blocker report, update
Linear if applicable, and bring in debugger/reviewer context.

## Product Invariants

- The product is a local decision-support dashboard for Elon Musk tweet-count
  Polymarket bracket markets.
- Current mode is Mode B: manual execution, read-only exchange APIs.
- No automated exchange order placement.
- `0 <= p_model <= 1`, `0 <= p_final <= 1`, and `0 <= p_market <= 1`.
- Kelly sizing must stay within safety caps, including the 10% bankroll final
  position cap.
- New count-signal positions are blocked under 6 hours remaining.
- Live XTracker correction is `1.0`; do not reintroduce a flat multiplier
  without new evidence and explicit approval.

## Context Updates

Treat required context updates as part of done.

Update durable docs only when the task changes runtime behavior, setup,
operations, architecture, contracts, validation strategy, user workflow, Linear
status, or important engineering decisions.

Use:

- Linear for live status, stage updates, blockers, and task evidence.
- PR description/comments for change summary, validation, risks, and links.
- `docs/` for durable decisions, runbooks, protocols, and handoff notes.
- `.scratch/` for temporary rolling context and investigation artifacts.

Do not keep important final state only in `.scratch/`.

## Safety And Hygiene

- Never read, print, or commit `.env`.
- Do not add production dependencies without explicit approval.
- Do not stop or kill processes just to free ports.
- Keep temporary artifacts under `.scratch/` or tool-owned temp directories.
- Preserve unrelated user changes.
- Do not hand-edit generated files unless the repository explicitly requires it.
- Task Master is historical only in this repository. Do not revive `.taskmaster`
  state or route new planning through Task Master.

## Completion Report

At the end of implementation or investigation, report:

- what changed and why;
- root cause, when identified;
- affected layers/docs;
- primary signal status;
- secondary checks run and their result;
- Linear/docs/context updates performed or intentionally skipped;
- remaining risks, missing coverage, or follow-ups;
- commit/PR status, if any;
- suggested Conventional Commit message when the change is ready.
