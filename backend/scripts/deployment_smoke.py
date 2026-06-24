"""Read-only post-deployment smoke checks for 24/7 paper/data mode."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urljoin
from urllib.request import Request, urlopen


SCHEDULER_HEALTH_PATH = (
    "/api/scheduler-health?"
    "max_signal_age_minutes=30&max_scheduler_age_minutes=30&max_backup_age_minutes=1440"
)


@dataclass(frozen=True)
class SmokeResult:
    code: str
    ok: bool
    message: str


FetchJson = Callable[[str, dict[str, str]], dict]


def _fetch_json(base_url: str, path: str, headers: dict[str, str], *, timeout: float) -> dict:
    url = urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))
    request = Request(url, headers=headers)
    with urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    return json.loads(body)


def run_smoke_checks(
    base_url: str,
    api_key: str,
    *,
    fetch: FetchJson | None = None,
    timeout: float = 10.0,
) -> list[SmokeResult]:
    headers = {"Authorization": f"Bearer {api_key}"}

    def fetch_json(path: str, request_headers: dict[str, str]) -> dict:
        if fetch is not None:
            return fetch(path, request_headers)
        return _fetch_json(base_url, path, request_headers, timeout=timeout)

    def safe_fetch(path: str, request_headers: dict[str, str]) -> tuple[dict, str | None]:
        try:
            return fetch_json(path, request_headers), None
        except Exception as exc:
            return {}, str(exc)

    results: list[SmokeResult] = []

    health, health_error = safe_fetch("/health", {})
    results.append(
        SmokeResult(
            "backend_health",
            health_error is None and health.get("status") == "ok",
            health_error or f"/health status={health.get('status')!r}",
        )
    )

    scheduler, scheduler_error = safe_fetch(SCHEDULER_HEALTH_PATH, headers)
    scheduler_status = str(scheduler.get("status") or "")
    results.append(
        SmokeResult(
            "scheduler_health",
            scheduler_error is None and scheduler_status == "healthy",
            scheduler_error or f"scheduler status={scheduler_status!r}",
        )
    )
    paper_accounting = dict(scheduler.get("paper_accounting") or {})
    results.append(
        SmokeResult(
            "paper_accounting",
            scheduler_error is None and paper_accounting.get("bankroll_reconciled") is True,
            scheduler_error
            or f"bankroll_reconciled={paper_accounting.get('bankroll_reconciled')!r}",
        )
    )

    readiness, readiness_error = safe_fetch("/api/admin/trading-readiness", headers)
    live_allowed = readiness.get("live_trading_allowed") is True
    results.append(
        SmokeResult(
            "trading_readiness_blocked",
            readiness_error is None and not live_allowed,
            readiness_error or f"live_trading_allowed={readiness.get('live_trading_allowed')!r}",
        )
    )

    return results


def _format_result(result: SmokeResult) -> str:
    status = "PASS" if result.ok else "FAIL"
    return f"{status} {result.code}: {result.message}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--api-key",
        default=os.getenv("API_KEY"),
        help="Backend API key. Defaults to API_KEY from the environment.",
    )
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args(argv)
    if not args.api_key:
        parser.error("--api-key is required when API_KEY is not set")

    results = run_smoke_checks(args.base_url, args.api_key, timeout=args.timeout)
    for result in results:
        print(_format_result(result))
    return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
