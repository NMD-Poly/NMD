"""Print a read-only live calibration report from resolved records.

Sources:
- resolved ``paper_trades`` rows;
- resolved ``decisions`` rows.

Usage:
    python3 backend/scripts/calibration_report.py
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from statistics import mean
import sys
from typing import Iterable

import duckdb
from dateutil import parser as dateparser

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.engine.fees import taker_fee

DEFAULT_DB_PATH = ROOT / "data" / "polymarket.duckdb"
NO_DATA_MESSAGE = "insufficient data: no resolved calibration samples"

BRACKET_RE = re.compile(r"^\s*(\d+)\s*(?:[-\u2013]\s*(\d+)|\+)?\s*$")
EXPLICIT_HOURS_RE = re.compile(r"\((\d+(?:\.\d+)?)\s*h\)", re.IGNORECASE)
QUESTION_PERIOD_RE = re.compile(
    r"from\s+(.+?)\s+to\s+(.+?)(?:\?|$)",
    re.IGNORECASE,
)
MONTHLY_RE = re.compile(r"\b(?:all\s+of|in)\s+[A-Za-z]+\s+\d{4}\b", re.IGNORECASE)
MONTH_NAME_RE = re.compile(
    r"\b("
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?"
    r")\b",
    re.IGNORECASE,
)

PERIOD_BUCKETS = ("2d", "7d", "8d", "monthly", "other", "unknown")
HORIZON_BUCKETS = ("<48h", "48-168h", ">=168h", "unknown")


@dataclass(frozen=True)
class CalibrationSample:
    source: str
    row_id: str
    action: str
    side: str | None
    p_model: float
    p_market: float | None
    outcome: int
    pnl: float
    created_at: datetime | None
    period_bucket: str
    horizon_bucket: str

    @property
    def brier(self) -> float:
        return (self.p_model - self.outcome) ** 2

    @property
    def is_trade(self) -> bool:
        return self.action == "BUY" and self.side in {"YES", "NO"}

    @property
    def won(self) -> bool | None:
        if not self.is_trade:
            return None
        return (self.side == "YES" and self.outcome == 1) or (
            self.side == "NO" and self.outcome == 0
        )


@dataclass(frozen=True)
class CalibrationMetrics:
    samples: int
    brier: float | None
    hit_rate: float | None
    wins: int
    trades: int
    net_pnl: float
    ece: float | None


def _db_path() -> Path:
    configured = os.getenv("DUCKDB_PATH")
    return Path(configured) if configured else DEFAULT_DB_PATH


def _actual_count_estimate(bracket: str) -> float | None:
    match = BRACKET_RE.match(bracket)
    if match is None:
        return None

    lower = int(match.group(1))
    upper_raw = match.group(2)
    if upper_raw is None:
        return float(lower)

    upper = int(upper_raw)
    if upper < lower:
        return None
    return (lower + upper) / 2.0


def _has_table(conn: duckdb.DuckDBPyConnection, table_name: str) -> bool:
    return (
        conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_name = ?
            """,
            [table_name],
        ).fetchone()
        is not None
    )


