# CLAUDE.md - Deprecated

Last updated: 2026-06-05

Claude/Cowork is no longer part of the active workflow for this repository.

Do not use Claude to:

- generate Codex tickets;
- manage Task Master;
- decide the next project priority;
- act as the math/architecture gate;
- instruct Codex to commit, skip commits, or edit context docs.

Active workflow:

1. **Gemini Gem "Polymarket Manager"** reads current context, performs
   math/research review, chooses the next task, and writes Codex tickets.
2. **Codex** implements the ticket, validates, updates context docs named in the
   ticket, and creates a focused task commit when validation passes and the
   ticket allows it.
3. **NotebookLM** stores and synthesizes long research packs when needed.
4. **Task Master** remains the backlog/status tracker.

Active instruction files:

- `GEM_PROMPT.md` - Gemini Manager Gem setup and system prompt.
- `WORKFLOW.md` - active AI-team workflow.
- `AGENTS.md` - Codex operating rules.
- `AI_CONTEXT.md` - compact current context.
- `STATE.md` - current status, evidence, backlog, and risks.

This file is kept only as a compatibility stub in case old tooling auto-loads
`CLAUDE.md`. If loaded, defer to `GEM_PROMPT.md`, `WORKFLOW.md`, `AGENTS.md`,
and `AI_CONTEXT.md`.
