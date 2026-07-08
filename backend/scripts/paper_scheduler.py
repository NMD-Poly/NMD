"""Paper-only forward-evidence scheduler cycle.

This module intentionally has no wallet, signing, CLOB order placement, or
real-money execution path. It can be used by a future cron wrapper, but the
default CLI mode is dry-run.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Awaitable, Callable, Protocol

import httpx

from backend.data.polymarket import PolymarketMarket, fetch_markets


class SignalLike(Protocol):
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
    count_quality: str
    window_status: str
    tradeability: dict[str, bool]
    signal_recorded_at: str | None
    quote_snapshot_id: str | None


MarketProvider = Callable[[], Awaitable[list[PolymarketMarket]]]
SignalProvider = Callable[[PolymarketMarket], Awaitable[SignalLike]]
PaperTradeWriter = Callable[[dict], Awaitable[None]]
DryRunJournalWriter = Callable[[dict], Awaitable[None]]
AutoResolver = Callable[[], Awaitable[None]]
ExistingOpenProvider = Callable[[], Awaitable[set[tuple[str, str, str]]]]

DEFAULT_PAPER_STRATEGY_ID = "count_signal_hold_to_resolution"
SCHEDULER_STRATEGY_ID = "gap_repricing"
SCHEDULER_ENTRY_REASON = "gap_entry"


@dataclass(frozen=True)
class SchedulerCandidate:
    market_id: str
    question: str
    direction: str
    p_final: float
    p_market: float
    size: float
    tweets_so_far: int
    evidence: dict


@dataclass(frozen=True)
class SchedulerError:
    stage: str
    market_id: str | None
    message: str


@dataclass(frozen=True)
class SchedulerCycleResult:
    dry_run: bool
    markets_seen: int
    signals_seen: int
    actionable: int
    paper_trades_written: int
    skipped_reasons: dict[str, int] = field(default_factory=dict)
    candidates: tuple[SchedulerCandidate, ...] = ()
    errors: tuple[SchedulerError, ...] = ()


@dataclass(frozen=True)
class BackendSignal:
    market_id: str
    question: str
    collection_run_id: str | None
    bracket: str | None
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
    count_quality: str
    window_status: str
    tradeability: dict[str, bool]
    signal_recorded_at: str | None = None
    quote_snapshot_id: str | None = None
    bracket_min: int | None = None
    bracket_max: int | None = None


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_optional_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _market_from_api(raw: dict) -> PolymarketMarket:
    yes_price = _as_float(raw.get("yes_price"))
    no_price = _as_float(raw.get("no_price"), default=max(0.0, 1.0 - yes_price))
    return PolymarketMarket(
        id=str(raw["id"]),
        question=str(raw["question"]),
        yes_price=yes_price,
        no_price=no_price,
        volume=_as_float(raw.get("volume")),
        volume_24h=_as_float(raw.get("volume_24h")),
        close_date=str(raw["close_date"]),
        slug=str(raw["slug"]) if raw.get("slug") else None,
        token_id=str(raw["token_id"]) if raw.get("token_id") else None,
        polymarket_url=str(raw["polymarket_url"]) if raw.get("polymarket_url") else None,
        last_trade_price=_as_optional_float(raw.get("last_trade_price")),
        start_date=str(raw["start_date"]) if raw.get("start_date") else None,
        fee_rate=_as_optional_float(raw.get("fee_rate")),
        fee_exponent=_as_optional_float(raw.get("fee_exponent")),
        best_bid=_as_optional_float(raw.get("best_bid")),
        best_ask=_as_optional_float(raw.get("best_ask")),
        spread=_as_optional_float(raw.get("spread")),
        active=bool(raw.get("active", True)),
        closed=bool(raw.get("closed", False)),
        accepting_orders=raw.get("accepting_orders"),
        uma_resolution_status=str(raw["uma_resolution_status"]) if raw.get("uma_resolution_status") else None,
        closed_time=str(raw["closed_time"]) if raw.get("closed_time") else None,
        is_tradable=bool(raw.get("is_tradable", True)),
        resolved=bool(raw.get("resolved", False)),
        winner=str(raw["winner"]) if raw.get("winner") else None,
    )


def _signal_from_api(raw: dict) -> BackendSignal:
    return BackendSignal(
        market_id=str(raw["market_id"]),
        question=str(raw["question"]),
        collection_run_id=str(raw["collection_run_id"]) if raw.get("collection_run_id") else None,
        bracket=str(raw["bracket"]) if raw.get("bracket") else None,
        p_model=float(raw["p_model"]),
        p_final=float(raw["p_final"]),
        p_market=_as_optional_float(raw.get("p_market")),
        direction=str(raw["direction"]),
        is_actionable=bool(raw.get("is_actionable", False)),
        size_final=_as_optional_float(raw.get("size_final")),
        recommended_size=_as_optional_float(raw.get("recommended_size")),
        kelly_fraction=_as_optional_float(raw.get("kelly_fraction")),
        tweets_so_far=int(raw.get("tweets_so_far") or 0),
        blocked_reasons=list(raw.get("blocked_reasons") or []),
        count_quality=str(raw.get("count_quality") or "unknown"),
        window_status=str(raw.get("window_status") or "unknown"),
        tradeability=dict(raw.get("tradeability") or {}),
        signal_recorded_at=str(raw["signal_recorded_at"]) if raw.get("signal_recorded_at") else None,
        quote_snapshot_id=str(raw["quote_snapshot_id"]) if raw.get("quote_snapshot_id") else None,
        bracket_min=raw.get("bracket_min"),
        bracket_max=raw.get("bracket_max"),
    )


class SchedulerBackendClient:
    """Small HTTP client for routing scheduler writes through the backend API."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8000/api",
        api_key: str | None = None,
        timeout: float = 30.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    async def fetch_markets(self) -> list[PolymarketMarket]:
        response = await self._client.get(
            self._url("markets"),
            params={"limit": 200, "musk_only": "true"},
            headers=self._headers,
        )
        response.raise_for_status()
        return [_market_from_api(item) for item in response.json()]

    async def count_signal(
        self,
        market: PolymarketMarket,
        *,
        bankroll: float,
        collection_run_id: str | None = None,
    ) -> BackendSignal:
        payload = build_count_signal_payload(market, bankroll=bankroll)
        if collection_run_id:
            payload["collection_run_id"] = collection_run_id
        response = await self._client.post(
            self._url("count-signals"),
            json=payload,
            headers=self._headers,
        )
        response.raise_for_status()
        return _signal_from_api(response.json())

    async def fetch_open_trade_keys(self) -> set[tuple[str, str, str]]:
        response = await self._client.get(
            self._url("paper-trades"),
            params={"status": "open"},
            headers=self._headers,
        )
        response.raise_for_status()
        return {
            (
                str(row["market_id"]),
                str(row["direction"]),
                str(row.get("strategy_id") or DEFAULT_PAPER_STRATEGY_ID),
            )
            for row in response.json()
            if row.get("market_id") and row.get("direction")
        }

    async def create_paper_trade(self, payload: dict) -> None:
        response = await self._client.post(
            self._url("paper-trades"),
            json=payload,
            headers=self._headers,
        )
        response.raise_for_status()

    async def record_manual_execution_journal(self, payload: dict) -> None:
        response = await self._client.post(
            self._url("manual-execution-journal"),
            json=payload,
            headers=self._headers,
        )
        response.raise_for_status()

    async def auto_resolve(self) -> None:
        response = await self._client.post(
            self._url("paper-trades/auto-resolve"),
            headers=self._headers,
        )
        response.raise_for_status()

    async def record_scheduler_run(
        self,
        result: SchedulerCycleResult,
        *,
        collection_run_id: str | None = None,
    ) -> None:
        payload = _result_payload(result)
        if collection_run_id:
            payload["collection_run_id"] = collection_run_id
        response = await self._client.post(
            self._url("scheduler-runs"),
            json=payload,
            headers=self._headers,
        )
        response.raise_for_status()

    async def scheduler_health(self, *, backup_max_age_minutes: int) -> dict:
        response = await self._client.get(
            self._url("scheduler-health"),
            params={"max_backup_age_minutes": backup_max_age_minutes},
            headers=self._headers,
        )
        response.raise_for_status()
        return dict(response.json())

    async def create_duckdb_backup(self) -> dict:
        response = await self._client.post(
            self._url("admin/duckdb-backup"),
            headers=self._headers,
        )
        response.raise_for_status()
        return dict(response.json())


