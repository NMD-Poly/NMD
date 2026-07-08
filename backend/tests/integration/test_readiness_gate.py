from __future__ import annotations

from datetime import datetime, timedelta, timezone

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.db import (
    ensure_scheduler_runs_table,
    ensure_signal_history_table,
    ensure_signal_quote_snapshots_table,
    get_db,
    init_db,
)
from backend.main import app
from backend.routes import paper_trades


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.delenv("LIVE_TRADING_APPROVED", raising=False)
    monkeypatch.delenv("GEMINI_READINESS_REVIEW_APPROVED", raising=False)
    monkeypatch.delenv("LIVE_MAX_POSITION_USD", raising=False)
    monkeypatch.delenv("LIVE_MAX_DAILY_LOSS_USD", raising=False)
    monkeypatch.delenv("LIVE_MAX_OPEN_EXPOSURE_USD", raising=False)
    monkeypatch.delenv("LIVE_MAX_POSITION_BANKROLL_FRACTION", raising=False)
    monkeypatch.delenv("EXECUTION_MODE", raising=False)
    db = init_db(":memory:")

    def override_get_db() -> duckdb.DuckDBPyConnection:
        return db

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_real_money_gate_is_blocked_by_default(client: TestClient) -> None:
    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["real_money_status"] == "BLOCKED"
    assert body["live_trading_allowed"] is False
    assert body["approved_mode"] is None
    assert body["locks"]["process"]["status"] == "red"
    assert body["locks"]["system"]["status"] == "red"
    assert body["locks"]["evidence_a"]["status"] == "red"
    assert body["locks"]["evidence_b"]["status"] == "red"
    assert body["locks"]["gemini_review"]["status"] == "red"
    assert body["locks"]["maksym_approval"]["status"] == "red"
    assert body["draft_limits"]["approval_status"] == "draft_requires_maksym_approval"


