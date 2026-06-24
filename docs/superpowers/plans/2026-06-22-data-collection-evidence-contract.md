# Data Collection Evidence Contract Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every live count signal persist enough quote/book evidence to prove whether the signal was executable, instead of relying on midpoint-only history.

**Architecture:** Keep Mode B read-only: fetch current CLOB `/book`, preserve the bounded raw book snapshot, and write it through the backend-owned DuckDB connection alongside `signal_history`. Do not place orders, do not change trading math, and do not add production dependencies. Use a new durable snapshot table rather than overloading the chart-oriented `signal_history` table.

**Tech Stack:** FastAPI, DuckDB, Pydantic, existing `httpx` CLOB client, pytest/TestClient.

---

## Context Snapshot

Linear: `TEE-18` (`DATA-COLLECT-01`) exists, priority Urgent, status `Todo`. Related issues: `TEE-5` manual fills, `TEE-6` signal-trade linking, `TEE-7` continuous collection, `TEE-8` execution report, `TEE-9` Go/No-Go execution evidence. `TEE-19` timestamp bug is `In Progress`; do not duplicate it unless implementation touches the same timestamp conversion.

Current evidence:
- `PYTHONPATH=. python3 backend/scripts/data_inventory_report.py`: walk-forward fixture has `67` markets, `1803` brackets, `246875` price rows, `0/246875` explicit historical bid/ask rows, `0/5409` explicit checkpoint bid/ask snapshots, DuckDB has `9931` signal rows, `4444` with top-of-book, `43/50` resolved paper trades.
- `PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py`: normalized Brier `0.0450`, executable trades `0`.
- `PYTHONPATH=. python3 backend/scripts/policy_grid_search.py`: `INSUFFICIENT_EXECUTION_DATA`.
- `PYTHONPATH=. python3 backend/scripts/evaluate_gonogo.py`: `INSUFFICIENT_DATA`, `43` resolved samples, needs `50`.
- `GET /api/scheduler-health`: backend live, `signal_history.fresh=true`, `scheduler.fresh=false`, status `stale`.

Primary source files:
- `backend/data/clob.py` fetches `/book` and currently keeps bids/asks only.
- `backend/routes/count_signals.py` fetches the book, computes microstructure, and logs top-of-book fields into `signal_history`.
- `backend/db.py` owns DuckDB table creation helpers.
- `backend/scripts/data_inventory_report.py` reports whether executable quote evidence exists.
- `backend/tests/integration/test_signal_flow.py` already tests signal-history persistence.
- `backend/tests/unit/test_data_inventory_report.py` already tests evidence-gap reporting.

Stop-points:
- Do not change prior, pooling, Kelly, EV gates, `backend/engine/rate_model.py`, or execution mode.
- Do not add a paid data vendor or production dependency without Maksym approval.
- Do not stop/kill the running backend to free locks; use backend APIs or snapshot-copy reads.
- Do not stage or commit unless the ticket or Maksym explicitly allows it.

## Acceptance Contract

Pass/fail criteria:
1. A live `/api/count-signals` call with a valid non-empty CLOB book writes a durable quote snapshot with `market_id`, `bracket`, `token_id`, `side`, `signal_recorded_at`, `book_timestamp`, `quote_age_ms`, best bid/ask, spread, slippage estimate, top bid/ask levels, and explicit missing/error status.
2. A live signal can still write `signal_history` for charting; snapshot persistence is separate and joinable by stable fields.
3. If `/book` is unavailable or empty, the system records an explicit missing-book reason without making the signal actionable.
4. `data_inventory_report.py` reports snapshot coverage from the new table and distinguishes raw/bounded book snapshots from `signal_history` top-of-book fields.
5. No exchange order placement, wallet call, secret read, or trading formula change is introduced.

Primary validation:
- Focused pytest for the new snapshot persistence and data inventory behavior.
- Existing backtest/policy scripts should remain read-only and may still report insufficient historical execution data until fresh forward snapshots accumulate.

## File Structure

