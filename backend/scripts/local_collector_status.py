"""Local collector supervision status check.

This helper is intentionally read-only. It verifies local runtime evidence
without treating stale PID files as proof that collection is running.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin
from urllib.request import Request, urlopen


DEFAULT_SCHEDULER_HEALTH_PATH = (
    "/api/scheduler-health?"
    "max_signal_age_minutes=30&max_scheduler_age_minutes=30&max_backup_age_minutes=1440"
)
EXPECTED_SCHEDULER_SCREEN_NAME = "polymarket-paper-scheduler"


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class CollectorStatusConfig:
    base_url: str = "http://127.0.0.1:8000"
    host: str = "127.0.0.1"
    port: int = 8000
    backend_pid_file: Path = Path(".scratch/collection-backend.pid")
    scheduler_pid_file: Path = Path(".scratch/paper-scheduler-loop.pid")
    command_timeout: float = 2.0
    http_timeout: float = 5.0
    health_path: str = "/health"
    scheduler_health_path: str = DEFAULT_SCHEDULER_HEALTH_PATH


@dataclass(frozen=True)
class ListenerStatus:
    endpoint: str
    state: str
    pids: tuple[str, ...]
    detail: str


@dataclass(frozen=True)
class PidFileStatus:
    label: str
    path: Path
    state: str
    pid: int | None
    detail: str


@dataclass(frozen=True)
class ScreenSessionStatus:
    state: str
    sessions: tuple[str, ...]
    detail: str


@dataclass(frozen=True)
class HealthStatus:
    path: str
    ok: bool
    status: str
    detail: str


@dataclass(frozen=True)
class SchedulerHealthStatus:
    path: str
    ok: bool
    status: str
    scheduler_fresh: bool | None
    latest_run_at: str | None
    signal_fresh: bool | None
    latest_signal_at: str | None
    backup_fresh: bool | None
    latest_backup_at: str | None
    paper_accounting_reconciled: bool | None
    bankroll_delta: float | None
    detail: str


@dataclass(frozen=True)
class CollectorStatusReport:
    listener: ListenerStatus
    backend_pid_file: PidFileStatus
    scheduler_pid_file: PidFileStatus
    screen_sessions: ScreenSessionStatus
    health: HealthStatus
    scheduler_health: SchedulerHealthStatus

    @property
    def scheduler_supervised(self) -> bool:
        if self.scheduler_pid_file.state == "live":
            return True
        return any(
            EXPECTED_SCHEDULER_SCREEN_NAME in session
            for session in self.screen_sessions.sessions
        )

    @property
    def exit_code(self) -> int:
        if (
            self.listener.state == "live"
            and self.health.ok
            and self.scheduler_health.scheduler_fresh is True
            and self.scheduler_supervised
        ):
            return 0
        return 1


CommandRunner = Callable[[list[str], float], CommandResult]
FetchJson = Callable[[str, float], dict]
PidExists = Callable[[int], bool]


def _run_command(command: list[str], timeout: float) -> CommandResult:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CommandResult(returncode=1, stdout="", stderr=str(exc))
    return CommandResult(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _fetch_json(base_url: str, path: str, timeout: float) -> dict:
    url = urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))
    request = Request(url)
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _parse_listener_pids(output: str) -> tuple[str, ...]:
    pids: list[str] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("COMMAND "):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit() and parts[1] not in pids:
            pids.append(parts[1])
    return tuple(pids)


def _check_listener(config: CollectorStatusConfig, command_runner: CommandRunner) -> ListenerStatus:
    result = command_runner(
        ["lsof", "-nP", f"-iTCP:{config.port}", "-sTCP:LISTEN"],
        config.command_timeout,
    )
    pids = _parse_listener_pids(result.stdout)
    endpoint = f"{config.host}:{config.port}"
    if pids:
        return ListenerStatus(
            endpoint=endpoint,
            state="live",
            pids=pids,
            detail=f"pid={','.join(pids)}",
        )
    detail = (result.stderr or result.stdout or "no listener found").strip()
    return ListenerStatus(endpoint=endpoint, state="missing", pids=(), detail=detail)


def _read_command_for_pid(pid: int, command_runner: CommandRunner, timeout: float) -> str:
    result = command_runner(["ps", "-p", str(pid), "-o", "command="], timeout)
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _check_pid_file(
    label: str,
    path: Path,
    expected_markers: tuple[str, ...],
    *,
    command_runner: CommandRunner,
    pid_exists: PidExists,
    timeout: float,
) -> PidFileStatus:
    if not path.exists():
        return PidFileStatus(label=label, path=path, state="missing", pid=None, detail="missing")
    try:
        raw_pid = path.read_text().strip()
    except OSError as exc:
        return PidFileStatus(
            label=label,
            path=path,
            state="error",
            pid=None,
            detail=f"could not read pid file: {exc}",
        )
    try:
        pid = int(raw_pid)
    except ValueError:
        return PidFileStatus(
            label=label,
            path=path,
            state="invalid",
            pid=None,
            detail=f"invalid pid value {raw_pid!r}",
        )
    if not pid_exists(pid):
        return PidFileStatus(
            label=label,
            path=path,
            state="stale",
            pid=pid,
            detail=f"pid={pid} is not running",
        )

    command = _read_command_for_pid(pid, command_runner, timeout)
    missing = [marker for marker in expected_markers if marker not in command]
    if missing:
        return PidFileStatus(
            label=label,
            path=path,
            state="unexpected",
            pid=pid,
            detail=(
                f"pid={pid} command={command!r} does not contain expected marker "
                f"{missing[0]!r}"
            ),
        )
    return PidFileStatus(
        label=label,
        path=path,
        state="live",
        pid=pid,
        detail=f"pid={pid} command={command}",
    )


def _check_screen_sessions(
    command_runner: CommandRunner,
    timeout: float,
) -> ScreenSessionStatus:
    result = command_runner(["screen", "-ls"], timeout)
    sessions: list[str] = []
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if EXPECTED_SCHEDULER_SCREEN_NAME in line:
            sessions.append(line)
    if sessions:
        return ScreenSessionStatus(state="live", sessions=tuple(sessions), detail="; ".join(sessions))
    if "No Sockets found" in result.stdout or result.returncode != 0:
        return ScreenSessionStatus(state="none", sessions=(), detail="none")
    return ScreenSessionStatus(state="unknown", sessions=(), detail=(result.stdout or result.stderr).strip())


def _fetch_health(path: str, fetch_json: FetchJson, timeout: float) -> HealthStatus:
    try:
        payload = fetch_json(path, timeout)
    except Exception as exc:
        return HealthStatus(path=path, ok=False, status="error", detail=str(exc))
    status = str(payload.get("status") or "")
    return HealthStatus(path=path, ok=status == "ok", status=status, detail=f"status={status!r}")


def _fetch_scheduler_health(path: str, fetch_json: FetchJson, timeout: float) -> SchedulerHealthStatus:
    try:
        payload = fetch_json(path, timeout)
    except Exception as exc:
        return SchedulerHealthStatus(
            path=path,
            ok=False,
            status="error",
            scheduler_fresh=None,
            latest_run_at=None,
            signal_fresh=None,
            latest_signal_at=None,
            backup_fresh=None,
            latest_backup_at=None,
            paper_accounting_reconciled=None,
            bankroll_delta=None,
            detail=str(exc),
        )

    scheduler = dict(payload.get("scheduler") or {})
    signal_history = dict(payload.get("signal_history") or {})
    backup = dict(payload.get("backup") or {})
    paper_accounting = dict(payload.get("paper_accounting") or {})
    bankroll_delta = paper_accounting.get("bankroll_delta")
    return SchedulerHealthStatus(
        path=path,
        ok=True,
        status=str(payload.get("status") or ""),
        scheduler_fresh=scheduler.get("fresh"),
        latest_run_at=scheduler.get("latest_run_at"),
        signal_fresh=signal_history.get("fresh"),
        latest_signal_at=signal_history.get("latest_recorded_at"),
        backup_fresh=backup.get("fresh"),
        latest_backup_at=backup.get("latest_recorded_at"),
        paper_accounting_reconciled=paper_accounting.get("bankroll_reconciled"),
        bankroll_delta=float(bankroll_delta) if bankroll_delta is not None else None,
        detail=f"status={payload.get('status')!r}",
    )


def collect_status(
    config: CollectorStatusConfig | None = None,
    *,
    command_runner: CommandRunner = _run_command,
    fetch_json: FetchJson | None = None,
    pid_exists: PidExists = _pid_exists,
) -> CollectorStatusReport:
    checked_config = config or CollectorStatusConfig()

    def fetch(path: str, timeout: float) -> dict:
        if fetch_json is not None:
            return fetch_json(path, timeout)
        return _fetch_json(checked_config.base_url, path, timeout)

    return CollectorStatusReport(
        listener=_check_listener(checked_config, command_runner),
        backend_pid_file=_check_pid_file(
            "backend",
            checked_config.backend_pid_file,
            ("uvicorn", "backend.main:app"),
            command_runner=command_runner,
            pid_exists=pid_exists,
            timeout=checked_config.command_timeout,
        ),
        scheduler_pid_file=_check_pid_file(
            "scheduler",
            checked_config.scheduler_pid_file,
            ("backend.scripts.paper_scheduler",),
            command_runner=command_runner,
            pid_exists=pid_exists,
            timeout=checked_config.command_timeout,
        ),
        screen_sessions=_check_screen_sessions(command_runner, checked_config.command_timeout),
        health=_fetch_health(checked_config.health_path, fetch, checked_config.http_timeout),
        scheduler_health=_fetch_scheduler_health(
            checked_config.scheduler_health_path,
            fetch,
            checked_config.http_timeout,
        ),
    )


def _display_scheduler_path(path: str) -> str:
    return path.split("?", 1)[0]


def _format_pid_file(status: PidFileStatus) -> str:
    label = status.state.upper()
    return f"{label} {status.label} pid-file {status.path}: {status.detail}"


def _format_health(status: HealthStatus) -> str:
    if status.ok:
        return f"HEALTH {status.path}: {status.status}"
    return f"HEALTH {status.path}: {status.status} {status.detail}".rstrip()


def _format_scheduler_health(status: SchedulerHealthStatus) -> str:
    if not status.ok:
        return (
            f"SCHEDULER {_display_scheduler_path(status.path)}: "
            f"{status.status} {status.detail}"
        ).rstrip()
    return (
        f"SCHEDULER {_display_scheduler_path(status.path)}: "
        f"{status.status} "
        f"scheduler.fresh={status.scheduler_fresh} "
        f"latest_run_at={status.latest_run_at}"
    )


def format_status(report: CollectorStatusReport) -> str:
    listener_detail = f"pid={','.join(report.listener.pids)}" if report.listener.pids else report.listener.detail
    lines = [
        f"LISTENER {report.listener.endpoint}: {report.listener.state} {listener_detail}",
        _format_pid_file(report.backend_pid_file),
        _format_pid_file(report.scheduler_pid_file),
        f"SCREEN sessions: {report.screen_sessions.detail}",
        _format_health(report.health),
        _format_scheduler_health(report.scheduler_health),
        (
            f"  signal.fresh={report.scheduler_health.signal_fresh} "
            f"latest_signal_at={report.scheduler_health.latest_signal_at}"
        ),
        (
            f"  backup.fresh={report.scheduler_health.backup_fresh} "
            f"latest_backup_at={report.scheduler_health.latest_backup_at}"
        ),
        (
            f"  paper_accounting.reconciled="
            f"{report.scheduler_health.paper_accounting_reconciled} "
            f"bankroll_delta={report.scheduler_health.bankroll_delta}"
        ),
        f"EXIT: {report.exit_code}",
    ]
    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--backend-pid-file", type=Path, default=Path(".scratch/collection-backend.pid"))
    parser.add_argument("--scheduler-pid-file", type=Path, default=Path(".scratch/paper-scheduler-loop.pid"))
    parser.add_argument("--command-timeout", type=float, default=2.0)
    parser.add_argument("--http-timeout", type=float, default=5.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    report = collect_status(
        CollectorStatusConfig(
            base_url=args.base_url,
            host=args.host,
            port=args.port,
            backend_pid_file=args.backend_pid_file,
            scheduler_pid_file=args.scheduler_pid_file,
            command_timeout=args.command_timeout,
            http_timeout=args.http_timeout,
        )
    )
    print(format_status(report))
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
