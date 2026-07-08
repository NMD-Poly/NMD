from __future__ import annotations

from dataclasses import dataclass

import httpx
import pytest

from backend.data.polymarket import PolymarketMarket
from backend.scripts.paper_scheduler import (
    SchedulerBackendClient,
    _bracket_label,
    _signal_from_api,
    build_count_signal_payload,
    run_backend_paper_scheduler_cycle,
    run_paper_scheduler_cycle,
)


@dataclass
class FakeSignal:
    market_id: str
    question: str
    p_model: float
    p_final: float
    p_market: float | None
    direction: str
    is_actionable: bool
    size_final: float | None
    recommended_size: float | None
    kelly_fraction: float | None
    tweets_so_far: int
    blocked_reasons: list[str]
    count_quality: str = "ok"
    window_status: str = "live"
    tradeability: dict[str, bool] | None = None
    bracket_min: int = 40
    bracket_max: int = 65
    signal_recorded_at: str | None = None
    quote_snapshot_id: str | None = None

    def __post_init__(self) -> None:
        if self.tradeability is None:
            self.tradeability = {
                "spread_ok": True,
                "depth_ok": True,
                "liquidity_ok": True,
                "book_ok": True,
                "slippage_ok": True,
            }


def _market(market_id: str) -> PolymarketMarket:
    return PolymarketMarket(
        id=market_id,
        question="Will Elon Musk post 40-65 tweets from June 1 to June 8, 2026?",
        yes_price=0.5,
        no_price=0.5,
        volume=1000.0,
        volume_24h=1000.0,
        close_date="2026-06-08T16:00:00Z",
        start_date="2026-06-01T16:00:00Z",
    )


def test_backend_signal_prefers_canonical_bracket_key_from_api() -> None:
    signal = _signal_from_api(
        {
            "market_id": "m1",
            "question": "Will Elon Musk post less than 40 tweets?",
            "p_model": 0.7,
            "p_final": 0.65,
            "p_market": 0.5,
            "direction": "YES",
            "is_actionable": True,
            "size_final": 20.0,
            "recommended_size": 25.0,
            "kelly_fraction": 0.02,
            "tweets_so_far": 8,
            "blocked_reasons": [],
            "count_quality": "ok",
            "window_status": "live",
            "tradeability": {"book_ok": True},
            "bracket": "<40",
            "bracket_min": 0,
            "bracket_max": 39,
            "execution_mode": "paper_only",
            "sizing_mode": "simulation",
        }
    )

    assert _bracket_label(signal) == "<40"


@pytest.mark.asyncio
async def test_paper_scheduler_refuses_auto_execution_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXECUTION_MODE", "AUTO")

    async def markets():
        raise AssertionError("market provider must not run when AUTO mode is set")

    async def signal(_market):
        raise AssertionError("signal provider must not run when AUTO mode is set")

    async def existing_open():
        raise AssertionError("open-trade provider must not run when AUTO mode is set")

    with pytest.raises(RuntimeError, match="paper scheduler requires EXECUTION_MODE"):
        await run_paper_scheduler_cycle(
            dry_run=False,
            market_provider=markets,
            signal_provider=signal,
            existing_open_provider=existing_open,
        )


