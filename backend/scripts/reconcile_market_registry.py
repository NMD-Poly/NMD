"""Reconcile resolved-market registry outcomes against final CLOB YES prices.

The Gamma ``outcomePrices`` field can be stale for some resolved bracket rows.
This script uses the already collected CLOB price history as the higher-quality
local evidence source when a final YES price is near resolution.

Default mode is read-only. Use ``--apply`` to rewrite ``data/raw/market_registry.json``.
"""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REGISTRY_PATH = Path("data/raw/market_registry.json")
PRICES_PATH = Path("data/raw/market_prices.json")
WIN_PRICE_THRESHOLD = 0.9
LOSE_PRICE_THRESHOLD = 0.1


@dataclass(frozen=True)
class ReconciliationResult:
    rows: list[dict[str, Any]]
    changed: int
    checked: int
    unresolved: int


def _final_yes_price(prices_entry: Any) -> float | None:
    if not isinstance(prices_entry, dict):
        return None
    points = prices_entry.get("points")
    if not isinstance(points, list) or not points:
        return None
    try:
        return float(points[-1].get("p"))
    except (AttributeError, TypeError, ValueError):
        return None


def _winner_from_final_price(final_price: float | None) -> bool | None:
    if final_price is None:
        return None
    if final_price >= WIN_PRICE_THRESHOLD:
        return True
    if final_price <= LOSE_PRICE_THRESHOLD:
        return False
    return None


def reconcile_registry_rows(
    registry_rows: list[dict[str, Any]],
    prices_by_token: dict[str, dict[str, Any]],
) -> ReconciliationResult:
    rows = deepcopy(registry_rows)
    changed = 0
    checked = 0
    unresolved = 0

    for row in rows:
        token_id = str(row.get("token_id") or "").strip()
        if not token_id:
            unresolved += 1
            continue

        final_price = _final_yes_price(prices_by_token.get(token_id))
        winner_yes = _winner_from_final_price(final_price)
        if winner_yes is None:
            unresolved += 1
            continue

        checked += 1
        previous = row.get("winner_yes")
        row["winner_source"] = "clob_final_price"
        row["winner_final_yes_price"] = round(float(final_price), 6)
        if previous != winner_yes:
            row["winner_reconciled_from"] = previous
            row["winner_yes"] = winner_yes
            changed += 1
        else:
            row.pop("winner_reconciled_from", None)

    return ReconciliationResult(
        rows=rows,
        changed=changed,
        checked=checked,
        unresolved=unresolved,
    )


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def _write_registry(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconcile market_registry winner_yes against final CLOB prices."
    )
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--prices", type=Path, default=PRICES_PATH)
    parser.add_argument("--apply", action="store_true", help="Rewrite registry file.")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    registry = _load_json(args.registry)
    prices = _load_json(args.prices)
    if not isinstance(registry, list):
        raise ValueError(f"Expected registry list in {args.registry}")
    if not isinstance(prices, dict):
        raise ValueError(f"Expected prices object in {args.prices}")

    result = reconcile_registry_rows(registry, prices)
    print(
        "registry reconciliation:",
        f"checked={result.checked}",
        f"changed={result.changed}",
        f"unresolved={result.unresolved}",
        f"apply={args.apply}",
    )

    if args.apply:
        _write_registry(args.registry, result.rows)
        print(f"rewrote {args.registry}")


if __name__ == "__main__":
    main()
