"""Operational admin endpoints for production maintenance."""

from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

import duckdb
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.db import create_duckdb_backup, ensure_backup_runs_table, get_db

router = APIRouter()
PROJECT_ROOT = Path(__file__).resolve().parents[2]
_backup_lock = threading.Lock()


class DuckDBBackupResponse(BaseModel):
    status: str
    path: str
    size_bytes: int
    created_at: str


def _is_production() -> bool:
    return os.getenv("ENVIRONMENT", "development").strip().lower() in {
        "prod",
        "production",
    }


def _backup_dir_from_env() -> Path:
    configured = os.getenv("DUCKDB_BACKUP_DIR", "").strip()
    if configured:
        return Path(configured)
    if _is_production():
        raise HTTPException(
            status_code=500,
            detail={
                "error": "backup_config_invalid",
                "message": "DUCKDB_BACKUP_DIR must be set when ENVIRONMENT=production",
                "path": None,
            },
        )
    return PROJECT_ROOT / ".scratch" / "backups"


def _backup_failure(path: Path, exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=500,
        detail={
            "error": "duckdb_backup_failed",
            "message": (
                "DUCKDB_BACKUP_DIR is invalid or unwritable; "
                f"could not create DuckDB backup at {path}: {exc}"
            ),
            "path": str(path),
        },
    )


@router.post("/admin/duckdb-backup", response_model=DuckDBBackupResponse)
def create_backup(
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> DuckDBBackupResponse:
    with _backup_lock:
        ensure_backup_runs_table(db)
        backup_dir = _backup_dir_from_env()
        try:
            backup = create_duckdb_backup(db, backup_dir=backup_dir)
        except (OSError, duckdb.Error, RuntimeError) as exc:
            raise _backup_failure(backup_dir, exc) from exc
        db.execute(
            """
            INSERT INTO backup_runs (id, recorded_at, path, size_bytes)
            VALUES (?, ?, ?, ?)
            """,
            [str(uuid.uuid4()), backup.created_at, str(backup.path), backup.size_bytes],
        )
    return DuckDBBackupResponse(
        status="created",
        path=str(backup.path),
        size_bytes=backup.size_bytes,
        created_at=backup.created_at.isoformat(),
    )
