"""Collect historical market price timelines from Polymarket CLOB API.

Fetches the YES-token price history for each resolved market and saves to
backend/tests/backtest/data/store/market_prices.json

Endpoint (confirmed working 2026-05-09):
    GET https://clob.polymarket.com/prices-history
        ?market={token_id}
        &startTs={unix_ts}
        &endTs={unix_ts}
        &fidelity=60        ← one data point per 60 minutes

Usage
-----
    python3 -m backend.tests.backtest.data.collectors.collect_market_prices
    python3 -m backend.tests.backtest.data.collectors.collect_market_prices --run
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import httpx

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_CLOB = "https://clob.polymarket.com"
_STORE = Path(__file__).parent.parent / "store"
_OUT   = _STORE / "market_prices.json"
_SLEEP = 0.4


# ── Market registry ────────────────────────────────────────────────────────────
# Source: Polymarket Gamma API events (elon-musk tag, closed=true)
# Regime: Apr 2025 – present (post-DOGE normalisation, ~100-200 tweets/week)
# These are the closest comparable windows to our 2026 historical_rates.py data.
#
# Format:
#   id           : unique identifier (window label)
#   token_id     : YES-side CLOB token (from clobTokenIds[0])
#   window_start : UTC ISO string (market start)
#   window_end   : UTC ISO string (market close)
#   bracket      : (min, max|None) — bracket this token represents
#   question     : full question text

RESOLVED_MARKETS: list[dict] = [

    # ── Apr–May 2025 (transition to current low-activity regime) ──────────────
    {
        "id": "apr11-18-2025-lt100",
        "token_id": "38086917376661271303400373517121315552440608305190324336862735377292244726779",
        "window_start": "2025-04-11T00:00:00Z",
        "window_end":   "2025-04-18T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times April 11–18?",
    },
    {
        "id": "apr18-25-2025-lt100",
        "token_id": "88203520855300580858445492746931516278551097018015891804834289064225068600413",
        "window_start": "2025-04-18T00:00:00Z",
        "window_end":   "2025-04-25T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times April 18–25?",
    },
    {
        "id": "apr25-may2-2025-lt100",
        "token_id": "44074858403787677976303242607960082729534985513474041403048193009397340285474",
        "window_start": "2025-04-25T00:00:00Z",
        "window_end":   "2025-05-02T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times April 25–May 2?",
    },
    {
        "id": "may2-9-2025-lt100",
        "token_id": "24748163136407834470687573222718618027882069175523261813476028994162655427714",
        "window_start": "2025-05-02T00:00:00Z",
        "window_end":   "2025-05-09T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times May 2–9?",
    },
    {
        "id": "may9-16-2025-lt100",
        "token_id": "33483435672658803588163557649843826282988895505022289524047424782700060847791",
        "window_start": "2025-05-09T00:00:00Z",
        "window_end":   "2025-05-16T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times May 9–16?",
    },
    {
        "id": "may16-23-2025-lt100",
        "token_id": "79379960249947866632223029300738440059684764513337551760977516012948534765090",
        "window_start": "2025-05-16T00:00:00Z",
        "window_end":   "2025-05-23T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times May 16–23?",
    },
    {
        "id": "may23-30-2025-lt100",
        "token_id": "10553397598318748366664011535432082940174073553286519097416601779432985879481",
        "window_start": "2025-05-23T00:00:00Z",
        "window_end":   "2025-05-30T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times May 23–30?",
    },

    # ── Jun–Aug 2025 ──────────────────────────────────────────────────────────
    {
        "id": "may30-jun6-2025-lt80",
        "token_id": "17073560698794262736706929828393832987434823481879026543523289247404009847462",
        "window_start": "2025-05-30T00:00:00Z",
        "window_end":   "2025-06-06T00:00:00Z",
        "bracket": [0, 79],
        "question": "Will Elon tweet less than 80 times May 30–June 6?",
    },
    {
        "id": "jun6-13-2025-lt150",
        "token_id": "84917252164879560858421174049519779929543001499374038574183875843484524459673",
        "window_start": "2025-06-06T00:00:00Z",
        "window_end":   "2025-06-13T00:00:00Z",
        "bracket": [0, 149],
        "question": "Will Elon tweet less than 150 times June 6–13?",
    },
    {
        "id": "jun27-jul4-2025-lt90",
        "token_id": "58385573414610706369561681210753618380893085619700929393960764773025494219936",
        "window_start": "2025-06-27T00:00:00Z",
        "window_end":   "2025-07-04T00:00:00Z",
        "bracket": [0, 89],
        "question": "Will Elon tweet less than 90 times June 27–July 4?",
    },
    {
        "id": "jul4-11-2025-90-104",
        "token_id": "57341395296777334881840333123827186892694447126540200428021736093018985741817",
        "window_start": "2025-07-04T00:00:00Z",
        "window_end":   "2025-07-11T00:00:00Z",
        "bracket": [90, 104],
        "question": "Will Elon tweet 90–104 times July 4–11?",
    },
    {
        "id": "jul25-aug1-2025-lt90",
        "token_id": "56797238432348081381192852418823427177617720434046786244613748543065813748218",
        "window_start": "2025-07-25T00:00:00Z",
        "window_end":   "2025-08-01T00:00:00Z",
        "bracket": [0, 89],
        "question": "Will Elon tweet less than 90 times July 25–August 1?",
    },
    {
        "id": "aug1-8-2025-lt90",
        "token_id": "87022259767837309310495284582892021613247278601044479386671866018018131975987",
        "window_start": "2025-08-01T00:00:00Z",
        "window_end":   "2025-08-08T00:00:00Z",
        "bracket": [0, 89],
        "question": "Will Elon tweet less than 90 times August 1–August 8?",
    },
    {
        "id": "aug8-15-2025-lt215",
        "token_id": "72404604588397967908606627607553386600867264218785097977777625126408494614601",
        "window_start": "2025-08-08T00:00:00Z",
        "window_end":   "2025-08-15T00:00:00Z",
        "bracket": [0, 214],
        "question": "Will Elon tweet less than 215 times August 8–August 15?",
    },
    {
        "id": "aug22-29-2025-lt150",
        "token_id": "37910946767440975238516739210399819064474819461948785568012476777337791437813",
        "window_start": "2025-08-22T00:00:00Z",
        "window_end":   "2025-08-29T00:00:00Z",
        "bracket": [0, 149],
        "question": "Will Elon tweet less than 150 times August 22–August 29?",
    },
    {
        "id": "aug29-sep5-2025-lt100",
        "token_id": "87717307398581125446522580983516267082540193396726501337534832756011754046484",
        "window_start": "2025-08-29T00:00:00Z",
        "window_end":   "2025-09-05T00:00:00Z",
        "bracket": [0, 99],
        "question": "Will Elon tweet less than 100 times August 29–September 5?",
    },

    # ── 2026 markets (add token_ids from frontend → market detail page) ───────
    # To find token_id: open market in browser → DevTools → Network → Gamma API
    # call → look for clobTokenIds field → parse JSON → take [0]
    # {
    #     "id": "jan19-21-2026-90-114",
    #     "token_id": "TODO",
    #     "window_start": "2026-01-19T16:00:00Z",
    #     "window_end":   "2026-01-21T16:00:00Z",
    #     "bracket": [90, 114],
    # },
]


# ── Fetch ──────────────────────────────────────────────────────────────────────

async def fetch_prices(client: httpx.AsyncClient, market: dict) -> list[dict]:
    token = market["token_id"]
    start = int(datetime.fromisoformat(market["window_start"].replace("Z", "+00:00")).timestamp())
    end   = int(datetime.fromisoformat(market["window_end"].replace("Z", "+00:00")).timestamp())

    params = {"market": token, "startTs": start, "endTs": end, "fidelity": 60}
    try:
        r = await client.get(f"{_CLOB}/prices-history", params=params, timeout=15.0)
        r.raise_for_status()
        history = r.json().get("history", [])
        logger.info("  %s: %d price points", market["id"], len(history))
        return history
    except Exception as e:
        logger.warning("  %s failed: %s", market["id"], e)
        return []


async def run_collection(markets: list[dict] | None = None) -> dict:
    targets = markets or RESOLVED_MARKETS
    result: dict = {}
    async with httpx.AsyncClient() as client:
        for m in targets:
            result[m["id"]] = {
                "token_id":     m["token_id"],
                "window_start": m["window_start"],
                "window_end":   m["window_end"],
                "bracket":      m.get("bracket"),
                "question":     m.get("question", ""),
                "history":      await fetch_prices(client, m),
            }
            await asyncio.sleep(_SLEEP)
    return result


def save(data: dict) -> None:
    _STORE.mkdir(parents=True, exist_ok=True)
    existing: dict = {}
    if _OUT.exists():
        existing = json.loads(_OUT.read_text())
    existing.update(data)
    _OUT.write_text(json.dumps(existing, indent=2))
    logger.info("Saved %d markets → %s", len(existing), _OUT)


def load() -> dict:
    return json.loads(_OUT.read_text()) if _OUT.exists() else {}


def price_at(history: list[dict], ts: datetime) -> float | None:
    t = ts.timestamp()
    result = None
    for pt in history:
        if pt["t"] <= t:
            result = pt["p"]
        else:
            break
    return result


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true", help="Actually fetch data")
    parser.add_argument("--token", nargs="+", help="Specific token_ids to fetch")
    args = parser.parse_args()

    if not args.run:
        print(f"Markets configured: {len(RESOLVED_MARKETS)}")
        for m in RESOLVED_MARKETS:
            print(f"  {m['id']}: {m['window_start'][:10]} → {m['window_end'][:10]}")
        print("\nRun with --run to fetch data.")
        return

    markets = None
    if args.token:
        markets = [
            {"id": t[:16], "token_id": t, "window_start": "2025-01-01T00:00:00Z",
             "window_end": "2025-12-31T00:00:00Z", "bracket": None}
            for t in args.token
        ]

    logger.info("Fetching price histories for %d markets...", len(markets or RESOLVED_MARKETS))
    data = asyncio.run(run_collection(markets))
    save(data)

    total_points = sum(len(v["history"]) for v in data.values())
    logger.info("Done. Total price points collected: %d", total_points)


if __name__ == "__main__":
    main()
