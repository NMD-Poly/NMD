"""Paper trading endpoints for simulated position tracking."""

from calendar import monthrange
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Query

from backend.data.polymarket import fetch_event_actual_bracket, fetch_market_by_id
from backend.data.xtracker_count import fetch_tweet_count
from backend.db import get_db
from backend.models.schemas import (
    PaperTradeExitStatus,
    PaperTradeCreate,
    PaperTradeDirection,
    PaperTradeFillStatus,
    PaperTradeFillUpdate,
    PaperTradeRecord,
    PaperTradeResolve,
    PaperTradeStatus,
    PaperTradeStatusFilter,
    PaperTradeSummary,
)

router = APIRouter()
logger = logging.getLogger(__name__)

DEFAULT_BANKROLL = 1000.0
BANKROLL_KEY = "paper_bankroll"
DEFAULT_STRATEGY_ID = "count_signal_hold_to_resolution"
VOID_MISSING_MARKET_AFTER = timedelta(days=7)
AUTO_RESOLVE_PERIOD_GRACE = timedelta(hours=24)


def _ensure_tables(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_trades (
            id VARCHAR PRIMARY KEY,
            market_id VARCHAR NOT NULL,
            event_slug VARCHAR DEFAULT NULL,
            strategy_id VARCHAR NOT NULL DEFAULT 'count_signal_hold_to_resolution',
            entry_reason VARCHAR DEFAULT NULL,
            bracket VARCHAR NOT NULL,
            direction VARCHAR NOT NULL CHECK (direction IN ('YES', 'NO')),
            entry_price FLOAT NOT NULL,
            size FLOAT NOT NULL,
            p_model FLOAT NOT NULL,
            p_market FLOAT NOT NULL,
            kelly FLOAT,
            bankroll_before FLOAT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            status VARCHAR NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
            resolved_yes BOOLEAN,
            pnl FLOAT,
            question VARCHAR DEFAULT '',
            period_label VARCHAR DEFAULT '',
            market_close_date VARCHAR DEFAULT NULL,
            actual_bracket VARCHAR DEFAULT NULL,
            tweets_so_far INTEGER DEFAULT NULL,
            resolved_count INTEGER DEFAULT NULL,
            resolved_count_source VARCHAR DEFAULT NULL,
            resolved_count_recorded_at TIMESTAMPTZ DEFAULT NULL,
            p_final FLOAT DEFAULT NULL,
            signal_recorded_at TIMESTAMPTZ DEFAULT NULL,
            quote_snapshot_id VARCHAR DEFAULT NULL,
            manual_opened_at VARCHAR DEFAULT NULL,
            manual_submitted_at VARCHAR DEFAULT NULL,
            manual_filled_at VARCHAR DEFAULT NULL,
            intended_size FLOAT DEFAULT NULL,
            filled_size FLOAT DEFAULT NULL,
            actual_fill_price FLOAT DEFAULT NULL,
            fill_status VARCHAR NOT NULL DEFAULT 'pending',
            fill_failure_reason VARCHAR DEFAULT NULL,
            exit_status VARCHAR NOT NULL DEFAULT 'open',
            exit_reason VARCHAR DEFAULT NULL,
            exit_price FLOAT DEFAULT NULL,
            exit_signal_recorded_at TIMESTAMPTZ DEFAULT NULL,
            exit_quote_snapshot_id VARCHAR DEFAULT NULL,
            exit_recorded_at TIMESTAMPTZ DEFAULT NULL,
            round_trip_pnl FLOAT DEFAULT NULL
        )
        """
    )
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS question VARCHAR DEFAULT ''")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS event_slug VARCHAR DEFAULT NULL")
    db.execute(
        "ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS strategy_id VARCHAR DEFAULT 'count_signal_hold_to_resolution'"
    )
    db.execute("UPDATE paper_trades SET strategy_id = ? WHERE strategy_id IS NULL", [DEFAULT_STRATEGY_ID])
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS entry_reason VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS period_label VARCHAR DEFAULT ''")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS market_close_date VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS actual_bracket VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS tweets_so_far INTEGER DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS resolved_count INTEGER DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS resolved_count_source VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS resolved_count_recorded_at TIMESTAMPTZ DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS p_final FLOAT DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS signal_recorded_at TIMESTAMPTZ DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS quote_snapshot_id VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS manual_opened_at VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS manual_submitted_at VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS manual_filled_at VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS intended_size FLOAT DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS filled_size FLOAT DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS actual_fill_price FLOAT DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS fill_status VARCHAR DEFAULT 'pending'")
    db.execute("UPDATE paper_trades SET fill_status = 'pending' WHERE fill_status IS NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS fill_failure_reason VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS exit_status VARCHAR DEFAULT 'open'")
    db.execute("UPDATE paper_trades SET exit_status = 'open' WHERE exit_status IS NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS exit_reason VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS exit_price FLOAT DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS exit_signal_recorded_at TIMESTAMPTZ DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS exit_quote_snapshot_id VARCHAR DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS exit_recorded_at TIMESTAMPTZ DEFAULT NULL")
    db.execute("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS round_trip_pnl FLOAT DEFAULT NULL")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_config (
            key VARCHAR PRIMARY KEY,
            value VARCHAR NOT NULL
        )
        """
    )
    db.execute(
        "INSERT OR IGNORE INTO paper_config (key, value) VALUES (?, ?)",
        [BANKROLL_KEY, str(DEFAULT_BANKROLL)],
    )


