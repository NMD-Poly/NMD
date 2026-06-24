# System Quality / Debug / Hosting Audit

Date: 2026-06-13
Scope: strategy evidence, paper-trading correctness, frontend/backend display
issues, DuckDB/runtime hygiene, Ukraine.com.ua hosting options.

## Verdict

The system is useful today as a paper-only decision-support and evidence
collection tool, but tradable edge is not proven. Real-money execution remains
NO-GO. Paper-only automation and 24/7 forward evidence collection are GO after
the `Actual`/resolve defects and runtime hygiene issues are fixed.

The strongest immediate work sequence is:

1. Fix event-level actual outcome resolution and repair old `actual_bracket`
   gaps.
2. Fix paper bankroll/ledger reconciliation risk.
3. Make paper scheduler production-ready as read-only/paper-only evidence
   collection.
4. Deploy 24/7 only after the scheduler and DB writer model are safe.

Current stop point as of 2026-06-14:

- `ACTUAL-01`, `REPAIR-01`, and `UI-01` are implemented. Paper trades can show
  the event-level actual bracket, historical actual gaps were repaired locally,
  and the UI separates actual bracket from WIN/LOSS result semantics.
- `LEDGER-01` first pass is implemented. Paper summary reports bankroll
  reconciliation diagnostics, and deleting a resolved trade rolls back realized
  PnL from `paper_bankroll`.
- `SCHED-01` repository work is implemented. The scheduler has a tested backend
  API cycle, default dry-run mode, paper-only writes through FastAPI,
  duplicate-open guards, structured error reporting, backend scheduler
  health/freshness endpoints, systemd service/timer templates, and a 24/7
  paper scheduler runbook. It is not yet deployed on a live host from this
  workspace.
- `MKT-DISCOVERY-01` is implemented. Total Gamma/XTracker outage no longer
  looks like a valid empty market list: the backend raises a discovery error
  that the API returns as `503`, while successful empty discovery still returns
  an empty list.
- `MODEL-MARKET-01` is implemented. Historical interval-censored resolved
  brackets now contribute count variance to the Gamma-Poisson prior instead of
  being treated as exact midpoint counts, and the bracket table compares Market
  against `p_final` while showing raw `p_model` as a diagnostic.
- Real-money execution remains blocked by `NO-ALPHA`,
  `NO_VALIDATED_POLICY`, and insufficient forward paper evidence.

## Money Platform Roadmap

Goal: build a platform that can make money on Elon Musk tweet-count Polymarket
markets. The current system must earn the right to trade real money by proving
edge first.

1. Safety/evidence foundation: keep backend read-only with respect to exchange
   orders, keep all automated actions paper-only, preserve backend as the only
   DuckDB writer, and keep paper accounting auditable.
2. Forward evidence collection: deploy the `SCHED-01` systemd service/timer on
   the target host using the runbook, then monitor scheduler health while it
   records paper trades via backend API only.
3. Profitability proof: collect at least 50 resolved actionable paper BUYs,
   then run `evaluate_gonogo.py`, backtest, alpha diagnostics, and policy-grid
   validation against realistic fees, spread, depth, slippage, and delay.
4. Model/policy decision: if forward evidence remains `NO-ALPHA` or
   `NO_VALIDATED_POLICY`, do not trade. Use the diagnostics to redesign prior,
   pooling, thresholds, or market selection, then repeat paper evidence.
5. Production hardening: deploy on VPS/systemd or an equivalent stable host
   with persistent DuckDB, backups, API auth, logs, health checks, and no
   competing DB writers.
6. Real-money gate: only after positive net PnL after costs, market-level
   bootstrap confidence, and explicit Go/No-Go approval should any wallet,
   signing, or order placement path be designed.

## Strategy Evidence

Current local evidence does not prove an edge over the market baseline:

- BT-06 replay: 67 markets, 64 trades, 29/64 wins, net PnL `-$173.45`.
- ALPHA-02: `Brier_market=0.038889`, `Brier_final=0.043999`; actionable subset
  also worse than market (`Brier_market=0.158009`,
  `Brier_final=0.165234`); verdict `NO-ALPHA`.
- Policy-grid: default OOS PnL `-$53.79`, selected OOS PnL `-$1.54`, both
  bootstrap CIs cross zero; verdict `NO_VALIDATED_POLICY`.
