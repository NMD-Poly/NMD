"""Integration coverage for paper trading endpoints."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.data.polymarket import PolymarketMarket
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
    assert payload["results"] == []
    assert "market not found: missing-market" in caplog.text
