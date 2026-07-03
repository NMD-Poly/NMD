"""Integration coverage for authenticated DuckDB backup endpoint."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone

import duckdb
from fastapi.testclient import TestClient


def test_admin_backup_endpoint_requires_api_key_and_creates_snapshot(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "polymarket.duckdb"
    backup_dir = tmp_path / "backups"
    monkeypatch.setenv("DUCKDB_PATH", str(db_path))
    monkeypatch.setenv("DUCKDB_BACKUP_DIR", str(backup_dir))
    monkeypatch.setenv("API_KEY", "test-secret")

    import backend.main as main
    import backend.db as db_module

    importlib.reload(main)
    try:
        db_dependency = db_module.get_db()
        db = next(db_dependency)
        db.execute("CREATE TABLE backup_probe AS SELECT 7 AS value")
        db_dependency.close()

        client = TestClient(main.app)
        unauthorized = client.post("/api/admin/duckdb-backup")
        authorized = client.post(
            "/api/admin/duckdb-backup",
            headers={"Authorization": "Bearer test-secret"},
        )

        assert unauthorized.status_code == 401
        assert authorized.status_code == 200
        body = authorized.json()
        assert body["status"] == "created"
        assert body["path"].startswith(str(backup_dir))
        assert body["size_bytes"] > 0
        backup_run = db.execute(
            """
            SELECT path, size_bytes
            FROM backup_runs
            ORDER BY recorded_at DESC
            LIMIT 1
            """
        ).fetchone()
        assert backup_run == (body["path"], body["size_bytes"])

        backup_db = duckdb.connect(body["path"], read_only=True)
        try:
            assert backup_db.execute("SELECT value FROM backup_probe").fetchone() == (7,)
        finally:
            backup_db.close()
    finally:
        db_module.close_db()
        monkeypatch.delenv("API_KEY", raising=False)
        importlib.reload(main)


def test_admin_backup_uses_local_scratch_default_outside_production(
    monkeypatch,
    tmp_path,
) -> None:
    db_path = tmp_path / "polymarket.duckdb"
    local_root = tmp_path / "repo"
    monkeypatch.setenv("DUCKDB_PATH", str(db_path))
    monkeypatch.delenv("DUCKDB_BACKUP_DIR", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("API_KEY", "test-secret")

    import backend.main as main
    import backend.db as db_module
    import backend.routes.admin as admin_route

    monkeypatch.setattr(admin_route, "PROJECT_ROOT", local_root, raising=False)
    importlib.reload(main)
    try:
        db_dependency = db_module.get_db()
        db = next(db_dependency)
        db.execute("CREATE TABLE local_backup_probe AS SELECT 11 AS value")
        db_dependency.close()

        client = TestClient(main.app, raise_server_exceptions=False)
        response = client.post(
            "/api/admin/duckdb-backup",
            headers={"Authorization": "Bearer test-secret"},
        )

        assert response.status_code == 200
        body = response.json()
        expected_dir = local_root / ".scratch" / "backups"
        assert body["path"].startswith(str(expected_dir))
        assert body["size_bytes"] > 0
    finally:
        db_module.close_db()
        monkeypatch.delenv("API_KEY", raising=False)
        importlib.reload(main)


def test_admin_backup_allows_multiple_snapshots_in_same_second(
    monkeypatch,
    tmp_path,
) -> None:
    db_path = tmp_path / "polymarket.duckdb"
    backup_dir = tmp_path / "backups"
    fixed_now = datetime(2026, 6, 26, 17, 42, 46, tzinfo=timezone.utc)
    monkeypatch.setenv("DUCKDB_PATH", str(db_path))
    monkeypatch.setenv("DUCKDB_BACKUP_DIR", str(backup_dir))
    monkeypatch.setenv("API_KEY", "test-secret")

    import backend.main as main
    import backend.db as db_module
    import backend.routes.admin as admin_route

    original_create_backup = admin_route.create_duckdb_backup

    def create_backup_with_fixed_now(db, *, backup_dir):
        return original_create_backup(db, backup_dir=backup_dir, now=fixed_now)

    monkeypatch.setattr(
        admin_route,
        "create_duckdb_backup",
        create_backup_with_fixed_now,
        raising=False,
    )
    importlib.reload(main)
    try:
        db_dependency = db_module.get_db()
        db = next(db_dependency)
        db.execute("CREATE TABLE repeated_backup_probe AS SELECT 17 AS value")
        db_dependency.close()

        client = TestClient(main.app, raise_server_exceptions=False)
        first = client.post(
            "/api/admin/duckdb-backup",
            headers={"Authorization": "Bearer test-secret"},
        )
        second = client.post(
            "/api/admin/duckdb-backup",
            headers={"Authorization": "Bearer test-secret"},
        )

        assert first.status_code == 200
        assert second.status_code == 200
        first_body = first.json()
        second_body = second.json()
        assert first_body["path"] != second_body["path"]
        assert first_body["path"].startswith(str(backup_dir))
        assert second_body["path"].startswith(str(backup_dir))
    finally:
        db_module.close_db()
        monkeypatch.delenv("API_KEY", raising=False)
        importlib.reload(main)


def test_admin_backup_returns_structured_error_for_invalid_target(
    monkeypatch,
    tmp_path,
) -> None:
    db_path = tmp_path / "polymarket.duckdb"
    invalid_backup_dir = tmp_path / "not-a-directory"
    invalid_backup_dir.write_text("not a directory")
    monkeypatch.setenv("DUCKDB_PATH", str(db_path))
    monkeypatch.setenv("DUCKDB_BACKUP_DIR", str(invalid_backup_dir))
    monkeypatch.setenv("API_KEY", "test-secret")

    import backend.main as main
    import backend.db as db_module

    importlib.reload(main)
    try:
        db_dependency = db_module.get_db()
        db = next(db_dependency)
        db.execute("CREATE TABLE failed_backup_probe AS SELECT 13 AS value")
        db_dependency.close()

        client = TestClient(main.app, raise_server_exceptions=False)
        response = client.post(
            "/api/admin/duckdb-backup",
            headers={"Authorization": "Bearer test-secret"},
        )

        assert response.status_code == 500
        detail = response.json()["detail"]
        assert detail["error"] == "duckdb_backup_failed"
        assert detail["path"] == str(invalid_backup_dir)
        assert "DUCKDB_BACKUP_DIR" in detail["message"]
        assert "test-secret" not in str(detail)
    finally:
        db_module.close_db()
        monkeypatch.delenv("API_KEY", raising=False)
        importlib.reload(main)