Modify:
- `backend/data/clob.py`: extend `OrderBook` to retain optional API metadata needed for quote timestamp and raw snapshot provenance.
- `backend/db.py`: add `ensure_signal_quote_snapshots_table(conn)`.
- `backend/routes/count_signals.py`: persist bounded quote snapshots through the backend DB writer path when signal history is logged.
- `backend/scripts/data_inventory_report.py`: include new snapshot-table coverage.
- `backend/tests/integration/test_signal_flow.py`: regression tests for snapshot writes and missing-book status.
- `backend/tests/unit/test_data_inventory_report.py`: report test for snapshot coverage.

Do not modify in this task:
- `backend/engine/rate_model.py`
- `backend/engine/kelly.py`
- `backend/engine/ev.py`
- frontend UI
- scheduler process supervision templates

## Task 1: Add The Snapshot Schema And Inventory Test

**Files:**
- Modify: `backend/db.py`
- Modify: `backend/tests/unit/test_data_inventory_report.py`
- Modify: `backend/scripts/data_inventory_report.py`

- [ ] **Step 1: Write the failing inventory fixture test**

Add a table to `_write_evidence_db()` in `backend/tests/unit/test_data_inventory_report.py`:

```python
        conn.execute(
            """
            CREATE TABLE signal_quote_snapshots (
                id VARCHAR,
                market_id VARCHAR,
                bracket VARCHAR,
                token_id VARCHAR,
                side VARCHAR,
                signal_recorded_at TIMESTAMPTZ,
                book_timestamp TIMESTAMPTZ,
                quote_age_ms BIGINT,
                best_bid FLOAT,
                best_ask FLOAT,
                spread FLOAT,
                slippage FLOAT,
                bid_levels_json TEXT,
                ask_levels_json TEXT,
                status VARCHAR,
                missing_reason VARCHAR
            )
            """
        )
        conn.execute(
            """
            INSERT INTO signal_quote_snapshots
              (id, market_id, bracket, token_id, side, signal_recorded_at,
               book_timestamp, quote_age_ms, best_bid, best_ask, spread,
               slippage, bid_levels_json, ask_levels_json, status, missing_reason)
            VALUES
              ('snap-1', 'm1', '0-99', 'token-yes', 'YES',
               '2026-06-01 00:00:00+00', '2026-06-01 00:00:00+00',
               125, 0.49, 0.51, 0.02, 0.01,
               '[{"price":0.49,"size":100.0}]',
               '[{"price":0.51,"size":80.0}]',
               'ok', NULL),
              ('snap-2', 'm1', '100+', 'token-no', 'NO',
               '2026-06-01 00:05:00+00', NULL,
               NULL, NULL, NULL, NULL, NULL,
               '[]', '[]', 'missing', 'book_unavailable')
            """
        )
```

Add assertions:

```python
    assert "Quote snapshots: **2** total, **1** ok, **1** missing" in report
    assert "Quote snapshots with explicit bid/ask: **1/2**" in report
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_data_inventory_report.py -q
```

Expected: fails because the report does not yet inspect `signal_quote_snapshots`.

- [ ] **Step 3: Add the table helper**

In `backend/db.py`, add:

```python
def ensure_signal_quote_snapshots_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create durable per-signal quote/book snapshot evidence."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS signal_quote_snapshots (
            id VARCHAR PRIMARY KEY,
            market_id TEXT NOT NULL,
            bracket TEXT NOT NULL,
            token_id TEXT,
            side TEXT,
            signal_recorded_at TIMESTAMPTZ NOT NULL,
            book_timestamp TIMESTAMPTZ,
            quote_age_ms BIGINT,
            best_bid FLOAT,
            best_ask FLOAT,
            spread FLOAT,
            slippage FLOAT,
            bid_levels_json TEXT NOT NULL,
            ask_levels_json TEXT NOT NULL,
            status TEXT NOT NULL,
            missing_reason TEXT
        )
        """
    )
    _ensure_timestamptz_column(conn, table="signal_quote_snapshots", column="signal_recorded_at")
    _ensure_timestamptz_column(conn, table="signal_quote_snapshots", column="book_timestamp")
```

- [ ] **Step 4: Extend the inventory report**

Add fields to `DuckDBProfile`:

```python
    quote_snapshots_total: int = 0
    quote_snapshots_ok: int = 0
    quote_snapshots_missing: int = 0
    quote_snapshots_with_bid_ask: int = 0
```

