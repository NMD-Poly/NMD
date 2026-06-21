# Loop Coding Protocol

Last updated: 2026-06-21

This protocol defines the default autonomous multi-agent workflow for
non-trivial work in the Polymarket Prediction System. It complements
`AGENTS.md`, `WORKFLOW.md`, `AI_CONTEXT.md`, `docs/guides/agent-git-and-graph-workflow.md`,
and `.agents/skills/commit/SKILL.md`.

## Objective

Loop coding means Codex owns a task end to end instead of waiting for Maksym at
each small step. The goal is not merely speed. The goal is to reduce Maksym's
context load while preserving evidence, scope control, and project state.

For non-trivial tasks, Codex should:

1. Start from Linear and current repository context.
2. Define a narrow acceptance contract.
3. Split work by system layer and stage.
4. Delegate independent work to focused subagents.
5. Integrate results through review and verification gates.
6. Update Linear, docs, PR/handoff context, and final report.
7. Stop only for true blockers, explicit stop-points, or completion.

## Default Lifecycle

### 1. Intake

Use the Linear issue as the starting point when one exists. If no Linear issue is
provided, state that assumption and continue locally unless the task requires
live status mutation.

Gather only the context needed to identify the owner layer and validation path:

- `AI_CONTEXT.md`, then relevant workflow/docs;
- the Linear issue, comments, and linked sub-issues when available;
- current branch and dirty-worktree status;
- caller/API/service/persistence/test path for the task;
- nearby analogous code and tests;
- runtime evidence only when it is needed for the primary signal.

### 2. Context Snapshot

Before edits, keep a compact snapshot:

```text
Goal:
Done criteria:
Linear:
Owner layer:
Likely files:
Stop-points:
Do not touch:
Primary validation:
Current branch/worktree:
Subagent plan:
```

This snapshot is working memory, not a long journal. It may live in chat, a
temporary `.scratch/rolling-context.md`, or a Linear comment for longer loops.
Important final state must move to Linear, PR, or durable docs.

### 3. Acceptance Contract

For non-trivial work, define 3-5 observable pass/fail criteria:

- what user-visible or runtime behavior proves the task;
- which tests, scripts, or checks cover the changed surface;
- what context docs or Linear updates are required;
- what is explicitly out of scope.

Do not add ceremony for small direct changes.

### 4. Execution Plan

Before changing files, decide:

- owner layer and adjacent layers that must stay consistent;
- implementation sequence;
- subagent roles and scopes;
- validation plan;
- Git safety plan;
- docs/context update plan.

Use the smallest coherent change that fixes the owner layer. Avoid child-side
fallbacks, duplicated decision logic, and broad refactors unless the owner-layer
fix genuinely requires them.

### 5. Subagent Delegation

Use Superpowers-first workflows when available:

- fresh implementer per independent task;
- spec compliance review after implementation;
- code quality review after spec review;
- verification before completion;
- parallel agents only for independent domains.

Add project-specific roles when useful:

- Linear/docs operator for stage updates, blocker updates, and handoff;
- researcher for independent evidence gathering;
- debugger for stuck loops;
- QA agent for runtime/API/UI/script verification.

Each subagent gets a focused brief, not the full chat history:

```text
Task:
Context:
Allowed files/layers:
Forbidden scope:
Acceptance:
Validation expected:
Escalate if:
Return:
```

## Role Model

| Role | Responsibility | Required output |
|---|---|---|
| Orchestrator | Owns task, context, scope, integration, Linear, final report | Decision log, integrated result, validation summary |
| Implementer | Implements a narrow task in an allowed layer | Files changed, tests run, self-review, concerns |
| Spec reviewer | Checks requested behavior vs actual implementation | Missing/extra/misread requirements with file references |
| Code quality reviewer | Checks design, maintainability, risks, and tests | Critical/Important/Minor findings and verdict |
| QA/verification | Proves primary behavior or best substitute signal | Commands/API/UI evidence and pass/fail result |
| Debugger | Investigates blockers or failed primary signal | Root-cause hypothesis, experiment, recommended fix |
| Researcher | Compares independent options or external constraints | Evidence-backed findings and tradeoffs |
| Linear/docs operator | Keeps task state and durable context current | Linear updates, doc updates, handoff notes |

The orchestrator remains responsible even when subagents do the work.

## Stop-Points

Stop and ask Maksym before:

