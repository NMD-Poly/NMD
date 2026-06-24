from __future__ import annotations

from pathlib import Path

from backend.scripts.local_collector_status import (
    CollectorStatusConfig,
    CommandResult,
    collect_status,
    format_status,
)


def test_status_reports_dead_pid_files_as_stale_artifacts(tmp_path: Path) -> None:
    backend_pid = tmp_path / "collection-backend.pid"
    scheduler_pid = tmp_path / "paper-scheduler-loop.pid"
    backend_pid.write_text("12264\n")
    scheduler_pid.write_text("12272\n")

    def run_command(command: list[str], timeout: float) -> CommandResult:
        assert timeout == 2.0
        if command[0] == "lsof":
            return CommandResult(
                returncode=0,
                stdout=(
                    "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
                    "Python 39140 max 5u IPv4 0x1 0t0 TCP 127.0.0.1:8000 (LISTEN)\n"
                ),
                stderr="",
            )
        if command[0] == "screen":
            return CommandResult(returncode=1, stdout="No Sockets found.\n", stderr="")
        if command[0] == "ps":
            raise AssertionError("dead pid files must not be treated as live processes")
        raise AssertionError(f"unexpected command: {command}")

    def fetch_json(path: str, timeout: float) -> dict:
        assert timeout == 5.0
        if path == "/health":
            return {"status": "ok"}
        if path.startswith("/api/scheduler-health"):
            return {
                "status": "stale",
                "scheduler": {
                    "fresh": False,
                    "latest_run_at": "2026-06-15T22:09:25.544361+00:00",
                    "age_seconds": 740000,
                    "error_count": 0,
                },
                "signal_history": {
                    "fresh": False,
                    "latest_recorded_at": "2026-06-22T17:33:53.952155+00:00",
                    "age_seconds": 150000,
                },
                "backup": {"fresh": False, "latest_recorded_at": None},
                "paper_accounting": {"bankroll_reconciled": False, "bankroll_delta": -27.7},
            }
        raise AssertionError(f"unexpected path: {path}")

    report = collect_status(
        CollectorStatusConfig(
            backend_pid_file=backend_pid,
            scheduler_pid_file=scheduler_pid,
            command_timeout=2.0,
            http_timeout=5.0,
        ),
        command_runner=run_command,
        fetch_json=fetch_json,
        pid_exists=lambda _pid: False,
    )

    assert report.listener.pids == ("39140",)
    assert report.backend_pid_file.state == "stale"
    assert report.scheduler_pid_file.state == "stale"
    assert report.screen_sessions.state == "none"
    assert report.health.ok is True
    assert report.scheduler_health.status == "stale"

    output = format_status(report)
    assert "LISTENER 127.0.0.1:8000: live pid=39140" in output
    assert f"STALE backend pid-file {backend_pid}: pid=12264 is not running" in output
    assert f"STALE scheduler pid-file {scheduler_pid}: pid=12272 is not running" in output
    assert "SCREEN sessions: none" in output
    assert "HEALTH /health: ok" in output
    assert "SCHEDULER /api/scheduler-health: stale scheduler.fresh=False" in output
    assert "latest_run_at=2026-06-15T22:09:25.544361+00:00" in output
    assert "signal.fresh=False latest_signal_at=2026-06-22T17:33:53.952155+00:00" in output
    assert "backup.fresh=False latest_backup_at=None" in output


