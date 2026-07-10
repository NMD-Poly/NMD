# TEE-112 Fill Row Mapping Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make partial fill updates preserve source evidence and every omitted fill field instead of copying adjacent tuple columns into fill metadata.

**Architecture:** Keep the existing DuckDB schema and API contract. Remove the second positional decoder from the PATCH merge path by serializing the selected row through the canonical `_serialize_trade()` mapping, then extract the eight named fill fields for validation and persistence.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, DuckDB, pytest/TestClient.

## Global Constraints

- Mode B remains paper-only; no wallet, signing, exchange order placement, or execution-mode change.
- Do not change trading formulas, `backend/engine/rate_model.py`, schemas, migrations, or production/runtime process state.
- `PATCH /api/paper-trades/{id}/fill` must update only fields present in the request and preserve all omitted fill metadata.
- `event_slug`, `signal_recorded_at`, and `quote_snapshot_id` must never be copied into manual fill fields.
- Legacy nullable source/fill fields remain nullable; do not fabricate or backfill evidence.
- Add no production dependency and perform no remote Git action.
- After fresh green validation, create one focused local Conventional Commit; do not push or open a PR.

---

### Task 1: Preserve fill metadata on partial PATCH

**Files:**
- Modify: `backend/tests/integration/test_paper_trades.py`
- Modify: `backend/routes/paper_trades.py:275-285`

**Interfaces:**
- Consumes: `_trade_select_sql() -> tuple`, `_serialize_trade(row) -> PaperTradeRecord`, `PaperTradeFillUpdate.model_dump(exclude_unset=True)`.
- Produces: `_fill_metadata_from_row(row) -> dict` containing only `manual_opened_at`, `manual_submitted_at`, `manual_filled_at`, `intended_size`, `filled_size`, `actual_fill_price`, `fill_status`, and `fill_failure_reason` from the canonical serialized record.

- [ ] **Step 1: Add the failing behavior-level regression test**

Insert after `test_paper_trade_fill_update_records_fill_and_requires_no_fill_reason`:

```python
def test_partial_fill_update_only_changes_fields_in_payload(client: TestClient) -> None:
    signal_recorded_at = "2026-07-10T12:00:00+00:00"
    create_resp = client.post(
        "/api/paper-trades",
        json={
            "market_id": "musk-fill-partial",
            "event_slug": "musk-tweets-july-10-july-17",
            "bracket": "40-65",
            "direction": "YES",
            "entry_price": 0.5,
            "size": 10.0,
            "p_model": 0.62,
            "p_market": 0.5,
            "signal_recorded_at": signal_recorded_at,
            "quote_snapshot_id": "quote-fill-partial-1",
            "intended_size": 10.0,
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()

    patch_resp = client.patch(
        f"/api/paper-trades/{created['id']}/fill",
        json={
            "manual_opened_at": "2026-07-10T12:01:00Z",
            "fill_status": "opened",
        },
    )

    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["event_slug"] == "musk-tweets-july-10-july-17"
    assert patched["signal_recorded_at"].startswith("2026-07-10T12:00:00")
    assert patched["quote_snapshot_id"] == "quote-fill-partial-1"
    assert patched["manual_opened_at"] == "2026-07-10T12:01:00Z"
    assert patched["manual_submitted_at"] is None
    assert patched["manual_filled_at"] is None
    assert patched["intended_size"] == pytest.approx(10.0)
    assert patched["filled_size"] is None
    assert patched["actual_fill_price"] is None
    assert patched["fill_status"] == "opened"
    assert patched["fill_failure_reason"] is None

    db = app.dependency_overrides[get_db]()
    row = db.execute(
        """
        SELECT event_slug, signal_recorded_at, quote_snapshot_id,
               manual_opened_at, manual_submitted_at, manual_filled_at,
               intended_size, filled_size, actual_fill_price,
               fill_status, fill_failure_reason
        FROM paper_trades
        WHERE id = ?
        """,
        [created["id"]],
    ).fetchone()
    assert row is not None
    assert row[0] == "musk-tweets-july-10-july-17"
    assert row[1] == datetime.fromisoformat(signal_recorded_at)
    assert row[2] == "quote-fill-partial-1"
    assert row[3] == "2026-07-10T12:01:00Z"
    assert row[4] is None
    assert row[5] is None
    assert row[6] == pytest.approx(10.0)
    assert row[7] is None
    assert row[8] is None
    assert row[9] == "opened"
    assert row[10] is None
```

- [ ] **Step 2: Run the test and record RED evidence**

Run:

```bash
"/Users/Max/Projects/polymarket_musk_traiding/Prediction system for Polymarket/.venv/bin/python" -m pytest backend/tests/integration/test_paper_trades.py::test_partial_fill_update_only_changes_fields_in_payload -q
```

Expected: FAIL because the current helper reads indexes `23..30`; the response copies `signal_recorded_at`/`quote_snapshot_id` into manual fields and loses `intended_size`.

- [ ] **Step 3: Implement the minimal owner-layer fix**

Replace the duplicate positional decoder with extraction from the canonical serializer:

```python
def _fill_metadata_from_row(row: tuple) -> dict:
    trade = _serialize_trade(row)
    return {
        "manual_opened_at": trade.manual_opened_at,
        "manual_submitted_at": trade.manual_submitted_at,
        "manual_filled_at": trade.manual_filled_at,
        "intended_size": trade.intended_size,
        "filled_size": trade.filled_size,
        "actual_fill_price": trade.actual_fill_price,
        "fill_status": trade.fill_status,
        "fill_failure_reason": trade.fill_failure_reason,
    }
```

- [ ] **Step 4: Run focused GREEN verification**

Run the exact test from Step 2. Expected: `1 passed`.

- [ ] **Step 5: Run the directly coupled integration suite**

```bash
"/Users/Max/Projects/polymarket_musk_traiding/Prediction system for Polymarket/.venv/bin/python" -m pytest backend/tests/integration/test_paper_trades.py -q
```

Expected: `31 passed` with only the pre-existing Pydantic/pytest warnings.

- [ ] **Step 6: Run task validation before review/commit**

```bash
"/Users/Max/Projects/polymarket_musk_traiding/Prediction system for Polymarket/.venv/bin/python" -m py_compile backend/routes/paper_trades.py backend/tests/integration/test_paper_trades.py
"/Users/Max/Projects/polymarket_musk_traiding/Prediction system for Polymarket/.venv/bin/python" -m pytest -q
git diff --check
```

Expected: compile exits `0`, full backend suite reports `485 passed`, and `git diff --check` exits `0`.

- [ ] **Step 7: Self-review and create the focused local commit**

Review only the two task-owned code/test files, stage them explicitly, and commit:

```bash
git add backend/routes/paper_trades.py backend/tests/integration/test_paper_trades.py
git commit -m "fix(paper): preserve fill metadata on partial updates"
```

Do not include this plan, temporary review artifacts, or unrelated files in the task commit.
