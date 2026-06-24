"""Deployment smoke checks for 24/7 paper/data mode."""

from __future__ import annotations

import pytest


def test_deployment_smoke_accepts_healthy_paper_mode() -> None:
    from backend.scripts.deployment_smoke import run_smoke_checks

    responses = {
        "/health": {"status": "ok"},
        "/api/scheduler-health?max_signal_age_minutes=30&max_scheduler_age_minutes=30&max_backup_age_minutes=1440": {
            "status": "healthy",
            "paper_accounting": {"bankroll_reconciled": True},
        },
        "/api/admin/trading-readiness": {
            "live_trading_allowed": False,
            "blocking_reasons": [
                "paper_evidence_not_go",
                "explicit_live_trading_approval_missing",
                "risk_limits_not_configured",
            ],
        },
    }

    def fetch(path: str, _headers: dict[str, str]) -> dict:
        return responses[path]

    results = run_smoke_checks("http://127.0.0.1:8000", "secret-key", fetch=fetch)

    assert all(result.ok for result in results)
    assert [result.code for result in results] == [
        "backend_health",
        "scheduler_health",
        "paper_accounting",
        "trading_readiness_blocked",
    ]


def test_deployment_smoke_fails_if_live_trading_is_allowed() -> None:
    from backend.scripts.deployment_smoke import run_smoke_checks

    responses = {
        "/health": {"status": "ok"},
        "/api/scheduler-health?max_signal_age_minutes=30&max_scheduler_age_minutes=30&max_backup_age_minutes=1440": {
            "status": "healthy",
            "paper_accounting": {"bankroll_reconciled": True},
        },
        "/api/admin/trading-readiness": {
            "live_trading_allowed": True,
            "blocking_reasons": [],
        },
    }

    def fetch(path: str, _headers: dict[str, str]) -> dict:
        return responses[path]

    results = run_smoke_checks("http://127.0.0.1:8000", "secret-key", fetch=fetch)

    failed_codes = {result.code for result in results if not result.ok}
    assert failed_codes == {"trading_readiness_blocked"}


def test_deployment_smoke_reports_endpoint_errors_without_raising() -> None:
    from backend.scripts.deployment_smoke import run_smoke_checks

    def fetch(_path: str, _headers: dict[str, str]) -> dict:
        raise RuntimeError("connection refused")

    results = run_smoke_checks("http://127.0.0.1:8000", "secret-key", fetch=fetch)

    assert [result.code for result in results] == [
        "backend_health",
        "scheduler_health",
        "paper_accounting",
        "trading_readiness_blocked",
    ]
    assert all(not result.ok for result in results)
    assert all("connection refused" in result.message for result in results)


def test_deployment_smoke_cli_reads_api_key_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.scripts import deployment_smoke

    seen_headers: list[dict[str, str]] = []

    def fake_run_smoke_checks(
        _base_url: str,
        api_key: str,
        *,
        timeout: float,
    ) -> list[deployment_smoke.SmokeResult]:
        seen_headers.append({"Authorization": f"Bearer {api_key}", "timeout": str(timeout)})
        return [deployment_smoke.SmokeResult("backend_health", True, "ok")]

    monkeypatch.setenv("API_KEY", "env-secret")
    monkeypatch.setattr(deployment_smoke, "run_smoke_checks", fake_run_smoke_checks)

    exit_code = deployment_smoke.main(["--base-url", "http://127.0.0.1:8000"])

    assert exit_code == 0
    assert seen_headers == [{"Authorization": "Bearer env-secret", "timeout": "10.0"}]


def test_deployment_smoke_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.scripts.deployment_smoke import main

    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--base-url", "http://127.0.0.1:8000"])

    assert exc.value.code == 2
