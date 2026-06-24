"""Production deployment preflight for 24/7 paper/data mode.

This is a local configuration check. It does not open DuckDB, call network
services, place orders, or mutate repository/runtime state.
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


PLACEHOLDER_MARKERS = ("replace-with", "example")
REQUIRED_PYTHON = (3, 12)
REQUIRED_DUCKDB_VERSION = "1.2.2"
LIVE_TRADING_ENV_VARS = (
    "LIVE_TRADING_APPROVED",
    "LIVE_MAX_POSITION_USD",
    "LIVE_MAX_DAILY_LOSS_USD",
    "LIVE_MAX_OPEN_EXPOSURE_USD",
    "LIVE_MAX_POSITION_BANKROLL_FRACTION",
)
DEFAULT_NGINX_API_AUTH_FILE = Path("/etc/nginx/polymarket_api_auth.conf")


@dataclass(frozen=True)
class CheckResult:
    code: str
    ok: bool
    message: str


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    return not lowered or any(marker in lowered for marker in PLACEHOLDER_MARKERS)


def _check_env_equals(env: dict[str, str], key: str, expected: str) -> CheckResult:
    actual = env.get(key, "").strip().lower()
    return CheckResult(
        key.lower(),
        actual == expected,
        f"{key} must be {expected!r}; got {actual!r}",
    )


def _check_api_key(env: dict[str, str]) -> CheckResult:
    value = env.get("API_KEY", "").strip()
    ok = bool(value) and not _is_placeholder(value) and len(value) >= 24
    return CheckResult(
        "api_key",
        ok,
        "API_KEY must be a non-placeholder secret with at least 24 characters",
    )


def _check_cors(env: dict[str, str]) -> CheckResult:
    origins = [item.strip() for item in env.get("CORS_ALLOW_ORIGINS", "").split(",") if item.strip()]
    ok = bool(origins)
    for origin in origins:
        parsed = urlparse(origin)
        ok = ok and parsed.scheme == "https" and bool(parsed.netloc) and not _is_placeholder(origin)
    return CheckResult(
        "cors_allow_origins",
        ok,
        "CORS_ALLOW_ORIGINS must contain explicit https origin(s), not placeholders",
    )


def _check_duckdb_path(env: dict[str, str]) -> CheckResult:
    value = env.get("DUCKDB_PATH", "").strip()
    path = Path(value) if value else Path()
    ok = bool(value) and path.is_absolute() and path.parent.is_dir() and os.access(path.parent, os.W_OK)
    return CheckResult(
        "duckdb_path_parent",
        ok,
        "DUCKDB_PATH must be absolute and its parent directory must exist and be writable",
    )


def _check_backup_dir(env: dict[str, str]) -> CheckResult:
    value = env.get("DUCKDB_BACKUP_DIR", "").strip()
    path = Path(value) if value else Path()
    ok = bool(value) and path.is_absolute() and path.is_dir() and os.access(path, os.W_OK)
    return CheckResult(
        "duckdb_backup_dir",
        ok,
        "DUCKDB_BACKUP_DIR must be absolute, existing, and writable",
    )


def _check_scheduler_backend_url(env: dict[str, str]) -> CheckResult:
    value = env.get("PAPER_SCHEDULER_BACKEND_URL", "").strip()
    ok = value == "http://127.0.0.1:8000/api"
    return CheckResult(
        "paper_scheduler_backend_url",
        ok,
        "PAPER_SCHEDULER_BACKEND_URL must point to local backend http://127.0.0.1:8000/api",
    )


def _check_execution_mode(env: dict[str, str]) -> CheckResult:
    value = env.get("EXECUTION_MODE", "MANUAL").strip().upper()
    ok = value in {"", "MANUAL"} and value != "AUTO"
    return CheckResult(
        "execution_mode",
        ok,
        "EXECUTION_MODE must be unset or MANUAL for 24/7 paper/data mode",
    )


def _check_live_trading_env_absent(env: dict[str, str]) -> CheckResult:
    present = sorted(key for key in LIVE_TRADING_ENV_VARS if env.get(key, "").strip())
    return CheckResult(
        "live_trading_env_absent",
        not present,
        "Live-trading approval/risk env vars must be absent for 24/7 paper/data mode"
        + (f"; found {', '.join(present)}" if present else ""),
    )


def _check_nginx_api_auth_file(path: Path, api_key: str) -> CheckResult:
    if not path.exists():
        return CheckResult(
            "nginx_api_auth_file",
            False,
            f"nginx API auth include does not exist: {path}",
        )

    expected = f'proxy_set_header Authorization "Bearer {api_key}";'
    try:
        content = path.read_text().strip()
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        return CheckResult(
            "nginx_api_auth_file",
            False,
            f"nginx API auth include is not readable: {path}; {exc}",
        )
    private_mode = not (mode & stat.S_IROTH) and not (mode & stat.S_IWOTH)
    ok = (
        expected in content
        and not _is_placeholder(content)
        and private_mode
    )
    return CheckResult(
        "nginx_api_auth_file",
        ok,
        "nginx API auth include must contain the configured API_KEY bearer header "
        "and must not be world-readable or world-writable",
    )


def _check_python_runtime() -> CheckResult:
    current = sys.version_info
    ok = (current.major, current.minor) == REQUIRED_PYTHON
    return CheckResult(
        "python_runtime",
        ok,
        f"Python runtime must be {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]}; "
        f"got {current.major}.{current.minor}.{current.micro}",
    )


def _check_duckdb_version() -> CheckResult:
    try:
        import duckdb
    except ImportError:
        return CheckResult("duckdb_version", False, "duckdb package must be installed")

    version = getattr(duckdb, "__version__", "")
    return CheckResult(
        "duckdb_version",
        version == REQUIRED_DUCKDB_VERSION,
        f"duckdb must be {REQUIRED_DUCKDB_VERSION}; got {version!r}",
    )


def run_checks(
    env: dict[str, str] | None = None,
    *,
    nginx_api_auth_file: Path | None = None,
) -> list[CheckResult]:
    checked_env = dict(os.environ if env is None else env)
    results = [
        _check_python_runtime(),
        _check_duckdb_version(),
        _check_env_equals(checked_env, "ENVIRONMENT", "production"),
        _check_api_key(checked_env),
        _check_cors(checked_env),
        _check_duckdb_path(checked_env),
        _check_backup_dir(checked_env),
        _check_scheduler_backend_url(checked_env),
        _check_execution_mode(checked_env),
        _check_live_trading_env_absent(checked_env),
    ]
    if nginx_api_auth_file is not None:
        results.append(
            _check_nginx_api_auth_file(
                nginx_api_auth_file,
                checked_env.get("API_KEY", "").strip(),
            )
        )
    return results


def _load_env_file(path: Path) -> tuple[dict[str, str], list[CheckResult]]:
    if not path.exists():
        return {}, [CheckResult("env_file", False, f"Environment file does not exist: {path}")]

    env: dict[str, str] = {}
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip("'\"")
    return env, [CheckResult("env_file", True, f"Read environment file: {path}")]


def _format_result(result: CheckResult) -> str:
    status = "PASS" if result.ok else "FAIL"
    return f"{status} {result.code}: {result.message}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        default="/etc/polymarket/polymarket.env",
        help="Path to production environment file.",
    )
    parser.add_argument(
        "--nginx-api-auth-file",
        default=str(DEFAULT_NGINX_API_AUTH_FILE),
        help="Path to private nginx include that injects backend API Authorization.",
    )
    args = parser.parse_args(argv)

    env, env_file_results = _load_env_file(Path(args.env_file))
    results = [*env_file_results]
    if all(result.ok for result in env_file_results):
        results.extend(
            run_checks(
                env,
                nginx_api_auth_file=Path(args.nginx_api_auth_file),
            )
        )

    for result in results:
        print(_format_result(result))
    return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
