---
name: repo-graphs
description: "Create evidence-backed repository graphs for architecture, runtime paths, Git/agent workflow, task dependencies, ownership, and validation flow. Use when the user asks about graphs, diagrams, Mermaid/DOT, agent navigation, workflow maps, codepath maps, or when a non-trivial repo change would benefit from a verified graph."
---

# Repo Graphs

Use graphs as navigation and review aids, not as a replacement for reading code.
Every node and edge must be grounded in repository evidence: files, line ranges,
commands, tests, docs, or runtime output.

## Core Rules

- Start from the repo: `rg`, `rg --files`, docs, tests, schemas, routes, and
  command output.
- Do not invent edges. If an edge is inferred, label it as inferred and explain
  the evidence.
- Prefer Markdown with Mermaid for durable docs. Use DOT only when graph
  analysis tooling is explicitly useful.
- Keep graphs small enough to audit. Split by layer or workflow when a diagram
  grows beyond roughly 12 nodes.
- Put evidence near the graph: `path:line`, command, test name, or doc section.
- Do not introduce a graph database, production dependency, generator, CI step,
  or runtime architecture change unless the user explicitly asks.
- Do not update architecture docs for temporary exploration. Use `.scratch/`
  for throwaway graph drafts.

## Graph Types

- Runtime path: caller -> route -> handler/service -> persistence/external
  system -> response.
- Agent workflow: user/Linear/Gemini/Codex/review/commit/PR handoff.
- Git workflow: trunk -> integration branch -> task branch -> draft PR ->
  review -> merge.
- Ownership map: layer -> files -> tests -> docs.
- Validation flow: changed surface -> primary signal -> secondary checks ->
  docs/context updates.
- Dependency graph: task -> blocker -> artifact -> validation evidence.

## Workflow

1. Define the graph question in one sentence.
2. Identify the graph boundary: workflow, runtime path, ownership, validation, or
   dependency.
3. Gather evidence with targeted repository reads.
4. Draft the graph in Mermaid.
5. Add an evidence list under the graph.
6. Mark uncertain edges as `inferred` or remove them.
7. If saving the graph, place it in the owning durable doc or a focused guide.
   For temporary drafts, use `.scratch/`.

## Mermaid Patterns

Runtime path:

```mermaid
flowchart LR
  UI["Frontend caller"] --> API["FastAPI route"]
  API --> Domain["Owning service/domain logic"]
  Domain --> DB["DuckDB/read model"]
  Domain --> Ext["External API"]
```

Agent workflow:

```mermaid
flowchart TD
  Linear["Linear issue"] --> Gemini["Gemini ticket"]
  Gemini --> Codex["Codex implementation"]
  Codex --> Validation["Validation evidence"]
  Validation --> Commit["Focused commit if allowed"]
  Commit --> PR["Push/PR only by explicit request"]
```

## Output Checklist

- [ ] The graph question is explicit.
- [ ] The graph boundary is clear.
- [ ] Each edge has evidence or is removed.
- [ ] The graph is Mermaid or DOT in Markdown.
- [ ] The output includes an evidence list.
- [ ] The graph did not create new runtime dependencies or architecture changes.