def test_auto_execution_flags_do_not_authorize_real_money(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXECUTION_MODE", "AUTO")
    monkeypatch.setattr(
        "backend.routes.trading_readiness.executor.is_live_execution_available",
        lambda: True,
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["live_trading_allowed"] is False
    assert body["execution"]["mode"] == "AUTO"
    assert body["execution"]["executor_available"] is True
    assert body["execution"]["auto_order_placement_enabled"] is False
    assert "automated_order_placement_disabled" in body["safety"]["invariants"]


def test_route_reports_evidence_counts_from_duckdb(client: TestClient) -> None:
    db = app.dependency_overrides[get_db]()
    ensure_signal_history_table(db)
    paper_trades._ensure_tables(db)
    db.execute(
        """
        INSERT INTO signal_history (
            market_id, bracket, recorded_at, p_model, p_market,
            tweets_so_far, is_actionable
        )
        VALUES
          ('m1', '40-65', '2026-06-24 00:00:00+00', 0.6, 0.4, 12, TRUE),
          ('m2', '66-90', '2026-06-24 00:05:00+00', 0.2, 0.5, 12, TRUE)
        """
    )
    db.execute(
        """
        INSERT INTO paper_trades (
            id, market_id, bracket, direction, entry_price, size,
            p_model, p_market, bankroll_before, status
        )
        VALUES
          ('p1', 'm1', '40-65', 'YES', 0.4, 5, 0.6, 0.4, 1000, 'open')
        """
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["evidence"]["actionable_signals"] == 2
    assert body["evidence"]["paper_trades"] == 1


def test_completed_dry_run_journal_rows_count_toward_process_lock(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    db.execute(
        """
        CREATE TABLE manual_execution_journal (
            id VARCHAR,
            created_at TIMESTAMPTZ,
            mode TEXT,
            market_id TEXT,
            bracket TEXT,
            direction TEXT,
            signal_time TIMESTAMPTZ,
            p_final FLOAT,
            p_market FLOAT,
            edge FLOAT,
            quote_snapshot_id TEXT,
            opened_at TIMESTAMPTZ,
            submitted_at TIMESTAMPTZ,
            simulated_filled_at TIMESTAMPTZ,
            latency_seconds FLOAT,
            intended_price FLOAT,
            fill_price FLOAT,
            slippage FLOAT,
            bankroll FLOAT,
            per_trade_cap FLOAT,
            exposure_cap FLOAT,
            loss_limit_status TEXT,
            decision_reason TEXT,
            blockers TEXT,
            missing_data_reasons TEXT
        )
        """
    )
    for index in range(5):
        db.execute(
            """
            INSERT INTO manual_execution_journal VALUES (
                ?, '2026-06-24 00:00:00+00', 'dry_run', 'm1', '40-65', 'YES',
                '2026-06-24 00:00:00+00', 0.6, 0.4, 0.2, 'snap-1',
                '2026-06-24 00:01:00+00', '2026-06-24 00:02:00+00',
                '2026-06-24 00:03:00+00', 120, 0.4, 0.405, 0.005,
                1000, 5, 20, 'within_limit', 'dry-run rehearsal',
                '[]', '[]'
            )
            """,
            [f"journal-{index}"],
        )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["evidence"]["dry_run_journal_completeness"] == 1.0
    assert body["locks"]["process"]["observed"]["dry_run_rehearsals"] == 5


def test_manual_execution_journal_endpoint_records_process_evidence(
    client: TestClient,
) -> None:
    payload = {
        "mode": "dry_run",
        "market_id": "m1",
        "bracket": "40-65",
        "direction": "YES",
        "signal_time": "2026-06-26T18:50:00+00:00",
        "p_final": 0.65,
        "p_market": 0.5,
        "edge": 0.15,
        "quote_snapshot_id": "quote-process-1",
        "opened_at": "2026-06-26T18:50:00+00:00",
        "submitted_at": "2026-06-26T18:50:00+00:00",
        "simulated_filled_at": "2026-06-26T18:50:00+00:00",
        "latency_seconds": 0.0,
        "intended_price": 0.5,
        "fill_price": 0.5,
        "slippage": 0.0,
        "bankroll": 777.0,
        "per_trade_cap": 20.0,
        "exposure_cap": 20.0,
        "loss_limit_status": "paper_only",
        "decision_reason": "actionable_signal",
        "strategy_id": "gap_repricing",
        "entry_reason": "gap_entry",
        "blockers": "[]",
        "missing_data_reasons": "[]",
        "collection_run_id": "collection-run-journal-1",
    }

    post_resp = client.post("/api/manual-execution-journal", json=payload)

    assert post_resp.status_code == 200
    assert post_resp.json()["status"] == "recorded"

    db = app.dependency_overrides[get_db]()
    row = db.execute(
        """
        SELECT collection_run_id, strategy_id, entry_reason
        FROM manual_execution_journal
        WHERE market_id = ?
        """,
        ["m1"],
    ).fetchone()
    assert row == ("collection-run-journal-1", "gap_repricing", "gap_entry")

    readiness_resp = client.get("/api/admin/trading-readiness")
    assert readiness_resp.status_code == 200
    body = readiness_resp.json()
    assert body["evidence"]["dry_run_rehearsals"] == 1
    assert body["evidence"]["dry_run_journal_completeness"] == 1.0


def _insert_continuous_scheduler_runs(
    db: duckdb.DuckDBPyConnection,
    now: datetime,
    *,
    error_index: int | None = None,
) -> None:
    ensure_scheduler_runs_table(db)
    for index in range(97):
        recorded_at = now - timedelta(minutes=30 * (96 - index))
        errors = '[{"stage":"cycle","message":"boom"}]' if index == error_index else "[]"
        db.execute(
            """
            INSERT INTO scheduler_runs (
                id, recorded_at, dry_run, markets_seen, signals_seen, actionable,
                paper_trades_written, skipped_reasons, errors
            )
            VALUES (?, ?, TRUE, 10, 10, 10, 0, '{}', ?)
            """,
            [f"scheduler-{index}", recorded_at, errors],
        )


def _insert_complete_dry_run_journal(db: duckdb.DuckDBPyConnection, now: datetime) -> None:
    db.execute(
        """
        CREATE TABLE manual_execution_journal (
            id VARCHAR,
            created_at TIMESTAMPTZ,
            mode TEXT,
            market_id TEXT,
            bracket TEXT,
            direction TEXT,
            signal_time TIMESTAMPTZ,
            p_final FLOAT,
            p_market FLOAT,
            edge FLOAT,
            quote_snapshot_id TEXT,
            opened_at TIMESTAMPTZ,
            submitted_at TIMESTAMPTZ,
            simulated_filled_at TIMESTAMPTZ,
            latency_seconds FLOAT,
            intended_price FLOAT,
            fill_price FLOAT,
            slippage FLOAT,
            bankroll FLOAT,
            per_trade_cap FLOAT,
            exposure_cap FLOAT,
            loss_limit_status TEXT,
            decision_reason TEXT,
            blockers TEXT,
            missing_data_reasons TEXT
        )
        """
    )
    for index in range(5):
        db.execute(
            """
            INSERT INTO manual_execution_journal VALUES (
                ?, ?, 'dry_run', 'm1', '40-65', 'YES',
                ?, 0.6, 0.4, 0.2, 'snap-1',
                ?, ?, ?, 120, 0.4, 0.405, 0.005,
                1000, 5, 20, 'within_limit', 'dry-run rehearsal',
                '[]', '[]'
            )
            """,
            [f"journal-{index}", now, now, now, now, now],
        )


def _insert_actionable_signals_with_snapshots(
    db: duckdb.DuckDBPyConnection,
    now: datetime,
    *,
    snapshot_count: int,
) -> None:
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    for index in range(20):
        db.execute(
            """
            INSERT INTO signal_history (
                market_id, bracket, recorded_at, p_model, p_market,
                tweets_so_far, is_actionable
            )
            VALUES (?, '40-65', ?, 0.6, 0.4, 12, TRUE)
            """,
            [f"m{index}", now],
        )
        if index < snapshot_count:
            db.execute(
                """
                INSERT INTO signal_quote_snapshots (
                    id, market_id, bracket, signal_recorded_at,
                    bid_levels_json, ask_levels_json, status
                )
                VALUES (?, ?, '40-65', ?, '[]', '[]', 'ok')
                """,
                [f"snap-{index}", f"m{index}", now],
            )


def _insert_open_paper_trades(db: duckdb.DuckDBPyConnection) -> None:
    paper_trades._ensure_tables(db)
    for index in range(10):
        db.execute(
            """
            INSERT INTO paper_trades (
                id, market_id, bracket, direction, entry_price, size,
                p_model, p_market, bankroll_before, status
            )
            VALUES (?, ?, '40-65', 'YES', 0.4, 5, 0.6, 0.4, 1000, 'open')
            """,
            [f"p{index}", f"m{index}"],
        )


def _insert_complete_resolved_execution_evidence(
    db: duckdb.DuckDBPyConnection,
    now: datetime,
    *,
    count: int = 60,
) -> None:
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    paper_trades._ensure_tables(db)
    for index in range(count):
        recorded_at = now - timedelta(minutes=index)
        market_id = f"execution-m{index}"
        quote_snapshot_id = f"execution-quote-{index}"
        db.execute(
            """
            INSERT INTO signal_history (
                market_id, bracket, recorded_at, p_model, p_final, p_market,
                tweets_so_far, is_actionable
            )
            VALUES (?, '40-65', ?, 0.9, 0.9, 0.4, 12, TRUE)
            """,
            [market_id, recorded_at],
        )
        db.execute(
            """
            INSERT INTO signal_quote_snapshots (
                id, market_id, bracket, signal_recorded_at, best_bid, best_ask,
                bid_levels_json, ask_levels_json, status
            )
            VALUES (?, ?, '40-65', ?, 0.49, 0.51, '[]', '[]', 'ok')
            """,
            [quote_snapshot_id, market_id, recorded_at],
        )
        db.execute(
            """
            INSERT INTO paper_trades (
                id, market_id, bracket, direction, entry_price, size,
                p_model, p_final, p_market, kelly, bankroll_before,
                status, resolved_yes, pnl, signal_recorded_at, quote_snapshot_id,
                manual_submitted_at, manual_filled_at, filled_size,
                actual_fill_price, fill_status
            )
            VALUES (?, ?, '40-65', 'YES', 0.5, 10.0, 0.9, 0.9, 0.4,
                    0.02, 1000.0, 'resolved', TRUE, 20.0, ?, ?, ?, ?,
                    10.0, 0.5, 'filled')
            """,
            [
                f"execution-p{index}",
                market_id,
                recorded_at,
                quote_snapshot_id,
                recorded_at + timedelta(seconds=10),
                recorded_at + timedelta(seconds=20),
            ],
        )


def test_sparse_scheduler_runs_do_not_satisfy_system_lock(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    now = datetime.now(timezone.utc)
    ensure_scheduler_runs_table(db)
    for index, recorded_at in enumerate((now - timedelta(hours=48), now)):
        db.execute(
            """
            INSERT INTO scheduler_runs (
                id, recorded_at, dry_run, markets_seen, signals_seen, actionable,
                paper_trades_written, skipped_reasons, errors
            )
            VALUES (?, ?, TRUE, 10, 10, 10, 0, '{}', '[]')
            """,
            [f"sparse-scheduler-{index}", recorded_at],
        )
    _insert_complete_dry_run_journal(db, now)
    _insert_actionable_signals_with_snapshots(db, now, snapshot_count=20)
    _insert_open_paper_trades(db)
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")
    monkeypatch.setenv("GEMINI_READINESS_REVIEW_APPROVED", "true")

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["real_money_status"] == "BLOCKED"
    assert body["locks"]["system"]["status"] == "red"
    assert "system_scheduler_gap_above_30m" in body["locks"]["system"]["blocking_reasons"]


def test_scheduler_errors_do_not_satisfy_system_lock(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    now = datetime.now(timezone.utc)
    _insert_continuous_scheduler_runs(db, now, error_index=3)
    _insert_complete_dry_run_journal(db, now)
    _insert_actionable_signals_with_snapshots(db, now, snapshot_count=20)
    _insert_open_paper_trades(db)
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")
    monkeypatch.setenv("GEMINI_READINESS_REVIEW_APPROVED", "true")

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["real_money_status"] == "BLOCKED"
    assert body["locks"]["system"]["status"] == "red"
    assert "system_scheduler_errors_present" in body["locks"]["system"]["blocking_reasons"]


def test_incomplete_quote_coverage_does_not_satisfy_evidence_lock(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    now = datetime.now(timezone.utc)
    _insert_continuous_scheduler_runs(db, now)
    _insert_complete_dry_run_journal(db, now)
    _insert_actionable_signals_with_snapshots(db, now, snapshot_count=1)
    _insert_open_paper_trades(db)
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")
    monkeypatch.setenv("GEMINI_READINESS_REVIEW_APPROVED", "true")

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["real_money_status"] == "BLOCKED"
    assert body["evidence"]["quote_snapshots_missing_unexplained"] == 19
    assert body["locks"]["evidence_a"]["status"] == "red"
    assert (
        "evidence_a_unexplained_quote_snapshot_gaps"
        in body["locks"]["evidence_a"]["blocking_reasons"]
    )


def test_pre_instrumentation_quote_gaps_are_reported_but_not_unexplained(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    now = datetime.now(timezone.utc)
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    legacy_recorded_at = now - timedelta(hours=2)
    instrumented_recorded_at = now - timedelta(hours=1)
    db.execute(
        """
        INSERT INTO signal_history (
            market_id, bracket, recorded_at, p_model, p_market,
            tweets_so_far, is_actionable
        )
        VALUES
          ('legacy-m1', '40-65', ?, 0.6, 0.4, 12, TRUE),
          ('instrumented-m1', '40-65', ?, 0.6, 0.4, 12, TRUE)
        """,
        [legacy_recorded_at, instrumented_recorded_at],
    )
    db.execute(
        """
        INSERT INTO signal_quote_snapshots (
            id, market_id, bracket, signal_recorded_at,
            bid_levels_json, ask_levels_json, status
        )
        VALUES ('snap-instrumented', 'instrumented-m1', '40-65', ?, '[]', '[]', 'ok')
        """,
        [instrumented_recorded_at],
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["evidence"]["quote_snapshots_missing_unexplained"] == 0
    assert body["evidence"]["quote_snapshots_legacy_uninstrumented"] == 1


def test_post_instrumentation_quote_gaps_remain_unexplained(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    now = datetime.now(timezone.utc)
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    first_quote_at = now - timedelta(hours=1)
    missing_quote_at = now
    db.execute(
        """
        INSERT INTO signal_quote_snapshots (
            id, market_id, bracket, signal_recorded_at,
            bid_levels_json, ask_levels_json, status
        )
        VALUES ('snap-seed', 'seed-m1', '40-65', ?, '[]', '[]', 'ok')
        """,
        [first_quote_at],
    )
    db.execute(
        """
        INSERT INTO signal_history (
            market_id, bracket, recorded_at, p_model, p_market,
            tweets_so_far, is_actionable
        )
        VALUES ('instrumented-gap', '40-65', ?, 0.6, 0.4, 12, TRUE)
        """,
        [missing_quote_at],
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["evidence"]["quote_snapshots_missing_unexplained"] == 1
    assert body["evidence"]["quote_snapshots_legacy_uninstrumented"] == 0


def test_instrumentation_gap_reason_does_not_clear_quote_gap(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    now = datetime.now(timezone.utc)
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    db.execute(
        """
        INSERT INTO signal_history (
            market_id, bracket, recorded_at, p_model, p_market,
            tweets_so_far, is_actionable
        )
        VALUES ('instrumentation-gap', '40-65', ?, 0.6, 0.4, 12, TRUE)
        """,
        [now],
    )
    db.execute(
        """
        INSERT INTO signal_quote_snapshots (
            id, market_id, bracket, signal_recorded_at,
            bid_levels_json, ask_levels_json, status, missing_reason
        )
        VALUES (
            'snap-instrumentation-gap', 'instrumentation-gap', '40-65',
            ?, '[]', '[]', 'missing', 'instrumentation_gap'
        )
        """,
        [now],
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["evidence"]["quote_snapshots_missing_unexplained"] == 1
    assert body["evidence"]["quote_snapshots_missing_by_reason"] == {
        "instrumentation_gap": 1
    }


def test_local_locks_and_external_approvals_allow_only_manual_test_status(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    now = datetime.now(timezone.utc)
    _insert_continuous_scheduler_runs(db, now)
    _insert_complete_dry_run_journal(db, now)
    _insert_complete_resolved_execution_evidence(db, now)
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")
    monkeypatch.setenv("GEMINI_READINESS_REVIEW_APPROVED", "true")
    monkeypatch.setenv("EXECUTION_MODE", "AUTO")
    monkeypatch.setattr(
        "backend.routes.trading_readiness.executor.is_live_execution_available",
        lambda: True,
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["real_money_status"] == "APPROVED_TEST"
    assert body["approved_mode"] == "ultra_conservative_execution_test"
    assert body["live_trading_allowed"] is False
    assert body["execution"]["auto_order_placement_enabled"] is False
    assert body["warnings"] == [
        "APPROVED_TEST permits only manual ultra-conservative execution testing; automated order placement remains disabled."
    ]
