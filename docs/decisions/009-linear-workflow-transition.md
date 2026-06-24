# 009 - Linear Workflow Transition

Date: 2026-06-20

## Status

Accepted for planned workflow transition.

## Context

The repository used Task Master as a local backlog and status tracker for the
Gemini -> Codex task loop. The project is moving to Linear as the canonical
planning and status system, so keeping Task Master MCP config and generated
state in the repo creates conflicting instructions for agents.

## Decision

Use Linear as the live backlog, planning, and status tracker.

Remove the Task Master MCP config and tracked `.taskmaster` state from the
repository. Treat old Task Master issue numbers in historical docs as labels
only, not as live routing or status data.

## Consequences

- Agents should read Linear issue/status context instead of running Task Master.
- Codex should not hand-edit or regenerate Task Master state.
- Historical docs may still mention Task Master when preserving old ticket
  snapshots or audit history.
- Local code/runtime validation is unchanged by this workflow transition.
