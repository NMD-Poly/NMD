# 24/7 Paper Scheduler Runbook

Use this runbook to run continuous paper-only forward evidence collection for
Elon Musk tweet-count Polymarket markets. This is not a real-money trading
runbook.

## Safety Contract

- The backend remains the only DuckDB writer.
- The scheduler runs as a one-shot API client through FastAPI.
- The scheduler may write simulated paper trades only with `--apply`.
- No wallet, signing, CLOB order placement, private keys, or real-money order
  execution belongs in this flow.
- Real-money remains blocked until `evaluate_gonogo.py` has at least 50 resolved
  BUYs and reports positive net PnL after fees, spread, slippage, and policy
  diagnostics.

## Gap/Repricing Paper Experiment Gate

The `gap_repricing` path is an auto-paper experiment inside Mode B. It is not a
live-trading mode and it is not evidence of profitability by itself.

Keep the states separate:

| State | Allowed behavior | Required signal |
|---|---|---|
| Dry-run | Scheduler records count-signal and manual-execution journal evidence only. No paper positions are created. | `/api/scheduler-health.scheduler.fresh=true`; no scheduler errors; strategy metadata persisted in dry-run journal rows. |
| Controlled paper apply | Scheduler may create virtual `paper_trades` rows with `strategy_id=gap_repricing` only after paper-state and backup preflight pass. | TEE-35 accepted; fresh backend backup; no unresolved expired rows unless explicitly accepted; paper accounting risk documented. |
| Repricing exit monitor | Scheduler may virtually close only `gap_repricing` paper rows when a pre-registered exit rule fires and fresh quote evidence exists. | TEE-104 accepted; exit trigger thresholds reviewed; stale or missing quote evidence blocks close. |
| Repricing report | Read-only report may compare completed round trips after costs and evidence completeness checks. | TEE-105 accepted; entry and exit quote evidence completeness >= 95%; no live approval result. |
| Live money | Out of scope for this runbook. | Separate Gemini/math review, Maksym approval, live execution implementation, and live runbook. |

Do not start a controlled `--apply` loop for `gap_repricing` while scheduler
health is stale, backup freshness is false, paper accounting is unreconciled
without an explicit operator decision, or execution evidence completeness is
still `0.0`. Do not treat idealized paper PnL, midpoint-only prices, or
hold-to-resolution `pnl` as repricing proof. Repricing promotion must use the
separate repricing round-trip report, not the normal hold-to-resolution
Go/No-Go result.

The hard stop-points remain: no automated exchange order execution, no wallet or
signing path, no `EXECUTION_MODE=AUTO`, no formula or `rate_model.py` changes,
and no production apply-mode change without explicit approval.

## Prior Local Audit Caveat

Read-only audit on 2026-06-21 found a live backend but no fresh continuous
paper scheduler:

- `/health` returned `ok`.
- `/api/scheduler-health` returned `stale`.
- Latest scheduler run was `2026-06-16T01:09:25.544361+00:00`.
- Fresh `signal_history` rows alone do not prove the scheduler loop is running.
- Paper accounting was unreconciled with `bankroll_delta=-27.70`.

For any "run all day" request, treat `scheduler.fresh=true` from
`/api/scheduler-health` as the primary signal. Backend process presence,
frontend process presence, or a fresh chart row are secondary signals only.
The TEE-24 local recovery section below supersedes this stale local runtime
snapshot for the current worktree, but the caveat remains the reason stale PID
files and backend listener presence are not enough evidence.

## Local Laptop Recovery

Use the repo-supported local status check before starting or changing local
collector processes:

```bash
PYTHONPATH=. python3 -m backend.scripts.local_collector_status
```

The check reports:

- the real listener on `127.0.0.1:8000`;
- `.scratch/collection-backend.pid` and
  `.scratch/paper-scheduler-loop.pid` validity;
- matching `screen` sessions, when present;
- `/health`;
- `/api/scheduler-health` freshness for signal history, scheduler runs,
  backups, and paper accounting.

Treat stale PID files as stale artifacts, not as process evidence. If
`local_collector_status` reports a live backend listener but a stale backend PID
file, reuse the listener and do not start another backend on the same port. Do
not stop or kill arbitrary processes just to free port `8000`; first identify
the owning command and decide whether it is the intended local backend.

If no backend listener exists, start a local supervised backend from the
repository root:

