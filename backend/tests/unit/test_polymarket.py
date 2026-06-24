"""Tests for Polymarket Gamma market parsing."""

import asyncio
from datetime import datetime, timezone

import pytest

from backend.data import polymarket
from backend.data.polymarket import (
    _fetch_musk_markets_from_gamma,
    _parse_market,
    fetch_musk_markets,
    fetch_market_by_id,
)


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
            "feeSchedule": {"rate": 0.05, "exponent": 1},
            "bestBid": "0.41",
            "bestAsk": "0.44",
            "active": True,
            "closed": True,
            "acceptingOrders": False,
            "umaResolutionStatus": "resolved",
            "closedTime": "2026-05-08 20:00:00+00",
        }
    )

    assert market is not None
    assert market.resolved is True
    assert market.winner == "YES"
    assert market.fee_rate == 0.05
    assert market.fee_exponent == 1.0
    assert market.best_bid == 0.41
    assert market.best_ask == 0.44
    assert market.spread == pytest.approx(0.03, abs=1e-9)
    assert market.active is True
    assert market.closed is True
    assert market.accepting_orders is False
    assert market.uma_resolution_status == "resolved"
    assert market.closed_time == "2026-05-08 20:00:00+00"
    assert market.is_tradable is False


def test_parse_market_prefers_event_slug_from_market_payload() -> None:
    market = _parse_market(
        {
            "conditionId": "0x123",
            "question": "Will Elon Musk post 180-199 tweets from May 22 to May 29, 2026?",
            "outcomePrices": '["1", "0"]',
            "volume": "1000",
            "endDate": "2026-05-29T16:00:00Z",
            "slug": "elon-musk-of-tweets-may-22-may-29-180-199",
            "events": [
                {
                    "slug": "elon-musk-of-tweets-may-22-may-29",
                }
            ],
        }
    )

    assert market is not None
    assert market.slug == "elon-musk-of-tweets-may-22-may-29"
    assert market.polymarket_url == (
        "https://polymarket.com/event/elon-musk-of-tweets-may-22-may-29"
    )


@pytest.mark.parametrize(
    "outcome_prices",
    [
        None,
        "",
        "not-json",
        '["0.5"]',
        '["1.2", "-0.2"]',
    ],
)
def test_parse_market_rejects_missing_or_invalid_outcome_prices(
    outcome_prices: object,
) -> None:
    market = _parse_market(
        {
            "conditionId": "0xinvalid-price",
            "question": "Will Elon Musk post 40-65 times?",
            "outcomePrices": outcome_prices,
            "endDate": "2026-05-09T16:00:00Z",
        }
    )

    assert market is None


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
        {"condition_ids": "0xclosed", "limit": 100},
        {"condition_ids": "0xclosed", "limit": 100, "closed": "true"},
    ]
    assert market is not None
    assert market.resolved is True
    assert market.winner == "YES"


def test_fetch_market_by_id_ignores_unrelated_rows(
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
                            "conditionId": "0xunrelated-2",
                            "question": "Another unrelated market",
                            "outcomePrices": '["0.5", "0.5"]',
                            "endDate": "2026-05-09T16:00:00Z",
                        }
                    ]
                )
            return FakeResponse(
                [
                    {
                        "conditionId": "0xunrelated-1",
                        "question": "Unrelated market",
                        "outcomePrices": '["0.5", "0.5"]',
                        "endDate": "2026-05-09T16:00:00Z",
                    }
                ]
            )

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    market = asyncio.run(fetch_market_by_id("0xtarget"))

    assert calls == [
        {"condition_ids": "0xtarget", "limit": 100},
        {"condition_ids": "0xtarget", "limit": 100, "closed": "true"},
    ]
    assert market is None


def test_fetch_market_by_id_selects_matching_condition_id_not_first_row(
    monkeypatch,
) -> None:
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
            return FakeResponse(
                [
                    {
                        "conditionId": "0xother",
                        "question": "Unrelated first row",
                        "outcomePrices": '["0.01", "0.99"]',
                        "endDate": "2026-05-09T16:00:00Z",
                        "resolved": True,
                        "winner": "NO",
                    },
                    {
                        "conditionId": "0xtarget",
                        "question": "Target market row",
                        "outcomePrices": '["1", "0"]',
                        "endDate": "2026-05-09T16:00:00Z",
                        "resolved": True,
                        "winner": "YES",
                    },
                ]
            )

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    market = asyncio.run(fetch_market_by_id("0xtarget"))

    assert market is not None
    assert market.id == "0xtarget"
    assert market.winner == "YES"