def build_count_signal_payload(market: PolymarketMarket, *, bankroll: float) -> dict:
    close_date = (
        market.close_date
        if "T" in market.close_date
        else f"{market.close_date}T16:00:00Z"
    )
    return {
        "market_id": market.id,
        "question": market.question,
        "close_date": close_date,
        "start_date": market.start_date,
        "p_market": market.yes_price,
        "polymarket_url": market.polymarket_url,
        "slug": market.slug,
        "fee_rate": market.fee_rate,
        "fee_exponent": market.fee_exponent,
        "best_bid": market.best_bid,
        "best_ask": market.best_ask,
        "volume_24h": market.volume_24h,
        "token_id": market.token_id,
        "active": market.active,
        "closed": market.closed,
        "accepting_orders": market.accepting_orders,
        "resolved": market.resolved,
        "is_tradable": market.is_tradable,
        "bankroll": bankroll,
    }


async def _default_market_provider() -> list[PolymarketMarket]:
    return await fetch_markets(limit=200, musk_only=True)


async def _noop_writer(_payload: dict) -> None:
    return None


async def _noop_resolver() -> None:
    return None


def _assert_paper_execution_mode() -> None:
    execution_mode = os.getenv("EXECUTION_MODE", "MANUAL").strip().upper()
    if execution_mode not in {"", "MANUAL"}:
        raise RuntimeError(
            "paper scheduler requires EXECUTION_MODE to be unset or MANUAL; "
            f"got {execution_mode!r}"
        )