- Paper API snapshot on 2026-06-13: 25 settled trades, 5 wins / 20 losses,
  win rate `20%`, total PnL `+$308.31`. This positive PnL is fragile because
  it is dominated by one large monthly trade:
  `All of May 2026, 800-839 YES`, entry `0.151`, size `$84.36`,
  PnL `+$474.32`.

Interpretation:

- Keep `paper_only` / `simulation` boundary.
- Do not use current backtest or paper PnL as real-money proof.
- The key forward test remains whether `p_final` beats `p_market` on
  forward-only actionable data after realistic spread, depth, slippage, fees,
  delay, and market-level bootstrap.

## App Debug Findings

### Market Discovery Outage

On 2026-06-14, `/api/markets?limit=200&musk_only=true` returned `200 []` while
Gamma and XTracker requests were timing out because VPN was off. After VPN was
enabled, Gamma, XTracker, and the local backend returned open Musk tweet-count
markets again.

Fix applied:

- Gamma series, Gamma tag, and XTracker discovery now record diagnostic success
  or failure independently.
- If every discovery source is unreachable and no markets are found, the data
  connector raises `MarketDiscoveryUnavailable`; the API route returns `503`
  instead of a false-success empty list.
- If upstream calls succeed but no matching open markets exist, the API still
  returns `200 []`.

### Model / Market Divergence

On 2026-06-14, the live `June 12 - June 19, 2026` market showed a large gap:
the model projected about `89` tweets with raw probability near zero for
`160-179`, while the market still priced `160-179` around `17c`.

Findings:

- The gap was real, not only a rendering issue. Normalized market prices implied
  an expected count around `169`, while the model used `21` tweets after about
  `42.5h` elapsed and projected about `89`.
- The table was misleading because it displayed raw `p_model`, but `edge` was
  computed from blended `p_final = w * p_model + (1 - w) * p_market`.
- Historical interval-censored resolved brackets were treated as exact
  midpoint counts in prior fitting, understating calibration uncertainty.

Fix applied:

- Bounded interval-censored historical brackets now use discrete-uniform count
  moments: `mean=(a+b)/2`, `variance=((b-a+1)^2-1)/12`.
- `load_model()` fits from interval-aware observations, preserving recency
  weighting and look-ahead prevention.
- `BracketTable` now shows `P_final` as the primary probability compared with
  Market and shows raw `p_model` as secondary diagnostic text when it differs.

### Actual Missing

`Actual` missing is not primarily a frontend rendering bug or DuckDB corruption.
The backend stores `actual_bracket` only when it can infer it from local paper
trades.

Current behavior:

- `backend/routes/paper_trades.py::_fill_actual_brackets()` fills losing trades
  only if the same `period_label` already has a local winning trade with
  `resolved_yes = TRUE` and non-null `actual_bracket`.
- `auto_resolve_paper_trades()` sets `actual_bracket = trade_bracket` only
  when that exact condition market resolves YES.
- If all local positions in a period lost, the system knows each bought bracket
  resolved NO, but it does not know which sibling bracket resolved YES.

Concrete data point at audit time:

- `May 22 - May 29, 2026` has four resolved paper trades, all losses, all with
  `actual_bracket = NULL`.
- Gamma event winner for that period is `180-199`.
- Current rows:
  - `160-179 YES`, PnL `-$0.78`, actual null
  - `200-219 YES`, PnL `-$19.44`, actual null
  - `220-239 YES`, PnL `-$38.37`, actual null
  - `240-259 YES`, PnL `-$23.00`, actual null
- `REPAIR-01` was later applied on 2026-06-13; these four rows now have
  `actual_bracket = 180-199`.

Fix direction:

- Add event-level resolver in `backend/data/polymarket.py` that fetches all
  markets for the event and identifies the actual winning bracket.
- Store `event_slug` or `polymarket_url` in `paper_trades` when creating
  trades from `AnalysisPanel`.
- Update auto-resolve so a resolved NO market can still fetch and write the
  period-level actual bracket.
- Add a repair script with read-only preview first, then controlled update for
  historical `actual_bracket IS NULL` rows.

### Win / Loss Semantics

The summary counts wins by `pnl > 0`, not by `resolved_yes`. This is correct for
NO trades, but the naming is easy to misread.

Example:

