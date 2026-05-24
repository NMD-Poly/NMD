"""Tests for Polymarket Gamma market parsing."""

import asyncio

from backend.data import polymarket
from backend.data.polymarket import _parse_market, fetch_market_by_id


def test_parse_market_reads_resolution_fields() -> None:
    market = _parse_market(
        {
            "conditionId": "0x123",
            "question": "Will Elon Musk post 40-65 times?",
            "outcomePrices": '["0.12", "0.88"]',
            "volume": "1000",
            "volume24hr": "25",
            "endDate": "2026-05-09T16:00:00Z",
            "resolved": "true",
            "winner": "yes",
        }
    )

    assert market is not None
    assert market.resolved is True
    assert market.winner == "YES"


def test_fetch_market_by_id_falls_back_to_closed_markets(
    monkeypatch,
) -> None:
    calls: list[dict] = []

    class FakeResponse:
        def __init__(self, payload: list[dict]) -> None:
            self.payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> list[dict]:
            return self.payload

    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, params: dict) -> FakeResponse:
            calls.append(params)
            if params.get("closed") == "true":
                return FakeResponse(
                    [
                        {
                            "conditionId": "0xclosed",
                            "question": "Will Elon Musk post 40-65 times?",
                            "outcomePrices": '["1", "0"]',
                            "endDate": "2026-05-09T16:00:00Z",
                            "resolved": True,
                            "winner": "YES",
                        }
                    ]
                )
            return FakeResponse([])

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    market = asyncio.run(fetch_market_by_id("0xclosed"))

    assert calls == [
        {"conditionId": "0xclosed", "limit": 1},
        {"conditionId": "0xclosed", "limit": 1, "closed": "true"},
    ]
    assert market is not None
    assert market.resolved is True
    assert market.winner == "YES"