```bash
mkdir -p .scratch
screen -dmS polymarket-backend zsh -lc '
  echo $$ > .scratch/collection-backend.pid
  PYTHONPATH=. python3 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
'
```

Then re-run the status check and verify `/health`:

```bash
PYTHONPATH=. python3 -m backend.scripts.local_collector_status
curl -fsS http://127.0.0.1:8000/health
```

Start the local paper scheduler loop only after the backend listener and
`/health` are good. The local recovery loop below is dry-run by default: it
records scheduler status and count-signal evidence through the backend, but it
does not pass `--apply` and therefore does not write simulated paper trades.
It also checks backup health after each cycle and triggers
`/api/admin/duckdb-backup` only when `/api/scheduler-health.backup.fresh=false`
under the 24-hour SLA. Evidence reports can still request their own read-only
snapshot, but local backup freshness should not depend on running those reports.

```bash
mkdir -p .scratch
screen -dmS polymarket-paper-scheduler zsh -lc '
  echo $$ > .scratch/paper-scheduler-loop.pid
  while true; do
    PYTHONPATH=. python3 -m backend.scripts.paper_scheduler \
      --backend-url http://127.0.0.1:8000/api \
      --record-status \
      --refresh-backup \
      --backup-max-age-minutes 1440
    sleep 300
  done
'
```

Prove freshness after the first scheduler cycle:

```bash
curl -fsS \
  "http://127.0.0.1:8000/api/scheduler-health?max_signal_age_minutes=30&max_scheduler_age_minutes=30&max_backup_age_minutes=1440" \
  | python3 -m json.tool
PYTHONPATH=. python3 -m backend.scripts.local_collector_status
```

The key fields are `scheduler.fresh=true` and `backup.fresh=true`. To prove the
loop continues to run, wait at least one local interval, run the same checks
again, and confirm `scheduler.latest_run_at` advanced. Fresh `signal_history`
alone is still not enough to claim continuous collection.

Timestamp note: new `signal_history`, `scheduler_runs`, and `backup_runs`
timestamps are persisted as timezone-aware instants. Scheduler health still
handles legacy naive rows as local process time before UTC age calculations.
Inspect `scheduler.latest_run_at` separately before concluding the collector is
healthy; fresh signal rows alone do not prove the scheduler loop is running.

## Prerequisites

- VPS or equivalent host with Python 3.12. The local worktree has also been
  observed with global `python3` 3.14.4 / DuckDB 1.5.2 while the project
  `.venv` reports Python 3.12.10 / DuckDB 1.2.2; use the deployment virtualenv
  consistently instead of mixing runtimes.
- On Ukraine.com.ua, use Shared VPS 4G as the minimum practical plan; Shared
  VPS 6G is preferred if builds, Docker, or heavier logs run on the same host.
  Business/shared hosting is a pilot-only fallback, not the durable 24/7 target.
- Ukraine.com.ua fit verified on 2026-06-14:
  - Shared VPS 4G: 1 CPU, 4 GB RAM, 40 GB NVMe, 3 TB traffic, 12.66 EUR/month.
  - Shared VPS 6G: 2 CPU, 6 GB RAM, 50 GB NVMe, 5 TB traffic, 18.69 EUR/month.
  - Source pages checked:
    https://www.ukraine.com.ua/vps/,
    https://www.ukraine.com.ua/wiki/hosting/python/overview/,
    https://www.ukraine.com.ua/wiki/hosting/cron/limits/,
    https://www.ukraine.com.ua/wiki/hosting/supervisor/overview/.
  - Reasoning: this app needs a long-running FastAPI backend, systemd timers,
    private server-side API auth, DuckDB persistence, backups, and predictable
    process control. VPS fits that shape. Shared/business hosting can run some
    Python/Supervisor flows, but its hosting-level process and cron limits make
    it weaker for the durable paper evidence collector.
- Repository installed at `/opt/polymarket`.
- Virtualenv at `/opt/polymarket/.venv`.
- Persistent DuckDB directory at `/var/lib/polymarket`.
- Runtime logs directory at `/var/log/polymarket`.
- Dedicated non-root user and group named `polymarket`.
- Secret environment file at `/etc/polymarket/polymarket.env`.

Ubuntu/Debian package baseline:

```bash
sudo apt-get update
sudo apt-get install -y \
  python3.12 python3.12-venv python3-pip \
  nodejs npm \
  nginx apache2-utils curl
```