- `May 29 - June 5, 2026`, `140-159 NO`, actual `180-199`,
  `resolved_yes=False`, PnL `+$1.47`, result WIN.

Frontend issue:

- `PaperTradingPanel` colors `Actual` based on
  `actual_bracket === trade.bracket`. That visual comparison is not the same as
  trade result, especially for NO trades.
- UI should separate "Actual bracket" from "Trade result" and avoid implying
  Actual color equals PnL/win.

### Bankroll / Ledger Smell

The API snapshot showed:

```text
paper_bankroll = 1272.59
total_pnl      = +308.31
open_count     = 5
resolved_count = 25
wins/losses    = 5 / 20
win_rate       = 20%
```

There is a reconciliation smell: `1000 + total_pnl - open_stakes` does not
cleanly match `paper_bankroll`. Possible causes include deleted resolved trades
or manual bankroll changes. The current model has `paper_config` but no
immutable transaction ledger.

Fix direction:

- Add reconciliation test for
  `paper_bankroll == initial_bankroll + realized_pnl - open_stakes`, with known
  handling for deletes/voids.
- Prefer adding a `paper_ledger` table before relying on long-running 24/7
  paper stats.

### Runtime / DuckDB Hygiene

- The project is pinned for Python 3.12 and `duckdb==1.2.2`.
- The active backend during audit was still a system Python 3.14 process using
  DuckDB 1.5.2.
- This can contribute to WAL and lock issues. The earlier WAL incident was
  recovered by quarantining the broken WAL and creating `.venv` with Python
  3.12.10 / DuckDB 1.2.2.

Fix direction:

- Restart backend from `.venv`, not system Python:

```bash
.venv/bin/python -m uvicorn backend.main:app --reload --port 8000
```

- For production, remove `--reload`.
- Keep backend as the single DuckDB writer. Scheduler should call backend API
  or run inside the same process, not open a competing writer connection.

## Hosting Findings: Ukraine.com.ua

### Best Option

Target recommendation remains VPS, preferably Shared VPS 4G minimum and Shared
VPS 6G if Docker/builds/logs need headroom. Rechecked against Ukraine.com.ua
public pages on 2026-06-14.

Ukraine.com.ua VPS facts from documentation:

- Shared VPS plans include 2G, 4G, 6G+ tiers with NVMe storage and 10 Gbit/s
  network. Current public prices: VPS 2G is 1 CPU / 2 GB RAM / 20 GB NVMe /
  1 TB traffic at 6.15 EUR/month; VPS 4G is 1 CPU / 4 GB RAM / 40 GB NVMe /
  3 TB traffic at 12.66 EUR/month; VPS 6G is 2 CPU / 6 GB RAM / 50 GB NVMe /
  5 TB traffic at 18.69 EUR/month.
- The 4G plan is the practical minimum for backend + frontend build artifact +
  DuckDB + scheduler + backups; 6G gives safer memory/CPU headroom.
- VPS provides root/SSH/VNC, installable Ubuntu/Debian, firewall, monitoring,
  backups, and full control over Python, Node, nginx, systemd, Docker, and
  DuckDB storage.

### Existing Best Hosting Tariff

If the current "best hosting tariff" is business hosting rather than VPS, it may
be acceptable for a pilot, but it is not the cleanest 24/7 architecture.

Business hosting can help because Ukraine.com.ua documents:

- Python web apps are supported on business hosting.
- Python packages can be installed with `pip` or virtual environments.
- Supervisor is available only for business hosting and can keep background
  processes running.
- cron can run every minute, but hosting cron has execution limits: 1 hour on
  regular hosting and 4 hours on business hosting.

Business hosting constraints:

- No root/systemd control.
- Docker is not a good assumption on shared/business hosting.
- Cron is not suitable for one infinite collector loop.
- Long-running DuckDB writer plus backend plus scheduler is riskier than on
  VPS.

Practical conclusion:

- Business hosting can be used to test a minimal deployment if Supervisor can
  run the backend and scheduler reliably.
- For durable 24/7 evidence collection, VPS is still the recommended target.

### Target Deployment Shape

- Nginx serves frontend static build and proxies `/api` to FastAPI.
- FastAPI runs on `127.0.0.1:8000` under systemd or Docker Compose.
- Scheduler is a separate service only after SCHED-01 is wired.
- DuckDB lives in a persistent path, for example:
  `/var/lib/polymarket/polymarket.duckdb`.
