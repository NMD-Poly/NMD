"""Integration coverage for decision logging and summary retrieval."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.db import get_db
from backend.main import app


@pytest.fixture
def client() -> TestClient:
    db = duckdb.connect(":memory:")

    def override_get_db() -> duckdb.DuckDBPyConnection:
        return db

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_post_decision_is_saved_and_returned_in_summary(client: TestClient) -> None:
    payload = {
        "market_id": "musk-10-20",
        "question": "Will Elon Musk post 10-20 times?",
        "direction": "BUY",
        "p_model": 0.61,
        "p_market": 0.42,
        "decision": "BUY",
    }

    post_resp = client.post("/api/decisions", json=payload)
    assert post_resp.status_code == 200
    decision_id = post_resp.json()["id"]

    summary_resp = client.get("/api/decisions/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()

    assert summary["total_buys"] == 1
    assert len(summary["recent_decisions"]) == 1
    record = summary["recent_decisions"][0]
    assert record["id"] == decision_id
    assert record["market_id"] == payload["market_id"]
    assert record["direction"] == "BUY"
    assert record["decision"] == "BUY"
    assert record["p_model"] == pytest.approx(payload["p_model"])
    assert record["p_market"] == pytest.approx(payload["p_market"])


def test_decision_rejects_invalid_probability(client: TestClient) -> None:
    resp = client.post("/api/decisions", json={
        "market_id": "bad-probability",
        "direction": "SKIP",
        "p_model": 0.5,
        "p_market": None,
        "decision": "SKIP",
    })

    assert resp.status_code == 422
