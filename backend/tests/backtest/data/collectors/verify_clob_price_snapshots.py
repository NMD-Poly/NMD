"""Verify checkpoint snapshot coverage for CLOB price snapshot store.

Usage:
    PYTHONPATH=. python3 -m backend.tests.backtest.data.collectors.verify_clob_price_snapshots
"""
from __future__ import annotations

import json
from pathlib import Path

STORE_PATH = Path(__file__).resolve().parents[1] / "store" / "clob_price_snapshots.json"


def main() -> None:
    payload = json.loads(STORE_PATH.read_text())
    markets = payload.get("markets", [])
    if not markets:
        raise SystemExit("No markets in clob_price_snapshots.json")

    first = markets[0]
    brackets = first.get("brackets", [])
    if not brackets:
        raise SystemExit(f"No brackets in market {first.get('id')}")

    target = brackets[0]
    snapshots = target.get("snapshots", [])
    if not snapshots:
        raise SystemExit("No snapshots for first bracket")

    missing = [
        item
        for item in snapshots
        if item.get("bid") is None or item.get("ask") is None
    ]
    if missing:
        raise SystemExit(f"Missing bid/ask in {len(missing)} snapshots")

    print("Store:", STORE_PATH)
    print("Market:", first.get("id"))
    print("Bracket:", target.get("label"))
    print("Snapshots:", len(snapshots))
    print(
        "Coverage:",
        "bid/ask present for all snapshots in sample bracket",
    )
    print("First snapshot:", snapshots[0])


if __name__ == "__main__":
    main()
