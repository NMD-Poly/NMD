# Paper Trading Execution Stats Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show detailed paper-trading execution statistics: entry price, shares bought at each price, stake, payout, profit, and relevant model/market context.

**Architecture:** Keep the backend contract unchanged because `paper_trades` already stores `entry_price`, `size`, `p_model`, `p_final`, `p_market`, `tweets_so_far`, and `bankroll_before`. Add pure frontend helpers in `PaperTradingPanel.tsx` for per-trade execution details and price buckets, test them with Vitest, then render the data in the existing Paper Trading tab.

**Tech Stack:** React, TypeScript, TanStack Query, Tailwind, Vitest, existing FastAPI paper-trades API.

---

## Acceptance Contract

Done means the Paper Trading tab makes execution details visible without changing trade persistence or resolution behavior.

Pass/fail criteria:
- Open and resolved rows show per-trade execution details: entry price, shares, stake, max payout, max profit, and relevant probability context.
- A summary table groups positions by direction and entry price, showing total shares bought at that price, total stake, total max payout, open count, and resolved count.
- Calculations are derived from existing API fields and do not require a database migration.
- Existing resolve, unresolve, delete, and auto-resolve controls remain wired to the same handlers.
- Targeted frontend tests, frontend typecheck, and paper-trading backend integration tests pass or any failure is reported with scope.

Primary signal: Paper Trading UI has visible execution-level statistics for each trade and price-level buckets.

Secondary signals: `PaperTradingExecutionStats.test.ts`, existing `PaperTradingPanel.test.ts`, frontend `typecheck`, and `backend/tests/integration/test_paper_trades.py`.

## File Structure

- Create `frontend/src/components/PaperTradingExecutionStats.test.ts` to cover pure execution helpers without taking ownership of the pre-existing untracked panel helper tests.
- Modify `frontend/src/components/PaperTradingPanel.tsx` to export helper functions and render detailed statistics.
- Add this plan under `docs/superpowers/plans/` as the durable implementation note.

## Tasks

### Task 1: Add Failing Helper Tests

**Files:**
- Create: `frontend/src/components/PaperTradingExecutionStats.test.ts`

- [ ] Add tests for `executionDetails` and `executionBuckets`.
- [ ] Run `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" npm test -- PaperTradingExecutionStats.test.ts --run` from `frontend/`.
- [ ] Confirm the tests fail because the helpers are not exported yet.

### Task 2: Implement Execution Helpers

**Files:**
- Modify: `frontend/src/components/PaperTradingPanel.tsx`

- [ ] Add `ExecutionDetails` and `ExecutionBucket` types.
- [ ] Add `executionDetails(trade)` with `shares = size / entry_price`, `maxPayout = shares`, `maxProfit = maxPayout - size`, `stakePctBankroll = size / bankroll_before`.
- [ ] Add `executionBuckets(trades)` grouped by `direction` and rounded entry price.
- [ ] Re-run `PaperTradingPanel.test.ts` and confirm it passes.

### Task 3: Render Detailed Statistics

**Files:**
- Modify: `frontend/src/components/PaperTradingPanel.tsx`

- [ ] Add an “Execution by Price” section above position tables.
- [ ] Add execution detail cells in both open and resolved position tables.
- [ ] Preserve existing action buttons and table handlers.
- [ ] Keep styling within the existing compact mono dashboard language.

### Task 4: Validate and Commit

**Files:**
- Modified files from tasks 1-3.

- [ ] Run `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" npm test -- PaperTradingExecutionStats.test.ts PaperTradingPanel.test.ts --run` from `frontend/`.
- [ ] Run `PATH="/opt/homebrew/bin:$HOME/.bun/bin:$PATH" npm run typecheck` from `frontend/`.
- [ ] Run `python3 -m pytest backend/tests/integration/test_paper_trades.py -q`.
- [ ] Review `git diff` for only intended changes.
- [ ] Stage exact files and commit with `feat(frontend): add paper execution stats`.