def _table_columns(conn: duckdb.DuckDBPyConnection, table_name: str) -> set[str]:
    if not _has_table(conn, table_name):
        return set()
    return {
        str(row[0])
        for row in conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = ?
            """,
            [table_name],
        ).fetchall()
    }


def _select_expr(columns: set[str], name: str, default_sql: str) -> str:
    if name in columns:
        return name
    return f"{default_sql} AS {name}"


def _parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = dateparser.parse(value)
            except (TypeError, ValueError, OverflowError):
                return None
            if parsed is None:
                return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _month_name(value: str) -> str | None:
    match = MONTH_NAME_RE.search(value)
    return match.group(1) if match else None


def _year_hint(*values: object) -> int:
    for value in values:
        parsed = _parse_datetime(value)
        if parsed is not None:
            return parsed.year
        if isinstance(value, str):
            match = re.search(r"\b(\d{4})\b", value)
            if match:
                return int(match.group(1))
    return datetime.now(timezone.utc).year


def _parse_date_fragment(
    raw: str,
    *,
    default_year: int,
    default_month: str | None = None,
) -> datetime | None:
    value = raw.strip().strip("?,.")
    if not value:
        return None
    if default_month is not None and _month_name(value) is None:
        value = f"{default_month} {value}"
    if re.search(r"\b\d{4}\b", value) is None:
        value = f"{value} {default_year}"
    try:
        parsed = dateparser.parse(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    return parsed.replace(tzinfo=timezone.utc)


def _period_range_parts(text: str) -> tuple[str, str] | None:
    question_match = QUESTION_PERIOD_RE.search(text)
    if question_match:
        return question_match.group(1), question_match.group(2)

    if "\u2013" in text:
        left, right = text.split("\u2013", 1)
        return left, right
    if " - " in text:
        left, right = text.split(" - ", 1)
        return left, right
    return None


def _period_hours(
    *,
    question: str,
    period_label: str,
    created_at: datetime | None,
    market_close_date: str | None,
) -> float | None:
    text = " ".join(part for part in (period_label, question) if part)
    explicit = EXPLICIT_HOURS_RE.search(text)
    if explicit:
        return float(explicit.group(1))

    parts = _period_range_parts(text)
    if parts is None:
        return None

    left, right = parts
    default_year = _year_hint(right, market_close_date, created_at)
    end_dt = _parse_date_fragment(right, default_year=default_year)
    if end_dt is None:
        return None

    start_dt = _parse_date_fragment(
        left,
        default_year=end_dt.year,
        default_month=_month_name(right),
    )
    if start_dt is None:
        return None

    if end_dt <= start_dt:
        return None
    return (end_dt - start_dt).total_seconds() / 3600.0


def _period_bucket(
    *,
    question: str,
    period_label: str,
    created_at: datetime | None,
    market_close_date: str | None,
) -> str:
    text = " ".join(part for part in (period_label, question) if part)
    if MONTHLY_RE.search(text):
        return "monthly"

    hours = _period_hours(
        question=question,
        period_label=period_label,
        created_at=created_at,
        market_close_date=market_close_date,
    )
    if hours is None:
        return "unknown"

    days = hours / 24.0
    if 1.5 <= days <= 2.5:
        return "2d"
    if 6.5 <= days <= 7.5:
        return "7d"
    if 7.5 < days <= 8.5:
        return "8d"
    if days >= 27:
        return "monthly"
    return "other"


def _period_end(
    *,
    question: str,
    period_label: str,
    created_at: datetime | None,
    market_close_date: str | None,
) -> datetime | None:
    close_dt = _parse_datetime(market_close_date)
    if close_dt is not None:
        return close_dt

    text = " ".join(part for part in (period_label, question) if part)
    parts = _period_range_parts(text)
    if parts is None:
        return None
    _, right = parts
    return _parse_date_fragment(
        right,
        default_year=_year_hint(right, created_at),
    )


def _horizon_bucket(
    *,
    question: str,
    period_label: str,
    created_at: datetime | None,
    market_close_date: str | None,
) -> str:
    if created_at is None:
        return "unknown"
    end_dt = _period_end(
        question=question,
        period_label=period_label,
        created_at=created_at,
        market_close_date=market_close_date,
    )
    if end_dt is None:
        return "unknown"

    hours = max(0.0, (end_dt - created_at).total_seconds() / 3600.0)
    if hours < 48.0:
        return "<48h"
    if hours < 168.0:
        return "48-168h"
    return ">=168h"


def _valid_probability(value: object) -> float | None:
    try:
        probability = float(value)
    except (TypeError, ValueError):
        return None
    if not 0.0 <= probability <= 1.0:
        return None
    return probability


def _trade_side(
    direction: object,
    p_model: float,
    p_market: float | None,
) -> str | None:
    raw = str(direction or "").upper()
    if raw in {"YES", "NO"}:
        return raw
    if p_market is None:
        return None
    if p_model > p_market:
        return "YES"
    if p_model < p_market:
        return "NO"
    return None


def _paper_net_pnl(
    pnl: float,
    size: float,
    p_market: float | None,
) -> float:
    if p_market is None or not 0.0 < p_market < 1.0:
        return pnl
    return pnl - size * taker_fee(p_market)


def _load_paper_trade_samples(
    conn: duckdb.DuckDBPyConnection,
) -> list[CalibrationSample]:
    columns = _table_columns(conn, "paper_trades")
    required = {
        "id",
        "direction",
        "size",
        "p_model",
        "p_market",
        "created_at",
        "status",
        "resolved_yes",
        "pnl",
    }
    if not required.issubset(columns):
        return []

    rows = conn.execute(
        f"""
        SELECT
            id,
            {_select_expr(columns, "question", "''")},
            {_select_expr(columns, "period_label", "''")},
            {_select_expr(columns, "market_close_date", "NULL")},
            direction,
            size,
            p_model,
            p_market,
            created_at,
            resolved_yes,
            pnl
        FROM paper_trades
        WHERE status = 'resolved'
          AND resolved_yes IS NOT NULL
          AND p_model IS NOT NULL
          AND pnl IS NOT NULL
        ORDER BY created_at
        """
    ).fetchall()

    samples: list[CalibrationSample] = []
    for row in rows:
        (
            row_id,
            question,
            period_label,
            market_close_date,
            direction,
            size_raw,
            p_model_raw,
            p_market_raw,
            created_raw,
            resolved_yes,
            pnl_raw,
        ) = row
        p_model = _valid_probability(p_model_raw)
        p_market = _valid_probability(p_market_raw)
        if p_model is None:
            continue

        created_at = _parse_datetime(created_raw)
        question_text = str(question or "")
        period_text = str(period_label or "")
        size = float(size_raw)
        pnl = _paper_net_pnl(float(pnl_raw), size, p_market)
        outcome = 1 if bool(resolved_yes) else 0
        samples.append(
            CalibrationSample(
                source="paper_trades",
                row_id=str(row_id),
                action="BUY",
                side=_trade_side(direction, p_model, p_market),
                p_model=p_model,
                p_market=p_market,
                outcome=outcome,
                pnl=pnl,
                created_at=created_at,
                period_bucket=_period_bucket(
                    question=question_text,
                    period_label=period_text,
                    created_at=created_at,
                    market_close_date=str(market_close_date) if market_close_date else None,
                ),
                horizon_bucket=_horizon_bucket(
                    question=question_text,
                    period_label=period_text,
                    created_at=created_at,
                    market_close_date=str(market_close_date) if market_close_date else None,
                ),
            )
        )
    return samples


def _load_decision_samples(
    conn: duckdb.DuckDBPyConnection,
) -> list[CalibrationSample]:
    columns = _table_columns(conn, "decisions")
    required = {
        "id",
        "question",
        "direction",
        "p_model",
        "p_market",
        "decision",
        "decided_at",
        "resolved_yes",
        "pnl",
    }
    if not required.issubset(columns):
        return []

    rows = conn.execute(
        f"""
        SELECT
            id,
            question,
            direction,
            p_model,
            p_market,
            decision,
            decided_at,
            resolved_yes,
            pnl,
            {_select_expr(columns, "actual_size", "NULL")}
        FROM decisions
        WHERE resolved_yes IS NOT NULL
          AND p_model IS NOT NULL
        ORDER BY decided_at
        """
    ).fetchall()

    samples: list[CalibrationSample] = []
    for row in rows:
        (
            row_id,
            question,
            direction,
            p_model_raw,
            p_market_raw,
            decision,
            decided_raw,
            resolved_yes,
            pnl_raw,
            _actual_size,
        ) = row
        p_model = _valid_probability(p_model_raw)
        p_market = _valid_probability(p_market_raw)
        if p_model is None:
            continue

        decided_at = _parse_datetime(decided_raw)
        question_text = str(question or "")
        action = str(decision or "").upper()
        side = _trade_side(direction, p_model, p_market) if action == "BUY" else None
        outcome = 1 if bool(resolved_yes) else 0
        samples.append(
            CalibrationSample(
                source="decisions",
                row_id=str(row_id),
                action=action,
                side=side,
                p_model=p_model,
                p_market=p_market,
                outcome=outcome,
                pnl=float(pnl_raw or 0.0),
                created_at=decided_at,
                period_bucket=_period_bucket(
                    question=question_text,
                    period_label="",
                    created_at=decided_at,
                    market_close_date=None,
                ),
                horizon_bucket=_horizon_bucket(
                    question=question_text,
                    period_label="",
                    created_at=decided_at,
                    market_close_date=None,
                ),
            )
        )
    return samples


def _load_samples(db_path: Path) -> list[CalibrationSample]:
    if not db_path.exists():
        return []

    try:
        conn = duckdb.connect(str(db_path), read_only=True)
    except duckdb.Error:
        return []

    try:
        return _load_paper_trade_samples(conn) + _load_decision_samples(conn)
    finally:
        conn.close()


def _expected_calibration_error(
    samples: Iterable[CalibrationSample],
    *,
    bins: int = 5,
) -> float | None:
    rows = list(samples)
    if not rows:
        return None

    total = len(rows)
    ece = 0.0
    for index in range(bins):
        lower = index / bins
        upper = (index + 1) / bins
        bucket = [
            sample
            for sample in rows
            if lower <= sample.p_model < upper or (index == bins - 1 and sample.p_model == 1.0)
        ]
        if not bucket:
            continue
        confidence = mean(sample.p_model for sample in bucket)
        accuracy = mean(sample.outcome for sample in bucket)
        ece += (len(bucket) / total) * abs(confidence - accuracy)
    return ece


def _compute_metrics(samples: Iterable[CalibrationSample]) -> CalibrationMetrics:
    rows = list(samples)
    if not rows:
        return CalibrationMetrics(
            samples=0,
            brier=None,
            hit_rate=None,
            wins=0,
            trades=0,
            net_pnl=0.0,
            ece=None,
        )

    trade_rows = [sample for sample in rows if sample.is_trade]
    wins = sum(1 for sample in trade_rows if sample.won)
    hit_rate = wins / len(trade_rows) if trade_rows else None
    return CalibrationMetrics(
        samples=len(rows),
        brier=mean(sample.brier for sample in rows),
        hit_rate=hit_rate,
        wins=wins,
        trades=len(trade_rows),
        net_pnl=sum(sample.pnl for sample in rows),
        ece=_expected_calibration_error(rows),
    )


def _format_float(value: float | None, digits: int = 4) -> str:
    return "insufficient data" if value is None else f"{value:.{digits}f}"


def _format_hit_rate(metrics: CalibrationMetrics) -> str:
    if metrics.hit_rate is None:
        return "insufficient data"
    return f"{metrics.hit_rate:.1%} ({metrics.wins}/{metrics.trades})"


def _format_money(value: float) -> str:
    sign = "+" if value > 0 else ""
    return f"{sign}${value:.2f}"


def _metrics_row(label: str, metrics: CalibrationMetrics) -> str:
    return (
        f"| {label} | {metrics.samples} | {_format_float(metrics.brier)} | "
        f"{_format_hit_rate(metrics)} | {_format_money(metrics.net_pnl)} | "
        f"{_format_float(metrics.ece)} |"
    )


def _render_group_table(
    title: str,
    samples: list[CalibrationSample],
    *,
    attr: str,
    order: tuple[str, ...],
) -> list[str]:
    lines = [
        "",
        title,
        "| bucket | n | Brier | hit rate | net PnL | ECE |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for bucket in order:
        group = [sample for sample in samples if getattr(sample, attr) == bucket]
        lines.append(_metrics_row(bucket, _compute_metrics(group)))
    return lines


def generate_report(db_path: Path | None = None) -> str:
    samples = _load_samples(db_path or _db_path())
    if not samples:
        return NO_DATA_MESSAGE

    source_counts = Counter(sample.source for sample in samples)
    overall = _compute_metrics(samples)

    lines = [
        "Live calibration report",
        f"Samples: {overall.samples} "
        f"(paper_trades={source_counts.get('paper_trades', 0)}, "
        f"decisions={source_counts.get('decisions', 0)})",
        "",
        "Overall",
        f"- Brier score: {_format_float(overall.brier)}",
        f"- Hit rate: {_format_hit_rate(overall)}",
        f"- Net PnL: {_format_money(overall.net_pnl)}",
        f"- Expected Calibration Error: {_format_float(overall.ece)}",
    ]
    lines.extend(
        _render_group_table(
            "By period bucket",
            samples,
            attr="period_bucket",
            order=PERIOD_BUCKETS,
        )
    )
    lines.extend(
        _render_group_table(
            "By horizon bucket",
            samples,
            attr="horizon_bucket",
            order=HORIZON_BUCKETS,
        )
    )
    return "\n".join(lines)


def main() -> None:
    print(generate_report())


if __name__ == "__main__":
    main()
