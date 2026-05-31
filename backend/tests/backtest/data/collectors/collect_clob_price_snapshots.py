"""Build checkpoint-tied CLOB price-history snapshots for walk-forward fixtures.

This collector is offline and deterministic: it reads the resolved BT-05 fixture
(`walk_forward_markets.json`) and derives per-checkpoint snapshots from real
`/prices-history` rows already stored for each bracket token.

Why this exists:
  - honest backtest needs point-in-time prices at signal timestamps;
  - fixture currently stores raw hourly rows (`t`, `p`) per bracket;
  - this collector pins explicit checkpoint snapshots in a dedicated store.

Important data note:
  - public CLOB `/prices-history` response contains `t` and `p`;
  - if explicit `bid`/`ask` appears in a row, it is used as-is;
  - otherwise `bid=ask=p` is stored as a single-price execution proxy from
    real CLOB history (no synthetic final-price reconstruction).

Usage:
    PYTHONPATH=. python3 -m backend.tests.backtest.data.collectors.collect_clob_price_snapshots
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_CHECKPOINTS: tuple[float, ...] = (0.25, 0.50, 0.75)
FIXTURE_PATH = Path(__file__).resolve().parents[1] / "store" / "walk_forward_markets.json"
OUT_PATH = Path(__file__).resolve().parents[1] / "store" / "clob_price_snapshots.json"


@dataclass(frozen=True)
class Snapshot:
    checkpoint: float
    signal_ts: datetime
    history_ts: datetime
    lag_seconds: int
    mid: float
    bid: float
    ask: float
    bid_ask_source: str
    has_explicit_bid_ask: bool


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _snapshot_target(period_start: datetime, period_end: datetime, checkpoint: float) -> datetime:
    window = period_end - period_start
    return period_start + timedelta(seconds=window.total_seconds() * checkpoint)


def _pick_row(rows: list[dict[str, Any]], target: datetime) -> dict[str, Any] | None:
    if not rows:
        return None
    target_ts = int(target.timestamp())
    sorted_rows = sorted(rows, key=lambda row: int(row.get("t", 0)))
    at_or_before = [row for row in sorted_rows if int(row.get("t", 0)) <= target_ts]
    if at_or_before:
        return at_or_before[-1]
    at_or_after = [row for row in sorted_rows if int(row.get("t", 0)) >= target_ts]
    if at_or_after:
        return at_or_after[0]
    return None


def _build_snapshot(
    row: dict[str, Any],
    checkpoint: float,
    signal_ts: datetime,
) -> Snapshot | None:
    try:
        history_ts = datetime.fromtimestamp(int(row["t"]), tz=timezone.utc)
        mid = float(row.get("mid", row.get("p")))
    except (KeyError, TypeError, ValueError):
        return None

    if not 0.0 < mid < 1.0:
        return None

    bid_raw = row.get("bid")
    ask_raw = row.get("ask")
    has_explicit = bid_raw is not None and ask_raw is not None

    if has_explicit:
        try:
            bid = float(bid_raw)
            ask = float(ask_raw)
        except (TypeError, ValueError):
            return None
        if not (0.0 <= bid <= mid <= ask <= 1.0):
            return None
        source = "clob_row_explicit_bid_ask"
    else:
        # Public historical rows contain one real market price point only.
        # Keep it as both sides to avoid synthetic spread modeling here.
        bid = mid
        ask = mid
        source = "clob_history_single_price_proxy"

    return Snapshot(
        checkpoint=checkpoint,
        signal_ts=signal_ts,
        history_ts=history_ts,
        lag_seconds=int((signal_ts - history_ts).total_seconds()),
        mid=round(mid, 6),
        bid=round(bid, 6),
        ask=round(ask, 6),
        bid_ask_source=source,
        has_explicit_bid_ask=has_explicit,
    )


def collect(checkpoints: tuple[float, ...] = DEFAULT_CHECKPOINTS) -> dict[str, Any]:
    payload = json.loads(FIXTURE_PATH.read_text())
    markets_out: list[dict[str, Any]] = []

    snapshots_total = 0
    snapshots_explicit = 0
    snapshots_proxy = 0

    for market in payload.get("markets", []):
        period_start = _parse_dt(market["period_start"])
        period_end = _parse_dt(market["period_end"])
        brackets_out: list[dict[str, Any]] = []

        for bracket in market.get("brackets", []):
            lo, hi = bracket["bracket"]
            label = f"{lo}+" if hi is None else f"{lo}-{hi}"
            rows = list(bracket.get("price_history", []))
            snapshots: list[dict[str, Any]] = []

            for checkpoint in checkpoints:
                signal_ts = _snapshot_target(period_start, period_end, checkpoint)
                row = _pick_row(rows, signal_ts)
                if row is None:
                    continue
                snap = _build_snapshot(row, checkpoint, signal_ts)
                if snap is None:
                    continue
                snapshots_total += 1
                if snap.has_explicit_bid_ask:
                    snapshots_explicit += 1
                else:
                    snapshots_proxy += 1

                snapshots.append(
                    {
                        "checkpoint": snap.checkpoint,
                        "signal_ts": snap.signal_ts.isoformat(),
                        "signal_ts_unix": int(snap.signal_ts.timestamp()),
                        "history_ts": snap.history_ts.isoformat(),
                        "history_t": int(snap.history_ts.timestamp()),
                        "lag_seconds": snap.lag_seconds,
                        "mid": snap.mid,
                        "bid": snap.bid,
                        "ask": snap.ask,
                        "bid_ask_source": snap.bid_ask_source,
                        "has_explicit_bid_ask": snap.has_explicit_bid_ask,
                    }
                )

            brackets_out.append(
                {
                    "label": label,
                    "token_id": str(bracket["token_id"]),
                    "resolved_yes": bool(bracket["resolved_yes"]),
                    "snapshots": snapshots,
                }
            )

        markets_out.append(
            {
                "id": str(market["id"]),
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
                "brackets": brackets_out,
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "fixture": str(FIXTURE_PATH),
            "price_history_origin": "CLOB /prices-history rows stored in BT-05 fixture",
            "checkpoints": "signal timestamps from period_start + fraction*(period_end-period_start)",
        },
        "checkpoints": list(checkpoints),
        "stats": {
            "markets": len(markets_out),
            "snapshots_total": snapshots_total,
            "snapshots_with_explicit_bid_ask": snapshots_explicit,
            "snapshots_with_single_price_proxy": snapshots_proxy,
        },
        "markets": markets_out,
    }


def main() -> None:
    data = collect()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, indent=2))
    print(
        "Saved snapshots:",
        OUT_PATH,
        "| markets=",
        data["stats"]["markets"],
        "| snapshots=",
        data["stats"]["snapshots_total"],
        "| explicit_bid_ask=",
        data["stats"]["snapshots_with_explicit_bid_ask"],
        "| single_price_proxy=",
        data["stats"]["snapshots_with_single_price_proxy"],
    )


if __name__ == "__main__":
    main()
