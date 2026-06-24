"""Deployment preflight checks for 24/7 paper/data mode."""

from __future__ import annotations

from pathlib import Path


def _valid_env(data_dir: Path, backup_dir: Path) -> dict[str, str]:
    return {
        "ENVIRONMENT": "production",
        "API_KEY": "0123456789abcdef0123456789abcdef",
        "CORS_ALLOW_ORIGINS": "https://polymarket.maksym.net",
        "DUCKDB_PATH": str(data_dir / "polymarket.duckdb"),
        "DUCKDB_BACKUP_DIR": str(backup_dir),
        "PAPER_SCHEDULER_BACKEND_URL": "http://127.0.0.1:8000/api",
        "EXECUTION_MODE": "MANUAL",
    }


def _codes(results) -> set[str]:
    return {result.code for result in results if not result.ok}


def _all_codes(results) -> set[str]:
    return {result.code for result in results}


def test_preflight_accepts_hardened_paper_only_production_env(tmp_path: Path) -> None:
    from backend.scripts import deployment_preflight

    data_dir = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    data_dir.mkdir()
    backup_dir.mkdir()

    results = deployment_preflight.run_checks(_valid_env(data_dir, backup_dir))

    assert all(result.ok for result in results)
    assert {"python_runtime", "duckdb_version"}.issubset(_all_codes(results))


def test_preflight_rejects_placeholders_and_auto_execution(tmp_path: Path) -> None:
    from backend.scripts import deployment_preflight

    results = deployment_preflight.run_checks(
        {
            "ENVIRONMENT": "production",
            "API_KEY": "replace-with-long-random-token",
            "CORS_ALLOW_ORIGINS": "https://replace-with-your-domain.example",
            "DUCKDB_PATH": str(tmp_path / "missing" / "polymarket.duckdb"),
            "DUCKDB_BACKUP_DIR": str(tmp_path / "missing-backups"),
            "PAPER_SCHEDULER_BACKEND_URL": "https://example.com/api",
            "EXECUTION_MODE": "AUTO",
        }
    )

    assert {
        "api_key",
        "cors_allow_origins",
        "duckdb_path_parent",
        "duckdb_backup_dir",
        "paper_scheduler_backend_url",
        "execution_mode",
    }.issubset(_codes(results))


def test_preflight_rejects_live_trading_env_in_paper_mode(tmp_path: Path) -> None:
    from backend.scripts import deployment_preflight

    data_dir = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    data_dir.mkdir()
    backup_dir.mkdir()

    env = _valid_env(data_dir, backup_dir)
    env["LIVE_TRADING_APPROVED"] = "true"
    env["LIVE_MAX_POSITION_USD"] = "25"

    results = deployment_preflight.run_checks(env)

    assert "live_trading_env_absent" in _codes(results)


def test_preflight_accepts_private_nginx_api_auth_include(tmp_path: Path) -> None:
    from backend.scripts import deployment_preflight

    data_dir = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    data_dir.mkdir()
    backup_dir.mkdir()
    auth_file = tmp_path / "polymarket_api_auth.conf"
    auth_file.write_text('proxy_set_header Authorization "Bearer 0123456789abcdef0123456789abcdef";\n')
    auth_file.chmod(0o640)

    results = deployment_preflight.run_checks(
        _valid_env(data_dir, backup_dir),
        nginx_api_auth_file=auth_file,
    )

    assert all(result.ok for result in results)
    assert "nginx_api_auth_file" in _all_codes(results)


def test_preflight_rejects_placeholder_or_world_readable_nginx_api_auth_include(
    tmp_path: Path,
) -> None:
    from backend.scripts import deployment_preflight

    data_dir = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    data_dir.mkdir()
    backup_dir.mkdir()
    auth_file = tmp_path / "polymarket_api_auth.conf"
    auth_file.write_text('proxy_set_header Authorization "Bearer replace-with-api-key";\n')
    auth_file.chmod(0o644)

    results = deployment_preflight.run_checks(
        _valid_env(data_dir, backup_dir),
        nginx_api_auth_file=auth_file,
    )

    assert "nginx_api_auth_file" in _codes(results)


def test_preflight_reports_unreadable_nginx_api_auth_include(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from backend.scripts import deployment_preflight

    data_dir = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    data_dir.mkdir()
    backup_dir.mkdir()
    auth_file = tmp_path / "polymarket_api_auth.conf"
    auth_file.write_text('proxy_set_header Authorization "Bearer 0123456789abcdef0123456789abcdef";\n')
    auth_file.chmod(0o640)
    original_read_text = Path.read_text

    def fake_read_text(path: Path, *args, **kwargs) -> str:
        if path == auth_file:
            raise PermissionError("permission denied")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fake_read_text)

    results = deployment_preflight.run_checks(
        _valid_env(data_dir, backup_dir),
        nginx_api_auth_file=auth_file,
    )

    failures = [result for result in results if result.code == "nginx_api_auth_file"]
    assert len(failures) == 1
    assert failures[0].ok is False
    assert "permission denied" in failures[0].message


def test_preflight_cli_exits_nonzero_on_failed_checks(tmp_path: Path, capsys) -> None:
    from backend.scripts import deployment_preflight

    exit_code = deployment_preflight.main(
        [
            "--env-file",
            str(tmp_path / "does-not-exist.env"),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "FAIL env_file" in captured.out
