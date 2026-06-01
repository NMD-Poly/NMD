"""Import resolved market registry rows into DuckDB `markets` table.

Usage:
    python3 -m backend.data.import_markets
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

from backend.db import get_db

REGISTRY_PATH = Path("data/raw/market_registry.json")

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MarketRow:
    market_id: str
    question: str
    yes_price: float
    no_price: float
    volume: float
    close_date: str


def _parse_close_date(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("window_end is missing")
    try:
        parsed = datetime.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValueError(f"invalid window_end: {raw!r}") from exc
    return parsed.date().isoformat()


def _to_float(raw: Any, *, field_name: str) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} is not a number: {raw!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"{field_name} is not finite: {raw!r}")
    return value


def _parse_row(raw: Any) -> MarketRow:
    if not isinstance(raw, dict):
        raise ValueError("row must be an object")

    market_id = str(raw.get("token_id") or "").strip()
    question = str(raw.get("question") or "").strip()
    if not market_id:
        raise ValueError("token_id is missing")
    if not question:
        raise ValueError("question is missing")

    outcome_prices = raw.get("outcome_prices")
    if not isinstance(outcome_prices, list) or not outcome_prices:
        raise ValueError("outcome_prices must be a non-empty list")

    yes_price = _to_float(outcome_prices[0], field_name="outcome_prices[0]")
    if not 0.0 <= yes_price <= 1.0:
        raise ValueError(f"yes_price out of range: {yes_price}")
    no_price = 1.0 - yes_price
    if not 0.0 <= no_price <= 1.0:
        raise ValueError(f"no_price out of range: {no_price}")

    volume_raw = raw.get("volume", 0)
    volume = _to_float(volume_raw, field_name="volume") if volume_raw is not None else 0.0
    if volume < 0:
        raise ValueError(f"volume must be >= 0: {volume}")

    close_date = _parse_close_date(raw.get("window_end"))

    return MarketRow(
        market_id=market_id,
        question=question,
        yes_price=yes_price,
        no_price=no_price,
        volume=volume,
        close_date=close_date,
    )


def _load_registry(path: Path) -> list[MarketRow]:
    payload = json.loads(path.read_text())
    if not isinstance(payload, list):
        raise ValueError("market_registry.json root must be a list")

    rows: list[MarketRow] = []
    skipped = 0
    for index, raw in enumerate(payload):
        try:
            rows.append(_parse_row(raw))
        except ValueError as exc:
            skipped += 1
            logger.warning("Skipping row #%d: %s", index, exc)

    by_question: dict[str, MarketRow] = {}
    deduplicated = 0
    for row in rows:
        existing = by_question.get(row.question)
        if existing is None:
            by_question[row.question] = row
            continue
        deduplicated += 1
        if (row.close_date, row.market_id) >= (existing.close_date, existing.market_id):
            by_question[row.question] = row

    final_rows = list(by_question.values())
    logger.info(
        "Loaded %d valid rows, skipped %d invalid rows, deduplicated %d by question",
        len(final_rows),
        skipped,
        deduplicated,
    )
    return final_rows


def _upsert_rows(rows: list[MarketRow]) -> int:
    db_dependency = None
    try:
        db_dependency = get_db()
        conn = next(db_dependency)
        upserted = 0
        for row in rows:
            now = datetime.now(timezone.utc)
            try:
                conn.execute(
                    """
                    INSERT INTO markets (id, question, yes_price, no_price, volume, close_date, fetched_at, last_updated)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        question = EXCLUDED.question,
                        yes_price = EXCLUDED.yes_price,
                        no_price = EXCLUDED.no_price,
                        volume = EXCLUDED.volume,
                        close_date = EXCLUDED.close_date,
                        fetched_at = ?,
                        last_updated = ?
                    """,
                    [
                        row.market_id,
                        row.question,
                        row.yes_price,
                        row.no_price,
                        row.volume,
                        row.close_date,
                        now,
                        now,
                        now,
                        now,
                    ],
                )
            except duckdb.ConstraintException as exc:
                # Legacy partial imports may already contain the same question
                # under a different id. Normalize by updating that question row.
                if 'question:' not in str(exc):
                    raise
                conn.execute(
                    """
                    UPDATE markets
                    SET
                        id = ?,
                        yes_price = ?,
                        no_price = ?,
                        volume = ?,
                        close_date = ?,
                        fetched_at = ?,
                        last_updated = ?
                    WHERE question = ?
                    """,
                    [
                        row.market_id,
                        row.yes_price,
                        row.no_price,
                        row.volume,
                        row.close_date,
                        now,
                        now,
                        row.question,
                    ],
                )
            upserted += 1
        return upserted
    finally:
        if db_dependency is not None:
            db_dependency.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

    if not REGISTRY_PATH.exists():
        raise FileNotFoundError(f"Registry file not found: {REGISTRY_PATH}")

    rows = _load_registry(REGISTRY_PATH)
    upserted = _upsert_rows(rows)
    logger.info("Upserted rows into markets: %d", upserted)


if __name__ == "__main__":
    main()
