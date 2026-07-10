"""Integration coverage for paper trading endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.data.polymarket import PolymarketMarket
from backend.db import (
    ensure_signal_history_table,
    ensure_signal_quote_snapshots_table,
    get_db,
    init_db,
)
from backend.main import app
from backend.routes.paper_trades import _parse_period_end_date, _parse_trade_bracket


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


def test_paper_trade_create_list_resolve_and_summary(client: TestClient) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-40-65",
            "bracket": "40-65",
            "tweets_so_far": 42,
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["id"]
    assert created["status"] == "open"
    assert created["strategy_id"] == "count_signal_hold_to_resolution"
    assert created["entry_reason"] is None
    assert created["exit_status"] == "open"
    assert created["exit_reason"] is None
    assert created["exit_price"] is None
    assert created["exit_signal_recorded_at"] is None
    assert created["exit_quote_snapshot_id"] is None
    assert created["exit_recorded_at"] is None
    assert created["round_trip_pnl"] is None
    assert created["tweets_so_far"] == 42
    assert created["bankroll_before"] == pytest.approx(1000.0)

    list_resp = client.get("/api/paper-trades", params={"status": "open"})
    assert list_resp.status_code == 200
    assert [trade["id"] for trade in list_resp.json()] == [created["id"]]
    assert list_resp.json()[0]["tweets_so_far"] == 42
    assert list_resp.json()[0]["strategy_id"] == "count_signal_hold_to_resolution"
    assert list_resp.json()[0]["exit_status"] == "open"

    summary_resp = client.get("/api/paper-trades/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["paper_bankroll"] == pytest.approx(900.0)
    assert summary["open_stakes"] == pytest.approx(100.0)
    assert summary["expected_bankroll"] == pytest.approx(900.0)
    assert summary["bankroll_delta"] == pytest.approx(0.0)
    assert summary["bankroll_reconciled"] is True
    assert summary["open_count"] == 1
    assert summary["resolved_count"] == 0
    assert summary["win_rate"] is None

    resolve_resp = client.post(
        f"/api/paper-trades/{created['id']}/resolve",
        json={"resolved_yes": True},
    )
    assert resolve_resp.status_code == 200
    resolved = resolve_resp.json()
    assert resolved["status"] == "resolved"
    assert resolved["resolved_yes"] is True
    assert resolved["actual_bracket"] == "40-65"
    assert resolved["pnl"] == pytest.approx(100.0)

    final_summary_resp = client.get("/api/paper-trades/summary")
    assert final_summary_resp.status_code == 200
    final_summary = final_summary_resp.json()
    assert final_summary["paper_bankroll"] == pytest.approx(1100.0)
    assert final_summary["total_pnl"] == pytest.approx(100.0)
    assert final_summary["open_stakes"] == pytest.approx(0.0)
    assert final_summary["expected_bankroll"] == pytest.approx(1100.0)
    assert final_summary["bankroll_delta"] == pytest.approx(0.0)
    assert final_summary["bankroll_reconciled"] is True
    assert final_summary["open_count"] == 0
    assert final_summary["resolved_count"] == 1
    assert final_summary["win_rate"] == pytest.approx(1.0)


def test_paper_trade_create_and_list_preserve_manual_fill_metadata(
    client: TestClient,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-fill-create",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 50.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
            "manual_opened_at": "2026-06-24T18:00:00Z",
            "intended_size": 50.0,
            "fill_status": "opened",
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["manual_opened_at"] == "2026-06-24T18:00:00Z"
    assert created["manual_submitted_at"] is None
    assert created["manual_filled_at"] is None
    assert created["intended_size"] == pytest.approx(50.0)
    assert created["filled_size"] is None
    assert created["actual_fill_price"] is None
    assert created["fill_status"] == "opened"
    assert created["fill_failure_reason"] is None

    list_resp = client.get("/api/paper-trades", params={"status": "open"})

    assert list_resp.status_code == 200
    listed = list_resp.json()[0]
    assert listed["id"] == created["id"]
    assert listed["manual_opened_at"] == "2026-06-24T18:00:00Z"
    assert listed["intended_size"] == pytest.approx(50.0)
    assert listed["fill_status"] == "opened"


def test_paper_trade_fill_update_records_fill_and_requires_no_fill_reason(
    client: TestClient,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-fill-update",
            "bracket": "80-99",
            "direction": "NO",
            "entry_price": 0.68,
            "size": 25.0,
            "p_model": 0.42,
            "p_market": 0.32,
            "kelly": 0.03,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    bad_no_fill_resp = client.patch(
        f"/api/paper-trades/{trade_id}/fill",
        json={"fill_status": "no_fill"},
    )
    assert bad_no_fill_resp.status_code == 400
    assert "fill_failure_reason" in bad_no_fill_resp.json()["detail"]

    filled_resp = client.patch(
        f"/api/paper-trades/{trade_id}/fill",
        json={
            "manual_opened_at": "2026-06-24T18:01:00Z",
            "manual_submitted_at": "2026-06-24T18:02:00Z",
            "manual_filled_at": "2026-06-24T18:02:30Z",
            "intended_size": 25.0,
            "filled_size": 24.5,
            "actual_fill_price": 0.69,
            "fill_status": "filled",
        },
    )
    assert filled_resp.status_code == 200
    filled = filled_resp.json()
    assert filled["manual_opened_at"] == "2026-06-24T18:01:00Z"
    assert filled["manual_submitted_at"] == "2026-06-24T18:02:00Z"
    assert filled["manual_filled_at"] == "2026-06-24T18:02:30Z"
    assert filled["intended_size"] == pytest.approx(25.0)
    assert filled["filled_size"] == pytest.approx(24.5)
    assert filled["actual_fill_price"] == pytest.approx(0.69)
    assert filled["fill_status"] == "filled"
    assert filled["fill_failure_reason"] is None

    summary_resp = client.get("/api/paper-trades/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["paper_bankroll"] == pytest.approx(975.0)


def test_partial_fill_update_only_changes_fields_in_payload(client: TestClient) -> None:
    signal_recorded_at = "2026-07-10T12:00:00+00:00"
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-fill-partial",
            "event_slug": "musk-tweets-july-10-july-17",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 10.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "signal_recorded_at": signal_recorded_at,
            "quote_snapshot_id": "quote-fill-partial-1",
            "intended_size": 10.0,
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()

    patch_resp = client.patch(
        f"/api/paper-trades/{created['id']}/fill",
        json={
            "manual_opened_at": "2026-07-10T12:01:00Z",
            "fill_status": "opened",
        },
    )

    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["event_slug"] == "musk-tweets-july-10-july-17"
    assert patched["signal_recorded_at"].startswith("2026-07-10T12:00:00")
    assert patched["quote_snapshot_id"] == "quote-fill-partial-1"
    assert patched["manual_opened_at"] == "2026-07-10T12:01:00Z"
    assert patched["manual_submitted_at"] is None
    assert patched["manual_filled_at"] is None
    assert patched["intended_size"] == pytest.approx(10.0)
    assert patched["filled_size"] is None
    assert patched["actual_fill_price"] is None
    assert patched["fill_status"] == "opened"
    assert patched["fill_failure_reason"] is None

    db = app.dependency_overrides[get_db]()
    row = db.execute(
        """
        SELECT event_slug, signal_recorded_at, quote_snapshot_id,
               manual_opened_at, manual_submitted_at, manual_filled_at,
               intended_size, filled_size, actual_fill_price,
               fill_status, fill_failure_reason
        FROM paper_trades
        WHERE id = ?
        """,
        [created["id"]],
    ).fetchone()
    assert row is not None
    assert row[0] == "musk-tweets-july-10-july-17"
    assert row[1] == datetime.fromisoformat(signal_recorded_at)
    assert row[2] == "quote-fill-partial-1"
    assert row[3] == "2026-07-10T12:01:00Z"
    assert row[4] is None
    assert row[5] is None
    assert row[6] == pytest.approx(10.0)
    assert row[7] is None
    assert row[8] is None
    assert row[9] == "opened"
    assert row[10] is None


def test_paper_trade_links_to_signal_history_and_quote_snapshot(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    ensure_signal_history_table(db)
    ensure_signal_quote_snapshots_table(db)
    signal_recorded_at = "2026-06-24T18:10:00+00:00"
    quote_snapshot_id = "quote-snapshot-for-paper-trade"
    db.execute(
        """
        INSERT INTO signal_history (
            market_id, bracket, recorded_at, p_model, p_final, p_market,
            tweets_so_far, direction, edge, is_actionable
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            "linked-market",
            "40-65",
            signal_recorded_at,
            0.62,
            0.64,
            0.50,
            42,
            "YES",
            0.14,
            True,
        ],
    )
    db.execute(
        """
        INSERT INTO signal_quote_snapshots (
            id, market_id, bracket, token_id, side, signal_recorded_at,
            best_bid, best_ask, spread, slippage, bid_levels_json,
            ask_levels_json, status, missing_reason
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            quote_snapshot_id,
            "linked-market",
            "40-65",
            "token-yes",
            "YES",
            signal_recorded_at,
            0.49,
            0.51,
            0.02,
            0.01,
            '[{"price":0.49,"size":100.0}]',
            '[{"price":0.51,"size":90.0}]',
            "ok",
            None,
        ],
    )

    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "linked-market",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 10.0,
            "p_model": 0.62,
            "p_final": 0.64,
            "p_market": 0.5,
            "kelly": 0.08,
            "signal_recorded_at": signal_recorded_at,
            "quote_snapshot_id": quote_snapshot_id,
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["signal_recorded_at"].startswith("2026-06-24T18:10:00")
    assert created["quote_snapshot_id"] == quote_snapshot_id

    row = db.execute(
        """
        SELECT history.p_final, history.edge, quote.status, quote.best_bid, quote.best_ask
        FROM paper_trades AS trade
        LEFT JOIN signal_history AS history
          ON history.market_id = trade.market_id
         AND history.bracket = trade.bracket
         AND history.recorded_at = trade.signal_recorded_at
        LEFT JOIN signal_quote_snapshots AS quote
          ON quote.id = trade.quote_snapshot_id
        WHERE trade.id = ?
        """,
        [created["id"]],
    ).fetchone()
    assert row is not None
    assert row[0] == pytest.approx(0.64)
    assert row[1] == pytest.approx(0.14)
    assert row[2] == "ok"
    assert row[3] == pytest.approx(0.49)
    assert row[4] == pytest.approx(0.51)


def test_gap_repricing_strategy_and_exit_evidence_serialize_through_api(
    client: TestClient,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "gap-repricing-market",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.41,
            "size": 25.0,
            "p_model": 0.58,
            "p_final": 0.61,
            "p_market": 0.41,
            "kelly": 0.03,
            "strategy_id": "gap_repricing",
            "entry_reason": "gap_entry",
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["strategy_id"] == "gap_repricing"
    assert created["entry_reason"] == "gap_entry"
    assert created["exit_status"] == "open"
    assert created["round_trip_pnl"] is None

    db = app.dependency_overrides[get_db]()
    db.execute(
        """
        UPDATE paper_trades
        SET exit_status = ?,
            exit_reason = ?,
            exit_price = ?,
            exit_signal_recorded_at = ?,
            exit_quote_snapshot_id = ?,
            exit_recorded_at = ?,
            round_trip_pnl = ?
        WHERE id = ?
        """,
        [
            "closed",
            "profit_target",
            0.55,
            "2026-07-07T18:55:00+00:00",
            "exit-quote-gap-1",
            "2026-07-07T18:55:30+00:00",
            8.5366,
            created["id"],
        ],
    )

    list_resp = client.get("/api/paper-trades", params={"status": "open"})

    assert list_resp.status_code == 200
    listed = list_resp.json()[0]
    assert listed["strategy_id"] == "gap_repricing"
    assert listed["entry_reason"] == "gap_entry"
    assert listed["exit_status"] == "closed"
    assert listed["exit_reason"] == "profit_target"
    assert listed["exit_price"] == pytest.approx(0.55)
    assert listed["exit_signal_recorded_at"].startswith("2026-07-07T18:55:00")
    assert listed["exit_quote_snapshot_id"] == "exit-quote-gap-1"
    assert listed["exit_recorded_at"].startswith("2026-07-07T18:55:30")
    assert listed["round_trip_pnl"] == pytest.approx(8.5366)


def test_paper_trade_persists_nonzero_tweets_so_far_in_db(
    client: TestClient,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-tweets-so-far-db-check",
            "bracket": "80-99",
            "tweets_so_far": 123,
            "direction": "YES",
            "entry_price": 0.41,
            "size": 25.0,
            "p_model": 0.58,
            "p_market": 0.41,
            "kelly": 0.03,
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["tweets_so_far"] == 123

    db = app.dependency_overrides[get_db]()
    row = db.execute(
        "SELECT tweets_so_far FROM paper_trades WHERE id = ?",
        [created["id"]],
    ).fetchone()
    assert row is not None
    assert row[0] == 123


def test_no_paper_trade_uses_no_entry_price_for_pnl(client: TestClient) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-no-100-plus",
            "bracket": "100+",
            "direction": "NO",
            "entry_price": 0.75,
            "size": 75.0,
            "p_model": 0.20,
            "p_market": 0.25,
            "kelly": 0.04,
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["direction"] == "NO"
    assert created["entry_price"] == pytest.approx(0.75)

    resolve_resp = client.post(
        f"/api/paper-trades/{created['id']}/resolve",
        json={"resolved_yes": False},
    )
    assert resolve_resp.status_code == 200
    resolved = resolve_resp.json()
    assert resolved["resolved_yes"] is False
    assert resolved["pnl"] == pytest.approx(25.0)

    summary_resp = client.get("/api/paper-trades/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["paper_bankroll"] == pytest.approx(1025.0)


def test_paper_summary_reports_bankroll_reconciliation_delta(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    db.execute(
        "UPDATE paper_config SET value = ? WHERE key = ?",
        ["777.0", "paper_bankroll"],
    )

    summary_resp = client.get("/api/paper-trades/summary")

    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["paper_bankroll"] == pytest.approx(777.0)
    assert summary["expected_bankroll"] == pytest.approx(1000.0)
    assert summary["bankroll_delta"] == pytest.approx(-223.0)
    assert summary["bankroll_reconciled"] is False


def test_paper_summary_reports_expired_open_and_duplicate_groups(
    client: TestClient,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "duplicate-open-market",
            "bracket": "180-199",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 10.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
            "market_close_date": "2020-01-02T16:00:00Z",
        },
    )
    assert create_resp.status_code == 200

    db = app.dependency_overrides[get_db]()
    db.execute(
        """
        INSERT INTO paper_trades (
            id, market_id, bracket, direction, entry_price, size,
            p_model, p_market, kelly, bankroll_before, created_at,
            status, question, period_label, market_close_date
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?, ?, ?, ?)
        """,
        [
            "duplicate-open-row",
            "duplicate-open-market",
            "180-199",
            "YES",
            0.5,
            11.0,
            0.62,
            0.5,
            0.08,
            990.0,
            "open",
            "Duplicate test",
            "January 1 - January 2, 2020",
            "2020-01-02T16:00:00Z",
        ],
    )

    summary_resp = client.get("/api/paper-trades/summary")

    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["expired_open_count"] == 2
    assert summary["duplicate_open_group_count"] == 1
    assert summary["duplicate_open_trade_count"] == 2
    assert summary["duplicate_open_groups"] == [
        {
            "market_id": "duplicate-open-market",
            "direction": "YES",
            "strategy_id": "count_signal_hold_to_resolution",
            "open_count": 2,
        }
    ]


def test_paper_trade_rejects_duplicate_open_market_direction_strategy(
    client: TestClient,
) -> None:
    payload = {
        "market_id": "one-open-position-market",
        "bracket": "140-159",
        "direction": "NO",
        "entry_price": 0.6,
        "size": 10.0,
        "p_model": 0.2,
        "p_market": 0.4,
        "kelly": 0.02,
    }
    first_resp = client.post("/api/paper-trades", json=payload)
    assert first_resp.status_code == 200

    repricing_resp = client.post(
        "/api/paper-trades",
        json={
            **payload,
            "strategy_id": "gap_repricing",
            "entry_reason": "gap_entry",
        },
    )
    assert repricing_resp.status_code == 200

    summary_resp = client.get("/api/paper-trades/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["duplicate_open_group_count"] == 0

    duplicate_resp = client.post(
        "/api/paper-trades",
        json={
            **payload,
            "strategy_id": "gap_repricing",
            "entry_reason": "gap_entry",
        },
    )

    assert duplicate_resp.status_code == 400
    assert duplicate_resp.json()["detail"] == (
        "open paper trade already exists for this market, direction, and strategy"
    )


def test_manual_resolve_propagates_actual_bracket_to_period_losses(
    client: TestClient,
) -> None:
    period_label = "January 1 – January 2, 2020"
    loser_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "manual-loser-market",
            "bracket": "260-279",
            "period_label": period_label,
            "direction": "YES",
            "entry_price": 0.4,
            "size": 50.0,
            "p_model": 0.2,
            "p_market": 0.4,
            "kelly": None,
        },
    )
    winner_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "manual-winner-market",
            "bracket": "140-159",
            "period_label": period_label,
            "direction": "YES",
            "entry_price": 0.5,
            "size": 50.0,
            "p_model": 0.7,
            "p_market": 0.5,
            "kelly": 0.1,
        },
    )
    assert loser_resp.status_code == 200
    assert winner_resp.status_code == 200
    loser_id = loser_resp.json()["id"]
    winner_id = winner_resp.json()["id"]

    loser_resolve_resp = client.post(
        f"/api/paper-trades/{loser_id}/resolve",
        json={"resolved_yes": False},
    )
    assert loser_resolve_resp.status_code == 200
    assert loser_resolve_resp.json()["actual_bracket"] is None

    winner_resolve_resp = client.post(
        f"/api/paper-trades/{winner_id}/resolve",
        json={"resolved_yes": True},
    )
    assert winner_resolve_resp.status_code == 200
    assert winner_resolve_resp.json()["actual_bracket"] == "140-159"

    resolved_resp = client.get("/api/paper-trades", params={"status": "resolved"})
    assert resolved_resp.status_code == 200
    resolved_by_id = {trade["id"]: trade for trade in resolved_resp.json()}
    assert resolved_by_id[loser_id]["actual_bracket"] == "140-159"
    assert resolved_by_id[winner_id]["actual_bracket"] == "140-159"

    unresolve_resp = client.post(f"/api/paper-trades/{winner_id}/unresolve")
    assert unresolve_resp.status_code == 200
    assert unresolve_resp.json()["actual_bracket"] is None


def test_paper_trade_rejects_size_above_bankroll(client: TestClient) -> None:
    resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-too-large",
            "bracket": "100+",
            "direction": "NO",
            "entry_price": 0.25,
            "size": 1001.0,
            "p_model": 0.2,
            "p_market": 0.25,
            "kelly": None,
        },
    )

    assert resp.status_code == 400


def test_delete_open_paper_trade_returns_stake_to_bankroll(client: TestClient) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "delete-open-market",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    before_delete = client.get("/api/paper-trades/summary").json()
    assert before_delete["paper_bankroll"] == pytest.approx(900.0)

    delete_resp = client.delete(f"/api/paper-trades/{trade_id}")

    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"deleted": True, "trade_id": trade_id}
    after_delete = client.get("/api/paper-trades/summary").json()
    assert after_delete["paper_bankroll"] == pytest.approx(1000.0)
    assert after_delete["open_count"] == 0
    assert client.get("/api/paper-trades").json() == []


def test_delete_resolved_paper_trade_rolls_back_realized_pnl(
    client: TestClient,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "delete-resolved-market",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]
    resolve_resp = client.post(
        f"/api/paper-trades/{trade_id}/resolve",
        json={"resolved_yes": True},
    )
    assert resolve_resp.status_code == 200
    before_delete = client.get("/api/paper-trades/summary").json()
    assert before_delete["paper_bankroll"] == pytest.approx(1100.0)

    delete_resp = client.delete(f"/api/paper-trades/{trade_id}")

    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"deleted": True, "trade_id": trade_id}
    after_delete = client.get("/api/paper-trades/summary").json()
    assert after_delete["paper_bankroll"] == pytest.approx(1000.0)
    assert after_delete["total_pnl"] == pytest.approx(0.0)
    assert after_delete["open_stakes"] == pytest.approx(0.0)
    assert after_delete["expected_bankroll"] == pytest.approx(1000.0)
    assert after_delete["bankroll_delta"] == pytest.approx(0.0)
    assert after_delete["bankroll_reconciled"] is True
    assert after_delete["resolved_count"] == 0
    assert client.get("/api/paper-trades").json() == []


def test_delete_missing_paper_trade_returns_404(client: TestClient) -> None:
    resp = client.delete("/api/paper-trades/not-found")

    assert resp.status_code == 404


def test_auto_resolve_uses_gamma_resolved_winner(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "gamma-resolved-market",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "gamma-resolved-market"
        return PolymarketMarket(
            id=market_id,
            question="Will Elon Musk post 40-65 times?",
            yes_price=0.03,
            no_price=0.97,
            volume=1000.0,
            volume_24h=50.0,
            close_date="2099-01-01T00:00:00Z",
            resolved=True,
            winner="YES",
        )

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 1
    assert payload["skipped_count"] == 0
    assert payload["results"] == [
        {
            "trade_id": trade_id,
            "resolved_yes": True,
            "pnl": pytest.approx(100.0),
        }
    ]


def test_auto_resolve_dry_run_previews_without_mutating_trades(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "dry-run-resolved-market",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "dry-run-resolved-market"
        return PolymarketMarket(
            id=market_id,
            question="Will Elon Musk post 40-65 times?",
            yes_price=0.03,
            no_price=0.97,
            volume=1000.0,
            volume_24h=50.0,
            close_date="2099-01-01T00:00:00Z",
            resolved=True,
            winner="YES",
        )

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve", params={"dry_run": True})

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["dry_run"] is True
    assert payload["resolved_count"] == 1
    assert payload["results"] == [
        {
            "trade_id": trade_id,
            "resolved_yes": True,
            "pnl": pytest.approx(100.0),
        }
    ]
    summary = client.get("/api/paper-trades/summary").json()
    assert summary["paper_bankroll"] == pytest.approx(900.0)
    assert summary["open_count"] == 1
    assert summary["resolved_count"] == 0
    open_trades = client.get("/api/paper-trades", params={"status": "open"}).json()
    assert [trade["id"] for trade in open_trades] == [trade_id]


def test_auto_resolve_logs_and_counts_missing_markets(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "missing-market",
            "bracket": "100+",
            "direction": "NO",
            "entry_price": 0.25,
            "size": 50.0,
            "p_model": 0.2,
            "p_market": 0.25,
            "kelly": None,
        },
    )
    assert create_resp.status_code == 200

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "missing-market"
        return None

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )

    with caplog.at_level("WARNING", logger="backend.routes.paper_trades"):
        auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 0
    assert payload["skipped_count"] == 1
    assert payload["voided_count"] == 0
    assert payload["results"] == []
    assert "market not found: missing-market" in caplog.text


def test_auto_resolve_voids_missing_market_after_stored_close_date(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "expired-archived-market",
            "bracket": "100+",
            "direction": "NO",
            "entry_price": 0.25,
            "size": 50.0,
            "p_model": 0.2,
            "p_market": 0.25,
            "kelly": None,
            "market_close_date": "2026-05-22T12:00:00Z",
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["market_close_date"] == "2026-05-22T12:00:00Z"
    trade_id = created["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "expired-archived-market"
        return None

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 1
    assert payload["skipped_count"] == 0
    assert payload["voided_count"] == 1
    assert payload["results"] == [
        {
            "trade_id": trade_id,
            "resolved_yes": None,
            "pnl": 0.0,
            "void": True,
        }
    ]


def test_auto_resolve_missing_monthly_market_uses_period_count(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "missing-monthly-market",
            "bracket": "800–839",
            "direction": "YES",
            "entry_price": 0.31,
            "size": 100.0,
            "p_model": 0.6,
            "p_market": 0.31,
            "kelly": 0.08,
            "period_label": "All of April 2026",
            "market_close_date": "2026-05-01T04:00:00Z",
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "missing-monthly-market"
        return None

    async def fake_fetch_tweet_count(*_args, **_kwargs) -> int:
        return 829

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )
    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_tweet_count",
        fake_fetch_tweet_count,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")
    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 1
    assert payload["skipped_count"] == 0
    assert payload["voided_count"] == 0
    assert payload["results"] == [
        {
            "trade_id": trade_id,
            "resolved_yes": True,
            "pnl": pytest.approx(222.5806, abs=1e-4),
        }
    ]
    assert any(
        item.get("reason") == "fallback_missing_market_month_count"
        for item in payload["debug"]
    )

    resolved = client.get("/api/paper-trades", params={"status": "resolved"})
    assert resolved.status_code == 200
    resolved_by_id = {trade["id"]: trade for trade in resolved.json()}
    assert resolved_by_id[trade_id]["resolved_yes"] is True
    assert resolved_by_id[trade_id]["tweets_so_far"] == 829
    assert resolved_by_id[trade_id]["resolved_count"] == 829
    assert resolved_by_id[trade_id]["resolved_count_source"] == "xtracker_period_count"
    resolved_count_recorded_at = resolved_by_id[trade_id]["resolved_count_recorded_at"]
    assert resolved_count_recorded_at is not None
    assert datetime.fromisoformat(resolved_count_recorded_at).tzinfo is not None


def test_parse_period_end_date_from_label() -> None:
    parsed = _parse_period_end_date("May 15 – May 22, 2026")

    assert parsed is not None
    assert parsed.isoformat() == "2026-05-22T00:00:00+00:00"


def test_parse_period_end_date_from_all_of_month_label() -> None:
    parsed = _parse_period_end_date("All of May 2026")

    assert parsed is not None
    assert parsed.isoformat() == "2026-05-31T00:00:00+00:00"


def test_parse_trade_bracket_supports_canonical_less_than_key() -> None:
    assert _parse_trade_bracket("<40") == (0, 39)


def test_auto_resolve_uses_period_label_when_gamma_close_date_is_future(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "period-ended-market",
            "bracket": "40-65",
            "period_label": "January 1 – January 2, 2020",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "period-ended-market"
        return PolymarketMarket(
            id=market_id,
            question="Will Elon Musk post 40-65 times?",
            yes_price=0.99,
            no_price=0.01,
            volume=1000.0,
            volume_24h=50.0,
            close_date="2099-01-01T00:00:00Z",
            resolved=False,
            winner=None,
        )

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 1
    assert payload["skipped_count"] == 0
    assert payload["voided_count"] == 0
    assert payload["results"] == [
        {
            "trade_id": trade_id,
            "resolved_yes": True,
            "pnl": pytest.approx(100.0),
        }
    ]
    assert payload["debug"] == [
        {
            "market_id": "period-ended-market",
            "trade_id": trade_id,
            "reason": "fallback_period_end",
            "close_date_api": "2099-01-01T00:00:00+00:00",
            "period_end": "2020-01-02T00:00:00+00:00",
            "period_label": "January 1 – January 2, 2020",
        }
    ]


def test_auto_resolve_treats_mismatched_market_response_as_missing(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "expected-market-id",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    async def fake_fetch_market_by_id(_market_id: str) -> PolymarketMarket | None:
        return PolymarketMarket(
            id="different-market-id",
            question="Wrong market",
            yes_price=0.99,
            no_price=0.01,
            volume=1000.0,
            volume_24h=50.0,
            close_date="2099-01-01T00:00:00Z",
            resolved=True,
            winner="YES",
        )

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")
    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 0
    assert payload["skipped_count"] == 1
    assert payload["voided_count"] == 0

    open_resp = client.get("/api/paper-trades", params={"status": "open"})
    assert open_resp.status_code == 200
    open_trades = open_resp.json()
    assert len(open_trades) == 1
    assert open_trades[0]["id"] == trade_id


def test_auto_resolve_propagates_actual_bracket_to_period_losses(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    period_label = "January 1 – January 2, 2020"
    winner_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "auto-winner-market",
            "bracket": "140-159",
            "period_label": period_label,
            "direction": "YES",
            "entry_price": 0.5,
            "size": 50.0,
            "p_model": 0.7,
            "p_market": 0.5,
            "kelly": 0.1,
        },
    )
    loser_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "auto-loser-market",
            "bracket": "260-279",
            "period_label": period_label,
            "direction": "YES",
            "entry_price": 0.4,
            "size": 50.0,
            "p_model": 0.2,
            "p_market": 0.4,
            "kelly": None,
        },
    )
    assert winner_resp.status_code == 200
    assert loser_resp.status_code == 200
    winner_id = winner_resp.json()["id"]
    loser_id = loser_resp.json()["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        yes_price = 0.99 if market_id == "auto-winner-market" else 0.01
        return PolymarketMarket(
            id=market_id,
            question=f"Will Elon Musk post {market_id} times?",
            yes_price=yes_price,
            no_price=1.0 - yes_price,
            volume=1000.0,
            volume_24h=50.0,
            close_date="2099-01-01T00:00:00Z",
            resolved=False,
            winner=None,
        )

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 2
    assert payload["skipped_count"] == 0

    resolved_resp = client.get("/api/paper-trades", params={"status": "resolved"})
    assert resolved_resp.status_code == 200
    resolved_by_id = {trade["id"]: trade for trade in resolved_resp.json()}
    assert resolved_by_id[winner_id]["actual_bracket"] == "140-159"
    assert resolved_by_id[loser_id]["actual_bracket"] == "140-159"


def test_auto_resolve_uses_event_actual_when_all_local_trades_lose(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    period_label = "May 22 - May 29, 2026"
    event_slug = "elon-musk-of-tweets-may-22-may-29"
    trade_ids: list[str] = []

    for market_id, bracket in [
        ("local-loser-160-179", "160-179"),
        ("local-loser-220-239", "220-239"),
    ]:
        create_resp = client.post(
            "/api/paper-trades",
            json={
                "market_id": market_id,
                "event_slug": event_slug,
                "bracket": bracket,
                "period_label": period_label,
                "direction": "YES",
                "entry_price": 0.4,
                "size": 25.0,
                "p_model": 0.2,
                "p_market": 0.4,
                "kelly": None,
            },
        )
        assert create_resp.status_code == 200
        assert create_resp.json()["event_slug"] == event_slug
        trade_ids.append(create_resp.json()["id"])

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        return PolymarketMarket(
            id=market_id,
            question=f"Will Elon Musk post {market_id} times?",
            yes_price=0.01,
            no_price=0.99,
            volume=1000.0,
            volume_24h=50.0,
            close_date="2026-05-29T16:00:00Z",
            slug=event_slug,
            resolved=True,
            winner="NO",
        )

    async def fake_fetch_event_actual_bracket(slug: str) -> str | None:
        assert slug == event_slug
        return "180-199"

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )
    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_event_actual_bracket",
        fake_fetch_event_actual_bracket,
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 2
    assert payload["skipped_count"] == 0

    resolved_resp = client.get("/api/paper-trades", params={"status": "resolved"})
    assert resolved_resp.status_code == 200
    resolved_by_id = {trade["id"]: trade for trade in resolved_resp.json()}
    for trade_id in trade_ids:
        assert resolved_by_id[trade_id]["resolved_yes"] is False
        assert resolved_by_id[trade_id]["actual_bracket"] == "180-199"


def test_auto_resolve_skips_period_label_inside_grace_window(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "period-grace-market",
            "bracket": "40-65",
            "period_label": "January 1 – January 2, 2020",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 100.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "period-grace-market"
        return PolymarketMarket(
            id=market_id,
            question="Will Elon Musk post 40-65 times?",
            yes_price=0.99,
            no_price=0.01,
            volume=1000.0,
            volume_24h=50.0,
            close_date="2099-01-01T00:00:00Z",
            resolved=False,
            winner=None,
        )

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )
    monkeypatch.setattr(
        "backend.routes.paper_trades.AUTO_RESOLVE_PERIOD_GRACE",
        timedelta(days=36500),
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 0
    assert payload["skipped_count"] == 1
    assert payload["results"] == []
    assert payload["debug"] == [
        {
            "market_id": "period-grace-market",
            "trade_id": trade_id,
            "reason": "period_end_grace",
            "close_date_api": "2099-01-01T00:00:00+00:00",
            "period_end": "2020-01-02T00:00:00+00:00",
            "period_label": "January 1 – January 2, 2020",
        }
    ]


def test_auto_resolve_voids_stale_missing_markets(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "stale-missing-market",
            "bracket": "100+",
            "direction": "NO",
            "entry_price": 0.25,
            "size": 50.0,
            "p_model": 0.2,
            "p_market": 0.25,
            "kelly": None,
        },
    )
    assert create_resp.status_code == 200
    trade_id = create_resp.json()["id"]

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "stale-missing-market"
        return None

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )
    monkeypatch.setattr(
        "backend.routes.paper_trades.VOID_MISSING_MARKET_AFTER",
        timedelta(0),
    )

    auto_resp = client.post("/api/paper-trades/auto-resolve")

    assert auto_resp.status_code == 200
    payload = auto_resp.json()
    assert payload["resolved_count"] == 1
    assert payload["skipped_count"] == 0
    assert payload["voided_count"] == 1
    assert payload["results"] == [
        {
            "trade_id": trade_id,
            "resolved_yes": None,
            "pnl": 0.0,
            "void": True,
        }
    ]

    resolved_resp = client.get("/api/paper-trades", params={"status": "resolved"})
    assert resolved_resp.status_code == 200
    resolved = resolved_resp.json()
    assert len(resolved) == 1
    assert resolved[0]["id"] == trade_id
    assert resolved[0]["resolved_yes"] is None
    assert resolved[0]["pnl"] == pytest.approx(0.0)

    summary_resp = client.get("/api/paper-trades/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["paper_bankroll"] == pytest.approx(1000.0)
    assert summary["open_count"] == 0
    assert summary["resolved_count"] == 1
    assert summary["void_count"] == 1
    assert summary["settled_count"] == 0
    assert summary["wins"] == 0
    assert summary["losses"] == 0
    assert summary["win_rate"] is None


def test_paper_summary_win_rate_excludes_voided_trades(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    winner_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "winner-market",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 50.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "kelly": 0.08,
        },
    )
    void_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "void-market",
            "bracket": "100+",
            "direction": "NO",
            "entry_price": 0.25,
            "size": 50.0,
            "p_model": 0.2,
            "p_market": 0.25,
            "kelly": None,
        },
    )
    assert winner_resp.status_code == 200
    assert void_resp.status_code == 200
    winner_id = winner_resp.json()["id"]
    void_id = void_resp.json()["id"]

    resolve_resp = client.post(
        f"/api/paper-trades/{winner_id}/resolve",
        json={"resolved_yes": True},
    )
    assert resolve_resp.status_code == 200

    async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
        assert market_id == "void-market"
        return None

    monkeypatch.setattr(
        "backend.routes.paper_trades.fetch_market_by_id",
        fake_fetch_market_by_id,
    )
    monkeypatch.setattr(
        "backend.routes.paper_trades.VOID_MISSING_MARKET_AFTER",
        timedelta(0),
    )
    auto_resp = client.post("/api/paper-trades/auto-resolve")
    assert auto_resp.status_code == 200
    assert auto_resp.json()["voided_count"] == 1
    assert auto_resp.json()["results"][0]["trade_id"] == void_id

    summary_resp = client.get("/api/paper-trades/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["resolved_count"] == 2
    assert summary["settled_count"] == 1
    assert summary["void_count"] == 1
    assert summary["wins"] == 1
    assert summary["losses"] == 0
    assert summary["win_rate"] == pytest.approx(1.0)