@pytest.mark.asyncio
async def test_paper_scheduler_dry_run_collects_candidates_without_writing() -> None:
    writes: list[dict] = []
    journal_entries: list[dict] = []

    async def markets():
        return [_market("m1")]

    async def signal(_market):
        return FakeSignal(
            market_id="m1",
            question="q",
            p_model=0.7,
            p_final=0.65,
            p_market=0.5,
            direction="YES",
            is_actionable=True,
            size_final=25.0,
            recommended_size=30.0,
            kelly_fraction=0.03,
            tweets_so_far=10,
            blocked_reasons=[],
            signal_recorded_at="2026-06-26T18:45:00+00:00",
            quote_snapshot_id="quote-dry-run-1",
        )

    async def writer(payload):
        writes.append(payload)

    async def journal_writer(payload):
        journal_entries.append(payload)

    result = await run_paper_scheduler_cycle(
        dry_run=True,
        market_provider=markets,
        signal_provider=signal,
        paper_trade_writer=writer,
        dry_run_journal_writer=journal_writer,
    )

    assert result.actionable == 1
    assert result.paper_trades_written == 0
    assert writes == []
    assert result.candidates[0].evidence["execution_mode"] == "paper_only"
    assert journal_entries == [
        {
            "mode": "dry_run",
            "market_id": "m1",
            "bracket": "40-65",
            "direction": "YES",
            "strategy_id": "gap_repricing",
            "entry_reason": "gap_entry",
            "signal_time": "2026-06-26T18:45:00+00:00",
            "p_final": 0.65,
            "p_market": 0.5,
            "edge": 0.15000000000000002,
            "quote_snapshot_id": "quote-dry-run-1",
            "opened_at": "2026-06-26T18:45:00+00:00",
            "submitted_at": "2026-06-26T18:45:00+00:00",
            "simulated_filled_at": "2026-06-26T18:45:00+00:00",
            "latency_seconds": 0.0,
            "intended_price": 0.5,
            "fill_price": 0.5,
            "slippage": 0.0,
            "bankroll": 1000.0,
            "per_trade_cap": 25.0,
            "exposure_cap": 25.0,
            "loss_limit_status": "paper_only",
            "decision_reason": "actionable_signal",
            "blockers": "[]",
            "missing_data_reasons": "[]",
        }
    ]


@pytest.mark.asyncio
async def test_paper_scheduler_writes_paper_payload_and_resolves() -> None:
    writes: list[dict] = []
    resolved = {"called": False}

    async def markets():
        return [_market("m1")]

    async def signal(_market):
        return FakeSignal(
            market_id="m1",
            question="q",
            p_model=0.7,
            p_final=0.65,
            p_market=0.5,
            direction="NO",
            is_actionable=True,
            size_final=20.0,
            recommended_size=25.0,
            kelly_fraction=0.02,
            tweets_so_far=8,
            blocked_reasons=[],
            signal_recorded_at="2026-06-24T18:10:00+00:00",
            quote_snapshot_id="quote-snapshot-1",
        )

    async def writer(payload):
        writes.append(payload)

    async def resolver():
        resolved["called"] = True

    result = await run_paper_scheduler_cycle(
        dry_run=False,
        market_provider=markets,
        signal_provider=signal,
        paper_trade_writer=writer,
        auto_resolver=resolver,
    )

    assert result.paper_trades_written == 1
    assert resolved["called"] is True
    assert writes[0]["direction"] == "NO"
    assert writes[0]["entry_price"] == 0.5
    assert writes[0]["p_final"] == 0.65
    assert writes[0]["signal_recorded_at"] == "2026-06-24T18:10:00+00:00"
    assert writes[0]["quote_snapshot_id"] == "quote-snapshot-1"
    assert writes[0]["strategy_id"] == "gap_repricing"
    assert writes[0]["entry_reason"] == "gap_entry"


def test_build_count_signal_payload_matches_backend_contract() -> None:
    market = _market("m1")
    market.close_date = "2026-06-08"
    market.slug = "elon-musk-tweets-june-1-june-8"
    market.polymarket_url = "https://polymarket.com/event/elon-musk-tweets"
    market.token_id = "token-yes"
    market.fee_rate = 0.05
    market.fee_exponent = 1.0
    market.best_bid = 0.48
    market.best_ask = 0.52
    market.resolved = False

    payload = build_count_signal_payload(market, bankroll=777.0)

    assert payload == {
        "market_id": "m1",
        "question": market.question,
        "close_date": "2026-06-08T16:00:00Z",
        "start_date": "2026-06-01T16:00:00Z",
        "p_market": 0.5,
        "polymarket_url": "https://polymarket.com/event/elon-musk-tweets",
        "slug": "elon-musk-tweets-june-1-june-8",
        "fee_rate": 0.05,
        "fee_exponent": 1.0,
        "best_bid": 0.48,
        "best_ask": 0.52,
        "volume_24h": 1000.0,
        "token_id": "token-yes",
        "active": True,
        "closed": False,
        "accepting_orders": None,
        "resolved": False,
        "is_tradable": True,
        "bankroll": 777.0,
    }