def test_pid_file_must_match_expected_process_command(tmp_path: Path) -> None:
    backend_pid = tmp_path / "collection-backend.pid"
    scheduler_pid = tmp_path / "paper-scheduler-loop.pid"
    backend_pid.write_text("39140\n")
    scheduler_pid.write_text("39141\n")

    def run_command(command: list[str], _timeout: float) -> CommandResult:
        if command[0] == "lsof":
            return CommandResult(returncode=1, stdout="", stderr="")
        if command[0] == "screen":
            return CommandResult(returncode=1, stdout="No Sockets found.\n", stderr="")
        if command[:3] == ["ps", "-p", "39140"]:
            return CommandResult(
                returncode=0,
                stdout="COMMAND\npython3 -m uvicorn backend.main:app --port 8000\n",
                stderr="",
            )
        if command[:3] == ["ps", "-p", "39141"]:
            return CommandResult(
                returncode=0,
                stdout="COMMAND\npython3 unrelated_worker.py\n",
                stderr="",
            )
        raise AssertionError(f"unexpected command: {command}")

    def fetch_json(path: str, _timeout: float) -> dict:
        if path == "/health":
            return {"status": "ok"}
        return {
            "status": "healthy",
            "scheduler": {"fresh": True, "latest_run_at": "2026-06-24T12:00:00+00:00"},
            "signal_history": {"fresh": True, "latest_recorded_at": "2026-06-24T12:00:00+00:00"},
            "backup": {"fresh": True, "latest_recorded_at": "2026-06-24T12:00:00+00:00"},
            "paper_accounting": {"bankroll_reconciled": True, "bankroll_delta": 0},
        }

    report = collect_status(
        CollectorStatusConfig(
            backend_pid_file=backend_pid,
            scheduler_pid_file=scheduler_pid,
        ),
        command_runner=run_command,
        fetch_json=fetch_json,
        pid_exists=lambda _pid: True,
    )

    assert report.backend_pid_file.state == "live"
    assert report.scheduler_pid_file.state == "unexpected"
    assert "uvicorn backend.main:app" in report.backend_pid_file.detail
    assert "does not contain expected marker" in report.scheduler_pid_file.detail


def test_status_exit_code_is_nonzero_when_scheduler_is_not_fresh(tmp_path: Path) -> None:
    report = collect_status(
        CollectorStatusConfig(
            host="127.0.0.1",
            port=8100,
            backend_pid_file=tmp_path / "missing-backend.pid",
            scheduler_pid_file=tmp_path / "missing-scheduler.pid",
        ),
        command_runner=lambda _command, _timeout: CommandResult(1, "", ""),
        fetch_json=lambda path, _timeout: (
            {"status": "ok"}
            if path == "/health"
            else {
                "status": "stale",
                "scheduler": {"fresh": False, "latest_run_at": None},
                "signal_history": {"fresh": False, "latest_recorded_at": None},
                "backup": {"fresh": False, "latest_recorded_at": None},
                "paper_accounting": {"bankroll_reconciled": True},
            }
        ),
        pid_exists=lambda _pid: False,
    )

    assert report.exit_code == 1
    assert "LISTENER 127.0.0.1:8100:" in format_status(report)


def test_status_exit_code_requires_supervised_scheduler_process(tmp_path: Path) -> None:
    report = collect_status(
        CollectorStatusConfig(
            backend_pid_file=tmp_path / "missing-backend.pid",
            scheduler_pid_file=tmp_path / "missing-scheduler.pid",
        ),
        command_runner=lambda command, _timeout: (
            CommandResult(
                0,
                "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
                "Python 39140 max 5u IPv4 0x1 0t0 TCP 127.0.0.1:8000 (LISTEN)\n",
                "",
            )
            if command[0] == "lsof"
            else CommandResult(1, "No Sockets found.\n", "")
        ),
        fetch_json=lambda path, _timeout: (
            {"status": "ok"}
            if path == "/health"
            else {
                "status": "degraded",
                "scheduler": {"fresh": True, "latest_run_at": "2026-06-24T12:00:00+00:00"},
                "signal_history": {
                    "fresh": True,
                    "latest_recorded_at": "2026-06-24T12:00:00+00:00",
                },
                "backup": {"fresh": False, "latest_recorded_at": None},
                "paper_accounting": {"bankroll_reconciled": False},
            }
        ),
        pid_exists=lambda _pid: False,
    )

    assert report.scheduler_health.scheduler_fresh is True
    assert report.scheduler_pid_file.state == "missing"
    assert report.screen_sessions.state == "none"
    assert report.exit_code == 1


