# Agent Git And Graph Workflow

Last updated: 2026-06-21

This guide defines how agents should handle Git and repository graphs in this
project. It complements `WORKFLOW.md`, `AI_CONTEXT.md`, and local skills under
`.agents/skills/`.

## Git Workflow

Use trunk-based development with short-lived task branches:

```mermaid
flowchart LR
  Master["master"] --> Integration["feature/accuracy-improvements"]
  Integration --> Task["codex/<task-id>-short-slug"]
  Task --> DraftPR["draft PR or review diff"]
  DraftPR --> Integration
  Integration --> Master
```

Rules:

- `master` is the stable base.
- `feature/accuracy-improvements` is the current integration branch while this
  line of work remains active.
- New agent work should use short-lived task branches such as
  `codex/sched-01-health` when the worktree is clean enough to branch safely.
- Do not let multiple agents commit directly into the same dirty integration
  branch.
- Create one focused Conventional Commit per coherent validated task when the
  ticket or user explicitly allows it.
- Stage exact files or hunks only. Never use `git add .` or `git add -A` in this
  repository.
- Do not push, open a PR, amend, rebase, reset, stash, delete files, or mutate
  remote state unless the user explicitly asks.
- If unrelated worktree changes overlap with the task, stop before staging and
  report what blocks safe isolation.

## Agent Handoff

```mermaid
flowchart TD
  User["Maksym / Linear"] --> Gemini["Gemini Gem"]
  Gemini --> Ticket["Codex ticket"]
  Ticket --> Codex["Codex"]
  Codex --> Validate["Validation"]
  Validate --> Context["Context docs if required"]
  Context --> Commit["Focused commit if allowed"]
  Commit --> Review["User review / PR by request"]
```

The ticket should identify the owning layer, acceptance checks, validation
commands, context-doc updates, and commit instruction. Codex should not infer
permission to push or merge from permission to commit.

## Graph Workflow

Graphs are useful for agents when they make code paths, ownership, or workflow
dependencies easier to audit. They should stay evidence-backed and lightweight.

Use graphs for:

- runtime paths: UI/API -> route -> service -> DB or external API;
- agent handoff: Linear/Gemini/Codex/validation/commit/review;
- Git flow: base branch -> task branch -> PR -> merge;
- ownership maps: layer -> files -> tests -> docs;
- validation maps: changed surface -> primary signal -> secondary checks.

Avoid:

- graph databases or new production dependencies for documentation needs;
- speculative architecture maps without file, test, or command evidence;
- diagrams that duplicate code structure without explaining ownership or risk;
- graph updates for temporary investigation unless kept under `.scratch/`.

Durable graphs belong in the closest owning doc. Temporary graphs belong in
`.scratch/`. Use the `repo-graphs` skill before creating or updating graph docs.

## Current Dirty-Worktree Caution

At the time this guide was added, the repository already had broad existing
uncommitted changes and deletions. Agents must treat that as pre-existing work:
do not revert it, do not stage it incidentally, and do not use branch switching
or destructive Git operations to clean it up without explicit user instruction.