def _get_bankroll(db: duckdb.DuckDBPyConnection) -> float:
    row = db.execute(
        "SELECT value FROM paper_config WHERE key = ?",
        [BANKROLL_KEY],
    ).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO paper_config (key, value) VALUES (?, ?)",
            [BANKROLL_KEY, str(DEFAULT_BANKROLL)],
        )
        return DEFAULT_BANKROLL
    return float(row[0])


def _set_bankroll(db: duckdb.DuckDBPyConnection, bankroll: float) -> None:
    db.execute(
        "UPDATE paper_config SET value = ? WHERE key = ?",
        [str(bankroll), BANKROLL_KEY],
    )


def _trade_select_sql() -> str:
    return """
        SELECT id, market_id, bracket, direction, entry_price, size, p_model,
               p_market, kelly, bankroll_before, created_at, status,
               resolved_yes, pnl, question, period_label, market_close_date,
               actual_bracket, tweets_so_far, resolved_count,
               resolved_count_source, resolved_count_recorded_at,
               p_final, event_slug, signal_recorded_at, quote_snapshot_id,
               manual_opened_at, manual_submitted_at, manual_filled_at,
               intended_size, filled_size, actual_fill_price, fill_status,
               fill_failure_reason, strategy_id, entry_reason, exit_status,
               exit_reason, exit_price, exit_signal_recorded_at,
               exit_quote_snapshot_id, exit_recorded_at, round_trip_pnl
        FROM paper_trades
    """


def _timestamp_to_utc_iso(value) -> str | None:
    if value is None:
        return None
    if not hasattr(value, "isoformat"):
        return str(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _serialize_trade(row: tuple) -> PaperTradeRecord:
    created_at = row[10].isoformat() if hasattr(row[10], "isoformat") else str(row[10])
    return PaperTradeRecord(
        id=row[0],
        market_id=row[1],
        event_slug=row[23] if len(row) > 23 else None,
        bracket=row[2],
        question=row[14] or "",
        period_label=row[15] or "",
        market_close_date=row[16],
        actual_bracket=row[17] if len(row) > 17 else None,
        tweets_so_far=int(row[18]) if len(row) > 18 and row[18] is not None else None,
        resolved_count=int(row[19]) if len(row) > 19 and row[19] is not None else None,
        resolved_count_source=row[20] if len(row) > 20 else None,
        resolved_count_recorded_at=_timestamp_to_utc_iso(row[21]) if len(row) > 21 else None,
        direction=row[3],
        entry_price=float(row[4]),
        size=float(row[5]),
        p_model=float(row[6]),
        p_final=float(row[22]) if len(row) > 22 and row[22] is not None else None,
        p_market=float(row[7]),
        kelly=float(row[8]) if row[8] is not None else None,
        bankroll_before=float(row[9]),
        created_at=created_at,
        status=row[11],
        resolved_yes=row[12],
        pnl=float(row[13]) if row[13] is not None else None,
        signal_recorded_at=_timestamp_to_utc_iso(row[24]) if len(row) > 24 else None,
        quote_snapshot_id=row[25] if len(row) > 25 else None,
        manual_opened_at=row[26] if len(row) > 26 else None,
        manual_submitted_at=row[27] if len(row) > 27 else None,
        manual_filled_at=row[28] if len(row) > 28 else None,
        intended_size=float(row[29]) if len(row) > 29 and row[29] is not None else None,
        filled_size=float(row[30]) if len(row) > 30 and row[30] is not None else None,
        actual_fill_price=float(row[31]) if len(row) > 31 and row[31] is not None else None,
        fill_status=row[32] if len(row) > 32 and row[32] else PaperTradeFillStatus.PENDING,
        fill_failure_reason=row[33] if len(row) > 33 else None,
        strategy_id=row[34] if len(row) > 34 and row[34] else DEFAULT_STRATEGY_ID,
        entry_reason=row[35] if len(row) > 35 else None,
        exit_status=row[36] if len(row) > 36 and row[36] else PaperTradeExitStatus.OPEN,
        exit_reason=row[37] if len(row) > 37 else None,
        exit_price=float(row[38]) if len(row) > 38 and row[38] is not None else None,
        exit_signal_recorded_at=_timestamp_to_utc_iso(row[39]) if len(row) > 39 else None,
        exit_quote_snapshot_id=row[40] if len(row) > 40 else None,
        exit_recorded_at=_timestamp_to_utc_iso(row[41]) if len(row) > 41 else None,
        round_trip_pnl=float(row[42]) if len(row) > 42 and row[42] is not None else None,
    )


def _fill_status_value(value: PaperTradeFillStatus | str | None) -> str:
    if value is None:
        return PaperTradeFillStatus.PENDING.value
    if isinstance(value, PaperTradeFillStatus):
        return value.value
    return PaperTradeFillStatus(value).value


def _normalize_fill_metadata(metadata: dict) -> dict:
    normalized = dict(metadata)
    normalized["fill_status"] = _fill_status_value(normalized.get("fill_status"))
    reason = normalized.get("fill_failure_reason")
    if reason is not None:
        stripped = str(reason).strip()
        normalized["fill_failure_reason"] = stripped or None
    return normalized


def _validate_fill_metadata_state(metadata: dict) -> dict:
    normalized = _normalize_fill_metadata(metadata)
    fill_status = normalized["fill_status"]
    if fill_status == PaperTradeFillStatus.NO_FILL.value and not normalized.get(
        "fill_failure_reason"
    ):
        raise HTTPException(
            status_code=400,
            detail="fill_failure_reason is required when fill_status is no_fill",
        )
    if fill_status == PaperTradeFillStatus.FILLED.value:
        missing = [
            field
            for field in ("manual_filled_at", "filled_size", "actual_fill_price")
            if normalized.get(field) is None
        ]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"filled paper trades require {', '.join(missing)}",
            )
    return normalized


