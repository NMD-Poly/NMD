"""Collect CLOB YES price history for resolved markets from market registry.

Input:
  data/raw/market_registry.json

Output:
  data/raw/market_prices.json
  {
    "<token_id>": {
      "token_id": "...",
      "points": [{"t": 1717174803, "p": 0.05}, ...]
    },
    ...
  }

Usage:
  python3 -m backend.scripts.collect_market_prices_history
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

CLOB_URL = "https://clob.polymarket.com/prices-history"
REQUEST_TIMEOUT = 20.0
FIDELITY = 60
SLEEP_SECONDS = 0.4

IN_PATH = Path("data/raw/market_registry.json")
OUT_PATH = Path("data/raw/market_prices.json")

logger = logging.getLogger(__name__)


def _parse_iso_datetime(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _load_registry() -> list[dict[str, Any]]:
    payload = json.loads(IN_PATH.read_text())
    if not isinstance(payload, list):
        raise ValueError(f"Expected list in {IN_PATH}, got {type(payload).__name__}")
    return [row for row in payload if isinstance(row, dict)]


def _dedupe_targets(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str]] = set()
    targets: list[dict[str, Any]] = []
    for row in rows:
        token_id = str(row.get("token_id") or "").strip()
        start = str(row.get("window_start") or "").strip()
        end = str(row.get("window_end") or "").strip()
        if not token_id or not start or not end:
            continue
        key = (token_id, start, end)
        if key in seen:
            continue
        seen.add(key)
        targets.append(
            {
                "token_id": token_id,
                "window_start": start,
                "window_end": end,
            }
        )
    return targets


def _normalize_points(history: Any) -> list[dict[str, float | int]]:
    if not isinstance(history, list):
        return []
    points: list[dict[str, float | int]] = []
    for row in history:
        if not isinstance(row, dict):
            continue
        try:
            points.append({"t": int(row["t"]), "p": float(row["p"])})
        except (KeyError, TypeError, ValueError):
            continue
    points.sort(key=lambda item: int(item["t"]))
    return points


async def _fetch_points(client: httpx.AsyncClient, target: dict[str, str]) -> list[dict[str, float | int]]:
    token_id = target["token_id"]
    start_ts = int(_parse_iso_datetime(target["window_start"]).timestamp())
    end_ts = int(_parse_iso_datetime(target["window_end"]).timestamp())

    params = {
        "market": token_id,
        "startTs": start_ts,
        "endTs": end_ts,
        "fidelity": FIDELITY,
    }
    response = await client.get(CLOB_URL, params=params)
    response.raise_for_status()
    return _normalize_points(response.json().get("history", []))


async def collect() -> dict[str, dict[str, Any]]:
    rows = _load_registry()
    targets = _dedupe_targets(rows)
    total_targets = len(targets)

    collected: dict[str, dict[str, Any]] = {}
    fetched_nonempty = 0
    fetched_two_or_more = 0
    skipped_empty = 0
    failed = 0

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        for index, target in enumerate(targets, start=1):
            token_id = target["token_id"]
            label = f"[{index}/{total_targets}] {token_id[:20]}..."
            try:
                points = await _fetch_points(client, target)
            except Exception as exc:
                failed += 1
                logger.warning("%s failed: %s", label, exc)
                await asyncio.sleep(SLEEP_SECONDS)
                continue

            if not points:
                skipped_empty += 1
                logger.warning("%s empty history -> skip", label)
                await asyncio.sleep(SLEEP_SECONDS)
                continue

            fetched_nonempty += 1
            if len(points) >= 2:
                fetched_two_or_more += 1
            collected[token_id] = {"token_id": token_id, "points": points}
            logger.info("%s points=%d", label, len(points))
            await asyncio.sleep(SLEEP_SECONDS)

    coverage_vs_registry = (fetched_two_or_more / total_targets) if total_targets else 0.0
    logger.info("Registry rows: %d", len(rows))
    logger.info("Unique targets: %d", total_targets)
    logger.info("Collected non-empty: %d", fetched_nonempty)
    logger.info("Collected with >=2 points: %d", fetched_two_or_more)
    logger.info("Skipped empty: %d", skipped_empty)
    logger.info("Failed requests: %d", failed)
    logger.info("Coverage >=2 points vs registry targets: %.2f%%", coverage_vs_registry * 100.0)
    return collected


def save(data: dict[str, dict[str, Any]]) -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    logger.info("Wrote %d tokens to %s", len(data), OUT_PATH)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    data = asyncio.run(collect())
    save(data)


if __name__ == "__main__":
    main()