def test_status_exit_code_rejects_unrelated_scheduler_named_screen(tmp_path: Path) -> None:
    report = collect_status(
        CollectorStatusConfig(
            backend_pid_file=tmp_path / "missing-backend.pid",
            scheduler_pid_file=tmp_path / "missing-scheduler.pid",
        ),
        command_runner=lambda command, _timeout: (
            CommandResult(
                0,
                "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
                "Python 39140 max 5u IPv4 0x1 0t0 TCP 127.0.0.1:8000 (LISTEN)\n",
                "",
            )
            if command[0] == "lsof"
            else CommandResult(0, "12345.other-scheduler\t(Detached)\n", "")
        ),
        fetch_json=lambda path, _timeout: (
            {"status": "ok"}
            if path == "/health"
            else {
                "status": "degraded",
                "scheduler": {"fresh": True, "latest_run_at": "2026-06-24T12:00:00+00:00"},
                "signal_history": {
                    "fresh": True,
                    "latest_recorded_at": "2026-06-24T12:00:00+00:00",
                },
                "backup": {"fresh": False, "latest_recorded_at": None},
                "paper_accounting": {"bankroll_reconciled": False},
            }
        ),
        pid_exists=lambda _pid: False,
    )

    assert report.screen_sessions.sessions == ()
    assert report.exit_code == 1


def test_status_exit_code_accepts_exact_scheduler_screen_name(tmp_path: Path) -> None:
    report = collect_status(
        CollectorStatusConfig(
            backend_pid_file=tmp_path / "missing-backend.pid",
            scheduler_pid_file=tmp_path / "missing-scheduler.pid",
        ),
        command_runner=lambda command, _timeout: (
            CommandResult(
                0,
                "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
                "Python 39140 max 5u IPv4 0x1 0t0 TCP 127.0.0.1:8000 (LISTEN)\n",
                "",
            )
            if command[0] == "lsof"
            else CommandResult(0, "40295.polymarket-paper-scheduler\t(Detached)\n", "")
        ),
        fetch_json=lambda path, _timeout: (
            {"status": "ok"}
            if path == "/health"
            else {
                "status": "degraded",
                "scheduler": {"fresh": True, "latest_run_at": "2026-06-24T12:00:00+00:00"},
                "signal_history": {
                    "fresh": True,
                    "latest_recorded_at": "2026-06-24T12:00:00+00:00",
                },
                "backup": {"fresh": False, "latest_recorded_at": None},
                "paper_accounting": {"bankroll_reconciled": False},
            }
        ),
        pid_exists=lambda _pid: False,
    )

    assert report.screen_sessions.sessions == ("40295.polymarket-paper-scheduler\t(Detached)",)
    assert report.exit_code == 0


def test_status_reports_unreadable_pid_file_without_crashing(tmp_path: Path) -> None:
    backend_pid = tmp_path / "collection-backend.pid"
    scheduler_pid = tmp_path / "paper-scheduler-loop.pid"
    backend_pid.mkdir()

    report = collect_status(
        CollectorStatusConfig(
            backend_pid_file=backend_pid,
            scheduler_pid_file=scheduler_pid,
        ),
        command_runner=lambda _command, _timeout: CommandResult(1, "", ""),
        fetch_json=lambda path, _timeout: (
            {"status": "ok"}
            if path == "/health"
            else {
                "status": "stale",
                "scheduler": {"fresh": False, "latest_run_at": None},
                "signal_history": {"fresh": False, "latest_recorded_at": None},
                "backup": {"fresh": False, "latest_recorded_at": None},
                "paper_accounting": {"bankroll_reconciled": True},
            }
        ),
        pid_exists=lambda _pid: False,
    )

    assert report.backend_pid_file.state == "error"
    assert "could not read pid file" in report.backend_pid_file.detail
    assert "ERROR backend pid-file" in format_status(report)


def test_status_output_includes_endpoint_error_details(tmp_path: Path) -> None:
    report = collect_status(
        CollectorStatusConfig(
            backend_pid_file=tmp_path / "missing-backend.pid",
            scheduler_pid_file=tmp_path / "missing-scheduler.pid",
        ),
        command_runner=lambda _command, _timeout: CommandResult(1, "", ""),
        fetch_json=lambda _path, _timeout: (_ for _ in ()).throw(RuntimeError("connection refused")),
        pid_exists=lambda _pid: False,
    )

    output = format_status(report)

    assert "HEALTH /health: error connection refused" in output
    assert "SCHEDULER /api/scheduler-health: error connection refused" in output