def test_gamma_discovery_does_not_send_active_filter(monkeypatch) -> None:
    calls: list[dict] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> list[dict]:
            return [
                {
                    "slug": "elon-musk-tweets-june-2-9",
                    "startTime": "2999-06-02T16:00:00Z",
                    "active": False,
                    "markets": [
                        {
                            "conditionId": "0xfuture",
                            "question": "Will Elon Musk post 40-65 tweets from June 2 to June 9?",
                            "outcomePrices": '["0.42", "0.58"]',
                            "endDate": "2999-06-09T16:00:00Z",
                            "active": False,
                            "resolved": False,
                        },
                        {
                            "conditionId": "0xclosed",
                            "question": "Will Elon Musk post 65-80 tweets from June 2 to June 9?",
                            "outcomePrices": '["0", "1"]',
                            "endDate": "2000-06-09T16:00:00Z",
                            "resolved": False,
                        },
                        {
                            "conditionId": "0xresolved",
                            "question": "Will Elon Musk post 80-100 tweets from June 2 to June 9?",
                            "outcomePrices": '["1", "0"]',
                            "endDate": "2999-06-09T16:00:00Z",
                            "resolved": True,
                        }
                    ],
                }
            ]

    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, params: dict) -> FakeResponse:
            calls.append(params)
            return FakeResponse()

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    markets = asyncio.run(_fetch_musk_markets_from_gamma())

    assert calls == [
        {"closed": "false", "series_slug": "elon-tweets", "limit": 200},
        {"closed": "false", "tag": "Elon Musk", "limit": 200},
    ]
    assert all("active" not in params for params in calls)
    assert [market.id for market in markets] == ["0xfuture", "0xresolved"]
    assert markets[0].start_date == "2999-06-02T16:00:00Z"
    assert markets[1].is_tradable is False


def test_gamma_discovery_uses_series_fallback_when_tag_search_is_sparse(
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
            if params.get("series_slug") == "elon-tweets":
                return FakeResponse(
                    [
                        {
                            "slug": "elon-musk-tweets-june-9-16",
                            "startTime": "2999-06-09T16:00:00Z",
                            "markets": [
                                {
                                    "conditionId": "0xseries",
                                    "question": "Will Elon Musk post 65-89 tweets from June 9 to June 16?",
                                    "outcomePrices": '["0.25", "0.75"]',
                                    "endDate": "2999-06-16T16:00:00Z",
                                }
                            ],
                        }
                    ]
                )
            return FakeResponse([])

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    markets = asyncio.run(_fetch_musk_markets_from_gamma())

    assert calls == [
        {"closed": "false", "series_slug": "elon-tweets", "limit": 200},
        {"closed": "false", "tag": "Elon Musk", "limit": 200},
    ]
    assert [market.id for market in markets] == ["0xseries"]


def test_fetch_musk_markets_adds_open_xtracker_slugs_even_when_series_has_weeklies(
    monkeypatch,
) -> None:
    calls: list[tuple[str, dict | None]] = []

    def market_payload(condition_id: str, question: str, end_date: str) -> dict:
        return {
            "conditionId": condition_id,
            "question": question,
            "outcomePrices": '["0.42", "0.58"]',
            "endDate": end_date,
            "active": True,
            "closed": False,
            "acceptingOrders": True,
        }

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

        async def get(self, url: str, params: dict | None = None) -> FakeResponse:
            calls.append((url, params))

            if "xtracker.polymarket.com" in url:
                return FakeResponse(
                    [
                        {
                            "marketLink": (
                                "https://polymarket.com/event/"
                                "elon-musk-of-tweets-june-13-june-15"
                            ),
                            "endDate": "2999-06-15T15:59:59.000Z",
                        },
                        {
                            "marketLink": (
                                "https://polymarket.com/event/"
                                "elon-musk-of-tweets-june-11-june-13"
                            ),
                            "endDate": "2000-06-13T15:59:59.000Z",
                        },
                    ]
                )

            if params and params.get("series_slug") == "elon-tweets":
                return FakeResponse(
                    [
                        {
                            "slug": "elon-musk-of-tweets-june-9-june-16",
                            "startTime": "2999-06-09T16:00:00Z",
                            "markets": [
                                market_payload(
                                    f"0xweekly-{idx}",
                                    (
                                        "Will Elon Musk post "
                                        f"{40 + idx * 20}-{59 + idx * 20} tweets "
                                        "from June 9 to June 16, 2999?"
                                    ),
                                    "2999-06-16T16:00:00Z",
                                )
                                for idx in range(3)
                            ],
                        }
                    ]
                )

            if params and params.get("slug") == "elon-musk-of-tweets-june-13-june-15":
                return FakeResponse(
                    [
                        {
                            "slug": "elon-musk-of-tweets-june-13-june-15",
                            "startTime": "2999-06-13T16:00:00Z",
                            "markets": [
                                market_payload(
                                    "0xshort",
                                    (
                                        "Will Elon Musk post 90-114 tweets "
                                        "from June 13 to June 15, 2999?"
                                    ),
                                    "2999-06-15T16:00:00Z",
                                )
                            ],
                        }
                    ]
                )

            if params and params.get("slug") == "elon-musk-of-tweets-june-11-june-13":
                raise AssertionError("stale XTracker slug should not be fetched")

            return FakeResponse([])

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    markets = asyncio.run(fetch_musk_markets())

    assert [market.id for market in markets] == [
        "0xshort",
        "0xweekly-0",
        "0xweekly-1",
        "0xweekly-2",
    ]
    assert {market.slug for market in markets} == {
        "elon-musk-of-tweets-june-13-june-15",
        "elon-musk-of-tweets-june-9-june-16",
    }


def test_musk_discovery_raises_when_all_sources_are_unavailable(monkeypatch) -> None:
    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, params: dict | None = None):
            raise polymarket.httpx.ConnectTimeout("vpn disabled")

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    with pytest.raises(polymarket.MarketDiscoveryUnavailable) as exc_info:
        asyncio.run(polymarket.fetch_markets(limit=200, musk_only=True))

    message = str(exc_info.value)
    assert "Gamma series" in message
    assert "Gamma tag" in message
    assert "XTracker" in message
    assert "ConnectTimeout: vpn disabled" in message