def _period_label(market: PolymarketMarket) -> str:
    if market.start_date and market.close_date:
        return f"{market.start_date} - {market.close_date}"
    return market.close_date


def _bracket_label(signal: SignalLike) -> str:
    # Signal providers can attach an exact bracket label if needed. The fallback
    # keeps the payload auditable without depending on frontend helpers.
    bracket = getattr(signal, "bracket", None)
    if bracket:
        return str(bracket)
    bracket_min = getattr(signal, "bracket_min", None)
    bracket_max = getattr(signal, "bracket_max", None)
    if bracket_min is not None and bracket_max is not None:
        return f"{bracket_min}-{bracket_max}"
    if bracket_min is not None:
        return f"{bracket_min}+"
    return "unknown"


def _entry_price(signal: SignalLike) -> float | None:
    if signal.p_market is None:
        return None
    if signal.direction == "YES":
        return signal.p_market
    if signal.direction == "NO":
        return 1.0 - signal.p_market
    return None


def _candidate_from_signal(market: PolymarketMarket, signal: SignalLike) -> SchedulerCandidate | None:
    if not signal.is_actionable or signal.direction not in ("YES", "NO"):
        return None
    if signal.p_market is None:
        return None
    size = signal.size_final if signal.size_final is not None else signal.recommended_size
    if size is None or size <= 0:
        return None
    price = _entry_price(signal)
    if price is None or not 0.0 < price < 1.0:
        return None

    evidence = {
        "count_quality": signal.count_quality,
        "window_status": signal.window_status,
        "blocked_reasons": list(signal.blocked_reasons),
        "tradeability": dict(signal.tradeability),
        "execution_mode": "paper_only",
        "strategy_id": SCHEDULER_STRATEGY_ID,
        "entry_reason": SCHEDULER_ENTRY_REASON,
    }
    return SchedulerCandidate(
        market_id=signal.market_id,
        question=signal.question,
        direction=signal.direction,
        p_final=signal.p_final,
        p_market=signal.p_market,
        size=size,
        tweets_so_far=signal.tweets_so_far,
        evidence=evidence,
    )


def _paper_payload(market: PolymarketMarket, signal: SignalLike, candidate: SchedulerCandidate) -> dict:
    payload = {
        "market_id": candidate.market_id,
        "event_slug": market.slug,
        "bracket": _bracket_label(signal),
        "question": candidate.question,
        "period_label": _period_label(market),
        "market_close_date": market.close_date,
        "tweets_so_far": candidate.tweets_so_far,
        "direction": candidate.direction,
        "strategy_id": SCHEDULER_STRATEGY_ID,
        "entry_reason": SCHEDULER_ENTRY_REASON,
        "entry_price": _entry_price(signal),
        "size": candidate.size,
        "p_model": signal.p_model,
        "p_final": candidate.p_final,
        "p_market": candidate.p_market,
        "kelly": signal.kelly_fraction,
    }
    signal_recorded_at = getattr(signal, "signal_recorded_at", None)
    quote_snapshot_id = getattr(signal, "quote_snapshot_id", None)
    if signal_recorded_at:
        payload["signal_recorded_at"] = signal_recorded_at
    if quote_snapshot_id:
        payload["quote_snapshot_id"] = quote_snapshot_id
    return payload


