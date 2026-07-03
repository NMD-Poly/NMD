"""Integration coverage for scheduler freshness and error health."""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import duckdb
import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import ensure_signal_history_table, get_db, init_db
from backend.main import app
from backend.routes import paper_trades


def _set_process_timezone(tz_name: str) -> str | None:
    previous_tz = os.environ.get("TZ")
    os.environ["TZ"] = tz_name
    if hasattr(time, "tzset"):
        time.tzset()
    return previous_tz


def _restore_process_timezone(previous_tz: str | None) -> None:
    if previous_tz is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = previous_tz
    if hasattr(time, "tzset"):
        time.tzset()


@pytest.fixture
def client() -> TestClient:
    db = init_db(":memory:")

    def override_get_db() -> duckdb.DuckDBPyConnection:
        return db

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        db.close()


def _insert_signal_history(db: duckdb.DuckDBPyConnection, recorded_at: datetime) -> None:
    ensure_signal_history_table(db)
    db.execute(
        """
        INSERT INTO signal_history (
            market_id, bracket, recorded_at, p_model, p_final, p_market,
            tweets_so_far, direction, is_actionable, blocked_reasons,
            count_quality, window_status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            "m1",
            "40-65",
            recorded_at,
            0.6,
            0.58,
            0.5,
            12,
            "YES",
            True,
            "[]",
            "ok",
            "live",
        ],
    )


def _insert_backup_run(db: duckdb.DuckDBPyConnection, recorded_at: datetime) -> None:
    db_module.ensure_backup_runs_table(db)
    db.execute(
        """
        INSERT INTO backup_runs (id, recorded_at, path, size_bytes)
        VALUES (?, ?, ?, ?)
        """,
        ["backup-1", recorded_at, "/tmp/polymarket-backup.duckdb", 1024],
    )


def _insert_open_paper_trade(db: duckdb.DuckDBPyConnection, size: float = 25.0) -> None:
    paper_trades._ensure_tables(db)
    db.execute(
        """
        INSERT INTO paper_trades (
            id, market_id, bracket, direction, entry_price, size,
            p_model, p_market, kelly, bankroll_before, created_at,
            status, question, period_label
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            "paper-1",
            "m1",
            "40-65",
            "YES",
            0.4,
            size,
            0.62,
            0.4,
            0.05,
            paper_trades.DEFAULT_BANKROLL,
            datetime.now(timezone.utc),
            "open",
            "Will tweets land in this bracket?",
            "2026-06",
        ],
    )
    db.execute(
        "UPDATE paper_config SET value = ? WHERE key = ?",
        [str(paper_trades.DEFAULT_BANKROLL - size), paper_trades.BANKROLL_KEY],
    )