- Backend is the only writer to DuckDB.
- Configure `API_KEY`, frontend API key usage, production CORS, backups, and
  health checks before exposing the app.

## Priority Fix Plan

1. `ACTUAL-01`: event-level actual resolver. Status: implemented for new
   paper trades on 2026-06-13.
   - Store event slug/source in paper trades.
   - Resolve actual bracket from sibling markets, not only local winning paper
     trades.
   - Add tests for "all local positions lost, actual still known".

2. `REPAIR-01`: historical actual repair. Status: implemented and applied to
   the local DB on 2026-06-13.
   - Read-only preview of rows with `status='resolved' AND actual_bracket IS NULL`.
   - Controlled update after preview.
   - Applied result: 11 resolved rows updated, 0 resolved rows remain with
     `actual_bracket IS NULL`.
   - May 22 - May 29 fixture repaired to actual `180-199`.

3. `LEDGER-01`: paper bankroll integrity. Status: first pass implemented on
   2026-06-14.
   - Summary now reports reconciliation diagnostics:
     `open_stakes`, `expected_bankroll`, `bankroll_delta`,
     `bankroll_reconciled`.
   - Deleting a resolved paper trade now rolls back realized `pnl` from
     `paper_bankroll`, preventing future delete-driven mismatches.
   - Full immutable `paper_ledger` remains a follow-up candidate before long
     24/7 collection.

4. `UI-01`: paper table clarity. Status: implemented on 2026-06-14.
   - Separate Actual bracket display from Trade result.
   - Make NO semantics explicit.
   - `Actual bracket` is now visually neutral; WIN/LOSS is shown only in the
     separate `Result` column based on PnL semantics.
   - Ensure closed period summary labels whether it uses `decisions` or
     `paper_trades`.

5. `RUNTIME-01`: enforce Python 3.12 / DuckDB 1.2.2 runtime.
   - Restart local backend from `.venv`.
   - Avoid concurrent DuckDB writers.

6. `SCHED-01`: production-ready paper scheduler. Status: repository
   implementation and operational artifacts ready on 2026-06-14; live host
   deployment still open.
   - `backend/scripts/paper_scheduler.py` runs one paper-only scheduler cycle.
   - Scheduler uses FastAPI as the writer boundary instead of opening a second
     DuckDB writer.
   - CLI defaults to dry-run; `--apply` writes paper trades and runs
     auto-resolve through backend endpoints.
   - Existing open `(market_id, direction)` positions are skipped to avoid
     duplicate paper entries.
   - Cycle output includes structured scheduler errors for signal, write, and
     auto-resolve stages.
   - `POST /api/scheduler-runs` records scheduler run metadata through the
     backend writer boundary.
   - `GET /api/scheduler-health` reports `healthy` / `degraded` / `stale` from
     `signal_history` freshness and the latest scheduler errors.
   - `deploy/systemd/` contains backend service, scheduler service, scheduler
     timer, and environment-file example.
   - `docs/runbooks/24-7-paper-scheduler.md` documents install, preflight,
     health checks, pause/rollback, and real-money evidence gates.
   - Remaining: install and enable these units on the chosen host, then collect
     forward paper evidence.

7. `DEPLOY-01`: hosting.
   - If using business hosting first, use Supervisor as a pilot only.
   - For stable 24/7, move to VPS 4G/6G with nginx + systemd + persistent
     DuckDB + backups.

## References

- Local context: `AI_CONTEXT.md`, `STATE.md`, `STRATEGY.md`,
  `SYSTEM_DESCRIPTION_FOR_GEMINI.md`.
- Runtime files: `backend/routes/paper_trades.py`,
  `backend/data/polymarket.py`, `frontend/src/components/PaperTradingPanel.tsx`,
  `frontend/src/components/EventDetail.tsx`,
  `backend/scripts/paper_scheduler.py`.
- Ukraine.com.ua:
  - https://www.ukraine.com.ua/vps/
  - https://www.ukraine.com.ua/wiki/vps/connect/ssh/
  - https://www.ukraine.com.ua/wiki/hosting/python/overview/
  - https://www.ukraine.com.ua/wiki/hosting/python/libs/
  - https://www.ukraine.com.ua/wiki/hosting/cron/limits/
  - https://www.ukraine.com.ua/wiki/hosting/supervisor/overview/