def test_musk_discovery_returns_empty_when_sources_successfully_find_no_markets(
    monkeypatch,
) -> None:
    class FakeResponse:
        def __init__(self, payload: object) -> None:
            self.payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            return self.payload

    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, params: dict | None = None) -> FakeResponse:
            if "xtracker.polymarket.com" in url:
                return FakeResponse({"success": True, "data": []})
            return FakeResponse([])

    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    assert asyncio.run(polymarket.fetch_markets(limit=200, musk_only=True)) == []


def test_fetch_markets_musk_only_keeps_complete_event_groups_when_limited(
    monkeypatch,
) -> None:
    def market(
        condition_id: str,
        slug: str,
        question: str,
        close_date: str,
    ) -> polymarket.PolymarketMarket:
        return polymarket.PolymarketMarket(
            id=condition_id,
            question=question,
            yes_price=0.5,
            no_price=0.5,
            volume=100.0,
            volume_24h=10.0,
            close_date=close_date,
            slug=slug,
        )

    async def fake_fetch_musk_markets(
        *,
        include_recent_closed: bool = False,
        recent_closed_days: int = 0,
    ) -> list[polymarket.PolymarketMarket]:
        return [
            market(
                "0xevent-a-0",
                "elon-musk-of-tweets-june-20-june-22",
                "Will Elon Musk post 0-19 tweets from June 20 to June 22, 2999?",
                "2999-06-22T16:00:00Z",
            ),
            market(
                "0xevent-a-1",
                "elon-musk-of-tweets-june-20-june-22",
                "Will Elon Musk post 20-39 tweets from June 20 to June 22, 2999?",
                "2999-06-22T16:00:00Z",
            ),
            market(
                "0xevent-b-0",
                "elon-musk-of-tweets-june-23-june-30",
                "Will Elon Musk post 0-19 tweets from June 23 to June 30, 2999?",
                "2999-06-30T16:00:00Z",
            ),
            market(
                "0xevent-b-1",
                "elon-musk-of-tweets-june-23-june-30",
                "Will Elon Musk post 20-39 tweets from June 23 to June 30, 2999?",
                "2999-06-30T16:00:00Z",
            ),
            market(
                "0xevent-b-2",
                "elon-musk-of-tweets-june-23-june-30",
                "Will Elon Musk post 40-59 tweets from June 23 to June 30, 2999?",
                "2999-06-30T16:00:00Z",
            ),
        ]

    monkeypatch.setattr(polymarket, "fetch_musk_markets", fake_fetch_musk_markets)

    markets = asyncio.run(polymarket.fetch_markets(limit=4, musk_only=True))

    assert [m.id for m in markets] == [
        "0xevent-a-0",
        "0xevent-a-1",
        "0xevent-b-0",
        "0xevent-b-1",
        "0xevent-b-2",
    ]


