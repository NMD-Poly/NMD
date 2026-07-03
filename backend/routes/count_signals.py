"""POST /api/count-signals — Poisson-based trading signal for tweet-count brackets.

Market data (question, close_date, p_market, etc.) is passed directly in the request
body — the frontend already has it from /api/markets. This avoids an extra Gamma API
call and sidesteps Gamma's conditionId lookup returning wrong markets.

Flow:
1. Parse bracket (e.g. "<40", "90-114", "240+") and period start from question text
2. Fetch @elonmusk tweet count for elapsed period from XTracker
3. Poisson P(final_count ∈ bracket) → p_model
4. EV / fees / Kelly / gamma pipeline → signal
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from dateutil import parser as dateparser
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from backend.data.clob import BookLevel, OrderBook, fetch_book
from backend.data.historical_rates import load_model
from backend.data.xtracker_count import apply_count_correction, fetch_tweet_count
from backend.engine.anomaly import VolumePoint, adams_gap
from backend.db import (
    ensure_signal_history_table,
    ensure_signal_quote_snapshots_table,
    get_db,
)
from backend.engine.ev import compute_ev, horizon_label, kelly_safety_for_horizon
from backend.engine.fees import apply_fees
from backend.engine.gamma_reduction import gamma_factor, reduce_size
from backend.engine.kelly import cap_position_size, compute_kelly
from backend.engine.microstructure import compute_metrics, compute_slippage
from backend.engine.tweet_count import compute_bracket_probability
from backend.models.schemas import MicrostructureBlock

# Load once at import time — uses historical prior if data is available
_RATE_MODEL = load_model()

logger = logging.getLogger(__name__)
router = APIRouter()

MIN_OBSERVED: float = 0.15
MIN_TWEETS: int = 1
P_FLOOR: float = 0.12
DELTA_MAX: float = 0.15
MAX_SPREAD_ALLOWED: float = 0.05
MIN_VOLUME_24H_USD: float = 1000.0

WINDOW_NOT_STARTED = "not_started"
WINDOW_LIVE = "live"
WINDOW_CLOSED = "closed"

_BRACKET_RANGE_RE = re.compile(
    r"(?:post\s+)?(\d+)\s*[–\-]\s*(\d+)\s+(?:tweets?|times?|posts?)",
    re.IGNORECASE,
)
_BRACKET_BETWEEN_RE = re.compile(
    r"between\s+(\d+)\s+and\s+(\d+)\s*(?:tweets?|times?|posts?)?",
    re.IGNORECASE,
)
_BRACKET_OPEN_RE = re.compile(
    r"(?:post\s+)?(\d+)\+\s*(?:tweets?|times?|posts?)",
    re.IGNORECASE,
)
_BRACKET_OR_MORE_RE = re.compile(
    r"(\d+)\s+or\s+more\s*(?:tweets?|times?|posts?)?",
    re.IGNORECASE,
)
_BRACKET_GT_RE = re.compile(
    r"(?:more|over)\s+than\s+(\d+)\s*(?:tweets?|times?|posts?)?",
    re.IGNORECASE,
)
_BRACKET_LT_RE = re.compile(
    r"(?:post\s+<|(?:less|fewer)\s+than\s+)(\d+)\s*(?:tweets?|times?|posts?)?",
    re.IGNORECASE,
)
_PERIOD_FROM_RE   = re.compile(r"from\s+(.+?)\s+to\s+(.+?)(?:\?|$)", re.IGNORECASE)
_PERIOD_IN_RE     = re.compile(r"in\s+([A-Za-z]+\s+\d{4})",          re.IGNORECASE)

_COUNT_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_TTL = 60.0
_SIGNAL_HISTORY_LOG_COUNT = 0
_SIGNAL_HISTORY_DEDUP_WINDOW = timedelta(minutes=5)
_SIGNAL_HISTORY_RETENTION = timedelta(days=14)


def _cache_get(key: str) -> Any | None:
    entry = _COUNT_CACHE.get(key)
    if entry and time.monotonic() - entry[0] < _CACHE_TTL:
        return entry[1]
    return None


def _cache_set(key: str, value: Any) -> None:
    _COUNT_CACHE[key] = (time.monotonic(), value)


def _parse_bracket(question: str) -> tuple[int, int | None]:
    m = _BRACKET_RANGE_RE.search(question)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _BRACKET_BETWEEN_RE.search(question)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _BRACKET_OPEN_RE.search(question)
    if m:
        return int(m.group(1)), None
    m = _BRACKET_OR_MORE_RE.search(question)
    if m:
        return int(m.group(1)), None
    m = _BRACKET_GT_RE.search(question)
    if m:
        return int(m.group(1)) + 1, None
    # "<40 tweets" → 0 to N-1
    m = _BRACKET_LT_RE.search(question)
    if m:
        return 0, int(m.group(1)) - 1
    raise ValueError(f"Cannot parse bracket from: {question!r}")


def _format_bracket(question: str, bracket_min: int, bracket_max: int | None) -> str:
    if _BRACKET_LT_RE.search(question):
        return f"<{(bracket_max or 0) + 1}"
    if bracket_max is None:
        return f"{bracket_min}+"
    return f"{bracket_min}-{bracket_max}"


def _parse_period_start(question: str, close_dt: datetime) -> datetime:
    year = close_dt.year

    # "from May 7 to May 9"
    m = _PERIOD_FROM_RE.search(question)
    if m:
        start_str = m.group(1).strip()
        if str(year) not in start_str:
            start_str = f"{start_str}, {year}"
        dt = dateparser.parse(start_str)
        if dt:
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)

    # "in May 2026" → first day of that month
    m = _PERIOD_IN_RE.search(question)
    if m:
        dt = dateparser.parse(m.group(1).strip())
        if dt:
            dt = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)

    raise ValueError(f"Cannot extract period start from: {question!r}")


class CountSignalRequest(BaseModel):
    """Market data passed from frontend — avoids re-fetching from Gamma."""
    collection_run_id: str | None = None
    market_id: str
    question: str
    close_date: str           # ISO string, e.g. "2026-05-09T16:00:00Z"
    start_date: str | None    # event startTime — actual period start (e.g. "2026-05-07T16:00:00Z")
    p_market: float           # yes_price (0–1)
    polymarket_url: str | None = None
    slug: str | None = None
    fee_rate: float | None = None
    fee_exponent: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    volume_24h: float | None = None
    token_id: str | None = None
    active: bool = True
    closed: bool = False
    accepting_orders: bool | None = None
    resolved: bool = False
    is_tradable: bool = True
    bankroll: float = 1000.0

    @field_validator("market_id", "question")
    @classmethod
    def _nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("field cannot be empty")
        return v.strip()

    @field_validator("p_market")
    @classmethod
    def _prob_range(cls, v: float) -> float:
        if not 0 <= v <= 1:
            raise ValueError("p_market must be in [0, 1]")
        return v

    @field_validator("fee_rate")
    @classmethod
    def _fee_rate_valid(cls, v: float | None) -> float | None:
        if v is not None and v < 0:
            raise ValueError("fee_rate must be non-negative")
        return v

    @field_validator("fee_exponent")
    @classmethod
    def _fee_exponent_valid(cls, v: float | None) -> float | None:
        if v is not None and v <= 0:
            raise ValueError("fee_exponent must be positive")
        return v

    @field_validator("best_bid", "best_ask")
    @classmethod
    def _book_price_valid(cls, v: float | None) -> float | None:
        if v is not None and not 0 <= v <= 1:
            raise ValueError("best_bid/best_ask must be in [0, 1]")
        return v

    @field_validator("volume_24h")
    @classmethod
    def _volume_valid(cls, v: float | None) -> float | None:
        if v is not None and v < 0:
            raise ValueError("volume_24h must be non-negative")
        return v

    @field_validator("bankroll")
    @classmethod
    def _positive(cls, v: float) -> float:
        if v < 0:
            raise ValueError("bankroll must be non-negative")
        return v


class CountSignalResponse(BaseModel):
    market_id: str
    question: str
    collection_run_id: str | None = None
    bracket: str
    bracket_min: int
    bracket_max: int | None
    tweets_so_far: int
    xtracker_raw: int = 0
    xtracker_corrected: int = 0
    hours_elapsed: float
    hours_remaining: float
    effective_elapsed: float      # activity-weighted elapsed hours
    effective_remaining: float    # activity-weighted remaining hours
    rate_per_hour: float
    expected_total: float
    ci_low: float
    ci_high: float
    model_alpha: float            # posterior α (Gamma-Poisson)
    model_beta: float             # posterior β
    p_model: float
    p_final: float
    execution_mode: str = "paper_only"
    sizing_mode: str = "simulation"
    p_market: float | None
    edge: float | None
    direction: str
    fee: float | None
    net_edge: float | None
    ev_roi: float | None
    ev_roi_net: float | None
    ev_threshold: float | None
    kelly_fraction: float | None
    recommended_size: float | None
    size_final: float | None
    gamma_factor: float
    horizon_hours: float
    horizon_label: str
    polymarket_url: str | None
    slug: str | None
    adams_gap_active: bool = False
    adams_gap_reason: str = "INSUFFICIENT_DATA"
    count_source: str = "xtracker_posts"
    count_quality: str = "ok"
    degrade_reason: str | None = None
    window_status: str = WINDOW_LIVE
    hours_until_start: float = 0.0
    blocked_reasons: list[str] = Field(default_factory=list)
    is_actionable: bool = False
    tradeability: dict[str, bool]
    microstructure: MicrostructureBlock | None = None
    signal_recorded_at: str | None = None
    quote_snapshot_id: str | None = None


class SignalHistoryRecord(BaseModel):
    recorded_at: str
    p_model: float
    p_final: float
    p_market: float | None
    tweets_so_far: int


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.astimezone(timezone.utc)
    return value.astimezone(timezone.utc)


def _book_levels_json(levels: list[BookLevel], *, limit: int = 5) -> str:
    return json.dumps(
        [{"price": level.price, "size": level.size} for level in levels[:limit]],
        separators=(",", ":"),
    )


def _book_timestamp_to_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        numeric = float(value)
    except ValueError:
        return None
    if numeric > 10_000_000_000:
        numeric = numeric / 1000.0
    return datetime.fromtimestamp(numeric, timezone.utc)


def _log_signal_history(
    *,
    market_id: str,
    bracket: str,
    p_model: float,
    p_final: float,
    p_market: float | None,
    tweets_so_far: int,
    direction: str,
    edge: float | None,
    fee: float | None,
    net_edge: float | None,
    ev_roi: float | None,
    ev_roi_net: float | None,
    ev_threshold: float | None,
    kelly_fraction: float | None,
    recommended_size: float | None,
    size_final: float | None,
    is_actionable: bool,
    blocked_reasons: list[str],
    best_bid: float | None,
    best_ask: float | None,
    spread: float | None,
    slippage: float | None,
    volume_24h: float | None,
    count_quality: str,
    window_status: str,
    hours_remaining: float,
    effective_elapsed: float,
    effective_remaining: float,
    observed_at: datetime | None = None,
    collection_run_id: str | None = None,
    recorded_at: datetime | None = None,
) -> datetime | None:
    global _SIGNAL_HISTORY_LOG_COUNT

    conn = None
    db_dependency = None
    try:
        db_dependency = get_db()
        conn = next(db_dependency)
        ensure_signal_history_table(conn)
        now = _as_utc(recorded_at or datetime.now(timezone.utc))
        collected_at = datetime.now(timezone.utc)
        signal_observed_at = _as_utc(observed_at or now)
        last = conn.execute(
            """
            SELECT recorded_at, COALESCE(p_final, p_model)
            FROM signal_history
            WHERE market_id = ? AND bracket = ?
            ORDER BY recorded_at DESC
            LIMIT 1
            """,
            [market_id, bracket],
        ).fetchone()

        should_insert = True
        durable_recorded_at = now
        if last is not None:
            last_recorded_at = _as_utc(last[0])
            last_p_signal = float(last[1])
            recent_duplicate = now - last_recorded_at <= _SIGNAL_HISTORY_DEDUP_WINDOW
            model_changed = abs(p_final - last_p_signal) > 0.005
            should_insert = (not recent_duplicate) or model_changed
            if not should_insert:
                # Preserve chart dedup while keeping returned source links durable.
                durable_recorded_at = last_recorded_at

        if should_insert:
            conn.execute(
                """
                INSERT INTO signal_history
                    (
                        market_id, bracket, recorded_at, p_model, p_final, p_market, tweets_so_far,
                        observed_at, collected_at, collection_run_id, direction, edge, fee, net_edge,
                        ev_roi, ev_roi_net, ev_threshold, kelly_fraction, recommended_size,
                        size_final, is_actionable, blocked_reasons, best_bid, best_ask,
                        spread, slippage, volume_24h,
                        count_quality, window_status, hours_remaining, effective_elapsed,
                        effective_remaining, quote_recorded_at
                    )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    market_id,
                    bracket,
                    now,
                    p_model,
                    p_final,
                    p_market,
                    tweets_so_far,
                    signal_observed_at,
                    collected_at,
                    collection_run_id,
                    direction,
                    edge,
                    fee,
                    net_edge,
                    ev_roi,
                    ev_roi_net,
                    ev_threshold,
                    kelly_fraction,
                    recommended_size,
                    size_final,
                    is_actionable,
                    json.dumps(blocked_reasons, separators=(",", ":")),
                    best_bid,
                    best_ask,
                    spread,
                    slippage,
                    volume_24h,
                    count_quality,
                    window_status,
                    hours_remaining,
                    effective_elapsed,
                    effective_remaining,
                    now,
                ],
            )

        _SIGNAL_HISTORY_LOG_COUNT += 1
        if _SIGNAL_HISTORY_LOG_COUNT % 100 == 0:
            conn.execute(
                "DELETE FROM signal_history WHERE recorded_at < ?",
                [now - _SIGNAL_HISTORY_RETENTION],
            )
        return durable_recorded_at
    except Exception:
        logger.exception("Failed to log signal history")
        return None
    finally:
        if db_dependency is not None:
            db_dependency.close()


