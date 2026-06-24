"""Static checks for paper-only deployment templates and runbook."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def _read(path: str) -> str:
    return (ROOT / path).read_text()


def test_backend_systemd_service_runs_production_uvicorn_without_reload() -> None:
    service = _read("deploy/systemd/polymarket-backend.service")

    assert "EnvironmentFile=/etc/polymarket/polymarket.env" in service
    assert "ExecStart=/opt/polymarket/.venv/bin/python -m uvicorn backend.main:app" in service
    assert "--host 127.0.0.1 --port 8000" in service
    assert "--reload" not in service
    assert "ReadWritePaths=/var/lib/polymarket /var/log/polymarket" in service
    assert "ProtectSystem=strict" in service


def test_scheduler_systemd_service_is_paper_only_backend_api_client() -> None:
    service = _read("deploy/systemd/polymarket-paper-scheduler.service")
    exec_start = next(line for line in service.splitlines() if line.startswith("ExecStart="))

    assert "Requires=polymarket-backend.service" in service
    assert "ExecStart=/opt/polymarket/.venv/bin/python -m backend.scripts.paper_scheduler" in exec_start
    assert "--backend-url ${PAPER_SCHEDULER_BACKEND_URL}" in exec_start
    assert "--apply" in exec_start
    assert "DUCKDB_PATH" not in exec_start
    assert "order" not in exec_start.lower()
    assert "wallet" not in exec_start.lower()
    assert "private_key" not in exec_start.lower()


def test_scheduler_timer_runs_one_shot_service_every_five_minutes() -> None:
    timer = _read("deploy/systemd/polymarket-paper-scheduler.timer")

    assert "OnBootSec=2min" in timer
    assert "OnUnitActiveSec=5min" in timer
    assert "Persistent=true" in timer
    assert "Unit=polymarket-paper-scheduler.service" in timer


def test_backup_systemd_service_calls_backend_backup_endpoint_only() -> None:
    service = _read("deploy/systemd/polymarket-backup.service")
    script = _read("backend/scripts/trigger_backup.py")
    exec_start = next(line for line in service.splitlines() if line.startswith("ExecStart="))

    assert "Requires=polymarket-backend.service" in service
    assert "WorkingDirectory=/opt/polymarket" in service
    assert "ExecStart=/opt/polymarket/.venv/bin/python -m backend.scripts.trigger_backup" in exec_start
    assert "api/admin/duckdb-backup" in script
    assert "Authorization" not in exec_start
    assert "API_KEY" not in exec_start
    assert "--api-key" not in exec_start
    assert "DUCKDB_PATH" not in exec_start


def test_backup_timer_runs_daily_backend_backup_service() -> None:
    timer = _read("deploy/systemd/polymarket-backup.timer")

    assert "OnCalendar=*-*-* 03:15:00" in timer
    assert "Persistent=true" in timer
    assert "Unit=polymarket-backup.service" in timer


def test_nginx_template_serves_private_frontend_and_proxies_api() -> None:
    nginx = _read("deploy/nginx/polymarket.conf.example")
    auth_include = _read("deploy/nginx/polymarket_api_auth.conf.example")

    assert "server_name replace-with-your-domain.example" in nginx
    assert "root /opt/polymarket/frontend/dist;" in nginx
    assert "try_files $uri $uri/ /index.html;" in nginx
    assert "auth_basic \"Polymarket Prediction System\";" in nginx
    assert "auth_basic_user_file /etc/nginx/.polymarket_htpasswd;" in nginx
    assert "location /api/" in nginx
    assert "proxy_pass http://127.0.0.1:8000/api/" in nginx
    assert "include /etc/nginx/polymarket_api_auth.conf;" in nginx
    assert "Bearer replace-with-api-key" not in nginx
    assert "proxy_set_header Authorization \"Bearer replace-with-api-key\";" in auth_include


def test_24_7_paper_scheduler_runbook_preserves_real_money_gates() -> None:
    runbook = _read("docs/runbooks/24-7-paper-scheduler.md")

    assert "No wallet, signing, CLOB order placement" in runbook
    assert "Shared VPS 4G" in runbook
    assert "VPS 6G" in runbook
    assert "Ukraine.com.ua fit verified on 2026-06-14" in runbook
    assert "Shared VPS 4G: 1 CPU, 4 GB RAM, 40 GB NVMe, 3 TB traffic, 12.66 EUR/month" in runbook
    assert "Shared VPS 6G: 2 CPU, 6 GB RAM, 50 GB NVMe, 5 TB traffic, 18.69 EUR/month" in runbook
    assert "https://www.ukraine.com.ua/vps/" in runbook
    assert "https://www.ukraine.com.ua/wiki/hosting/python/overview/" in runbook
    assert "https://www.ukraine.com.ua/wiki/hosting/cron/limits/" in runbook
    assert "https://www.ukraine.com.ua/wiki/hosting/supervisor/overview/" in runbook
    assert "Business/shared hosting is a pilot-only fallback" in runbook
    assert "sudo apt-get update" in runbook
    assert "python3.12-venv" in runbook
    assert "nodejs" in runbook
    assert "npm" in runbook
    assert "nginx" in runbook
    assert "apache2-utils" in runbook
    assert "curl" in runbook
    assert "getent group polymarket >/dev/null 2>&1 || sudo groupadd --system polymarket" in runbook
    assert "sudo useradd --system --gid polymarket --home /opt/polymarket --shell /usr/sbin/nologin polymarket" in runbook
    assert runbook.index("sudo groupadd --system polymarket") < runbook.index("sudo useradd --system")
    assert runbook.index("sudo useradd --system") < runbook.index("sudo install -d -o polymarket")
    assert "sudo chown -R polymarket:polymarket /opt/polymarket" in runbook
    assert runbook.index("sudo chown -R polymarket:polymarket /opt/polymarket") < runbook.index(
        "python3.12 -m venv /opt/polymarket/.venv"
    )
    assert "sudo install -m 0640 -o root -g polymarket" in runbook
    assert "CORS_ALLOW_ORIGINS" in runbook
    assert "EXECUTION_MODE=MANUAL" in runbook
    assert "paper scheduler aborts" in runbook
    assert "/api/admin/trading-readiness" in runbook
    assert "LIVE_TRADING_APPROVED=true" in runbook
    assert "LIVE_MAX_POSITION_USD" in runbook
    assert "LIVE_MAX_DAILY_LOSS_USD" in runbook
    assert "LIVE_MAX_OPEN_EXPOSURE_USD" in runbook
    assert "LIVE_MAX_POSITION_BANKROLL_FRACTION" in runbook
    assert "backend.engine.executor" in runbook
    assert "EXECUTION_MODE=AUTO" in runbook
    assert "deploy/nginx/polymarket.conf.example" in runbook
    assert "polymarket_api_auth.conf" in runbook
    assert "sudo install -m 0640 -o root -g polymarket deploy/nginx/polymarket_api_auth.conf.example" in runbook
    assert "VITE_API_URL=/api" in runbook
    assert "npm ci" in runbook
    assert runbook.index("npm ci") < runbook.index("VITE_API_URL=/api npm run build")
    assert "python3.12 -m venv /opt/polymarket/.venv" in runbook
    assert runbook.index("sudo -u polymarket /bin/bash -lc") < runbook.index(
        "python3.12 -m venv /opt/polymarket/.venv"
    )
    assert "  .venv/bin/python -m pytest backend/tests/unit backend/tests/integration -q" in runbook
    assert "  cd /opt/polymarket/frontend\n  npm ci\n  VITE_API_URL=/api npm run build" in runbook
    assert ".venv/bin/python -m pip install -r backend/requirements.txt" in runbook
    assert runbook.index(".venv/bin/python -m pip install -r backend/requirements.txt") < runbook.index(
        ".venv/bin/python -m pytest backend/tests/unit backend/tests/integration -q"
    )
    assert "Do not put `API_KEY` into `VITE_API_KEY`" in runbook
    assert "backend.scripts.deployment_preflight" in runbook
    assert "sudo -u polymarket /bin/bash -lc" in runbook
    assert runbook.count("sudo -u polymarket /bin/bash -lc") >= 5
    assert "--nginx-api-auth-file /etc/nginx/polymarket_api_auth.conf" in runbook
    assert "This preflight must fail" in runbook
    assert "`LIVE_TRADING_APPROVED` or any `LIVE_MAX_*`" in runbook
    assert "backend.scripts.deployment_smoke" in runbook
    assert "blocked live-trading readiness" in runbook
    assert "--api-key \"$API_KEY\"" not in runbook
    assert "polymarket-backup.timer" in runbook
    assert "backend.scripts.trigger_backup" in runbook
    assert "/api/admin/duckdb-backup" in runbook
    assert "curl -fsS http://127.0.0.1:8000/health" in runbook
    assert "/api/scheduler-health" in runbook
    assert "evaluate_gonogo.py" in runbook
    assert "NO-ALPHA" in runbook
    assert "NO_VALIDATED_POLICY" in runbook
    assert "non-positive net PnL" in runbook


def test_runbook_runs_preflight_before_enabling_24_7_services() -> None:
    runbook = _read("docs/runbooks/24-7-paper-scheduler.md")

    preflight_index = runbook.index("## Preflight")
    enable_backend_index = runbook.index("sudo systemctl enable --now polymarket-backend.service")
    dry_run_index = runbook.index("--record-status", preflight_index)
    enable_scheduler_index = runbook.index(
        "sudo systemctl enable --now polymarket-paper-scheduler.timer"
    )
    enable_backup_index = runbook.index("sudo systemctl enable --now polymarket-backup.timer")

    assert preflight_index < enable_backend_index
    assert enable_backend_index < dry_run_index
    assert dry_run_index < enable_scheduler_index
    assert dry_run_index < enable_backup_index
    assert preflight_index < enable_scheduler_index
    assert preflight_index < enable_backup_index


def test_environment_example_declares_production_api_security_settings() -> None:
    env_example = _read("deploy/systemd/polymarket.env.example")

    assert "set mode 0640" in env_example
    assert "ENVIRONMENT=production" in env_example
    assert "API_KEY=replace-with-long-random-token" in env_example
    assert "CORS_ALLOW_ORIGINS=https://replace-with-your-domain.example" in env_example
    assert "DUCKDB_BACKUP_DIR=/var/lib/polymarket/backups" in env_example
    assert "EXECUTION_MODE=MANUAL" in env_example
    assert "LIVE_TRADING_APPROVED is intentionally omitted" in env_example
    assert "LIVE_MAX_POSITION_USD" in env_example
    assert "LIVE_MAX_DAILY_LOSS_USD" in env_example
    assert "LIVE_MAX_OPEN_EXPOSURE_USD" in env_example
    assert "LIVE_MAX_POSITION_BANKROLL_FRACTION" in env_example