def test_fetch_markets_musk_only_can_include_recent_closed_xtracker_events(
    monkeypatch,
) -> None:
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2999, 6, 24, 16, 0, tzinfo=timezone.utc)

    def market_payload(
        condition_id: str,
        question: str,
        end_date: str,
        *,
        active: bool,
        closed: bool,
        accepting_orders: bool,
    ) -> dict:
        return {
            "conditionId": condition_id,
            "question": question,
            "outcomePrices": '["0.42", "0.58"]',
            "endDate": end_date,
            "active": active,
            "closed": closed,
            "acceptingOrders": accepting_orders,
        }

    fetched_slugs: list[str] = []

    class FakeResponse:
        def __init__(self, payload: object) -> None:
            self.payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            return self.payload

    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, params: dict | None = None) -> FakeResponse:
            if "xtracker.polymarket.com" in url:
                return FakeResponse(
                    [
                        {
                            "marketLink": (
                                "https://polymarket.com/event/"
                                "elon-musk-of-tweets-june-22-june-24"
                            ),
                            "endDate": "2999-06-23T16:00:00Z",
                        },
                        {
                            "marketLink": (
                                "https://polymarket.com/event/"
                                "elon-musk-of-tweets-may-31-june-7"
                            ),
                            "endDate": "2999-06-07T16:00:00Z",
                        },
                    ]
                )

            if params and params.get("series_slug") == "elon-tweets":
                return FakeResponse(
                    [
                        {
                            "slug": "elon-musk-of-tweets-june-24-july-1",
                            "startTime": "2999-06-24T16:00:00Z",
                            "markets": [
                                market_payload(
                                    "0xactive",
                                    (
                                        "Will Elon Musk post 0-19 tweets "
                                        "from June 24 to July 1, 2999?"
                                    ),
                                    "2999-07-01T16:00:00Z",
                                    active=True,
                                    closed=False,
                                    accepting_orders=True,
                                )
                            ],
                        }
                    ]
                )

            if params and params.get("tag") == "Elon Musk":
                return FakeResponse([])

            if params and params.get("slug") == "elon-musk-of-tweets-june-22-june-24":
                fetched_slugs.append(params["slug"])
                return FakeResponse(
                    [
                        {
                            "slug": "elon-musk-of-tweets-june-22-june-24",
                            "startTime": "2999-06-22T16:00:00Z",
                            "markets": [
                                market_payload(
                                    "0xclosed-0",
                                    (
                                        "Will Elon Musk post 0-19 tweets "
                                        "from June 22 to June 24, 2999?"
                                    ),
                                    "2999-06-23T16:00:00Z",
                                    active=False,
                                    closed=True,
                                    accepting_orders=False,
                                ),
                                market_payload(
                                    "0xclosed-1",
                                    (
                                        "Will Elon Musk post 20-39 tweets "
                                        "from June 22 to June 24, 2999?"
                                    ),
                                    "2999-06-23T16:00:00Z",
                                    active=False,
                                    closed=True,
                                    accepting_orders=False,
                                ),
                            ],
                        }
                    ]
                )

            if params and params.get("slug") == "elon-musk-of-tweets-may-31-june-7":
                raise AssertionError("stale closed XTracker slug should not be fetched")

            return FakeResponse([])

    monkeypatch.setattr(polymarket, "datetime", FixedDateTime)
    monkeypatch.setattr(polymarket.httpx, "AsyncClient", FakeAsyncClient)

    markets = asyncio.run(
        polymarket.fetch_markets(
            limit=500,
            musk_only=True,
            include_recent_closed=True,
            recent_closed_days=7,
        )
    )

    assert [market.id for market in markets] == [
        "0xactive",
        "0xclosed-0",
        "0xclosed-1",
    ]
    assert fetched_slugs == ["elon-musk-of-tweets-june-22-june-24"]
    assert markets[1].closed is True
    assert markets[1].is_tradable is False