- production, deploy, CI/CD, server, or infrastructure changes;
- secrets, `.env`, credentials, tokens, or private data;
- new production dependencies or paid services;
- broad architecture or multi-contract changes;
- irreversible, remote, or externally visible actions unless explicitly allowed;
- trading formulas, prior/pooling math, Kelly, EV gates, execution mode, or
  `backend/engine/rate_model.py` changes without a specific owner/Gemini
  decision.

For money, production, security, and secrets, stop faster than for ordinary code
or docs uncertainty.

## Linear Operating Rules

Linear is the live source of truth for project status.

Use Linear for:

- issue objective and current priority;
- stage updates;
- blocker reports;
- sub-issue decomposition;
- links to PRs, commits, docs, and validation evidence;
- follow-up issues for adjacent work that should not be folded into the current
  scope.

Keep updates short enough to read from a phone:

```text
Stage: implementation
Done: added scheduler health regression test
Now: fixing stale timestamp handling
Risk: none
Next: run focused pytest and reviewer gate
```

For blockers:

```text
Blocker: primary signal still failing after 3 attempts
Tried:
- ...
- ...
Current hypothesis:
Next experiment:
Need from Maksym:
```

Do not silently mutate Linear when the current ticket says local-only or no
Linear mutation.

## Git And PR Rules

Follow `docs/guides/agent-git-and-graph-workflow.md` and
`.agents/skills/commit/SKILL.md`.

Default:

- one Linear issue maps to one short-lived task branch when safe;
- local commits are allowed only after validation and explicit ticket/user
  permission;
- stage exact files or hunks only;
- draft PR/push is allowed only when the current ticket or Maksym explicitly
  authorizes remote action;
- merge/release/production is always human-controlled.

Permission to commit is not permission to push or open a PR.

If the worktree is already dirty, preserve unrelated changes. If safe isolation
is unclear, report the exact overlap and stop before staging.

## Validation Gates

Do not declare completion without fresh evidence from this task.

Minimum gates for non-trivial code:

1. Implementation self-review.
2. Spec compliance review.
3. Code quality review.
4. QA/verification through tests, scripts, API, UI, or runtime checks.
5. Final orchestrator review against acceptance criteria.

For docs-only tasks:

- inspect the final diff;
- run targeted `rg` checks for outdated/conflicting terms;
- verify links/paths exist when practical.

If the primary signal cannot be checked, state why and provide the best
available substitute signal. Mark the result partially validated.

## Failure Protocol

Do not spin forever.

Trigger failure protocol when:

- the same failure persists after 3 attempts;
- 30-60 minutes pass without primary-signal progress;
- subagents disagree on a material conclusion;
- validation output gets worse;
- production/money/security/secret risk appears.

Then:

1. Write a short blocker report for Maksym.
2. Update Linear when the issue is live there.
3. Dispatch a debugger or reviewer for independent analysis when useful.
4. Narrow to a minimal reproducible case.
5. Continue only if the next experiment is concrete and low risk.

## Scope Rules

Default to the original task.

Allowed adjacent work:

- required to fix the owner layer correctly;
- required to keep producer/consumer contracts aligned;
- required to make validation meaningful;
- low-risk docs/context alignment caused by the task.

Do not silently expand into broad refactors. If a better systemic fix is larger
than the current task, create or propose a follow-up Linear issue with context.

Final reports must separate:

- main task;
- adjacent changes;
- follow-ups noticed but not changed.

## Context Hygiene

Use a hybrid context model:

- Linear: live task status, decisions, evidence, blockers, sub-issues.
- Repo docs: durable protocol, architecture, runbooks, ADRs, handoffs.
- PR: change summary, validation, risks, reviewer/QA notes.
- `AGENTS.md` and Codex memory: stable operating rules.
- `.scratch/`: temporary rolling context and investigation artifacts only.

Keep the rolling context compact:

```text
Goal:
Done:
Stage:
Decisions:
Changed:
Evidence:
Risks:
Do not touch:
Subagents:
Next:
```

## Completion Contract

A loop-coding task is ready for human review when:

- acceptance criteria are met or gaps are explicit;
- implementation has no hidden TODOs for required scope;
- spec/code review and verification gates are complete for code tasks;
- Linear is updated when applicable;
- docs/context updates are complete when durable behavior changed;
- PR/handoff summary exists when a branch or long task needs it;
- follow-ups are captured instead of buried in chat.

Final report should include:

```text
What changed:
Why:
Root cause:
Affected layers:
Primary signal:
Secondary checks:
Subagents/review:
Linear/docs/PR updates:
Risks/follow-ups:
Git status:
Suggested commit:
```
