---
name: commit
description: "Prepare focused task commits using Conventional Commits for the Polymarket Prediction System. Use after a validated coherent work block when the ticket or user explicitly allows committing; never push, amend, rebase, reset, stash, or stage broad/unrelated changes unless explicitly asked."
---

# Commit - Polymarket Prediction System

Prepare a focused task commit after completing and validating a coherent work
block. Use Conventional Commits format and preserve unrelated worktree changes.

## When to trigger

Use this skill only when all are true:

- The work block is complete and validation has passed.
- The Gemini/Codex ticket or user explicitly allows a commit.
- The files for this task can be separated from unrelated worktree changes.
- No secrets, private credentials, raw `.env` values, or generated cache files
  are included.

Do not use this skill just because a session is ending. Do not push or create a
pull request unless Maksym explicitly asks for that action.

If the worktree contains unrelated overlapping edits, stop before staging and
report the exact files that prevent safe isolation.

## Conventional Commits Format

```text
<type>(<scope>): <short description>
```

Types:

| Type | When to use | Example |
|------|-------------|---------|
| `feat` | New feature or capability | `feat(engine): add Kelly fraction cap validation` |
| `fix` | Bug fix | `fix(gamma): correct token_id JSON parsing` |
| `refactor` | Code restructuring, no behavior change | `refactor(rate-model): extract negbin cdf helper` |
| `perf` | Performance improvement | `perf(xtracker): fetch slugs concurrently` |
| `test` | Adding or updating tests | `test(kelly): cover p_market boundary` |
| `docs` | Documentation and context files | `docs(workflow): define agent branch policy` |
| `chore` | Tooling, config, non-runtime maintenance | `chore(agents): align commit skill with repo policy` |
| `data` | Historical rates or data-pipeline artifacts | `data(history): add resolved market window` |

Short description rules:

- Use imperative mood: `add`, `fix`, `update`, not `added` or `fixes`.
- Start lowercase.
- Do not end with a period.
- Keep it under 72 characters when practical.

## Workflow

### Step 1: Check Status

```bash
git status
```

If no task-owned changes exist, exit. Nothing should be committed.

### Step 2: Review The Exact Diff

```bash
git diff -- <task-owned files>
git diff --cached
```

Confirm the diff contains only the current task. If a file mixes unrelated
changes with task changes, stage hunks carefully or stop and report that safe
isolation is not possible.

### Step 3: Stage Specific Files

```bash
git add <specific files>
```

Important:

- Do not use `git add .` or `git add -A`.
- Stage only the specific files or hunks for the task.
- Prefer hunk staging when a file contains unrelated changes.

Never commit:

- `.env` or any file containing live secrets.
- `tmp/` temporary files.
- `.scratch/` one-off investigation artifacts unless the task explicitly asks.
- `__pycache__/`, `*.pyc`, `.DS_Store`.
- `frontend/node_modules/`.
- `data/raw/` raw market data.
- Generated build outputs or caches.

### Step 4: Re-check The Staged Diff

```bash
git diff --cached --stat
git diff --cached
```

Do not continue if the staged diff includes unrelated edits, secrets, broad
formatting churn, or files outside the task scope.

### Step 5: Commit

```bash
git commit -m "<type>(<scope>): <description>"
```

### Step 6: Stop Before Remote Actions

Do not push, create a PR, amend, rebase, reset, stash, or delete files unless
Maksym explicitly asks. Report the commit hash and validation status.

## Checklist

- [ ] `git status` confirms task-owned changes exist.
- [ ] The ticket or user explicitly allows a commit.
- [ ] Validation passed.
- [ ] Only specific task files or hunks were staged.
- [ ] The staged diff contains only task-owned changes.
- [ ] The commit message follows Conventional Commits.
- [ ] No push, PR, amend, rebase, reset, stash, or delete action was performed
      unless explicitly requested.