def _journal_payload(
    market: PolymarketMarket,
    signal: SignalLike,
    candidate: SchedulerCandidate,
    *,
    bankroll: float,
    collection_run_id: str | None = None,
) -> dict:
    signal_time = getattr(signal, "signal_recorded_at", None) or datetime.now(
        timezone.utc
    ).isoformat()
    quote_snapshot_id = getattr(signal, "quote_snapshot_id", None)
    intended_price = _entry_price(signal)
    missing_data_reasons = []
    if not getattr(signal, "signal_recorded_at", None):
        missing_data_reasons.append("signal_recorded_at_missing")
    if not quote_snapshot_id:
        missing_data_reasons.append("quote_snapshot_id_missing")
    if intended_price is None:
        missing_data_reasons.append("intended_price_missing")

    payload = {
        "mode": "dry_run",
        "market_id": candidate.market_id,
        "bracket": _bracket_label(signal),
        "direction": candidate.direction,
        "strategy_id": SCHEDULER_STRATEGY_ID,
        "entry_reason": SCHEDULER_ENTRY_REASON,
        "signal_time": signal_time,
        "p_final": candidate.p_final,
        "p_market": candidate.p_market,
        "edge": (
            candidate.p_final - candidate.p_market
            if candidate.direction == "YES"
            else candidate.p_market - candidate.p_final
        ),
        "quote_snapshot_id": quote_snapshot_id or "",
        "opened_at": signal_time,
        "submitted_at": signal_time,
        "simulated_filled_at": signal_time,
        "latency_seconds": 0.0,
        "intended_price": intended_price,
        "fill_price": intended_price,
        "slippage": 0.0,
        "bankroll": bankroll,
        "per_trade_cap": candidate.size,
        "exposure_cap": candidate.size,
        "loss_limit_status": "paper_only",
        "decision_reason": "actionable_signal",
        "blockers": json.dumps(list(signal.blocked_reasons), separators=(",", ":")),
        "missing_data_reasons": json.dumps(missing_data_reasons, separators=(",", ":")),
    }
    signal_collection_run_id = getattr(signal, "collection_run_id", None)
    if collection_run_id or signal_collection_run_id:
        payload["collection_run_id"] = collection_run_id or signal_collection_run_id
    return payload


async def run_paper_scheduler_cycle(
    *,
    dry_run: bool = True,
    bankroll: float = 1000.0,
    market_provider: MarketProvider = _default_market_provider,
    signal_provider: SignalProvider | None = None,
    paper_trade_writer: PaperTradeWriter = _noop_writer,
    dry_run_journal_writer: DryRunJournalWriter = _noop_writer,
    auto_resolver: AutoResolver = _noop_resolver,
    existing_open_provider: ExistingOpenProvider | None = None,
    collection_run_id: str | None = None,
) -> SchedulerCycleResult:
    _assert_paper_execution_mode()
    if signal_provider is None:
        raise ValueError("signal_provider is required until the cron wrapper wires count-signals")

    markets = await market_provider()
    existing_open = await existing_open_provider() if existing_open_provider else set()
    skipped_reasons: dict[str, int] = {}
    candidates: list[SchedulerCandidate] = []
    errors: list[SchedulerError] = []
    paper_trades_written = 0
    signals_seen = 0

    for market in markets:
        try:
            signal = await signal_provider(market)
        except Exception as exc:
            skipped_reasons["signal_error"] = skipped_reasons.get("signal_error", 0) + 1
            errors.append(SchedulerError(stage="signal", market_id=market.id, message=str(exc)))
            continue
        signals_seen += 1
        candidate = _candidate_from_signal(market, signal)
        if candidate is None:
            reasons = getattr(signal, "blocked_reasons", []) or ["not_actionable"]
            for reason in reasons:
                skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1
            continue
        trade_key = (candidate.market_id, candidate.direction, SCHEDULER_STRATEGY_ID)
        if trade_key in existing_open:
            reason = f"already_open_{SCHEDULER_STRATEGY_ID}"
            skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1
            continue
        candidates.append(candidate)
        if not dry_run:
            try:
                await paper_trade_writer(_paper_payload(market, signal, candidate))
            except Exception as exc:
                skipped_reasons["write_error"] = skipped_reasons.get("write_error", 0) + 1
                errors.append(SchedulerError(stage="write", market_id=market.id, message=str(exc)))
                continue
            paper_trades_written += 1
            existing_open.add(trade_key)
        else:
            await dry_run_journal_writer(
                _journal_payload(
                    market,
                    signal,
                    candidate,
                    bankroll=bankroll,
                    collection_run_id=collection_run_id,
                )
            )

    if not dry_run:
        try:
            await auto_resolver()
        except Exception as exc:
            skipped_reasons["auto_resolve_error"] = skipped_reasons.get("auto_resolve_error", 0) + 1
            errors.append(SchedulerError(stage="auto_resolve", market_id=None, message=str(exc)))

    return SchedulerCycleResult(
        dry_run=dry_run,
        markets_seen=len(markets),
        signals_seen=signals_seen,
        actionable=len(candidates),
        paper_trades_written=paper_trades_written,
        skipped_reasons=skipped_reasons,
        candidates=tuple(candidates),
        errors=tuple(errors),
    )