Example environment file:

```bash
ENVIRONMENT=production
API_KEY=replace-with-long-random-token
CORS_ALLOW_ORIGINS=https://replace-with-your-domain.example
DUCKDB_PATH=/var/lib/polymarket/polymarket.duckdb
DUCKDB_BACKUP_DIR=/var/lib/polymarket/backups
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
PAPER_SCHEDULER_BACKEND_URL=http://127.0.0.1:8000/api
EXECUTION_MODE=MANUAL
```

Do not commit the real environment file.

In production, the backend refuses to start without `API_KEY`. Set
`CORS_ALLOW_ORIGINS` to the exact HTTPS origin that serves the frontend. For
the recommended same-origin nginx deployment, build the frontend with
`VITE_API_URL=/api`. Do not put `API_KEY` into `VITE_API_KEY`; Vite embeds
frontend environment variables into the browser bundle. Keep the backend bearer
token server-side in the nginx `/api` proxy config. Keep `EXECUTION_MODE`
unset or `MANUAL`; the paper scheduler aborts before fetching markets or
writing simulated trades if this is set to any live/auto mode. Do not set
`LIVE_TRADING_APPROVED` or live risk-limit variables in paper/data mode.

## Install

```bash
getent group polymarket >/dev/null 2>&1 || sudo groupadd --system polymarket
id -u polymarket >/dev/null 2>&1 || \
  sudo useradd --system --gid polymarket --home /opt/polymarket --shell /usr/sbin/nologin polymarket
sudo chown -R polymarket:polymarket /opt/polymarket
sudo install -d -o polymarket -g polymarket \
  /var/lib/polymarket /var/lib/polymarket/backups /var/log/polymarket
sudo install -d -m 0750 /etc/polymarket
sudo install -m 0640 -o root -g polymarket deploy/systemd/polymarket.env.example /etc/polymarket/polymarket.env
sudo editor /etc/polymarket/polymarket.env

sudo install -m 0644 deploy/systemd/polymarket-backend.service /etc/systemd/system/
sudo install -m 0644 deploy/systemd/polymarket-paper-scheduler.service /etc/systemd/system/
sudo install -m 0644 deploy/systemd/polymarket-paper-scheduler.timer /etc/systemd/system/
sudo install -m 0644 deploy/systemd/polymarket-backup.service /etc/systemd/system/
sudo install -m 0644 deploy/systemd/polymarket-backup.timer /etc/systemd/system/

sudo systemctl daemon-reload
```

Create the backend virtualenv and install pinned dependencies:

```bash
sudo -u polymarket /bin/bash -lc '
  cd /opt/polymarket
  python3.12 -m venv /opt/polymarket/.venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r backend/requirements.txt
'
```

Build the frontend for same-origin `/api` access:

```bash
sudo -u polymarket /bin/bash -lc '
  cd /opt/polymarket/frontend
  npm ci
  VITE_API_URL=/api npm run build
'
```

Install the nginx templates after replacing `server_name` in the site config
and `replace-with-api-key` in the private auth include with the same `API_KEY`
from `/etc/polymarket/polymarket.env`. Keep the bearer token out of the public
site file:

```bash
sudo install -m 0644 deploy/nginx/polymarket.conf.example /etc/nginx/sites-available/polymarket
sudo install -m 0640 -o root -g polymarket deploy/nginx/polymarket_api_auth.conf.example /etc/nginx/polymarket_api_auth.conf
sudo editor /etc/nginx/sites-available/polymarket
sudo editor /etc/nginx/polymarket_api_auth.conf
sudo ln -sfn /etc/nginx/sites-available/polymarket /etc/nginx/sites-enabled/polymarket
sudo htpasswd -c /etc/nginx/.polymarket_htpasswd maksym
sudo nginx -t
sudo systemctl reload nginx
```

Use HTTPS before exposing the dashboard outside a trusted network.

## Preflight

Run tests before enabling the timer on a new deployment:

```bash
sudo -u polymarket /bin/bash -lc '
  cd /opt/polymarket
  .venv/bin/python -m pytest backend/tests/unit backend/tests/integration -q
  cd /opt/polymarket/frontend
  npm ci
  VITE_API_URL=/api npm run build
'
```

Validate production environment as the runtime service user before enabling
services:

```bash
sudo -u polymarket /bin/bash -lc '
  cd /opt/polymarket
  .venv/bin/python -m backend.scripts.deployment_preflight \
    --env-file /etc/polymarket/polymarket.env \
    --nginx-api-auth-file /etc/nginx/polymarket_api_auth.conf
'
```

This preflight must fail if paper/data deployment accidentally includes
`LIVE_TRADING_APPROVED` or any `LIVE_MAX_*` risk-limit variable. It must also
fail if the nginx API auth include still contains `replace-with-api-key`, does
not match `API_KEY`, or is world-readable/world-writable.

Start the backend only after tests, frontend build, and production preflight
pass. The scheduler dry-run below uses the backend API.

```bash
sudo systemctl enable --now polymarket-backend.service
```

Run one dry-run scheduler cycle without paper writes:

```bash
sudo -u polymarket /bin/bash -lc '
  set -a
  source /etc/polymarket/polymarket.env
  set +a
  cd /opt/polymarket
  .venv/bin/python -m backend.scripts.paper_scheduler \
    --backend-url "$PAPER_SCHEDULER_BACKEND_URL" \
    --record-status
'
```

Enable the recurring scheduler and backup timers only after the dry-run
scheduler check passes:

```bash
sudo systemctl enable --now polymarket-paper-scheduler.timer
sudo systemctl enable --now polymarket-backup.timer
```

## Health Checks

Backend process:

```bash
curl -fsS http://127.0.0.1:8000/health
```

Scheduler freshness and latest errors:

```bash
sudo -u polymarket /bin/bash -lc '
  set -a
  source /etc/polymarket/polymarket.env
  set +a
  curl -fsS \
    -H "Authorization: Bearer $API_KEY" \
    "http://127.0.0.1:8000/api/scheduler-health?max_signal_age_minutes=30&max_scheduler_age_minutes=30&max_backup_age_minutes=1440" \
    | python3 -m json.tool
'
```

Expected status during healthy collection:

```json
{
  "status": "healthy"
}
```

Treat `degraded` as a paper evidence quality issue: inspect scheduler errors,
signal freshness, backup freshness, and `paper_accounting.bankroll_reconciled`.
If paper accounting is unreconciled, compare `paper_bankroll`,
`expected_bankroll`, `bankroll_delta`, and `open_stakes` before trusting
forward PnL statistics. Treat `stale` as a collection outage or a
market-discovery gap until proven otherwise.

For the current accounting attribution, prefer a backend-created backup. With
the local scheduler loop running as above, `/api/scheduler-health.backup` should
already remain fresh; report-triggered snapshots are still valid ad-hoc read
copies, not the freshness policy.

```bash
PYTHONPATH=. python3 backend/scripts/paper_accounting_report.py \
  --use-backend-backup \
  --backend-base-url http://127.0.0.1:8000 \
  --json
```

If the report returns `unreconciled_legacy_delta`, current `paper_trades` rows
do not explain the stored `paper_bankroll`. Do not repair the bankroll from
that status alone; the current schema has no immutable paper ledger or
deleted-row history, so any repair is an explicit operator decision.

For local development, if `DUCKDB_BACKUP_DIR` is unset and `ENVIRONMENT` is not
production, the backend backup route writes snapshots under `.scratch/backups`.
Production must set `DUCKDB_BACKUP_DIR` explicitly. If the configured target is
invalid or unwritable, `/api/admin/duckdb-backup` returns a structured 500 with
the invalid path and an operator-readable message. Repeated backup triggers in
the same second are serialized by the backend and receive unique snapshot
filenames instead of failing on a path collision.

For expired or duplicate open paper trades, start with the read-only preview:

```bash
curl -fsS -X POST \
  "http://127.0.0.1:8000/api/paper-trades/auto-resolve?dry_run=true" \
  | python3 -m json.tool
```

Review `results` and `debug` before applying. Applying auto-resolve to the
current DuckDB paper rows is a gated mutation:

```bash
curl -fsS -X POST \
  "http://127.0.0.1:8000/api/paper-trades/auto-resolve" \
  | python3 -m json.tool
```

After applying, re-check `/api/paper-trades/summary`. The target for expired
row repair is `expired_open_count=0`; future-period duplicate groups can remain
visible until their period ends or the rows are explicitly reconciled.

Live-trading readiness must stay blocked during paper/data collection:

```bash
sudo -u polymarket /bin/bash -lc '
  set -a
  source /etc/polymarket/polymarket.env
  set +a
  curl -fsS \
    -H "Authorization: Bearer $API_KEY" \
    "http://127.0.0.1:8000/api/admin/trading-readiness" \
    | python3 -m json.tool
'
```

Expected paper/data response shape:

```json
{
  "live_trading_allowed": false,
  "blocking_reasons": [
    "paper_evidence_not_go",
    "explicit_live_trading_approval_missing",
    "risk_limits_not_configured"
  ]
}
```

If `evidence.status` eventually becomes `GO`, live trading still remains
blocked until a separate operator decision explicitly sets
`LIVE_TRADING_APPROVED=true` and configures all required live risk caps:
`LIVE_MAX_POSITION_USD`, `LIVE_MAX_DAILY_LOSS_USD`,
`LIVE_MAX_OPEN_EXPOSURE_USD`, and
`LIVE_MAX_POSITION_BANKROLL_FRACTION`. It also remains blocked until a separate
live-execution implementation replaces the current `backend.engine.executor`
stub and a live runbook intentionally switches `EXECUTION_MODE=AUTO`.

Run the read-only smoke check after enabling services:

```bash
sudo -u polymarket /bin/bash -lc '
  cd /opt/polymarket
  set -a
  source /etc/polymarket/polymarket.env
  set +a
  .venv/bin/python -m backend.scripts.deployment_smoke \
    --base-url http://127.0.0.1:8000
'
```

It must pass backend health, scheduler health, paper bankroll reconciliation,
and blocked live-trading readiness.

Run one backend-owned DuckDB backup through `backend.scripts.trigger_backup`.
The helper calls `/api/admin/duckdb-backup` and reads `API_KEY` from the
environment, so the key is not placed in process arguments:

```bash
sudo -u polymarket /bin/bash -lc '
  cd /opt/polymarket
  set -a
  source /etc/polymarket/polymarket.env
  set +a
  .venv/bin/python -m backend.scripts.trigger_backup \
    --base-url http://127.0.0.1:8000
'
```

## Operations

Inspect timer state:

```bash
systemctl list-timers polymarket-paper-scheduler.timer
systemctl status polymarket-paper-scheduler.timer
systemctl status polymarket-paper-scheduler.service
systemctl status polymarket-backup.timer
systemctl status polymarket-backup.service
```

Inspect logs:

```bash
journalctl -u polymarket-backend.service -n 200 --no-pager
journalctl -u polymarket-paper-scheduler.service -n 200 --no-pager
journalctl -u polymarket-backup.service -n 200 --no-pager
```

Run one apply cycle manually:

```bash
sudo systemctl start polymarket-paper-scheduler.service
```

Run one backup manually:

```bash
sudo systemctl start polymarket-backup.service
```

Pause collection without stopping the backend:

```bash
sudo systemctl disable --now polymarket-paper-scheduler.timer
```

## Rollback

Stop scheduler first, then backend if needed:

```bash
sudo systemctl disable --now polymarket-paper-scheduler.timer
sudo systemctl disable --now polymarket-backup.timer
sudo systemctl stop polymarket-paper-scheduler.service
sudo systemctl stop polymarket-backup.service
sudo systemctl stop polymarket-backend.service
```

Do not delete `/var/lib/polymarket/polymarket.duckdb` during rollback unless you
have a verified backup and explicitly intend to discard local paper evidence.

## Evidence Gates

Before any real-money discussion:

```bash
PYTHONPATH=. /opt/polymarket/.venv/bin/python backend/scripts/evaluate_gonogo.py \
  --use-backend-backup \
  --backend-base-url http://127.0.0.1:8000
PYTHONPATH=. /opt/polymarket/.venv/bin/python backend/tests/backtest/backtest_count_signals.py
PYTHONPATH=. /opt/polymarket/.venv/bin/python backend/scripts/alpha_test.py
PYTHONPATH=. /opt/polymarket/.venv/bin/python backend/scripts/policy_grid_search.py
```

Use the direct `evaluate_gonogo.py` DB read only when the backend is stopped or
the target database is an existing backup passed with `--snapshot-db`.

Stop and request a decision if these diagnostics still show `NO-ALPHA`,
`NO_VALIDATED_POLICY`, insufficient resolved BUYs, or non-positive net PnL after
fees, spread, slippage, and realistic execution delay.
