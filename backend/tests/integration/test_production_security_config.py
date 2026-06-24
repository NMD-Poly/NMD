"""Production security configuration checks for the FastAPI boundary."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def _run_import_snippet(code: str, *, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    clean_env = os.environ.copy()
    clean_env.update(env)
    for key in ("API_KEY", "CORS_ALLOW_ORIGINS", "ENVIRONMENT"):
        if key not in env:
            clean_env.pop(key, None)

    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=clean_env,
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


def test_production_requires_api_key_at_startup() -> None:
    result = _run_import_snippet(
        "import backend.main",
        env={"ENVIRONMENT": "production"},
    )

    assert result.returncode != 0
    assert "API_KEY" in result.stderr


def test_production_cors_uses_explicit_allowlist() -> None:
    result = _run_import_snippet(
        """
from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)
allowed = client.options(
    "/api/markets",
    headers={
        "Origin": "https://polymarket.example.com",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    },
)
blocked = client.options(
    "/api/markets",
    headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    },
)

assert allowed.headers.get("access-control-allow-origin") == "https://polymarket.example.com"
assert blocked.headers.get("access-control-allow-origin") is None
""",
        env={
            "ENVIRONMENT": "production",
            "API_KEY": "test-secret",
            "CORS_ALLOW_ORIGINS": "https://polymarket.example.com",
        },
    )

    assert result.returncode == 0, result.stderr
