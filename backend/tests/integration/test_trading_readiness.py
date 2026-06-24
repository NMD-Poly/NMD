"""Integration coverage for guarded live-trading readiness gates."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.db import get_db, init_db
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


def _insert_go_paper_evidence(db: duckdb.DuckDBPyConnection, count: int = 60) -> None:
    paper_trades._ensure_tables(db)
    for index in range(count):
        db.execute(
            """
            INSERT INTO paper_trades (
                id, market_id, bracket, direction, entry_price, size,
                p_model, p_final, p_market, kelly, bankroll_before,
                status, resolved_yes, pnl
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                f"trade-{index}",
                f"market-{index}",
                "40-65",
                "YES",
                0.5,
                10.0,
                0.7,
                0.9,
                0.4,
                0.02,
                1000.0,
                "resolved",
                True,
                20.0,
            ],
        )


def test_trading_readiness_blocks_live_trading_without_paper_evidence(
    client: TestClient,
) -> None:
    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["real_money_status"] == "BLOCKED"
    assert body["live_trading_allowed"] is False
    assert body["evidence"]["go_nogo"]["status"] == "INSUFFICIENT_DATA"
    assert body["approval"]["maksym_approval"] is False
    assert body["locks"]["process"]["status"] == "red"
    assert body["locks"]["system"]["status"] == "red"
    assert body["locks"]["evidence_a"]["status"] == "red"
    assert "process_lock_incomplete" in body["blocking_reasons"]


def test_trading_readiness_requires_explicit_approval_even_when_evidence_is_go(
    client: TestClient,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_go_paper_evidence(db)

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["live_trading_allowed"] is False
    assert body["evidence"]["go_nogo"]["status"] == "GO"
    assert body["approval"]["maksym_approval"] is False
    assert body["risk_limits"]["configured"] is False
    assert body["real_money_status"] == "BLOCKED"
    assert "maksym_approval_missing" in body["blocking_reasons"]


def test_trading_readiness_remains_blocked_after_go_evidence_and_maksym_approval(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_go_paper_evidence(db)
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["live_trading_allowed"] is False
    assert body["evidence"]["go_nogo"]["status"] == "GO"
    assert body["approval"]["maksym_approval"] is True
    assert body["approval"]["gemini_review"] is False
    assert body["risk_limits"]["configured"] is False
    assert body["real_money_status"] == "BLOCKED"
    assert "gemini_review_missing" in body["blocking_reasons"]


def test_trading_readiness_blocks_live_until_execution_mode_is_auto(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_go_paper_evidence(db)
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")
    monkeypatch.setenv("LIVE_MAX_POSITION_USD", "25")
    monkeypatch.setenv("LIVE_MAX_DAILY_LOSS_USD", "50")
    monkeypatch.setenv("LIVE_MAX_OPEN_EXPOSURE_USD", "100")
    monkeypatch.setenv("LIVE_MAX_POSITION_BANKROLL_FRACTION", "0.05")

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["live_trading_allowed"] is False
    assert body["evidence"]["go_nogo"]["status"] == "GO"
    assert body["approval"]["maksym_approval"] is True
    assert body["risk_limits"]["configured"] is True
    assert body["execution"]["mode"] == "MANUAL"
    assert body["execution"]["auto_mode"] is False
    assert body["execution"]["auto_order_placement_enabled"] is False
    assert "automated_order_placement_disabled" in body["safety"]["invariants"]


def test_trading_readiness_blocks_live_until_executor_is_implemented(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_go_paper_evidence(db)
    monkeypatch.setenv("EXECUTION_MODE", "AUTO")
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")
    monkeypatch.setenv("LIVE_MAX_POSITION_USD", "25")
    monkeypatch.setenv("LIVE_MAX_DAILY_LOSS_USD", "50")
    monkeypatch.setenv("LIVE_MAX_OPEN_EXPOSURE_USD", "100")
    monkeypatch.setenv("LIVE_MAX_POSITION_BANKROLL_FRACTION", "0.05")

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["live_trading_allowed"] is False
    assert body["execution"]["mode"] == "AUTO"
    assert body["execution"]["auto_mode"] is True
    assert body["execution"]["executor_available"] is False
    assert body["execution"]["auto_order_placement_enabled"] is False
    assert "automated_order_placement_disabled" in body["safety"]["invariants"]


def test_trading_readiness_never_allows_live_after_auto_executor_flags_clear(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = app.dependency_overrides[get_db]()
    _insert_go_paper_evidence(db)
    monkeypatch.setenv("EXECUTION_MODE", "AUTO")
    monkeypatch.setenv("LIVE_TRADING_APPROVED", "true")
    monkeypatch.setenv("LIVE_MAX_POSITION_USD", "25")
    monkeypatch.setenv("LIVE_MAX_DAILY_LOSS_USD", "50")
    monkeypatch.setenv("LIVE_MAX_OPEN_EXPOSURE_USD", "100")
    monkeypatch.setenv("LIVE_MAX_POSITION_BANKROLL_FRACTION", "0.05")
    monkeypatch.setattr(
        "backend.routes.trading_readiness.executor.is_live_execution_available",
        lambda: True,
    )

    resp = client.get("/api/admin/trading-readiness")

    assert resp.status_code == 200
    body = resp.json()
    assert body["live_trading_allowed"] is False
    assert body["execution"] == {
        "mode": "AUTO",
        "auto_mode": True,
        "executor_available": True,
        "auto_order_placement_enabled": False,
    }
    assert body["risk_limits"]["max_position_usd"] == 25.0
    assert body["risk_limits"]["max_daily_loss_usd"] == 50.0
    assert body["risk_limits"]["max_open_exposure_usd"] == 100.0
    assert body["risk_limits"]["max_position_bankroll_fraction"] == 0.05
    assert body["risk_limits"]["missing"] == []
    assert body["risk_limits"]["invalid"] == []
    assert body["real_money_status"] == "BLOCKED"
    assert "automated_order_placement_disabled" in body["safety"]["invariants"]
