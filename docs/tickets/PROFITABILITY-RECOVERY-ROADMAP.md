# Profitability Recovery Roadmap

Status: draft ticket pack for Gemini / Task Master / Codex
Updated: 2026-06-07

## Context

Current evidence is `NO-ALPHA / NO_VALIDATED_POLICY`.

- BT-06 default replay: correction `1.000`, 64 trades, 29 wins, net PnL `-$173.45`.
- ALPHA-02: `p_final` does not beat `p_market` on actionable subset.
- Policy grid: train/validation/OOS tested; selected and default policies fail OOS proof.
- XTracker correction remains `1.0`.
- Mode remains paper/manual decision support only; no automated order placement.

Do not implement `Interval MLE`, `BLP`, `scipy`, or live sizing changes directly in runtime until an offline report clears OOS promotion gates.

## DIAG-01 - Stratified Alpha Report

ЗАДАЧА
Expand alpha diagnostics to identify where the strategy fails by price, phase, direction, horizon, bracket width, spread, and slippage.

TASK MASTER
New task, profitability diagnostics.

ФАЙЛЫ
- `backend/scripts/alpha_test.py`

КОНТЕКСТ ДЛЯ CODEX
The current aggregate and phase-only alpha test is insufficient to decide whether failure is caused by longshot selection, directional bias, liquidity, prior shape, or pooling.

OWNER LAYER
scripts

ОГРАНИЧЕНИЯ
- Read-only report.
- Do not change live math or policy gates.
- Do not use network.

ACCEPTANCE
- Report prints segment rows with sample count, actionable count, YES/NO split, Brier market/model/final, Brier delta, and realized edge.
- Segments include price bucket, signal direction, horizon bucket, bracket width, spread bucket, and slippage bucket.

ВАЛИДАЦИЯ
- `PYTHONPATH=. python3 backend/scripts/alpha_test.py`

ОБНОВИТЬ КОНТЕКСТ
- `AI_CONTEXT.md`
- `STATE.md`

КОММИТ
`feat(scripts): add deep alpha stratification report`

## DIAG-02 - Policy Grid Deep Diagnostics

ЗАДАЧА
Extend policy grid output with OOS segment diagnostics for selected and default policies.

TASK MASTER
New task, profitability diagnostics.

ФАЙЛЫ
- `backend/scripts/policy_grid_search.py`
- `backend/tests/unit/test_policy_grid_search.py`

КОНТЕКСТ ДЛЯ CODEX
Policy-grid headline metrics are not enough; the selected policy can still hide directional or price-bucket failures.

OWNER LAYER
scripts / tests

ОГРАНИЧЕНИЯ
- Read-only report.
- No runtime threshold changes.

ACCEPTANCE
- Selected/default OOS sections print segment diagnostics by price, direction, phase, and spread.
- Regression test confirms segment diagnostics are populated.

ВАЛИДАЦИЯ
- `python3 -m pytest backend/tests/unit/test_policy_grid_search.py -q`
- `PYTHONPATH=. python3 backend/scripts/policy_grid_search.py`

КОММИТ
`feat(scripts): add policy oos segment diagnostics`

## CALIB-04A/B/C - Offline Candidate Math

ЗАДАЧА
Create a read-only candidate report for interval-censored prior and pooling alternatives without changing live runtime defaults.

TASK MASTER
Replace unsafe direct-implementation form of `#79`.

ФАЙЛЫ
- `backend/scripts/offline_candidate_math.py`
- `backend/tests/unit/test_offline_candidate_math.py`

КОНТЕКСТ ДЛЯ CODEX
MLE/BLP are candidate fixes, not approved live changes. The repository currently avoids `scipy`; dependency approval is required before production use.

OWNER LAYER
scripts / tests

ОГРАНИЧЕНИЯ
- No production dependencies.
- No route or live model mutation.
- OOS split must remain untouched until final report.

ACCEPTANCE
- Report compares legacy recency midpoint MoM with an interval-censored grid candidate.
- Report compares linear, logit, posterior-precision, and beta-transformed pooling candidates.
- Final line is one of `PROMOTE_CANDIDATE` or `KEEP_CURRENT_PAPER_ONLY`.

ВАЛИДАЦИЯ
- `python3 -m pytest backend/tests/unit/test_offline_candidate_math.py -q`
- `PYTHONPATH=. python3 backend/scripts/offline_candidate_math.py`

КОММИТ
`feat(scripts): add offline candidate math report`

## SAFE-01 / SCHED-01 - Paper-Only Forward Evidence

ЗАДАЧА
Make the API/UI boundary explicitly paper-only and add a scheduler cycle primitive for forward evidence collection.

TASK MASTER
Refine `#71`; do not mix with real-money execution.

ФАЙЛЫ
- `backend/routes/count_signals.py`
- `backend/routes/paper_trades.py`
- `backend/models/schemas.py`
- `backend/scripts/paper_scheduler.py`
- `frontend/src/api/client.ts`
- `frontend/src/components/AnalysisPanel.tsx`

КОНТЕКСТ ДЛЯ CODEX
The current signal size is simulation evidence, not an instruction to place a real order.

OWNER LAYER
routes / scripts / frontend

ОГРАНИЧЕНИЯ
- No wallet calls.
- No CLOB order placement.
- Scheduler is paper-only and dependency-injected until a cron wrapper is explicitly requested.

ACCEPTANCE
- Count-signal response includes `execution_mode="paper_only"` and `sizing_mode="simulation"`.
- UI labels size as simulated and the decision button as `LOG BUY`.
- Paper trades can store `p_final`.
- Scheduler dry-run collects actionable candidates without writes.

ВАЛИДАЦИЯ
- `python3 -m pytest backend/tests/unit/test_paper_scheduler.py backend/tests/integration/test_signal_flow.py -q`
- `cd frontend && npx tsc --noEmit`

КОММИТ
`feat(routes): mark count signals paper-only and add scheduler primitive`

## GONOGO-01/02/03 - Evidence Gate

ЗАДАЧА
Create a read-only Go/No-Go evaluator for resolved paper trades and document mandatory promotion criteria.

TASK MASTER
Refine `#72`.

ФАЙЛЫ
- `backend/scripts/evaluate_gonogo.py`
- `backend/tests/unit/test_evaluate_gonogo.py`
- `TDD.md`
- `STRATEGY.md`
- `AI_CONTEXT.md`
- `STATE.md`

КОНТЕКСТ ДЛЯ CODEX
The system cannot return to capital-risk recommendations until forward paper evidence clears explicit gates.

OWNER LAYER
scripts / docs

ОГРАНИЧЕНИЯ
- Read-only evaluator.
- If sample size is under 50, output `INSUFFICIENT_DATA`.

ACCEPTANCE
- Evaluator prints sample size, Brier market/final/delta, simulated PnL, market-level PnL CI, hit rate, ECE, and status.
- Status is `GO`, `NO_GO`, or `INSUFFICIENT_DATA`.
- Docs define stop/pivot path if gates fail.

ВАЛИДАЦИЯ
- `python3 -m pytest backend/tests/unit/test_evaluate_gonogo.py -q`
- `PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py --use-backend-backup` when backend is live; use direct DB mode only offline or with `--snapshot-db`

КОММИТ
`feat(scripts): add paper go-no-go evaluator`