Inside `_profile_duckdb()`, if the table exists, count:

```python
        quote_total = quote_ok = quote_missing = quote_with_bid_ask = 0
        if "signal_quote_snapshots" in tables:
            quote_total = _count(conn, "signal_quote_snapshots")
            quote_ok = _count_where(conn, "signal_quote_snapshots", "status = 'ok'")
            quote_missing = _count_where(conn, "signal_quote_snapshots", "status <> 'ok'")
            quote_with_bid_ask = _count_where(
                conn,
                "signal_quote_snapshots",
                "best_bid IS NOT NULL AND best_ask IS NOT NULL",
            )
```

Add report lines under DuckDB evidence:

```python
    lines.append(
        f"- Quote snapshots: **{duckdb_profile.quote_snapshots_total}** total, "
        f"**{duckdb_profile.quote_snapshots_ok}** ok, "
        f"**{duckdb_profile.quote_snapshots_missing}** missing"
    )
    lines.append(
        f"- Quote snapshots with explicit bid/ask: "
        f"**{duckdb_profile.quote_snapshots_with_bid_ask}/"
        f"{duckdb_profile.quote_snapshots_total}**"
    )
```

- [ ] **Step 5: Run focused validation**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_data_inventory_report.py -q
```

Expected: pass.

## Task 2: Preserve Book Metadata In The CLOB Client

**Files:**
- Modify: `backend/data/clob.py`
- Create: `backend/tests/unit/test_clob.py`

- [ ] **Step 1: Write a failing parser test**

Create `backend/tests/unit/test_clob.py` and add a unit test that calls `_normalize_book("token-yes", raw)` with:

```python
from backend.data.clob import _normalize_book


def test_normalize_book_preserves_snapshot_metadata() -> None:
    raw = {
        "market": "condition-1",
        "asset_id": "token-yes",
        "timestamp": "1760000000",
        "hash": "book-hash",
        "bids": [{"price": "0.49", "size": "100"}],
        "asks": [{"price": "0.51", "size": "80"}],
        "min_order_size": "1",
        "tick_size": "0.01",
        "last_trade_price": "0.50",
    }

    book = _normalize_book("token-yes", raw)

    assert book.market == "condition-1"
    assert book.timestamp == "1760000000"
    assert book.hash == "book-hash"
    assert book.min_order_size == "1"
    assert book.tick_size == "0.01"
    assert book.last_trade_price == 0.50
```

- [ ] **Step 2: Run the focused parser test and verify it fails**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_clob.py -q
```

Expected: fails because `OrderBook` does not expose those fields.

- [ ] **Step 3: Extend `OrderBook` conservatively**

Change the dataclass to:

```python
@dataclass(frozen=True)
class OrderBook:
    token_id: str
    bids: list[BookLevel]
    asks: list[BookLevel]
    market: str | None = None
    timestamp: str | None = None
    hash: str | None = None
    min_order_size: str | None = None
    tick_size: str | None = None
    last_trade_price: float | None = None
```

In `_normalize_book()`, parse `last_trade_price` with a safe float conversion and pass the metadata through:

```python
def _optional_float(value: object) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _normalize_book(token_id: str, raw: dict) -> OrderBook:
    bids_raw = raw.get("bids") or []
    asks_raw = raw.get("asks") or []
    bids = sorted(_parse_levels(bids_raw), key=lambda l: l.price, reverse=True)
    asks = sorted(_parse_levels(asks_raw), key=lambda l: l.price)
    return OrderBook(
        token_id=token_id,
        bids=bids,
        asks=asks,
        market=str(raw["market"]) if raw.get("market") is not None else None,
        timestamp=str(raw["timestamp"]) if raw.get("timestamp") is not None else None,
        hash=str(raw["hash"]) if raw.get("hash") is not None else None,
        min_order_size=str(raw["min_order_size"]) if raw.get("min_order_size") is not None else None,
        tick_size=str(raw["tick_size"]) if raw.get("tick_size") is not None else None,
        last_trade_price=_optional_float(raw.get("last_trade_price")),
    )
```