def _fill_metadata_from_row(row: tuple) -> dict:
    return {
        "manual_opened_at": row[23] if len(row) > 23 else None,
        "manual_submitted_at": row[24] if len(row) > 24 else None,
        "manual_filled_at": row[25] if len(row) > 25 else None,
        "intended_size": float(row[26]) if len(row) > 26 and row[26] is not None else None,
        "filled_size": float(row[27]) if len(row) > 27 and row[27] is not None else None,
        "actual_fill_price": float(row[28]) if len(row) > 28 and row[28] is not None else None,
        "fill_status": row[29] if len(row) > 29 and row[29] else PaperTradeFillStatus.PENDING.value,
        "fill_failure_reason": row[30] if len(row) > 30 else None,
    }


def _fill_actual_brackets(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(
        """
        UPDATE paper_trades
        SET actual_bracket = (
            SELECT bracket FROM paper_trades AS w
            WHERE w.period_label = paper_trades.period_label
              AND w.resolved_yes = TRUE
              AND w.actual_bracket IS NOT NULL
            LIMIT 1
        )
        WHERE status = 'resolved'
          AND resolved_yes = FALSE
          AND actual_bracket IS NULL
        """
    )
    db.execute(
        """
        UPDATE paper_trades
        SET actual_bracket = (
            SELECT bracket FROM paper_trades AS w
            WHERE w.event_slug = paper_trades.event_slug
              AND w.resolved_yes = TRUE
              AND w.actual_bracket IS NOT NULL
            LIMIT 1
        )
        WHERE status = 'resolved'
          AND resolved_yes = FALSE
          AND actual_bracket IS NULL
          AND event_slug IS NOT NULL
        """
    )


def _set_period_actual_bracket(
    db: duckdb.DuckDBPyConnection,
    *,
    actual_bracket: str | None,
    event_slug: str | None,
    period_label: str | None,
) -> None:
    if not actual_bracket:
        return

    if event_slug:
        db.execute(
            """
            UPDATE paper_trades
            SET actual_bracket = ?
            WHERE status = 'resolved'
              AND actual_bracket IS NULL
              AND event_slug = ?
            """,
            [actual_bracket, event_slug],
        )
        return

    if period_label:
        db.execute(
            """
            UPDATE paper_trades
            SET actual_bracket = ?
            WHERE status = 'resolved'
              AND actual_bracket IS NULL
              AND period_label = ?
            """,
            [actual_bracket, period_label],
        )


def _calculate_pnl(
    direction: PaperTradeDirection,
    resolved_yes: bool,
    entry_price: float,
    size: float,
) -> float:
    won = (
        (direction == PaperTradeDirection.YES and resolved_yes)
        or (direction == PaperTradeDirection.NO and not resolved_yes)
    )
    if won:
        return size * (1.0 / entry_price - 1.0)
    return -size


def _parse_market_close_date(close_date: str) -> datetime | None:
    if not close_date:
        return None
    normalized = close_date.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_period_end_date(period_label: str | None) -> datetime | None:
    if not period_label:
        return None

    match = re.search(r"[\u2013\-]\s*(\w+ \d+,?\s*\d{4})", period_label)
    if match is not None:
        try:
            return datetime.strptime(
                match.group(1).strip(),
                "%B %d, %Y",
            ).replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    # Supports labels like "All of May 2026".
    month_match = re.match(r"^\s*All of\s+([A-Za-z]+)\s+(\d{4})\s*$", period_label)
    if month_match is None:
        return None

    month_name = month_match.group(1)
    year = int(month_match.group(2))
    try:
        month = datetime.strptime(month_name, "%B").month
    except ValueError:
        return None
    last_day = monthrange(year, month)[1]
    return datetime(year, month, last_day, tzinfo=timezone.utc)


def _parse_trade_bracket(bracket: str | None) -> tuple[int, int | None] | None:
    if not bracket:
        return None

    plus_match = re.match(r"^\s*(\d+)\s*\+\s*$", bracket)
    if plus_match is not None:
        return int(plus_match.group(1)), None

    less_than_match = re.match(r"^\s*<\s*(\d+)\s*$", bracket)
    if less_than_match is not None:
        return 0, int(less_than_match.group(1)) - 1

    range_match = re.match(r"^\s*(\d+)\s*[\u2013\-]\s*(\d+)\s*$", bracket)
    if range_match is None:
        return None
    low = int(range_match.group(1))
    high = int(range_match.group(2))
    return low, high


def _is_count_in_bracket(count: int, bracket: tuple[int, int | None]) -> bool:
    low, high = bracket
    if high is None:
        return count >= low
    return low <= count <= high


def _month_window_for_label(
    period_label: str,
    close_hint: datetime | None,
) -> tuple[datetime, datetime] | None:
    month_match = re.match(r"^\s*All of\s+([A-Za-z]+)\s+(\d{4})\s*$", period_label)
    if month_match is None:
        return None

    month_name = month_match.group(1)
    year = int(month_match.group(2))
    try:
        month = datetime.strptime(month_name, "%B").month
    except ValueError:
        return None

    if close_hint is not None:
        anchor_hour = close_hint.hour
        anchor_minute = close_hint.minute
        anchor_second = close_hint.second
    else:
        anchor_hour = 0
        anchor_minute = 0
        anchor_second = 0

    start = datetime(
        year,
        month,
        1,
        anchor_hour,
        anchor_minute,
        anchor_second,
        tzinfo=timezone.utc,
    )
    if month == 12:
        end = datetime(
            year + 1,
            1,
            1,
            anchor_hour,
            anchor_minute,
            anchor_second,
            tzinfo=timezone.utc,
        )
    else:
        end = datetime(
            year,
            month + 1,
            1,
            anchor_hour,
            anchor_minute,
            anchor_second,
            tzinfo=timezone.utc,
        )
    return start, end


def _parse_utc_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _open_position_exists(
    db: duckdb.DuckDBPyConnection,
    *,
    market_id: str,
    direction: PaperTradeDirection,
    strategy_id: str,
) -> bool:
    row = db.execute(
        """
        SELECT 1
        FROM paper_trades
        WHERE status = ?
          AND market_id = ?
          AND direction = ?
          AND COALESCE(strategy_id, ?) = ?
        LIMIT 1
        """,
        [
            PaperTradeStatus.OPEN.value,
            market_id,
            direction.value,
            DEFAULT_STRATEGY_ID,
            strategy_id,
        ],
    ).fetchone()
    return row is not None


def _expired_open_count(db: duckdb.DuckDBPyConnection, now: datetime) -> int:
    rows = db.execute(
        """
        SELECT market_close_date
        FROM paper_trades
        WHERE status = ?
          AND market_close_date IS NOT NULL
        """,
        [PaperTradeStatus.OPEN.value],
    ).fetchall()
    count = 0
    for (raw_close_date,) in rows:
        close_date = _parse_utc_datetime(raw_close_date)
        if close_date is not None and close_date <= now:
            count += 1
    return count


def _duplicate_open_groups(db: duckdb.DuckDBPyConnection) -> list[dict[str, str | int]]:
    rows = db.execute(
        """
        SELECT market_id, direction, strategy_id, COUNT(*) AS open_count
        FROM (
            SELECT market_id, direction, COALESCE(strategy_id, ?) AS strategy_id
            FROM paper_trades
            WHERE status = ?
        ) AS normalized_open
        GROUP BY market_id, direction, strategy_id
        HAVING COUNT(*) > 1
        ORDER BY open_count DESC, market_id ASC, direction ASC, strategy_id ASC
        """,
        [DEFAULT_STRATEGY_ID, PaperTradeStatus.OPEN.value],
    ).fetchall()
    return [
        {
            "market_id": str(market_id),
            "direction": str(direction),
            "strategy_id": str(strategy_id),
            "open_count": int(open_count),
        }
        for market_id, direction, strategy_id, open_count in rows
    ]


@router.post("/paper-trades", response_model=PaperTradeRecord)
def create_paper_trade(
    body: PaperTradeCreate,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> PaperTradeRecord:
    _ensure_tables(db)
    bankroll = _get_bankroll(db)
    if body.size > bankroll:
        raise HTTPException(status_code=400, detail="paper bankroll is insufficient")
    if _open_position_exists(
        db,
        market_id=body.market_id,
        direction=body.direction,
        strategy_id=body.strategy_id,
    ):
        raise HTTPException(
            status_code=400,
            detail="open paper trade already exists for this market, direction, and strategy",
        )
    fill_metadata = _validate_fill_metadata_state(
        {
            "manual_opened_at": body.manual_opened_at,
            "manual_submitted_at": body.manual_submitted_at,
            "manual_filled_at": body.manual_filled_at,
            "intended_size": body.intended_size,
            "filled_size": body.filled_size,
            "actual_fill_price": body.actual_fill_price,
            "fill_status": body.fill_status,
            "fill_failure_reason": body.fill_failure_reason,
        }
    )

    trade_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    db.execute(
        """
        INSERT INTO paper_trades
          (id, market_id, event_slug, strategy_id, entry_reason,
           bracket, direction, entry_price, size, p_model,
           p_market, kelly, bankroll_before, created_at, status, question,
           period_label, market_close_date, tweets_so_far, p_final,
           signal_recorded_at, quote_snapshot_id,
           manual_opened_at, manual_submitted_at, manual_filled_at, intended_size,
           filled_size, actual_fill_price, fill_status, fill_failure_reason,
           exit_status, exit_reason, exit_price, exit_signal_recorded_at,
           exit_quote_snapshot_id, exit_recorded_at, round_trip_pnl)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            trade_id,
            body.market_id,
            body.event_slug,
            body.strategy_id,
            body.entry_reason,
            body.bracket,
            body.direction.value,
            body.entry_price,
            body.size,
            body.p_model,
            body.p_market,
            body.kelly,
            bankroll,
            created_at,
            PaperTradeStatus.OPEN.value,
            body.question,
            body.period_label,
            body.market_close_date,
            body.tweets_so_far,
            body.p_final,
            body.signal_recorded_at,
            body.quote_snapshot_id,
            fill_metadata["manual_opened_at"],
            fill_metadata["manual_submitted_at"],
            fill_metadata["manual_filled_at"],
            fill_metadata["intended_size"],
            fill_metadata["filled_size"],
            fill_metadata["actual_fill_price"],
            fill_metadata["fill_status"],
            fill_metadata["fill_failure_reason"],
            body.exit_status.value,
            body.exit_reason,
            body.exit_price,
            body.exit_signal_recorded_at,
            body.exit_quote_snapshot_id,
            body.exit_recorded_at,
            body.round_trip_pnl,
        ],
    )
    _set_bankroll(db, bankroll - body.size)

    row = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    return _serialize_trade(row)


@router.get("/paper-trades", response_model=list[PaperTradeRecord])
def list_paper_trades(
    status: PaperTradeStatusFilter = PaperTradeStatusFilter.ALL,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> list[PaperTradeRecord]:
    _ensure_tables(db)
    query = _trade_select_sql()
    params: list[str] = []
    if status != PaperTradeStatusFilter.ALL:
        query += " WHERE status = ?"
        params.append(status.value)
    query += " ORDER BY created_at DESC"

    rows = db.execute(query, params).fetchall()
    return [_serialize_trade(row) for row in rows]


@router.patch("/paper-trades/{trade_id}/fill", response_model=PaperTradeRecord)
def update_paper_trade_fill(
    trade_id: str,
    body: PaperTradeFillUpdate,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> PaperTradeRecord:
    _ensure_tables(db)
    row = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Paper trade {trade_id!r} not found")

    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="fill update payload is empty")

    merged = _fill_metadata_from_row(row)
    merged.update(updates)
    fill_metadata = _validate_fill_metadata_state(merged)
    db.execute(
        """
        UPDATE paper_trades
        SET manual_opened_at = ?,
            manual_submitted_at = ?,
            manual_filled_at = ?,
            intended_size = ?,
            filled_size = ?,
            actual_fill_price = ?,
            fill_status = ?,
            fill_failure_reason = ?
        WHERE id = ?
        """,
        [
            fill_metadata["manual_opened_at"],
            fill_metadata["manual_submitted_at"],
            fill_metadata["manual_filled_at"],
            fill_metadata["intended_size"],
            fill_metadata["filled_size"],
            fill_metadata["actual_fill_price"],
            fill_metadata["fill_status"],
            fill_metadata["fill_failure_reason"],
            trade_id,
        ],
    )
    updated = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    return _serialize_trade(updated)


@router.post("/paper-trades/{trade_id}/resolve", response_model=PaperTradeRecord)
def resolve_paper_trade(
    trade_id: str,
    body: PaperTradeResolve,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> PaperTradeRecord:
    _ensure_tables(db)
    row = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Paper trade {trade_id!r} not found")
    if row[11] == PaperTradeStatus.RESOLVED.value:
        raise HTTPException(status_code=400, detail="paper trade is already resolved")

    direction = PaperTradeDirection(row[3])
    entry_price = float(row[4])
    size = float(row[5])
    pnl = _calculate_pnl(direction, body.resolved_yes, entry_price, size)
    bankroll = _get_bankroll(db)
    actual_bracket = row[2] if body.resolved_yes else None

    db.execute(
        """
        UPDATE paper_trades
        SET status = ?, resolved_yes = ?, pnl = ?, actual_bracket = ?
        WHERE id = ?
        """,
        [
            PaperTradeStatus.RESOLVED.value,
            body.resolved_yes,
            pnl,
            actual_bracket,
            trade_id,
        ],
    )
    _fill_actual_brackets(db)
    _set_bankroll(db, bankroll + size + pnl)

    updated = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    return _serialize_trade(updated)


@router.post("/paper-trades/{trade_id}/unresolve", response_model=PaperTradeRecord)
def unresolve_paper_trade(
    trade_id: str,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> PaperTradeRecord:
    _ensure_tables(db)
    row = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Paper trade {trade_id!r} not found")
    if row[11] != PaperTradeStatus.RESOLVED.value:
        raise HTTPException(status_code=400, detail="paper trade is not resolved")

    size = float(row[5])
    pnl = float(row[13]) if row[13] is not None else 0.0
    bankroll = _get_bankroll(db)
    _set_bankroll(db, bankroll - size - pnl)

    db.execute(
        """
        UPDATE paper_trades
        SET status = ?, resolved_yes = NULL, pnl = NULL, actual_bracket = NULL,
            resolved_count = NULL,
            resolved_count_source = NULL,
            resolved_count_recorded_at = NULL
        WHERE id = ?
        """,
        [PaperTradeStatus.OPEN.value, trade_id],
    )

    updated = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    return _serialize_trade(updated)


@router.delete("/paper-trades/{trade_id}")
def delete_paper_trade(
    trade_id: str,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> dict:
    _ensure_tables(db)
    row = db.execute(
        _trade_select_sql() + " WHERE id = ?",
        [trade_id],
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Paper trade {trade_id!r} not found")

    status = PaperTradeStatus(row[11])
    bankroll = _get_bankroll(db)
    if status == PaperTradeStatus.OPEN:
        size = float(row[5])
        _set_bankroll(db, bankroll + size)
    elif status == PaperTradeStatus.RESOLVED:
        pnl = float(row[13]) if row[13] is not None else 0.0
        _set_bankroll(db, bankroll - pnl)

    db.execute("DELETE FROM paper_trades WHERE id = ?", [trade_id])
    return {"deleted": True, "trade_id": trade_id}


@router.post("/paper-trades/auto-resolve")
async def auto_resolve_paper_trades(
    dry_run: bool = Query(False),
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> dict:
    _ensure_tables(db)
    rows = db.execute(
        """
        SELECT id, market_id, bracket, direction, entry_price, size, created_at,
               market_close_date, period_label, event_slug
        FROM paper_trades
        WHERE status = ?
        """,
        [PaperTradeStatus.OPEN.value],
    ).fetchall()

    trades_by_market: dict[str, list[tuple]] = {}
    for row in rows:
        trades_by_market.setdefault(row[1], []).append(row)

    results: list[dict] = []
    debug: list[dict] = []
    skipped_count = 0
    voided_count = 0
    now = datetime.now(timezone.utc)
    bankroll = _get_bankroll(db)
    monthly_count_cache: dict[tuple[str, str | None], int] = {}
    actual_bracket_cache: dict[str, str | None] = {}

    async def get_event_actual_bracket(event_slug: str | None) -> str | None:
        if not event_slug:
            return None
        if event_slug not in actual_bracket_cache:
            actual_bracket_cache[event_slug] = await fetch_event_actual_bracket(event_slug)
        return actual_bracket_cache[event_slug]

    for market_id, trades in trades_by_market.items():
        market = await fetch_market_by_id(market_id)
        if market is not None and market.id.strip().lower() != market_id.strip().lower():
            logger.warning(
                "fetched mismatched market for %s: got %s; treating as missing",
                market_id,
                market.id,
            )
            market = None
        if market is None:
            logger.warning("market not found: %s", market_id)
            market_close_hints: dict[str, datetime | None] = {}
            for *_, trade_close_date, trade_period_label, _ in trades:
                period = trade_period_label or ""
                if period in market_close_hints and market_close_hints[period] is not None:
                    continue
                market_close_hints[period] = (
                    _parse_utc_datetime(trade_close_date) if trade_close_date else None
                )

            for (
                trade_id,
                _,
                trade_bracket,
                direction_raw,
                entry_price_raw,
                size_raw,
                created_at_raw,
                trade_close_date,
                trade_period_label,
                trade_event_slug,
            ) in trades:
                created_at = _parse_utc_datetime(created_at_raw)
                close_dt = _parse_utc_datetime(trade_close_date) if trade_close_date else None
                period_label = trade_period_label or ""

                month_close_hint = market_close_hints.get(period_label)
                month_window = _month_window_for_label(period_label, month_close_hint)
                if month_window is not None:
                    month_start, month_end = month_window
                    if now < month_end:
                        skipped_count += 1
                        debug.append(
                            {
                                "market_id": market_id,
                                "trade_id": trade_id,
                                "reason": "month_period_not_finished",
                                "close_date_api": None,
                                "period_end": month_end.isoformat(),
                                "period_label": period_label,
                            }
                        )
                        continue

                    cache_key = (
                        period_label,
                        month_close_hint.isoformat() if month_close_hint else None,
                    )
                    if cache_key not in monthly_count_cache:
                        monthly_count_cache[cache_key] = await fetch_tweet_count(
                            month_start,
                            month_end,
                        )
                    monthly_count = monthly_count_cache[cache_key]
                    resolved_count_recorded_at = datetime.now(timezone.utc)
                    parsed_bracket = _parse_trade_bracket(trade_bracket)
                    if parsed_bracket is not None:
                        resolved_yes = _is_count_in_bracket(
                            monthly_count,
                            parsed_bracket,
                        )
                        direction = PaperTradeDirection(direction_raw)
                        entry_price = float(entry_price_raw)
                        size = float(size_raw)
                        pnl = _calculate_pnl(direction, resolved_yes, entry_price, size)
                        actual_bracket = trade_bracket if resolved_yes else None

                        if not dry_run:
                            db.execute(
                                """
                                UPDATE paper_trades
                                SET status = ?, resolved_yes = ?, pnl = ?,
                                    actual_bracket = ?, tweets_so_far = ?,
                                    resolved_count = ?,
                                    resolved_count_source = ?,
                                    resolved_count_recorded_at = ?
                                WHERE id = ?
                                """,
                                [
                                    PaperTradeStatus.RESOLVED.value,
                                    resolved_yes,
                                    pnl,
                                    actual_bracket,
                                    monthly_count,
                                    monthly_count,
                                    "xtracker_period_count",
                                    resolved_count_recorded_at,
                                    trade_id,
                                ],
                            )
                            bankroll = bankroll + size + pnl
                            _set_bankroll(db, bankroll)
                            _set_period_actual_bracket(
                                db,
                                actual_bracket=actual_bracket,
                                event_slug=trade_event_slug,
                                period_label=period_label,
                            )
                        results.append(
                            {
                                "trade_id": trade_id,
                                "resolved_yes": resolved_yes,
                                "pnl": pnl,
                            }
                        )
                        debug.append(
                            {
                                "market_id": market_id,
                                "trade_id": trade_id,
                                "reason": "fallback_missing_market_month_count",
                                "close_date_api": None,
                                "period_end": month_end.isoformat(),
                                "period_label": period_label,
                                "tweets_so_far": monthly_count,
                                "resolved_count_source": "xtracker_period_count",
                                "resolved_count_recorded_at": resolved_count_recorded_at.isoformat(),
                            }
                        )
                        continue

                market_expired = close_dt is not None and close_dt < now
                trade_old = (
                    created_at is not None
                    and now - created_at >= VOID_MISSING_MARKET_AFTER
                )
                if not market_expired and not trade_old:
                    skipped_count += 1
                    debug.append(
                        {
                            "market_id": market_id,
                            "trade_id": trade_id,
                            "reason": "missing_market_not_expired",
                            "close_date_api": None,
                            "period_end": None,
                            "period_label": trade_period_label,
                        }
                    )
                    continue

                size = float(size_raw)
                if not dry_run:
                    db.execute(
                        """
                        UPDATE paper_trades
                        SET status = ?, resolved_yes = NULL, pnl = ?
                        WHERE id = ?
                        """,
                        [PaperTradeStatus.RESOLVED.value, 0.0, trade_id],
                    )
                    bankroll = bankroll + size
                    _set_bankroll(db, bankroll)
                voided_count += 1
                results.append(
                    {
                        "trade_id": trade_id,
                        "resolved_yes": None,
                        "pnl": 0.0,
                        "void": True,
                    }
                )
                debug.append(
                    {
                        "market_id": market_id,
                        "trade_id": trade_id,
                        "reason": "void_missing_market",
                        "close_date_api": None,
                        "period_end": close_dt.isoformat() if close_dt else None,
                        "period_label": trade_period_label,
                    }
                )
                if not dry_run:
                    logger.info(
                        "voided paper trade for missing market: trade_id=%s market_id=%s",
                        trade_id,
                        market_id,
                    )
            continue

        if market.resolved:
            resolved_yes = market.winner == "YES"
            close_date = _parse_market_close_date(market.close_date)
            for (
                trade_id,
                _,
                trade_bracket,
                direction_raw,
                entry_price_raw,
                size_raw,
                _,
                _,
                trade_period_label,
                trade_event_slug,
            ) in trades:
                direction = PaperTradeDirection(direction_raw)
                entry_price = float(entry_price_raw)
                size = float(size_raw)
                pnl = _calculate_pnl(direction, resolved_yes, entry_price, size)
                actual_bracket = trade_bracket if resolved_yes else None
                actual_event_slug = trade_event_slug or market.slug
                if actual_bracket is None:
                    actual_bracket = await get_event_actual_bracket(actual_event_slug)

                if not dry_run:
                    db.execute(
                        """
                        UPDATE paper_trades
                        SET status = ?, resolved_yes = ?, pnl = ?, actual_bracket = ?
                        WHERE id = ?
                        """,
                        [
                            PaperTradeStatus.RESOLVED.value,
                            resolved_yes,
                            pnl,
                            actual_bracket,
                            trade_id,
                        ],
                    )
                    bankroll = bankroll + size + pnl
                    _set_bankroll(db, bankroll)
                    _set_period_actual_bracket(
                        db,
                        actual_bracket=actual_bracket,
                        event_slug=actual_event_slug,
                        period_label=trade_period_label,
                    )
                results.append(
                    {
                        "trade_id": trade_id,
                        "resolved_yes": resolved_yes,
                        "pnl": pnl,
                    }
                )
                debug.append(
                    {
                        "market_id": market_id,
                        "trade_id": trade_id,
                        "reason": "gamma_resolved",
                        "close_date_api": (
                            close_date.isoformat() if close_date else market.close_date
                        ),
                        "period_end": None,
                        "period_label": trade_period_label,
                    }
                )
            continue

        close_date = _parse_market_close_date(market.close_date)
        for (
            trade_id,
            _,
            trade_bracket,
            direction_raw,
            entry_price_raw,
            size_raw,
            _,
            _,
            trade_period_label,
            trade_event_slug,
        ) in trades:
            period_end = None
            if close_date is None or close_date > now:
                period_end = _parse_period_end_date(trade_period_label)
                if period_end is None or period_end > now:
                    skipped_count += 1
                    debug.append(
                        {
                            "market_id": market_id,
                            "trade_id": trade_id,
                            "reason": "period_end_missing_or_future",
                            "close_date_api": (
                                close_date.isoformat() if close_date else market.close_date
                            ),
                            "period_end": period_end.isoformat() if period_end else None,
                            "period_label": trade_period_label,
                        }
                    )
                    continue
                if now - period_end < AUTO_RESOLVE_PERIOD_GRACE:
                    skipped_count += 1
                    debug.append(
                        {
                            "market_id": market_id,
                            "trade_id": trade_id,
                            "reason": "period_end_grace",
                            "close_date_api": (
                                close_date.isoformat() if close_date else market.close_date
                            ),
                            "period_end": period_end.isoformat(),
                            "period_label": trade_period_label,
                        }
                    )
                    continue

            resolved_yes = market.yes_price >= 0.95
            reason = (
                "fallback_period_end"
                if period_end is not None
                else "fallback_api_close_date"
            )
            logger.info(
                "fallback paper trade resolution by %s: market_id=%s yes_price=%.4f resolved_yes=%s",
                "period_label" if period_end is not None else "close_date",
                market_id,
                market.yes_price,
                resolved_yes,
            )
            direction = PaperTradeDirection(direction_raw)
            entry_price = float(entry_price_raw)
            size = float(size_raw)
            pnl = _calculate_pnl(direction, resolved_yes, entry_price, size)
            actual_bracket = trade_bracket if resolved_yes else None
            actual_event_slug = trade_event_slug or market.slug
            if actual_bracket is None:
                actual_bracket = await get_event_actual_bracket(actual_event_slug)

            if not dry_run:
                db.execute(
                    """
                    UPDATE paper_trades
                    SET status = ?, resolved_yes = ?, pnl = ?, actual_bracket = ?
                    WHERE id = ?
                    """,
                    [
                        PaperTradeStatus.RESOLVED.value,
                        resolved_yes,
                        pnl,
                        actual_bracket,
                        trade_id,
                    ],
                )
                bankroll = bankroll + size + pnl
                _set_bankroll(db, bankroll)
                _set_period_actual_bracket(
                    db,
                    actual_bracket=actual_bracket,
                    event_slug=actual_event_slug,
                    period_label=trade_period_label,
                )
            results.append(
                {
                    "trade_id": trade_id,
                    "resolved_yes": resolved_yes,
                    "pnl": pnl,
                }
            )
            debug.append(
                {
                    "market_id": market_id,
                    "trade_id": trade_id,
                    "reason": reason,
                    "close_date_api": (
                        close_date.isoformat() if close_date else market.close_date
                    ),
                    "period_end": period_end.isoformat() if period_end else None,
                    "period_label": trade_period_label,
                }
            )

    if not dry_run:
        _fill_actual_brackets(db)

    return {
        "dry_run": dry_run,
        "resolved_count": len(results),
        "skipped_count": skipped_count,
        "voided_count": voided_count,
        "results": results,
        "debug": debug,
    }


@router.get("/paper-trades/summary", response_model=PaperTradeSummary)
def get_paper_trade_summary(
    db: duckdb.DuckDBPyConnection = Depends(get_db),
) -> PaperTradeSummary:
    _ensure_tables(db)
    bankroll = _get_bankroll(db)
    row = db.execute(
        """
        SELECT
            COALESCE(SUM(COALESCE(pnl, 0)), 0) AS total_pnl,
            COALESCE(SUM(CASE WHEN status = 'open' THEN size ELSE 0 END), 0) AS open_stakes,
            SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN status = 'resolved' THEN 1 ELSE 0 END) AS resolved_count,
            SUM(CASE WHEN status = 'resolved' AND resolved_yes IS NULL THEN 1 ELSE 0 END) AS void_count,
            SUM(CASE WHEN status = 'resolved' AND resolved_yes IS NOT NULL THEN 1 ELSE 0 END) AS settled_count,
            SUM(CASE WHEN status = 'resolved' AND resolved_yes IS NOT NULL AND COALESCE(pnl, 0) > 0 THEN 1 ELSE 0 END) AS wins,
            SUM(CASE WHEN status = 'resolved' AND resolved_yes IS NOT NULL AND COALESCE(pnl, 0) <= 0 THEN 1 ELSE 0 END) AS losses
        FROM paper_trades
        """
    ).fetchone()

    total_pnl = float(row[0] or 0.0)
    open_stakes = float(row[1] or 0.0)
    open_count = int(row[2] or 0)
    resolved_count = int(row[3] or 0)
    void_count = int(row[4] or 0)
    settled_count = int(row[5] or 0)
    wins = int(row[6] or 0)
    losses = int(row[7] or 0)
    win_rate = (wins / settled_count) if settled_count > 0 else None
    expected_bankroll = DEFAULT_BANKROLL + total_pnl - open_stakes
    bankroll_delta = bankroll - expected_bankroll
    expired_open_count = _expired_open_count(db, datetime.now(timezone.utc))
    duplicate_open_groups = _duplicate_open_groups(db)
    duplicate_open_trade_count = sum(
        int(group["open_count"])
        for group in duplicate_open_groups
    )

    return PaperTradeSummary(
        paper_bankroll=round(bankroll, 2),
        total_pnl=round(total_pnl, 2),
        open_stakes=round(open_stakes, 2),
        expected_bankroll=round(expected_bankroll, 2),
        bankroll_delta=round(bankroll_delta, 2),
        bankroll_reconciled=abs(bankroll_delta) < 0.005,
        expired_open_count=expired_open_count,
        duplicate_open_group_count=len(duplicate_open_groups),
        duplicate_open_trade_count=duplicate_open_trade_count,
        duplicate_open_groups=duplicate_open_groups,
        open_count=open_count,
        resolved_count=resolved_count,
        settled_count=settled_count,
        void_count=void_count,
        wins=wins,
        losses=losses,
        win_rate=round(win_rate, 3) if win_rate is not None else None,
    )
