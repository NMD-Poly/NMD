"""Integration coverage for paper trading endpoints."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.db import get_db, init_db
from backend.main import app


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
    assert created["bankroll_before"] == pytest.approx(1000.0)

    list_resp = client.get("/api/paper-trades", params={"status": "open"})
    assert list_resp.status_code == 200
    assert [trade["id"] for trade in list_resp.json()] == [created["id"]]

    summary_resp = client.get("/api/paper-trades/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["paper_bankroll"] == pytest.approx(900.0)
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
    assert resolved["pnl"] == pytest.approx(100.0)

    final_summary_resp = client.get("/api/paper-trades/summary")
    assert final_summary_resp.status_code == 200
    final_summary = final_summary_resp.json()
    assert final_summary["paper_bankroll"] == pytest.approx(1100.0)
    assert final_summary["total_pnl"] == pytest.approx(100.0)
    assert final_summary["open_count"] == 0
    assert final_summary["resolved_count"] == 1
    assert final_summary["win_rate"] == pytest.approx(1.0)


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
