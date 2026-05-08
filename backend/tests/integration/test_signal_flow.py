"""End-to-end integration tests for POST /api/signals (STRATEGY.md §5).

Verifies the new payload — fees, gamma factor, OBI/VAMP, polymarket deep link,
blocked reasons — exactly as the frontend will see them. CLOB orderbook is
mocked at the http layer so the test is hermetic.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.data.clob import BookLevel, OrderBook
from backend.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


class TestSignalsBasic:
    def test_basic_yes_signal_no_token(self, client):
        """Without token_id the response carries fee + gamma but no microstructure."""
        resp = client.post("/api/signals", json={
            "p_model": 0.62,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 168,
        })
        assert resp.status_code == 200
        body = resp.json()

        assert body["direction"] == "YES"
        assert body["edge"] == pytest.approx(0.12, abs=1e-4)
        # fee at p=0.5 is 0.018
        assert body["fee"] == pytest.approx(0.018, abs=1e-4)
        # net edge = 0.12 - 0.018 = 0.102
        assert body["net_edge"] == pytest.approx(0.102, abs=1e-4)
        # ev_roi_net = 0.102 / 0.5 = 0.204
        assert body["ev_roi_net"] == pytest.approx(0.204, abs=1e-4)
        # gamma factor = 1.0 (initial == current horizon)
        assert body["gamma_factor"] == 1.0
        assert body["size_final"] == body["recommended_size"]
        assert body["microstructure"] is None
        assert body["polymarket_url"] is None
        assert body["blocked_reason"] is None

    def test_gamma_decay_applied(self, client):
        """initial=168h, remaining=42h → gamma factor 0.5, size halved."""
        resp = client.post("/api/signals", json={
            "p_model": 0.62,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 42,
            "initial_horizon_hours": 168,
        })
        body = resp.json()
        assert body["gamma_factor"] == pytest.approx(0.5, abs=1e-4)
        assert body["size_final"] == pytest.approx(body["recommended_size"] * 0.5, abs=0.01)

    def test_polymarket_url_from_slug(self, client):
        resp = client.post("/api/signals", json={
            "p_model": 0.55,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 168,
            "market_slug": "will-musk-tweet-doge",
        })
        body = resp.json()
        assert body["polymarket_url"] == "https://polymarket.com/event/will-musk-tweet-doge"

    def test_polymarket_url_from_market_id_fallback(self, client):
        resp = client.post("/api/signals", json={
            "p_model": 0.55,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 168,
            "market_id": "0xabc123",
        })
        body = resp.json()
        assert body["polymarket_url"] == "https://polymarket.com/market/0xabc123"

    def test_invalid_probability_returns_422(self, client):
        resp = client.post("/api/signals", json={
            "p_model": 1.5,
            "p_market": 0.5,
            "bankroll": 1000,
            "horizon_hours": 168,
        })
        assert resp.status_code == 422


class TestSignalsWithBook:
    """token_id triggers book fetch; we mock fetch_book to control the book."""

    def _mock_fetch(self, book: OrderBook):
        async def _fake(_token_id: str) -> OrderBook:
            return book
        return _fake

    def test_thick_book_passes_through(self, client):
        book = OrderBook(
            token_id="t1",
            bids=[BookLevel(0.49, 500)],
            asks=[BookLevel(0.51, 500)],
        )
        with patch("backend.routes.signals.fetch_book", side_effect=self._mock_fetch(book)):
            resp = client.post("/api/signals", json={
                "p_model": 0.62,
                "p_market": 0.50,
                "bankroll": 1000,
                "horizon_hours": 168,
                "token_id": "t1",
            })
        body = resp.json()
        assert body["direction"] == "YES"
        m = body["microstructure"]
        assert m is not None
        assert m["obi"] == pytest.approx(0.0, abs=1e-6)
        assert m["vamp"] == pytest.approx(0.5, abs=1e-6)
        assert m["is_thin"] is False
        # slippage = ask - vamp = 0.01
        assert m["slippage"] == pytest.approx(0.01, abs=1e-6)
        assert body["blocked_reason"] is None

    def test_thin_book_blocks(self, client):
        # bid_usd = 0.49 * 5 = 2.45; ask_usd = 0.51 * 5 = 2.55 → both < $50
        book = OrderBook(
            token_id="t1",
            bids=[BookLevel(0.49, 5)],
            asks=[BookLevel(0.51, 5)],
        )
        with patch("backend.routes.signals.fetch_book", side_effect=self._mock_fetch(book)):
            resp = client.post("/api/signals", json={
                "p_model": 0.62,
                "p_market": 0.50,
                "bankroll": 1000,
                "horizon_hours": 168,
                "token_id": "t1",
            })
        body = resp.json()
        assert body["blocked_reason"] == "BOOK_TOO_THIN"
        assert body["direction"] == "NONE"

    def test_book_fetch_failure_does_not_500(self, client):
        async def _boom(_token_id: str):
            raise RuntimeError("network down")

        with patch("backend.routes.signals.fetch_book", side_effect=_boom):
            resp = client.post("/api/signals", json={
                "p_model": 0.62,
                "p_market": 0.50,
                "bankroll": 1000,
                "horizon_hours": 168,
                "token_id": "t1",
            })
        # Even when CLOB is down we still produce the math-only signal.
        assert resp.status_code == 200
        assert resp.json()["microstructure"] is None
