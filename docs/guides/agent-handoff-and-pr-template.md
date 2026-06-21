# Agent Handoff And PR Template

Last updated: 2026-06-21

Use this template for draft PR descriptions, final Codex reports, and handoff
notes after non-trivial loop-coding tasks. Keep the final version short enough
to review quickly, but include enough evidence for the next agent to continue
without redoing the investigation.

## PR Description Template

```markdown
## Summary
- [What changed]
- [Why it changed]
- [User-visible/runtime outcome]

## Linear
- Issue:
- Sub-issues:
- Status update:

## Scope
Main task:
- ...

Adjacent changes:
- ...

Out of scope / follow-ups:
- ...

## Affected layers
- UI:
- API/routes:
- Domain/engine:
- Persistence/schema:
- Scripts/ops:
- Docs/context:

## Subagent ledger
- Orchestrator:
- Implementer(s):
- Spec reviewer:
- Code quality reviewer:
- QA/verification:
- Researcher/debugger, if used:

## Validation evidence
Primary signal:
- [command/API/UI/runtime check]: [result]

Secondary checks:
- [command]: [result]
- [command]: [result]

Not run:
- [check]: [why and substitute signal]

## Review notes
Spec compliance:
- [passed/issues]

Code quality:
- [passed/issues]

QA:
- [passed/issues]

## Risks
- [remaining risk or none]

## Rollout / migration
- [none / migration note / operational note]

## Docs and context updates
- AGENTS.md:
- AI_CONTEXT.md:
- STATE.md:
- README.md:
- docs/README.md:
- Other docs:

## Follow-ups
- [Linear issue/link or proposed follow-up]
```

## Final Codex Report Template

```markdown
Changed:
- ...

Root cause:
- ...

Affected layers:
- ...

Primary signal:
- Met / partially validated / not met
- Evidence:

Secondary checks:
- ...

Subagents/review:
- ...

Linear/docs/context:
- ...

Git/PR:
- Branch:
- Commit:
- PR:
- Remote actions:

Remaining risks/follow-ups:
- ...

Suggested commit:
`type(scope): short imperative summary`
```

## Handoff Note Template

Use a handoff note when an epic is long, partially complete, blocked, or likely
to continue in another Codex thread. Prefer a dated file under a durable docs
location only when the note has future value; keep temporary notes in `.scratch/`
and move the useful final state into Linear/PR/docs.

```markdown
# Handoff: [Task or epic]

Date:
Linear:
Branch:
Status: [ready for review / blocked / partial / superseded]

## Goal
[What this work was trying to achieve.]

## Current state
[What is now true.]

## Decisions made
- [Decision]: [why, evidence]

## Files touched
- `path`: [why]

## Validation
- [command/check]: [result]

## Known risks
- ...

## What not to redo
- [Investigation already completed and conclusion.]

## Next useful step
1. ...
2. ...

## Links
- Linear:
- PR:
- Commit:
- Docs:
```

## Blocker Report Template

```markdown
Blocker:
Primary signal:
Attempts:
1. ...
2. ...
3. ...
What changed:
Current hypothesis:
Debugger/reviewer result:
Recommended next experiment:
Need from Maksym:
Linear updated: yes/no
```

## Reviewer Output Expectations

Reviewer findings should lead with issues, not reassurance:

```markdown
Findings:
- [Severity] [file:line] Problem, impact, fix.

Open questions:
- ...

Assessment:
- Ready / with fixes / blocked
```

The orchestrator must not treat "no issues found" as proof by itself. It still
needs fresh validation evidence for the primary signal.