async def run_backend_paper_scheduler_cycle(
    api: SchedulerBackendClient,
    *,
    dry_run: bool = True,
    bankroll: float = 1000.0,
    record_status: bool = False,
    refresh_backup: bool = False,
    backup_max_age_minutes: int = 1440,
    collection_run_id: str | None = None,
) -> SchedulerCycleResult:
    effective_collection_run_id = collection_run_id or str(uuid.uuid4())

    async def market_provider() -> list[PolymarketMarket]:
        return await api.fetch_markets()

    async def signal_provider(market: PolymarketMarket) -> BackendSignal:
        return await api.count_signal(
            market,
            bankroll=bankroll,
            collection_run_id=effective_collection_run_id,
        )

    result = await run_paper_scheduler_cycle(
        dry_run=dry_run,
        bankroll=bankroll,
        market_provider=market_provider,
        signal_provider=signal_provider,
        paper_trade_writer=api.create_paper_trade,
        dry_run_journal_writer=api.record_manual_execution_journal,
        auto_resolver=api.auto_resolve,
        existing_open_provider=api.fetch_open_trade_keys,
        collection_run_id=effective_collection_run_id,
    )
    if record_status:
        await api.record_scheduler_run(
            result,
            collection_run_id=effective_collection_run_id,
        )
    if refresh_backup:
        health = await api.scheduler_health(backup_max_age_minutes=backup_max_age_minutes)
        if not bool(dict(health.get("backup") or {}).get("fresh")):
            await api.create_duckdb_backup()
    return result


def _result_payload(result: SchedulerCycleResult) -> dict:
    return {
        "dry_run": result.dry_run,
        "markets_seen": result.markets_seen,
        "signals_seen": result.signals_seen,
        "actionable": result.actionable,
        "paper_trades_written": result.paper_trades_written,
        "skipped_reasons": result.skipped_reasons,
        "errors": [error.__dict__ for error in result.errors],
    }


def _format_result(result: SchedulerCycleResult) -> str:
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **_result_payload(result),
        "candidates": [candidate.__dict__ for candidate in result.candidates],
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one paper-only scheduler cycle.")
    parser.add_argument("--backend-url", default=os.getenv("PAPER_SCHEDULER_BACKEND_URL", "http://127.0.0.1:8000/api"))
    parser.add_argument("--api-key", default=os.getenv("API_KEY"))
    parser.add_argument("--bankroll", type=float, default=1000.0)
    parser.add_argument("--apply", action="store_true", help="Write paper trades and run auto-resolve. Default is dry-run.")
    parser.add_argument("--dry-run", action="store_true", help="Explicit no-write mode. This is the default.")
    parser.add_argument(
        "--record-status",
        action="store_true",
        help="Record scheduler run metadata through the backend API. Apply mode records status automatically.",
    )
    parser.add_argument(
        "--refresh-backup",
        action="store_true",
        help=(
            "After the cycle, trigger a backend DuckDB backup only if "
            "/scheduler-health reports backup.fresh=false."
        ),
    )
    parser.add_argument(
        "--backup-max-age-minutes",
        type=int,
        default=int(os.getenv("PAPER_SCHEDULER_BACKUP_MAX_AGE_MINUTES", "1440")),
        help="Freshness SLA used by --refresh-backup. Defaults to 1440 minutes.",
    )
    parser.add_argument(
        "--collection-run-id",
        default=None,
        help="Optional explicit collection run id. Defaults to a generated UUID per cycle.",
    )
    return parser.parse_args()


async def _amain() -> None:
    args = _parse_args()
    api = SchedulerBackendClient(base_url=args.backend_url, api_key=args.api_key)
    try:
        result = await run_backend_paper_scheduler_cycle(
            api,
            dry_run=not args.apply,
            bankroll=args.bankroll,
            record_status=args.apply or args.record_status,
            refresh_backup=args.refresh_backup,
            backup_max_age_minutes=args.backup_max_age_minutes,
            collection_run_id=args.collection_run_id,
        )
        print(_format_result(result))
    finally:
        await api.aclose()


if __name__ == "__main__":
    asyncio.run(_amain())