def _log_signal_quote_snapshot(
    *,
    quote_snapshot_id: str,
    market_id: str,
    bracket: str,
    token_id: str | None,
    side: str,
    signal_recorded_at: datetime,
    book: OrderBook | None,
    slippage: float | None,
    missing_reason: str | None,
    collection_run_id: str | None = None,
) -> bool:
    db_dependency = None
    try:
        db_dependency = get_db()
        conn = next(db_dependency)
        ensure_signal_quote_snapshots_table(conn)

        status = "ok"
        if book is None or book.is_empty or missing_reason is not None:
            status = "missing"

        book_timestamp = _book_timestamp_to_utc(book.timestamp if book else None)
        collected_at = datetime.now(timezone.utc)
        quote_age_ms = None
        if book_timestamp is not None:
            quote_age_ms = max(
                0,
                int((_as_utc(signal_recorded_at) - book_timestamp).total_seconds() * 1000),
            )

        best_bid = book.best_bid.price if book and book.best_bid else None
        best_ask = book.best_ask.price if book and book.best_ask else None
        spread = None
        if best_bid is not None and best_ask is not None:
            spread = max(0.0, best_ask - best_bid)

        conn.execute(
            """
            INSERT INTO signal_quote_snapshots (
                id, market_id, bracket, token_id, side, signal_recorded_at,
                book_timestamp, collected_at, collection_run_id, quote_age_ms,
                best_bid, best_ask, spread,
                slippage, bid_levels_json, ask_levels_json, status,
                missing_reason
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                quote_snapshot_id,
                market_id,
                bracket,
                token_id,
                side,
                _as_utc(signal_recorded_at),
                book_timestamp,
                collected_at,
                collection_run_id,
                quote_age_ms,
                best_bid,
                best_ask,
                spread,
                slippage,
                _book_levels_json(book.bids) if book else "[]",
                _book_levels_json(book.asks) if book else "[]",
                status,
                missing_reason,
            ],
        )
        return True
    except Exception:
        logger.exception("Failed to log signal quote snapshot")
        return False
    finally:
        if db_dependency is not None:
            db_dependency.close()


def _linear_pool_weight(*, effective_elapsed: float, effective_remaining: float) -> float:
    total = effective_elapsed + effective_remaining
    if total <= 0:
        return 1.0
    return min(1.0, max(0.0, effective_elapsed / total))


def _tradeability_status(
    *,
    best_bid: float | None,
    best_ask: float | None,
    volume_24h: float | None,
) -> dict[str, bool]:
    spread_ok = True
    if best_bid is not None and best_ask is not None:
        if best_ask < best_bid:
            spread_ok = False
        else:
            spread_ok = (best_ask - best_bid) <= MAX_SPREAD_ALLOWED

    liquidity_ok = True
    if volume_24h is not None:
        liquidity_ok = volume_24h >= MIN_VOLUME_24H_USD

    # We use 24h notional as a depth proxy when full L2 book is unavailable.
    depth_ok = liquidity_ok
    return {
        "spread_ok": spread_ok,
        "depth_ok": depth_ok,
        "liquidity_ok": liquidity_ok,
        "book_ok": True,
        "slippage_ok": True,
    }


def _append_reason(reasons: list[str], reason: str, condition: bool) -> None:
    if condition and reason not in reasons:
        reasons.append(reason)


def _json_safe_float(value: float | None) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return value


@router.post("/count-signals", response_model=CountSignalResponse)
async def get_count_signal(
    body: CountSignalRequest,
):
    """Poisson-based trading signal for a Musk tweet-count bracket market."""

    try:
        bracket_min, bracket_max = _parse_bracket(body.question)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    count_source = "xtracker_posts"
    count_quality = "ok"
    degrade_reason: str | None = None

    try:
        close_date_str = body.close_date
        # Gamma returns date-only strings; Polymarket closes at 12pm ET = 16:00 UTC
        if "T" not in close_date_str:
            close_date_str = f"{close_date_str}T16:00:00Z"
        close_dt = datetime.fromisoformat(close_date_str.replace("Z", "+00:00"))
        if close_dt.tzinfo is None:
            close_dt = close_dt.replace(tzinfo=timezone.utc)
    except Exception:
        raise HTTPException(status_code=422, detail=f"Unparseable close_date: {body.close_date!r}")

    # Use event startTime when available — it's the authoritative period start (e.g. 12pm ET).
    # Fall back to parsing question text only when startTime is missing.
    if body.start_date:
        try:
            period_start = datetime.fromisoformat(body.start_date.replace("Z", "+00:00"))
            if period_start.tzinfo is None:
                period_start = period_start.replace(tzinfo=timezone.utc)
        except Exception:
            raise HTTPException(status_code=422, detail=f"Unparseable start_date: {body.start_date!r}")
    else:
        # Missing structured event boundary is a data-quality warning.
        count_quality = "degraded"
        degrade_reason = "missing_window_bounds"
        try:
            period_start = _parse_period_start(body.question, close_dt)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    if period_start >= close_dt:
        count_quality = "degraded"
        degrade_reason = "invalid_window_bounds"
        period_start = close_dt - timedelta(hours=24)

    now = datetime.now(timezone.utc)
    total_hours = max((close_dt - period_start).total_seconds() / 3600, 1.0)
    hours_until_start = max((period_start - now).total_seconds() / 3600, 0.0)
    is_pre_start = now < period_start
    window_status = (
        WINDOW_NOT_STARTED
        if is_pre_start
        else WINDOW_CLOSED if now >= close_dt else WINDOW_LIVE
    )
    market_status_blocks: list[str] = []
    if body.closed or body.resolved:
        market_status_blocks.append("market_closed")
    if body.accepting_orders is False:
        market_status_blocks.append("orders_closed")
    if not body.active:
        market_status_blocks.append("market_inactive")
    if not body.is_tradable and not market_status_blocks:
        market_status_blocks.append("not_tradable")
    market_is_tradable = not market_status_blocks

    hours_elapsed = 0.0 if is_pre_start else max((now - period_start).total_seconds() / 3600, 0.1)
    hours_remaining = max((close_dt - now).total_seconds() / 3600, 0.0)

    if is_pre_start:
        raw_count = 0
        tweets_so_far = 0
        count_source = "prior"
        count_observed_at = now
    else:
        cache_key = f"{body.slug or ''}:{period_start.isoformat()}:{close_dt.isoformat()}"
        cached_count = _cache_get(cache_key)
        if cached_count is not None:
            raw_count = max(0, int(cached_count))
        else:
            try:
                raw_count = await fetch_tweet_count(period_start, min(now, close_dt))
            except Exception as exc:
                raise HTTPException(status_code=503, detail=f"XTracker unavailable: {exc}")
            _cache_set(cache_key, raw_count)

        count_observed_at = datetime.now(timezone.utc)
        tweets_so_far = apply_count_correction(raw_count)
        logger.info(
            "XTracker raw=%d corrected=%d",
            raw_count,
            tweets_so_far,
        )
    tradeability = _tradeability_status(
        best_bid=body.best_bid,
        best_ask=body.best_ask,
        volume_24h=body.volume_24h,
    )
    microstructure: MicrostructureBlock | None = None
    book: OrderBook | None = None
    book_fetch_failed = False
    book_empty = False
    book_evidence_required = (
        market_is_tradable
        and window_status == WINDOW_LIVE
        and body.p_market > 0.0
    )

    if book_evidence_required:
        if body.token_id:
            try:
                book = await fetch_book(body.token_id)
            except Exception as exc:
                logger.warning("CLOB book fetch failed for %s: %s", body.token_id, exc)
                book = None
                book_fetch_failed = True

            if book is None:
                tradeability["book_ok"] = False
                tradeability["depth_ok"] = False
            elif book.is_empty:
                book_empty = True
                tradeability["book_ok"] = False
                tradeability["depth_ok"] = False
            else:
                metrics = compute_metrics(book)
                tradeability["book_ok"] = True
                tradeability["spread_ok"] = metrics.spread <= MAX_SPREAD_ALLOWED
                tradeability["depth_ok"] = not metrics.is_thin
                microstructure = MicrostructureBlock(
                    obi=metrics.obi,
                    vamp=metrics.vamp,
                    best_bid=metrics.best_bid,
                    best_ask=metrics.best_ask,
                    spread=metrics.spread,
                    bid_size=metrics.bid_size,
                    ask_size=metrics.ask_size,
                    is_thin=metrics.is_thin,
                    slippage=0.0,
                )
        else:
            tradeability["book_ok"] = False
            tradeability["depth_ok"] = False

    count_result = compute_bracket_probability(
        tweets_so_far=tweets_so_far,
        bracket_min=bracket_min,
        bracket_max=bracket_max,
        period_start=period_start,
        now=period_start if is_pre_start else now,
        period_end=close_dt,
        model=_RATE_MODEL,
    )

    g_factor  = gamma_factor(hours_remaining, total_hours)
    elapsed_fraction = min(1.0, max(0.0, hours_elapsed / total_hours))

    p_model = count_result.p_model
    p_final = p_model
    p_market: float | None = None
    edge: float | None = None
    direction = "NONE"
    raw_direction = "NONE"
    fee: float | None = None
    net_edge: float | None = None
    ev_roi: float | None = None
    ev_roi_net: float | None = None
    ev_threshold: float | None = None
    kelly_fraction: float | None = None
    recommended_size: float | None = None
    size_final: float | None = None
    blocked_reasons: list[str] = []

    volume_history: list[VolumePoint] = []
    gap_result = adams_gap(
        volume_history=volume_history,
        last_tweet_at=None,
    )

    _append_reason(blocked_reasons, "window_not_started", is_pre_start)
    _append_reason(blocked_reasons, "window_closed", window_status == WINDOW_CLOSED)
    for reason in market_status_blocks:
        _append_reason(blocked_reasons, reason, True)
    book_unavailable = book_evidence_required and (
        not body.token_id or book_fetch_failed or book is None or book_empty
    )
    _append_reason(blocked_reasons, "book_unavailable", book_unavailable)
    _append_reason(blocked_reasons, "missing_price", body.p_market <= 0.0)
    _append_reason(blocked_reasons, "wide_spread", not tradeability["spread_ok"])
    _append_reason(blocked_reasons, "low_liquidity", not tradeability["liquidity_ok"])
    _append_reason(blocked_reasons, "low_depth", not tradeability["depth_ok"])
    _append_reason(blocked_reasons, "degraded_count", count_quality != "ok")
    if degrade_reason:
        _append_reason(blocked_reasons, degrade_reason, True)
    _append_reason(blocked_reasons, "adams_gap", gap_result.active)

    if body.p_market > 0.0 and not is_pre_start:
        p_market = min(0.999, body.p_market)
        pool_weight = _linear_pool_weight(
            effective_elapsed=count_result.effective_elapsed,
            effective_remaining=count_result.effective_remaining,
        )
        p_final = (pool_weight * p_model) + ((1.0 - pool_weight) * p_market)
        edge = round(p_final - p_market, 4)
        raw_direction = "YES" if edge > 0 else ("NO" if edge < 0 else "NONE")

        fee_block = apply_fees(
            p_final,
            p_market,
            fee_rate=body.fee_rate,
            fee_exponent=body.fee_exponent or 1.0,
        )
        ev = compute_ev(p_final, p_market, hours_remaining)

        fee = fee_block.fee
        net_edge = fee_block.net_edge
        ev_roi = round(ev.ev_roi, 4)
        ev_roi_net = fee_block.net_ev_roi
        ev_threshold = ev.ev_threshold
        has_observed_data = (
            elapsed_fraction >= MIN_OBSERVED
            or count_result.tweets_so_far >= MIN_TWEETS
        )
        market_in_floor = P_FLOOR <= p_market <= (1.0 - P_FLOOR)
        delta_within_cap = abs(p_final - p_market) <= DELTA_MAX
        slippage_ok = True
        if microstructure is not None and raw_direction != "NONE":
            slippage = compute_slippage(
                book,  # type: ignore[arg-type]
                side=raw_direction,
            )
            microstructure.slippage = round(slippage, 6)
            if abs(edge) > 0:
                slippage_ok = (slippage / abs(edge)) <= 0.5
            tradeability["slippage_ok"] = slippage_ok

        _append_reason(blocked_reasons, "no_edge", raw_direction == "NONE")
        _append_reason(blocked_reasons, "ev_below_threshold", fee_block.net_ev_roi < ev.ev_threshold)
        _append_reason(blocked_reasons, "price_floor", not market_in_floor)
        _append_reason(blocked_reasons, "delta_cap", not delta_within_cap)
        _append_reason(blocked_reasons, "short_horizon", hours_remaining < 6.0)
        _append_reason(blocked_reasons, "insufficient_observation", not has_observed_data)
        _append_reason(blocked_reasons, "high_slippage", not slippage_ok)

        signal_allowed = (
            raw_direction != "NONE"
            and fee_block.net_ev_roi >= ev.ev_threshold
            and market_in_floor
            and delta_within_cap
            and hours_remaining >= 6.0
            and has_observed_data
            and not gap_result.active
            and tradeability["spread_ok"]
            and tradeability["depth_ok"]
            and tradeability["liquidity_ok"]
            and tradeability["book_ok"]
            and tradeability["slippage_ok"]
            and count_quality == "ok"
            and market_is_tradable
        )

        if signal_allowed:
            safety = kelly_safety_for_horizon(hours_remaining)
            kelly = compute_kelly(
                p_final,
                p_market,
                body.bankroll,
                safety,
                side=raw_direction,
                net_edge=fee_block.net_edge,
            )

            size_fin = reduce_size(kelly.recommended_size, hours_remaining, total_hours)
            size_fin = cap_position_size(size_fin, body.bankroll)
            if size_fin > 0:
                direction = raw_direction
                kelly_fraction = kelly.kelly_fraction
                recommended_size = kelly.recommended_size
                size_final = round(size_fin, 2)

    if direction == "NONE":
        kelly_fraction = 0.0
        recommended_size = 0.0
        size_final = 0.0

    rounded_p_model = round(p_model, 4)
    rounded_p_final = round(p_final, 4)
    rounded_p_market = round(p_market, 4) if p_market is not None else None
    response_ev_threshold = _json_safe_float(ev_threshold)
    is_actionable = direction in ("YES", "NO") and not blocked_reasons
    history_best_bid = microstructure.best_bid if microstructure else body.best_bid
    history_best_ask = microstructure.best_ask if microstructure else body.best_ask
    history_spread = microstructure.spread if microstructure else None
    if history_spread is None and history_best_bid is not None and history_best_ask is not None:
        history_spread = max(0.0, history_best_ask - history_best_bid)
    history_slippage = microstructure.slippage if microstructure else None
    signal_recorded_at: datetime | None = None
    quote_snapshot_id: str | None = None
    bracket_label = _format_bracket(body.question, bracket_min, bracket_max)
    if (
        window_status == WINDOW_LIVE
        and rounded_p_market is not None
        and count_quality == "ok"
        and market_is_tradable
    ):
        signal_recorded_at = datetime.now(timezone.utc)
        quote_snapshot_id = str(uuid.uuid4())
        missing_quote_reason = None
        if not body.token_id:
            missing_quote_reason = "missing_token_id"
        elif book_fetch_failed:
            missing_quote_reason = "book_unavailable"
        elif book is None:
            missing_quote_reason = "book_unavailable"
        elif book_empty:
            missing_quote_reason = "book_empty"

        signal_recorded_at = _log_signal_history(
            market_id=body.market_id,
            bracket=bracket_label,
            p_model=rounded_p_model,
            p_final=rounded_p_final,
            p_market=rounded_p_market,
            tweets_so_far=count_result.tweets_so_far,
            direction=direction,
            edge=edge,
            fee=fee,
            net_edge=net_edge,
            ev_roi=ev_roi,
            ev_roi_net=ev_roi_net,
            ev_threshold=response_ev_threshold,
            kelly_fraction=kelly_fraction,
            recommended_size=recommended_size,
            size_final=size_final,
            is_actionable=is_actionable,
            blocked_reasons=blocked_reasons,
            best_bid=history_best_bid,
            best_ask=history_best_ask,
            spread=history_spread,
            slippage=history_slippage,
            volume_24h=body.volume_24h,
            count_quality=count_quality,
            window_status=window_status,
            hours_remaining=count_result.hours_remaining,
            effective_elapsed=count_result.effective_elapsed,
            effective_remaining=count_result.effective_remaining,
            observed_at=count_observed_at,
            collection_run_id=body.collection_run_id,
            recorded_at=signal_recorded_at,
        )
        if signal_recorded_at is None:
            quote_snapshot_id = None
        else:
            quote_logged = _log_signal_quote_snapshot(
                quote_snapshot_id=quote_snapshot_id,
                market_id=body.market_id,
                bracket=bracket_label,
                token_id=body.token_id,
                side=raw_direction,
                signal_recorded_at=signal_recorded_at,
                book=book,
                slippage=history_slippage,
                missing_reason=missing_quote_reason,
                collection_run_id=body.collection_run_id,
            )
            if not quote_logged:
                quote_snapshot_id = None

    return CountSignalResponse(
        market_id=body.market_id,
        question=body.question,
        collection_run_id=body.collection_run_id,
        bracket=bracket_label,
        bracket_min=bracket_min,
        bracket_max=bracket_max,
        tweets_so_far=count_result.tweets_so_far,
        xtracker_raw=raw_count,
        xtracker_corrected=count_result.tweets_so_far,
        hours_elapsed=count_result.hours_elapsed,
        hours_remaining=count_result.hours_remaining,
        effective_elapsed=count_result.effective_elapsed,
        effective_remaining=count_result.effective_remaining,
        rate_per_hour=count_result.rate_per_hour,
        expected_total=count_result.expected_total,
        ci_low=count_result.ci_low,
        ci_high=count_result.ci_high,
        model_alpha=count_result.model_alpha,
        model_beta=count_result.model_beta,
        p_model=rounded_p_model,
        p_final=rounded_p_final,
        execution_mode="paper_only",
        sizing_mode="simulation",
        p_market=rounded_p_market,
        edge=edge,
        direction=direction,
        fee=fee,
        net_edge=net_edge,
        ev_roi=ev_roi,
        ev_roi_net=ev_roi_net,
        ev_threshold=response_ev_threshold,
        kelly_fraction=kelly_fraction,
        recommended_size=recommended_size,
        size_final=size_final,
        gamma_factor=round(g_factor, 6),
        horizon_hours=round(hours_remaining, 1),
        horizon_label=horizon_label(hours_remaining),
        polymarket_url=body.polymarket_url,
        slug=body.slug,
        adams_gap_active=gap_result.active,
        adams_gap_reason=gap_result.reason,
        count_source=count_source,
        count_quality=count_quality,
        degrade_reason=degrade_reason,
        window_status=window_status,
        hours_until_start=round(hours_until_start, 1),
        blocked_reasons=blocked_reasons,
        is_actionable=is_actionable,
        tradeability=tradeability,
        microstructure=microstructure,
        signal_recorded_at=signal_recorded_at.isoformat() if signal_recorded_at else None,
        quote_snapshot_id=quote_snapshot_id,
    )


@router.get("/signal-history", response_model=list[SignalHistoryRecord])
def get_signal_history(
    market_id: str = Query(..., min_length=1),
    bracket: str = Query(..., min_length=1),
    db=Depends(get_db),
) -> list[SignalHistoryRecord]:
    ensure_signal_history_table(db)
    rows = db.execute(
        """
        SELECT recorded_at, p_model, COALESCE(p_final, p_model) AS p_final, p_market, tweets_so_far
        FROM (
            SELECT recorded_at, p_model, p_final, p_market, tweets_so_far
            FROM signal_history
            WHERE market_id = ? AND bracket = ?
            ORDER BY recorded_at DESC
            LIMIT 200
        ) recent
        ORDER BY recorded_at ASC
        """,
        [market_id, bracket],
    ).fetchall()
    return [
        SignalHistoryRecord(
            recorded_at=_as_utc(row[0]).isoformat() if isinstance(row[0], datetime) else str(row[0]),
            p_model=float(row[1]),
            p_final=float(row[2]),
            p_market=float(row[3]) if row[3] is not None else None,
            tweets_so_far=int(row[4]),
        )
        for row in rows
    ]
