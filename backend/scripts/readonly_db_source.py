"""Resolve safe read-only DuckDB sources for evidence scripts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urljoin
from urllib.request import Request, urlopen


class TriggerBackup(Protocol):
    def __call__(
        self,
        base_url: str,
        api_key: str | None = None,
        *,
        timeout: float = 10.0,
    ) -> dict: ...


@dataclass(frozen=True)
class ReadOnlyDBSource:
    kind: str
    path: Path
    report_line: str


def _request_backend_backup(
    base_url: str,
    api_key: str | None = None,
    *,
    timeout: float = 10.0,
) -> dict:
    if api_key:
        from backend.scripts.trigger_backup import trigger_backup

        return trigger_backup(base_url, api_key, timeout=timeout)

    url = urljoin(base_url.rstrip("/") + "/", "api/admin/duckdb-backup")
    request = Request(url, data=b"", headers={}, method="POST")
    with urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    return json.loads(body)


def _backup_path_from_response(response: dict) -> Path:
    raw_path = response.get("path") or response.get("backup_path")
    if not raw_path:
        raise ValueError("backend backup response did not include a path")
    path = Path(str(raw_path))
    if not path.exists():
        raise FileNotFoundError(f"backend backup DB is not readable locally: {path}")
    return path


def resolve_readonly_db_source(
    *,
    db_path: str | Path,
    snapshot_db: str | Path | None = None,
    use_backend_backup: bool = False,
    backend_base_url: str = "http://127.0.0.1:8000",
    api_key: str | None = None,
    timeout: float = 10.0,
    trigger_backup_fn: TriggerBackup | None = None,
) -> ReadOnlyDBSource:
    """Choose the database file an evidence script should read.

    Direct mode is for offline use. Snapshot modes are explicit so operators can
    avoid opening the live DuckDB file while the backend owns the writer lock.
    """
    if snapshot_db is not None and use_backend_backup:
        raise ValueError("choose only one safe DB mode: snapshot_db or use_backend_backup")

    if snapshot_db is not None:
        path = Path(snapshot_db)
        if not path.exists():
            raise FileNotFoundError(f"snapshot DB does not exist: {path}")
        return ReadOnlyDBSource(
            kind="snapshot",
            path=path,
            report_line=f"Data source: snapshot/backup DB ({path})",
        )

    if use_backend_backup:
        trigger = trigger_backup_fn or _request_backend_backup
        response = trigger(
            backend_base_url,
            api_key,
            timeout=timeout,
        )
        path = _backup_path_from_response(response)
        return ReadOnlyDBSource(
            kind="backend_backup",
            path=path,
            report_line=f"Data source: backend-created backup DB ({path})",
        )

    path = Path(db_path)
    return ReadOnlyDBSource(
        kind="direct",
        path=path,
        report_line=f"Data source: direct DB ({path})",
    )
