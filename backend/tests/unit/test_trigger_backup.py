"""CLI helper tests for triggering protected backend DuckDB backups."""

from __future__ import annotations

import pytest


def test_trigger_backup_posts_to_backend_with_environment_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.scripts import trigger_backup

    calls: list[tuple[str, dict[str, str]]] = []

    def fetch(url: str, headers: dict[str, str], *, timeout: float) -> dict:
        calls.append((url, {**headers, "timeout": str(timeout)}))
        return {"backup_path": "/var/lib/polymarket/backups/polymarket.duckdb"}

    monkeypatch.setenv("API_KEY", "env-secret")

    result = trigger_backup.trigger_backup(
        "http://127.0.0.1:8000",
        api_key=None,
        fetch=fetch,
        timeout=7.5,
    )

    assert result == {"backup_path": "/var/lib/polymarket/backups/polymarket.duckdb"}
    assert calls == [
        (
            "http://127.0.0.1:8000/api/admin/duckdb-backup",
            {"Authorization": "Bearer env-secret", "timeout": "7.5"},
        )
    ]


def test_trigger_backup_cli_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.scripts.trigger_backup import main

    monkeypatch.delenv("API_KEY", raising=False)

    with pytest.raises(SystemExit) as exc:
        main(["--base-url", "http://127.0.0.1:8000"])

    assert exc.value.code == 2


def test_trigger_backup_cli_reads_api_key_from_environment(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from backend.scripts import trigger_backup

    seen: list[tuple[str, str | None, float]] = []

    def fake_trigger_backup(base_url: str, api_key: str | None, *, timeout: float) -> dict:
        seen.append((base_url, api_key, timeout))
        return {"ok": True}

    monkeypatch.setenv("API_KEY", "env-secret")
    monkeypatch.setattr(trigger_backup, "trigger_backup", fake_trigger_backup)

    exit_code = trigger_backup.main(["--base-url", "http://127.0.0.1:8000"])

    assert exit_code == 0
    assert seen == [("http://127.0.0.1:8000", "env-secret", 10.0)]
    assert '"ok": true' in capsys.readouterr().out
