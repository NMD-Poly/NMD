"""Manual execution dry-run journal policy helpers."""

from __future__ import annotations

from collections import Counter
from typing import Mapping

MANDATORY_DRY_RUN_FIELDS = (
    "market_id",
    "bracket",
    "direction",
    "signal_time",
    "p_final",
    "p_market",
    "edge",
    "quote_snapshot_id",
    "opened_at",
    "submitted_at",
    "simulated_filled_at",
    "latency_seconds",
    "intended_price",
    "fill_price",
    "slippage",
    "bankroll",
    "per_trade_cap",
    "exposure_cap",
    "loss_limit_status",
    "decision_reason",
    "blockers",
    "missing_data_reasons",
)


def _field_complete(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return True


def journal_completeness(rows: list[Mapping[str, object]]) -> dict:
    if not rows:
        return {
            "dry_run_rehearsals": 0,
            "required_fields": 0,
            "completed_fields": 0,
            "completeness": 0.0,
            "missing_fields": {},
        }

    missing: Counter[str] = Counter()
    completed = 0
    for row in rows:
        for field in MANDATORY_DRY_RUN_FIELDS:
            if _field_complete(row.get(field)):
                completed += 1
            else:
                missing[field] += 1

    required = len(MANDATORY_DRY_RUN_FIELDS) * len(rows)
    return {
        "dry_run_rehearsals": len(rows),
        "required_fields": required,
        "completed_fields": completed,
        "completeness": round(completed / required, 4),
        "missing_fields": dict(sorted(missing.items())),
    }
