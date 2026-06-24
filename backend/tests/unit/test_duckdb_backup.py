"""DuckDB backup helpers for 24/7 evidence collection."""

from __future__ import annotations

from datetime import datetime, timezone

import duckdb

import backend.db as db_module


def test_create_duckdb_backup_copies_live_database_through_existing_connection(tmp_path) -> None:
    db_path = tmp_path / "polymarket.duckdb"
    backup_dir = tmp_path / "backups"
    db = db_module.init_db(db_path)
    try:
        db.execute("CREATE TABLE evidence_probe AS SELECT 42 AS value")

        backup = db_module.create_duckdb_backup(
            db,
            backup_dir=backup_dir,
            now=datetime(2026, 6, 14, 12, 30, 45, tzinfo=timezone.utc),
        )

        assert backup.path == backup_dir / "polymarket-20260614T123045Z.duckdb"
        assert backup.path.exists()
        assert backup.size_bytes > 0

        backup_db = duckdb.connect(str(backup.path), read_only=True)
        try:
            assert backup_db.execute("SELECT value FROM evidence_probe").fetchone() == (42,)
        finally:
            backup_db.close()
    finally:
        db.close()