@pytest.mark.asyncio
async def test_backend_fetch_open_trade_keys_defaults_missing_strategy_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/paper-trades"
        assert request.url.params["status"] == "open"
        return httpx.Response(
            200,
            json=[
                {"market_id": "legacy-missing", "direction": "YES"},
                {"market_id": "legacy-null", "direction": "NO", "strategy_id": None},
                {
                    "market_id": "gap-open",
                    "direction": "YES",
                    "strategy_id": "gap_repricing",
                },
            ],
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        api = SchedulerBackendClient(
            base_url="http://backend.test/api",
            api_key="scheduler-key",
            http_client=http_client,
        )
        keys = await api.fetch_open_trade_keys()

    assert keys == {
        ("legacy-missing", "YES", "count_signal_hold_to_resolution"),
        ("legacy-null", "NO", "count_signal_hold_to_resolution"),
        ("gap-open", "YES", "gap_repricing"),
    }


@pytest.mark.asyncio
async def test_backend_scheduler_cycle_uses_backend_api_boundary() -> None:
    requests: list[httpx.Request] = []
    paper_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["authorization"] == "Bearer scheduler-key"
        if request.method == "GET" and request.url.path == "/api/markets":
            assert request.url.params["musk_only"] == "true"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "m1",
                        "question": "Will Elon Musk post less than 40 tweets from June 1 to June 8, 2026?",
                        "yes_price": 0.5,
                        "no_price": 0.5,
                        "volume": 1000.0,
                        "volume_24h": 1000.0,
                        "close_date": "2026-06-08T16:00:00Z",
                        "start_date": "2026-06-01T16:00:00Z",
                        "slug": "event-slug",
                        "token_id": "token-yes",
                        "polymarket_url": "https://polymarket.com/event/event-slug",
                        "active": True,
                        "closed": False,
                        "accepting_orders": True,
                        "is_tradable": True,
                    }
                ],
            )
        if request.method == "GET" and request.url.path == "/api/paper-trades":
            assert request.url.params["status"] == "open"
            return httpx.Response(200, json=[])
        if request.method == "POST" and request.url.path == "/api/count-signals":
            payload = dict(request.read() and __import__("json").loads(request.content))
            assert payload["market_id"] == "m1"
            assert payload["bankroll"] == 777.0
            return httpx.Response(
                200,
                json={
                    "market_id": "m1",
                    "question": payload["question"],
                    "p_model": 0.7,
                    "p_final": 0.65,
                    "p_market": 0.5,
                    "direction": "NO",
                    "is_actionable": True,
                    "size_final": 20.0,
                    "recommended_size": 25.0,
                    "kelly_fraction": 0.02,
                    "tweets_so_far": 8,
                    "blocked_reasons": [],
                    "count_quality": "ok",
                    "window_status": "live",
                    "tradeability": {"book_ok": True},
                    "bracket": "<40",
                    "bracket_min": 0,
                    "bracket_max": 39,
                    "execution_mode": "paper_only",
                    "sizing_mode": "simulation",
                },
            )
        if request.method == "POST" and request.url.path == "/api/paper-trades":
            paper_payloads.append(__import__("json").loads(request.content))
            return httpx.Response(200, json={"id": "paper-1"})
        if request.method == "POST" and request.url.path == "/api/paper-trades/auto-resolve":
            return httpx.Response(200, json={"resolved_count": 0})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        api = SchedulerBackendClient(
            base_url="http://backend.test/api",
            api_key="scheduler-key",
            http_client=http_client,
        )
        result = await run_backend_paper_scheduler_cycle(
            api,
            dry_run=False,
            bankroll=777.0,
        )

    assert result.paper_trades_written == 1
    assert result.actionable == 1
    assert paper_payloads == [
        {
            "market_id": "m1",
            "event_slug": "event-slug",
            "bracket": "<40",
            "question": "Will Elon Musk post less than 40 tweets from June 1 to June 8, 2026?",
            "period_label": "2026-06-01T16:00:00Z - 2026-06-08T16:00:00Z",
            "market_close_date": "2026-06-08T16:00:00Z",
            "tweets_so_far": 8,
            "direction": "NO",
            "strategy_id": "gap_repricing",
            "entry_reason": "gap_entry",
            "entry_price": 0.5,
            "size": 20.0,
            "p_model": 0.7,
            "p_final": 0.65,
            "p_market": 0.5,
            "kelly": 0.02,
        }
    ]
    assert [request.url.path for request in requests] == [
        "/api/markets",
        "/api/paper-trades",
        "/api/count-signals",
        "/api/paper-trades",
        "/api/paper-trades/auto-resolve",
    ]