def test_scheduler_health_stale_without_runs_or_signal_history(client: TestClient) -> None:
    resp = client.get("/api/scheduler-health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "stale"
    assert body["signal_history"]["fresh"] is False
    assert body["signal_history"]["latest_recorded_at"] is None
    assert body["signal_history"]["row_count"] == 0
    assert body["scheduler"]["fresh"] is False
    assert body["scheduler"]["latest_run_at"] is None
    assert body["scheduler"]["error_count"] == 0
    assert body["backup"]["fresh"] is False
    assert body["backup"]["latest_recorded_at"] is None
    assert body["paper_accounting"]["bankroll_reconciled"] is True


def test_scheduler_health_is_healthy_with_fresh_signal_history_and_clean_run(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_signal_history(db, datetime.now(timezone.utc) - timedelta(minutes=3))
    _insert_backup_run(db, datetime.now(timezone.utc) - timedelta(hours=2))
    _insert_open_paper_trade(db)

    run_resp = client.post(
        "/api/scheduler-runs",
        json={
            "dry_run": False,
            "markets_seen": 4,
            "signals_seen": 4,
            "actionable": 1,
            "paper_trades_written": 1,
            "skipped_reasons": {"not_actionable": 3},
            "errors": [],
        },
    )
    assert run_resp.status_code == 200

    health_resp = client.get(
        "/api/scheduler-health",
        params={
            "max_signal_age_minutes": 30,
            "max_scheduler_age_minutes": 30,
            "max_backup_age_minutes": 1440,
        },
    )

    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "healthy"
    assert body["signal_history"]["fresh"] is True
    assert body["signal_history"]["row_count"] == 1
    assert body["scheduler"]["fresh"] is True
    assert body["scheduler"]["markets_seen"] == 4
    assert body["scheduler"]["paper_trades_written"] == 1
    assert body["scheduler"]["error_count"] == 0
    assert body["scheduler"]["skipped_reasons"] == {"not_actionable": 3}
    assert body["backup"]["fresh"] is True
    assert body["backup"]["path"] == "/tmp/polymarket-backup.duckdb"
    assert body["backup"]["size_bytes"] == 1024
    assert body["paper_accounting"]["bankroll_reconciled"] is True
    assert body["paper_accounting"]["paper_bankroll"] == 975.0
    assert body["paper_accounting"]["expected_bankroll"] == 975.0
    assert body["paper_accounting"]["open_stakes"] == 25.0


def test_scheduler_run_endpoint_accepts_collection_run_id(
    client: TestClient,
) -> None:
    run_resp = client.post(
        "/api/scheduler-runs",
        json={
            "collection_run_id": "collection-run-1",
            "dry_run": True,
            "markets_seen": 1,
            "signals_seen": 1,
            "actionable": 0,
            "paper_trades_written": 0,
            "skipped_reasons": {},
            "errors": [],
        },
    )

    assert run_resp.status_code == 200
    assert run_resp.json()["id"] == "collection-run-1"

    db = app.dependency_overrides[get_db]()
    row = db.execute("SELECT id FROM scheduler_runs").fetchone()
    assert row == ("collection-run-1",)


def test_scheduler_health_treats_existing_naive_signal_rows_as_local_time(
    client: TestClient,
) -> None:
    previous_tz = _set_process_timezone("Europe/Riga")
    try:
        db = app.dependency_overrides[get_db]()
        db.execute("SET TimeZone='UTC'")
        five_minutes_ago_utc = datetime.now(timezone.utc) - timedelta(minutes=5)
        existing_naive_local_row = (
            five_minutes_ago_utc.astimezone(ZoneInfo("Europe/Riga")).replace(tzinfo=None)
        )
        db.execute(
            """
            CREATE TABLE signal_history (
                market_id VARCHAR NOT NULL,
                bracket VARCHAR NOT NULL,
                recorded_at TIMESTAMP NOT NULL,
                p_model FLOAT NOT NULL,
                p_final FLOAT,
                p_market FLOAT,
                tweets_so_far INTEGER NOT NULL
            )
            """
        )
        db.execute(
            """
            INSERT INTO signal_history (
                market_id, bracket, recorded_at, p_model, p_final, p_market, tweets_so_far
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            ["legacy-local", "40-65", existing_naive_local_row, 0.6, 0.58, 0.5, 12],
        )

        health_resp = client.get(
            "/api/scheduler-health",
            params={"max_signal_age_minutes": 30},
        )
    finally:
        _restore_process_timezone(previous_tz)

    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "stale"
    assert body["signal_history"]["fresh"] is True
    assert 240 <= body["signal_history"]["age_seconds"] <= 420
    assert body["scheduler"]["fresh"] is False


def test_scheduler_health_degrades_when_paper_bankroll_is_unreconciled(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_signal_history(db, datetime.now(timezone.utc) - timedelta(minutes=3))
    _insert_backup_run(db, datetime.now(timezone.utc) - timedelta(hours=2))
    _insert_open_paper_trade(db)
    db.execute(
        "UPDATE paper_config SET value = ? WHERE key = ?",
        ["1000", paper_trades.BANKROLL_KEY],
    )

    run_resp = client.post(
        "/api/scheduler-runs",
        json={
            "dry_run": False,
            "markets_seen": 4,
            "signals_seen": 4,
            "actionable": 1,
            "paper_trades_written": 1,
            "skipped_reasons": {},
            "errors": [],
        },
    )
    assert run_resp.status_code == 200

    health_resp = client.get("/api/scheduler-health")

    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "degraded"
    assert body["scheduler"]["fresh"] is True
    assert body["signal_history"]["fresh"] is True
    assert body["backup"]["fresh"] is True
    assert body["paper_accounting"]["bankroll_reconciled"] is False
    assert body["paper_accounting"]["paper_bankroll"] == 1000.0
    assert body["paper_accounting"]["expected_bankroll"] == 975.0
    assert body["paper_accounting"]["bankroll_delta"] == 25.0


def test_scheduler_health_degrades_when_latest_backup_is_stale(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_signal_history(db, datetime.now(timezone.utc) - timedelta(minutes=3))
    _insert_backup_run(db, datetime.now(timezone.utc) - timedelta(hours=30))

    run_resp = client.post(
        "/api/scheduler-runs",
        json={
            "dry_run": False,
            "markets_seen": 4,
            "signals_seen": 4,
            "actionable": 1,
            "paper_trades_written": 1,
            "skipped_reasons": {},
            "errors": [],
        },
    )
    assert run_resp.status_code == 200

    health_resp = client.get(
        "/api/scheduler-health",
        params={"max_backup_age_minutes": 1440},
    )

    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "degraded"
    assert body["scheduler"]["fresh"] is True
    assert body["signal_history"]["fresh"] is True
    assert body["backup"]["fresh"] is False
    assert body["backup"]["age_seconds"] > body["backup"]["max_age_seconds"]


def test_scheduler_health_degrades_on_latest_scheduler_errors(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_signal_history(db, datetime.now(timezone.utc) - timedelta(minutes=3))
    _insert_backup_run(db, datetime.now(timezone.utc) - timedelta(hours=2))

    run_resp = client.post(
        "/api/scheduler-runs",
        json={
            "dry_run": False,
            "markets_seen": 2,
            "signals_seen": 1,
            "actionable": 0,
            "paper_trades_written": 0,
            "skipped_reasons": {"signal_error": 1},
            "errors": [
                {
                    "stage": "signal",
                    "market_id": "bad-market",
                    "message": "signal failed",
                }
            ],
        },
    )
    assert run_resp.status_code == 200

    health_resp = client.get("/api/scheduler-health")

    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "degraded"
    assert body["scheduler"]["fresh"] is True
    assert body["scheduler"]["error_count"] == 1
    assert body["scheduler"]["errors"] == [
        {
            "stage": "signal",
            "market_id": "bad-market",
            "message": "signal failed",
        }
    ]
