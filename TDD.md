# TDD.md

## Meta
- Last updated: 2026-04-26
- Owner: Maksym
- Status: draft (to be enforced once first code module ships)

---

## 1. Testing Strategy
- **Primary approach:** Test-Driven Development (red → green → refactor) for all backend engine logic; integration tests for API connectors
- **Test pyramid ratio:** 60% unit / 30% integration / 10% E2E
- **Coverage target:** ≥ 80% for `backend/engine/` and `backend/models/`; ≥ 60% overall backend

---

## 2. Test Environments
- **Local:** `pytest` (backend), `vitest` (frontend) — run before every commit
- **CI:** GitHub Actions (future) — run on every push to `main` and PRs
- **Staging:** Not applicable in MVP (single-user local tool)

---

## 3. Test Types
- **Unit:** Pure logic — edge calculation, Kelly formula, probability calibration functions
- **Integration:** API connectors with mocked HTTP responses (Polymarket, Claude); DuckDB read/write round-trips
- **Contract:** FastAPI endpoint schema validation (request/response shape matches OpenAPI spec)
- **E2E:** Not in MVP scope; consider Playwright for dashboard smoke test in v2
- **Visual regression:** Not in MVP scope
- **Performance smoke:** LLM estimate endpoint must respond within 15s; market list endpoint within 2s

---

## 4. Red-Green-Refactor Workflow
1. Write a failing test that captures the required behavior (ref: `REQ.md` acceptance criteria)
2. Implement the minimal code to make the test pass
3. Refactor — improve structure/naming without breaking tests
4. Update `STATE.md` (mark task done, update risks)

---

## 5. Feature Test Templates

### FR-003 — Edge Calculation
- **Requirement link:** `REQ.md#FR-003`
- **Context link:** `CONTEXT.md#5-domain-model`

**Cases:**
1. Happy path: `P_model=0.70, P_market=0.55` → `edge=+0.15`, direction=YES
2. Negative edge: `P_model=0.40, P_market=0.60` → `edge=-0.20`, direction=NO
3. No edge: `P_model=0.60, P_market=0.58` → `|edge|=0.02 < threshold` → direction=NONE
4. Boundary: `P_model=0.55, P_market=0.50` → `edge=0.05` exactly at threshold → direction=YES (inclusive)

**Test data:**
- No external fixtures needed — pure math functions
- `threshold` default = 0.05 (configurable via env var)

**Exit criteria:** All 4 cases green; function handles `P_model` or `P_market` outside [0,1] with `ValueError`

---

### FR-004 — Kelly Criterion
- **Requirement link:** `REQ.md#FR-004`
- **Context link:** `CONTEXT.md#5-domain-model`

**Cases:**
1. Happy path: `P_model=0.70, P_market=0.55, bankroll=1000` → `full_kelly ≈ 0.333`, `fractional = 0.333 × 0.25 = 0.083` → recommended = $83.33
2. Zero edge: `edge=0` → `kelly_fraction=0`, recommended = $0
3. Negative edge: `edge < 0` → `kelly_fraction ≤ 0`, recommended = $0 (never bet against Kelly signal)
4. Safety cap: if computed Kelly > 25% of bankroll, cap at 25%

**Test data:** Pure math; no external dependencies

**Exit criteria:** All 4 cases green; output is always ≥ $0

---

### FR-001 — Market Feed (Integration)
- **Requirement link:** `REQ.md#FR-001`
- **Context link:** `CONTEXT.md#6-api-contracts`

**Cases:**
1. Happy path: mock CLOB + Gamma API responses → endpoint returns list of markets with expected fields
2. API unavailable: mock 5xx from Polymarket → endpoint returns cached data with `stale: true` flag
3. Empty market list: mock empty response → endpoint returns `[]` with 200

**Test data:**
- `tests/fixtures/polymarket_markets.json` — sample CLOB response
- `tests/fixtures/polymarket_prices.json` — sample price response

**Exit criteria:** All cases green; `httpx` mock used (no real network calls in unit/integration tests)

---

### FR-002 — LLM Probability Estimation (Integration)
- **Requirement link:** `REQ.md#FR-002`
- **Context link:** `CONTEXT.md#6-api-contracts`

**Cases:**
1. Happy path: mock Anthropic API response → returns `{P_model, confidence_low, confidence_high, factors[]}`
2. LLM returns malformed JSON → endpoint raises 502 with descriptive error
3. LLM API timeout (> 15s) → returns 504 with retry hint

**Test data:**
- `tests/fixtures/claude_response_valid.json`
- `tests/fixtures/claude_response_malformed.json`

**Exit criteria:** All cases green; never hit real Claude API in tests (always mocked)

---

## 6. Regression Checklist
- Edge calculation returns NONE for `|edge| < threshold` — must not break on threshold changes
- Kelly output is always ≥ 0 regardless of input
- Market list endpoint never returns raw API errors to the client — always wraps in typed error response
- All API keys are read from environment — never hardcoded, test suite must not require real keys

---

## 7. Quality Gates in CI
- **Lint/type checks:** `ruff` (Python), `mypy --strict` (backend); `eslint` + `tsc --noEmit` (frontend)
- **Unit tests:** `pytest tests/unit/` — must pass with 0 failures
- **Integration tests:** `pytest tests/integration/` — must pass with mocked HTTP
- **E2E smoke:** Not configured in MVP
- **Coverage threshold:** `pytest --cov=backend --cov-fail-under=80` for engine + models

---

## 8. Defect Log

| Bug ID | Found in | Test added? | Root cause | Preventive action |
|---|---|---|---|---|
| — | — | — | — | — |

---

## 9. Flakiness Protocol
- **How to quarantine:** Mark flaky test with `@pytest.mark.skip(reason="flaky: <description>")` + create issue
- **Max quarantine period:** 5 working days before fix is required
- **Owner to fix:** Whoever introduced the test