@pytest.mark.asyncio
async def test_backend_scheduler_dry_run_records_manual_execution_journal() -> None:
    requests: list[httpx.Request] = []
    journal_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["authorization"] == "Bearer scheduler-key"
        if request.method == "GET" and request.url.path == "/api/markets":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "m1",
                        "question": "Will Elon Musk post 40-65 tweets from June 1 to June 8, 2026?",
                        "yes_price": 0.5,
                        "no_price": 0.5,
                        "volume": 1000.0,
                        "volume_24h": 1000.0,
                        "close_date": "2026-06-08T16:00:00Z",
                        "start_date": "2026-06-01T16:00:00Z",
                        "slug": "event-slug",
                        "token_id": "token-yes",
                        "polymarket_url": "https://polymarket.com/event/event-slug",
                        "active": True,
                        "closed": False,
                        "accepting_orders": True,
                        "is_tradable": True,
                    }
                ],
            )
        if request.method == "GET" and request.url.path == "/api/paper-trades":
            assert request.url.params["status"] == "open"
            return httpx.Response(200, json=[])
        if request.method == "POST" and request.url.path == "/api/count-signals":
            payload = __import__("json").loads(request.content)
            return httpx.Response(
                200,
                json={
                    "market_id": "m1",
                    "question": payload["question"],
                    "p_model": 0.7,
                    "p_final": 0.65,
                    "p_market": 0.5,
                    "direction": "YES",
                    "is_actionable": True,
                    "size_final": 20.0,
                    "recommended_size": 25.0,
                    "kelly_fraction": 0.02,
                    "tweets_so_far": 8,
                    "blocked_reasons": [],
                    "count_quality": "ok",
                    "window_status": "live",
                    "tradeability": {"book_ok": True},
                    "bracket_min": 40,
                    "bracket_max": 65,
                    "execution_mode": "paper_only",
                    "sizing_mode": "simulation",
                    "signal_recorded_at": "2026-06-26T18:50:00+00:00",
                    "quote_snapshot_id": "quote-backend-dry-run",
                },
            )
        if request.method == "POST" and request.url.path == "/api/manual-execution-journal":
            journal_payloads.append(__import__("json").loads(request.content))
            return httpx.Response(200, json={"status": "recorded", "id": "journal-1"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        api = SchedulerBackendClient(
            base_url="http://backend.test/api",
            api_key="scheduler-key",
            http_client=http_client,
        )
        result = await run_backend_paper_scheduler_cycle(
            api,
            dry_run=True,
            bankroll=777.0,
        )

    assert result.actionable == 1
    assert result.paper_trades_written == 0
    assert journal_payloads[0]["mode"] == "dry_run"
    assert journal_payloads[0]["market_id"] == "m1"
    assert journal_payloads[0]["quote_snapshot_id"] == "quote-backend-dry-run"
    assert journal_payloads[0]["strategy_id"] == "gap_repricing"
    assert journal_payloads[0]["entry_reason"] == "gap_entry"
    assert journal_payloads[0]["bankroll"] == 777.0
    assert [request.url.path for request in requests] == [
        "/api/markets",
        "/api/paper-trades",
        "/api/count-signals",
        "/api/manual-execution-journal",
    ]


@pytest.mark.asyncio
async def test_backend_scheduler_cycle_can_record_run_status() -> None:
    requests: list[httpx.Request] = []
    recorded_runs: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/api/markets":
            return httpx.Response(200, json=[])
        if request.method == "GET" and request.url.path == "/api/paper-trades":
            return httpx.Response(200, json=[])
        if request.method == "POST" and request.url.path == "/api/paper-trades/auto-resolve":
            return httpx.Response(200, json={"resolved_count": 0})
        if request.method == "POST" and request.url.path == "/api/scheduler-runs":
            recorded_runs.append(__import__("json").loads(request.content))
            return httpx.Response(200, json={"status": "recorded"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        api = SchedulerBackendClient(
            base_url="http://backend.test/api",
            api_key="scheduler-key",
            http_client=http_client,
        )
        result = await run_backend_paper_scheduler_cycle(
            api,
            dry_run=False,
            bankroll=777.0,
            record_status=True,
        )

    assert result.markets_seen == 0
    assert recorded_runs[0].pop("collection_run_id")
    assert recorded_runs == [
        {
            "dry_run": False,
            "markets_seen": 0,
            "signals_seen": 0,
            "actionable": 0,
            "paper_trades_written": 0,
            "skipped_reasons": {},
            "errors": [],
        }
    ]
    assert [request.url.path for request in requests] == [
        "/api/markets",
        "/api/paper-trades",
        "/api/paper-trades/auto-resolve",
        "/api/scheduler-runs",
    ]


@pytest.mark.asyncio
async def test_backend_scheduler_propagates_collection_run_id_across_cycle() -> None:
    requests: list[httpx.Request] = []
    journal_payloads: list[dict] = []
    recorded_runs: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/api/markets":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "m1",
                        "question": "Will Elon Musk post 40-65 tweets from June 1 to June 8, 2026?",
                        "yes_price": 0.5,
                        "no_price": 0.5,
                        "volume": 1000.0,
                        "volume_24h": 1000.0,
                        "close_date": "2026-06-08T16:00:00Z",
                        "start_date": "2026-06-01T16:00:00Z",
                        "slug": "event-slug",
                        "token_id": "token-yes",
                        "polymarket_url": "https://polymarket.com/event/event-slug",
                        "active": True,
                        "closed": False,
                        "accepting_orders": True,
                        "is_tradable": True,
                    }
                ],
            )
        if request.method == "GET" and request.url.path == "/api/paper-trades":
            return httpx.Response(200, json=[])
        if request.method == "POST" and request.url.path == "/api/count-signals":
            payload = __import__("json").loads(request.content)
            assert payload["collection_run_id"] == "collection-run-cycle-1"
            return httpx.Response(
                200,
                json={
                    "market_id": "m1",
                    "question": payload["question"],
                    "collection_run_id": "collection-run-cycle-1",
                    "p_model": 0.7,
                    "p_final": 0.65,
                    "p_market": 0.5,
                    "direction": "YES",
                    "is_actionable": True,
                    "size_final": 20.0,
                    "recommended_size": 25.0,
                    "kelly_fraction": 0.02,
                    "tweets_so_far": 8,
                    "blocked_reasons": [],
                    "count_quality": "ok",
                    "window_status": "live",
                    "tradeability": {"book_ok": True},
                    "bracket": "40-65",
                    "bracket_min": 40,
                    "bracket_max": 65,
                    "execution_mode": "paper_only",
                    "sizing_mode": "simulation",
                    "signal_recorded_at": "2026-06-26T18:50:00+00:00",
                    "quote_snapshot_id": "quote-backend-dry-run",
                },
            )
        if request.method == "POST" and request.url.path == "/api/manual-execution-journal":
            payload = __import__("json").loads(request.content)
            journal_payloads.append(payload)
            return httpx.Response(200, json={"status": "recorded", "id": "journal-1"})
        if request.method == "POST" and request.url.path == "/api/scheduler-runs":
            payload = __import__("json").loads(request.content)
            recorded_runs.append(payload)
            return httpx.Response(
                200,
                json={
                    "status": "recorded",
                    "id": "collection-run-cycle-1",
                    "recorded_at": "2026-06-26T18:50:01+00:00",
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        api = SchedulerBackendClient(
            base_url="http://backend.test/api",
            api_key="scheduler-key",
            http_client=http_client,
        )
        result = await run_backend_paper_scheduler_cycle(
            api,
            dry_run=True,
            bankroll=777.0,
            record_status=True,
            collection_run_id="collection-run-cycle-1",
        )

    assert result.actionable == 1
    assert journal_payloads[0]["collection_run_id"] == "collection-run-cycle-1"
    assert recorded_runs[0]["collection_run_id"] == "collection-run-cycle-1"
    assert [request.url.path for request in requests] == [
        "/api/markets",
        "/api/paper-trades",
        "/api/count-signals",
        "/api/manual-execution-journal",
        "/api/scheduler-runs",
    ]


@pytest.mark.asyncio
async def test_backend_scheduler_refreshes_stale_backup_after_recording_status() -> None:
    requests: list[httpx.Request] = []
    recorded_runs: list[dict] = []
    backup_calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["authorization"] == "Bearer scheduler-key"
        if request.method == "GET" and request.url.path == "/api/markets":
            return httpx.Response(200, json=[])
        if request.method == "GET" and request.url.path == "/api/paper-trades":
            return httpx.Response(200, json=[])
        if request.method == "POST" and request.url.path == "/api/paper-trades/auto-resolve":
            return httpx.Response(200, json={"resolved_count": 0})
        if request.method == "POST" and request.url.path == "/api/scheduler-runs":
            recorded_runs.append(__import__("json").loads(request.content))
            return httpx.Response(200, json={"status": "recorded"})
        if request.method == "GET" and request.url.path == "/api/scheduler-health":
            assert request.url.params["max_backup_age_minutes"] == "1440"
            return httpx.Response(
                200,
                json={"backup": {"fresh": False, "latest_recorded_at": None}},
            )
        if request.method == "POST" and request.url.path == "/api/admin/duckdb-backup":
            backup_calls.append({"called": True})
            return httpx.Response(
                200,
                json={
                    "status": "created",
                    "path": ".scratch/backups/polymarket.duckdb",
                    "size_bytes": 1024,
                    "created_at": "2026-07-03T05:00:00+00:00",
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        api = SchedulerBackendClient(
            base_url="http://backend.test/api",
            api_key="scheduler-key",
            http_client=http_client,
        )
        result = await run_backend_paper_scheduler_cycle(
            api,
            dry_run=False,
            bankroll=777.0,
            record_status=True,
            refresh_backup=True,
            backup_max_age_minutes=1440,
        )

    assert result.markets_seen == 0
    assert recorded_runs[0].pop("collection_run_id")
    assert recorded_runs == [
        {
            "dry_run": False,
            "markets_seen": 0,
            "signals_seen": 0,
            "actionable": 0,
            "paper_trades_written": 0,
            "skipped_reasons": {},
            "errors": [],
        }
    ]
    assert backup_calls == [{"called": True}]
    assert [request.url.path for request in requests] == [
        "/api/markets",
        "/api/paper-trades",
        "/api/paper-trades/auto-resolve",
        "/api/scheduler-runs",
        "/api/scheduler-health",
        "/api/admin/duckdb-backup",
    ]


@pytest.mark.asyncio
async def test_backend_scheduler_skips_backup_refresh_when_backup_is_fresh() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/api/markets":
            return httpx.Response(200, json=[])
        if request.method == "GET" and request.url.path == "/api/paper-trades":
            return httpx.Response(200, json=[])
        if request.method == "GET" and request.url.path == "/api/scheduler-health":
            return httpx.Response(
                200,
                json={
                    "backup": {
                        "fresh": True,
                        "latest_recorded_at": "2026-07-03T05:00:00+00:00",
                    }
                },
            )
        if request.method == "POST" and request.url.path == "/api/admin/duckdb-backup":
            raise AssertionError("fresh backup should not be refreshed")
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        api = SchedulerBackendClient(
            base_url="http://backend.test/api",
            api_key="scheduler-key",
            http_client=http_client,
        )
        result = await run_backend_paper_scheduler_cycle(
            api,
            dry_run=True,
            bankroll=777.0,
            record_status=False,
            refresh_backup=True,
            backup_max_age_minutes=1440,
        )

    assert result.markets_seen == 0
    assert [request.url.path for request in requests] == [
        "/api/markets",
        "/api/paper-trades",
        "/api/scheduler-health",
    ]


@pytest.mark.asyncio
async def test_paper_scheduler_skips_already_open_gap_repricing_market_direction() -> None:
    writes: list[dict] = []

    async def markets():
        return [_market("m1")]

    async def signal(_market):
        return FakeSignal(
            market_id="m1",
            question="q",
            p_model=0.7,
            p_final=0.65,
            p_market=0.5,
            direction="YES",
            is_actionable=True,
            size_final=25.0,
            recommended_size=30.0,
            kelly_fraction=0.03,
            tweets_so_far=10,
            blocked_reasons=[],
        )

    async def writer(payload):
        writes.append(payload)

    async def existing_open():
        return {("m1", "YES", "gap_repricing")}

    result = await run_paper_scheduler_cycle(
        dry_run=False,
        market_provider=markets,
        signal_provider=signal,
        paper_trade_writer=writer,
        existing_open_provider=existing_open,
    )

    assert result.actionable == 0
    assert result.paper_trades_written == 0
    assert result.skipped_reasons == {"already_open_gap_repricing": 1}
    assert writes == []


@pytest.mark.asyncio
async def test_paper_scheduler_legacy_open_default_strategy_does_not_block_gap_repricing() -> None:
    writes: list[dict] = []

    async def markets():
        return [_market("m1")]

    async def signal(_market):
        return FakeSignal(
            market_id="m1",
            question="q",
            p_model=0.7,
            p_final=0.65,
            p_market=0.5,
            direction="YES",
            is_actionable=True,
            size_final=25.0,
            recommended_size=30.0,
            kelly_fraction=0.03,
            tweets_so_far=10,
            blocked_reasons=[],
        )

    async def writer(payload):
        writes.append(payload)

    async def existing_open():
        return {("m1", "YES", "count_signal_hold_to_resolution")}

    result = await run_paper_scheduler_cycle(
        dry_run=False,
        market_provider=markets,
        signal_provider=signal,
        paper_trade_writer=writer,
        existing_open_provider=existing_open,
    )

    assert result.actionable == 1
    assert result.paper_trades_written == 1
    assert result.skipped_reasons == {}
    assert writes[0]["strategy_id"] == "gap_repricing"
    assert writes[0]["entry_reason"] == "gap_entry"


@pytest.mark.asyncio
async def test_paper_scheduler_reports_signal_errors_and_continues() -> None:
    writes: list[dict] = []

    async def markets():
        return [_market("bad"), _market("good")]

    async def signal(market):
        if market.id == "bad":
            raise RuntimeError("signal failed")
        return FakeSignal(
            market_id="good",
            question="q",
            p_model=0.7,
            p_final=0.65,
            p_market=0.5,
            direction="YES",
            is_actionable=True,
            size_final=25.0,
            recommended_size=30.0,
            kelly_fraction=0.03,
            tweets_so_far=10,
            blocked_reasons=[],
        )

    async def writer(payload):
        writes.append(payload)

    result = await run_paper_scheduler_cycle(
        dry_run=False,
        market_provider=markets,
        signal_provider=signal,
        paper_trade_writer=writer,
    )

    assert result.signals_seen == 1
    assert result.paper_trades_written == 1
    assert result.skipped_reasons == {"signal_error": 1}
    assert len(result.errors) == 1
    assert result.errors[0].market_id == "bad"
    assert result.errors[0].stage == "signal"
    assert "signal failed" in result.errors[0].message
