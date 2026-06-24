from __future__ import annotations

from pathlib import Path

import pytest

from backend.scripts.readonly_db_source import resolve_readonly_db_source


def test_resolve_readonly_db_source_uses_direct_db_by_default(tmp_path: Path) -> None:
    db_path = tmp_path / "polymarket.duckdb"
    db_path.write_bytes(b"duckdb")

    source = resolve_readonly_db_source(db_path=db_path)

    assert source.kind == "direct"
    assert source.path == db_path
    assert "direct DB" in source.report_line


def test_resolve_readonly_db_source_uses_existing_snapshot(tmp_path: Path) -> None:
    live_db = tmp_path / "live.duckdb"
    snapshot_db = tmp_path / "snapshots" / "polymarket-20260622T120000Z.duckdb"
    snapshot_db.parent.mkdir()
    snapshot_db.write_bytes(b"duckdb")

    source = resolve_readonly_db_source(db_path=live_db, snapshot_db=snapshot_db)

    assert source.kind == "snapshot"
    assert source.path == snapshot_db
    assert "snapshot/backup DB" in source.report_line


def test_resolve_readonly_db_source_rejects_missing_snapshot(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="snapshot DB does not exist"):
        resolve_readonly_db_source(
            db_path=tmp_path / "live.duckdb",
            snapshot_db=tmp_path / "missing.duckdb",
        )


def test_resolve_readonly_db_source_rejects_multiple_safe_modes(tmp_path: Path) -> None:
    snapshot_db = tmp_path / "snapshot.duckdb"
    snapshot_db.write_bytes(b"duckdb")

    with pytest.raises(ValueError, match="choose only one"):
        resolve_readonly_db_source(
            db_path=tmp_path / "live.duckdb",
            snapshot_db=snapshot_db,
            use_backend_backup=True,
        )


def test_resolve_readonly_db_source_triggers_backend_backup(tmp_path: Path) -> None:
    backup_db = tmp_path / "backups" / "polymarket-20260622T120000Z.duckdb"
    backup_db.parent.mkdir()
    backup_db.write_bytes(b"duckdb")
    calls: list[tuple[str, str | None, float]] = []

    def fake_trigger_backup(
        base_url: str,
        api_key: str | None = None,
        *,
        timeout: float = 10.0,
    ) -> dict:
        calls.append((base_url, api_key, timeout))
        return {
            "path": str(backup_db),
            "size_bytes": backup_db.stat().st_size,
            "created_at": "2026-06-22T12:00:00+00:00",
        }

    source = resolve_readonly_db_source(
        db_path=tmp_path / "live.duckdb",
        use_backend_backup=True,
        backend_base_url="http://127.0.0.1:8000",
        api_key="secret",
        timeout=7.5,
        trigger_backup_fn=fake_trigger_backup,
    )

    assert calls == [("http://127.0.0.1:8000", "secret", 7.5)]
    assert source.kind == "backend_backup"
    assert source.path == backup_db
    assert "backend-created backup DB" in source.report_line


def test_resolve_readonly_db_source_rejects_unreadable_backend_backup_response(
    tmp_path: Path,
) -> None:
    def fake_trigger_backup(
        base_url: str,
        api_key: str | None = None,
        *,
        timeout: float = 10.0,
    ) -> dict:
        return {"status": "created"}

    with pytest.raises(ValueError, match="backup response did not include a path"):
        resolve_readonly_db_source(
            db_path=tmp_path / "live.duckdb",
            use_backend_backup=True,
            trigger_backup_fn=fake_trigger_backup,
        )
