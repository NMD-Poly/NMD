# Linear Loop Coding Issue Template

Last updated: 2026-06-21

Use this template for Linear issues that should be safe for autonomous
loop-coding execution. Keep the issue compact; link longer context instead of
copying it into every issue.

## Title

`[AREA-ID] Imperative outcome`

Examples:

- `[SCHED-01] prove scheduler health freshness after restart`
- `[CALIB-04] prepare prior decision memo from NO-ALPHA evidence`
- `[UI-02] show stale scheduler warning in dashboard`

## Description

```markdown
## Objective
[One concrete outcome. Avoid "improve" without a measurable result.]

## Why now
[Why this is the next useful task. Mention profitability, evidence, safety, or
workflow impact.]

## Owner layer
[route / engine / data connector / frontend / docs / scripts / ops]

## Context links
- AI context:
- Relevant docs:
- Relevant code:
- Prior PR/commit:
- Runtime evidence:

## Stop-points
Agent must ask Maksym before:
- production/deploy/CI/CD/infrastructure changes
- secrets, .env, credentials, tokens, private data
- new production dependencies or paid services
- broad architecture or multi-contract changes
- remote/irreversible actions not explicitly allowed here
- trading formula/prior/pooling/Kelly/EV/execution-mode changes without explicit owner/Gemini decision

## Scope
In scope:
- ...

Out of scope:
- ...

Do not touch:
- ...

## Acceptance
- [ ] Observable result 1
- [ ] Observable result 2
- [ ] Required docs/context update is complete or explicitly not needed
- [ ] Follow-up issues created/proposed for adjacent work not included here

## Primary validation signal
[User-visible/runtime/API/test/script signal that proves the outcome.]

## Secondary validation
- [ ] Command/check:
- [ ] Command/check:
- [ ] Reviewer/QA gate:

## Subagent plan
[Let Codex choose details, but name obvious roles if known.]
- Researcher:
- Implementer:
- Spec reviewer:
- Code quality reviewer:
- QA/verification:
- Debugger, only if blocked:

## Linear update policy
Expected updates:
- start/context snapshot
- stage update after research/plan
- stage update after implementation
- blocker update if stuck
- final validation/handoff

## Git/PR policy
- Branch: one short-lived task branch if safe
- Commit: [allowed after green validation / no commit]
- Push/draft PR: [allowed / ask first]
- Merge/release: human only

## Context update policy
- AI_CONTEXT.md:
- STATE.md:
- README.md:
- docs/README.md:
- Durable guide/runbook/ADR:
- PR description/handoff:

## Final report required
Include:
- what changed and why
- affected layers
- subagents/review
- validation evidence
- Linear/docs/PR updates
- risks/follow-ups
- git status and suggested commit message
```

## Stage Update Snippets

Short normal update:

```markdown
Stage: research
Done: identified owner layer and validation path
Now: implementing focused change in backend scheduler health
Risk: none
Next: focused pytest + QA verification
```

Decision update:

```markdown
Decision: [chosen option]
Why: [1-2 sentence tradeoff]
Rejected: [option and risk]
Evidence: [file/test/runtime/source]
Impact: [scope or validation change]
```

Blocker update:

```markdown
Blocker: [primary signal still failing / missing context / unsafe Git overlap]
Tried:
- [attempt 1]
- [attempt 2]
- [attempt 3]
Current hypothesis: [specific]
Next experiment: [specific and bounded]
Need from Maksym: [only if required]
```

Final Linear update:

```markdown
Result: [ready for review / partially validated / blocked]
Changed: [short summary]
Validation:
- [command/check]: [result]
Review:
- Spec: [passed/issues]
- Code quality: [passed/issues]
- QA: [passed/issues]
Docs/context: [updated/not needed]
PR/commit: [link/hash/none]
Follow-ups:
- [issue/link or proposed follow-up]
```

## Quality Bar

A Linear issue is ready for autonomous execution when:

- the objective is precise;
- stop-points are explicit;
- owner layer and primary validation signal are named;
- out-of-scope work is clear;
- Git/PR permissions are explicit;
- context update expectations are explicit.
