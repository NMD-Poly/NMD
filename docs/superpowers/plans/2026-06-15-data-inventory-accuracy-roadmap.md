# Data Inventory Accuracy Roadmap Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a repeatable, source-backed report that explains which data the prediction system currently uses, which data gaps block better accuracy/profit validation, and whether external internet datasets should be used.

**Architecture:** Implement a read-only reporting script under `backend/scripts/` that profiles local calibration windows, backtest fixtures, DuckDB evidence tables, and generated data files. The script writes a durable Markdown audit without calling external APIs or changing trading math.

**Tech Stack:** Python 3.12, standard library, DuckDB, pytest, existing repository data files.

---

### Task 1: Data Inventory Report Tests

**Files:**
- Create: `backend/tests/unit/test_data_inventory_report.py`

- [ ] **Step 1: Write failing tests**

Add tests that create a minimal temporary project data layout and verify:
- the report counts historical CLOB rows with no explicit bid/ask;
- the report identifies live-paper sample gaps before 50 resolved paper trades;
- the report treats external internet datasets as secondary and gated by count semantics, freshness, and licensing.

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
python3 -m pytest backend/tests/unit/test_data_inventory_report.py -q
```

Expected: fail with `ModuleNotFoundError` or missing `build_report` because the script does not exist yet.

### Task 2: Read-Only Report Script

**Files:**
- Create: `backend/scripts/data_inventory_report.py`

- [ ] **Step 1: Implement minimal code**

Implement:
- `build_report(project_root: Path = PROJECT_ROOT, db_path: Path | None = None, today: date | None = None) -> str`
- fixture profiling for `walk_forward_markets.json`, `clob_price_snapshots.json`, and `musk_tweets.csv`;
- historical prior profiling from `backend.data.historical_rates`;
- DuckDB profiling for `signal_history`, `paper_trades`, `decisions`, and `scheduler_runs`;
- Markdown sections for current data, data gaps, collection priorities, external dataset verdict, and next tickets.

- [ ] **Step 2: Run the tests and verify GREEN**

Run:

```bash
python3 -m pytest backend/tests/unit/test_data_inventory_report.py -q
```

Expected: pass.

### Task 3: Generate Current Audit

**Files:**
- Create: `docs/audits/2026-06-15-data-inventory-and-accuracy-roadmap.md`

- [ ] **Step 1: Run the report**

Run:

```bash
PYTHONPATH=. python3 -m backend.scripts.data_inventory_report --write docs/audits/2026-06-15-data-inventory-and-accuracy-roadmap.md
```

Expected: report prints to stdout and writes the audit file.

- [ ] **Step 2: Review generated audit**

Check that the report includes:
- local historical prior window counts;
- walk-forward fixture size and explicit bid/ask gap;
- DuckDB signal/paper evidence counts;
- a clear priority order for new data collection;
- a qualified recommendation on internet datasets.

### Task 4: Validation

**Files:**
- No additional files.

- [ ] **Step 1: Run targeted tests**

Run:

```bash
python3 -m pytest backend/tests/unit/test_data_inventory_report.py -q
```

Expected: pass.

- [ ] **Step 2: Run script smoke test**

Run:

```bash
PYTHONPATH=. python3 -m backend.scripts.data_inventory_report
```

Expected: exits 0 and prints a Markdown report.

- [ ] **Step 3: Inspect worktree**

Run:

```bash
git status --short
git diff -- backend/scripts/data_inventory_report.py backend/tests/unit/test_data_inventory_report.py docs/audits/2026-06-15-data-inventory-and-accuracy-roadmap.md docs/superpowers/plans/2026-06-15-data-inventory-accuracy-roadmap.md
```

Expected: only scoped new files are in this task diff.

No commit is performed because the repository instructions require explicit user approval for staging or committing.