- [ ] **Step 4: Run focused validation**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_clob.py backend/tests/unit/test_microstructure.py -q
```

Expected: pass.

## Task 3: Persist Quote Snapshots From Count Signals

**Files:**
- Modify: `backend/routes/count_signals.py`
- Modify: `backend/tests/integration/test_signal_flow.py`

- [ ] **Step 1: Write a failing integration test for successful snapshot persistence**

In `backend/tests/integration/test_signal_flow.py`, add a test using a temp `DUCKDB_PATH`, patch `fetch_tweet_count`, and patch `backend.routes.count_signals.fetch_book` to return:

```python
OrderBook(
    token_id="token-yes",
    bids=[BookLevel(price=0.49, size=100.0), BookLevel(price=0.48, size=50.0)],
    asks=[BookLevel(price=0.51, size=80.0), BookLevel(price=0.52, size=60.0)],
    market="condition-1",
    timestamp=str(int(datetime.now(timezone.utc).timestamp())),
    hash="book-hash",
    min_order_size="1",
    tick_size="0.01",
    last_trade_price=0.50,
)
```

Post `/api/count-signals` with `token_id="token-yes"` and assert:

```python
row = conn.execute(
    """
    SELECT market_id, bracket, token_id, side, status, missing_reason,
           best_bid, best_ask, spread, quote_age_ms,
           bid_levels_json, ask_levels_json
    FROM signal_quote_snapshots
    WHERE market_id = ?
    """,
    ["quote-snapshot-market"],
).fetchone()
assert row is not None
assert row[2] == "token-yes"
assert row[4] == "ok"
assert row[5] is None
assert row[6] == pytest.approx(0.49)
assert row[7] == pytest.approx(0.51)
assert row[8] == pytest.approx(0.02)
assert row[9] is not None and row[9] >= 0
assert json.loads(row[10])[0] == {"price": 0.49, "size": 100.0}
assert json.loads(row[11])[0] == {"price": 0.51, "size": 80.0}
```

- [ ] **Step 2: Write a failing integration test for missing-book status**

Patch `fetch_book` to return `OrderBook(token_id="token-yes", bids=[], asks=[])`. Assert a snapshot row exists with:

```python
assert row["status"] == "missing"
assert row["missing_reason"] == "book_empty"
assert row["best_bid"] is None
assert row["best_ask"] is None
```

- [ ] **Step 3: Run the focused tests and verify they fail**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/integration/test_signal_flow.py -q
```

Expected: fails because `signal_quote_snapshots` is not written.

- [ ] **Step 4: Add bounded snapshot serialization helpers**

In `backend/routes/count_signals.py`, add helpers near `_log_signal_history()`:

```python
def _book_levels_json(levels: list[BookLevel], *, limit: int = 5) -> str:
    return json.dumps(
        [{"price": level.price, "size": level.size} for level in levels[:limit]],
        separators=(",", ":"),
    )
```

Add a UTC parser for the CLOB timestamp:

```python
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
```

- [ ] **Step 5: Add snapshot writer**

Import `ensure_signal_quote_snapshots_table` and write:

```python
def _log_signal_quote_snapshot(
    *,
    market_id: str,
    bracket: str,
    token_id: str | None,
    side: str,
    signal_recorded_at: datetime,
    book: OrderBook | None,
    slippage: float | None,
    missing_reason: str | None,
) -> None:
    db_dependency = None
    try:
        db_dependency = get_db()
        conn = next(db_dependency)
        ensure_signal_quote_snapshots_table(conn)
        status = "ok" if book is not None and not book.is_empty and missing_reason is None else "missing"
        book_timestamp = _book_timestamp_to_utc(book.timestamp if book else None)
        quote_age_ms = None
        if book_timestamp is not None:
            quote_age_ms = max(
                0,
                int((signal_recorded_at - book_timestamp).total_seconds() * 1000),
            )
        best_bid = book.best_bid.price if book and book.best_bid else None
        best_ask = book.best_ask.price if book and book.best_ask else None
        spread = max(0.0, best_ask - best_bid) if best_bid is not None and best_ask is not None else None
        conn.execute(
            """
            INSERT INTO signal_quote_snapshots (
                id, market_id, bracket, token_id, side, signal_recorded_at,
                book_timestamp, quote_age_ms, best_bid, best_ask, spread, slippage,
                bid_levels_json, ask_levels_json, status, missing_reason
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                str(uuid.uuid4()),
                market_id,
                bracket,
                token_id,
                side,
                signal_recorded_at,
                book_timestamp,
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
    finally:
        if db_dependency is not None:
            db_dependency.close()
```

- [ ] **Step 6: Call the writer from the existing signal path**

When the route has `window_status == WINDOW_LIVE`, `rounded_p_market is not None`, `count_quality == "ok"`, and `market_is_tradable`, schedule both:
- `_log_signal_history(...)`
- `_log_signal_quote_snapshot(...)`

Use the same `signal_recorded_at = datetime.now(timezone.utc)` for both if possible. If keeping `_log_signal_history()`'s internal `now`, adjust it to accept an optional `recorded_at` argument so the snapshot join fields match exactly.

Set missing reasons:
- `book_fetch_failed`: `"book_unavailable"`
- `book_empty`: `"book_empty"`
- no `token_id`: `"missing_token_id"`
- non-live/non-tradable cases should not write a quote snapshot unless the route already writes `signal_history`.

- [ ] **Step 7: Run focused validation**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/integration/test_signal_flow.py backend/tests/unit/test_data_inventory_report.py -q
```

Expected: pass.

## Task 4: Verify The Evidence Loop Contract

**Files:**
- Modify docs only if behavior changed materially: `AI_CONTEXT.md`, `STATE.md`, or `TDD.md`.
- Do not update docs for mere implementation detail unless the data contract is now durable.

- [ ] **Step 1: Run owner-layer validation**

Run:

```bash
PYTHONPATH=. python3 -m pytest backend/tests/unit/test_data_inventory_report.py backend/tests/integration/test_signal_flow.py backend/tests/unit/test_microstructure.py -q
```

Expected: pass.

- [ ] **Step 2: Run script-level evidence checks**

Run:

```bash
PYTHONPATH=. python3 backend/scripts/data_inventory_report.py
PYTHONPATH=. python3 backend/tests/backtest/backtest_count_signals.py
PYTHONPATH=. python3 backend/scripts/policy_grid_search.py
```

Expected:
- inventory reports `signal_quote_snapshots` coverage;
- backtest can still run and may still show `0` executable historical trades;
- policy grid can still report `INSUFFICIENT_EXECUTION_DATA` until enough new forward snapshots/fills exist.

- [ ] **Step 3: Runtime smoke if backend is already running**

Run:

```bash
curl -sS --max-time 8 http://127.0.0.1:8000/health
curl -sS --max-time 8 http://127.0.0.1:8000/api/scheduler-health
```

Expected: backend responds. Scheduler may remain `stale` unless `TEE-7` is separately executed; do not claim all-day collection from fresh `signal_history` alone.

- [ ] **Step 4: Context update decision**

If snapshot persistence is implemented:
- update `AI_CONTEXT.md` current evidence wording from "signal_history stores top-of-book and derived fields, not raw L2 order-book levels" to the new precise contract;
- update `STATE.md` CLOB/book-gates row and evidence status;
- update `TDD.md` only if validation strategy changes.

If no runtime behavior was changed, do not update durable docs.

- [ ] **Step 5: Linear update**

Add a concise comment to `TEE-18`:

```text
Stage: validation
Done: implemented durable signal quote snapshot contract through backend writer boundary.
Evidence: <commands and results>
Remaining: forward collection still needs TEE-7 fresh scheduler loop and Go/No-Go still needs enough resolved/fill-complete trades.
```

Do not move the issue to `Done` unless acceptance and validation are met.

## Execution Order Recommendation

Start with `TEE-18`, but avoid overlapping active `TEE-19` timestamp work. If `TEE-19` is still in progress, either wait for it to land or coordinate before touching `backend/db.py`, `backend/routes/count_signals.py`, or timestamp tests.

After `TEE-18`, the natural order is:
1. `TEE-7` fresh continuous collection loop.
2. `TEE-6` link paper trades to signal/quote snapshots.
3. `TEE-5` manual fill fields.
4. `TEE-8` execution report.
5. `TEE-9` Go/No-Go execution evidence gate.

Self-review result: this plan covers the missing data contract, avoids trading math, uses existing dependencies, starts from failing tests, and leaves scheduler operation as a separate ticket.
