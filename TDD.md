# TDD.md

## Meta
- Last updated: 2026-04-30
- Owner: Maksym
- Status: active

---

## 1. Testing Philosophy

The goal of testing in this project is not just code correctness — it is **signal reliability**. A bug in `edge.py` is a code problem. A systematically wrong P_model is a money problem. Both need tests, but they need different kinds of tests.

**Test pyramid ratio:** 60% unit / 30% integration / 10% calibration/outcome tracking

**Coverage targets:**
- `backend/engine/` — ≥ 90% (pure math, zero tolerance for logic errors)
- `backend/models/` — ≥ 80%
- `backend/data/` — ≥ 70% (integration tests with mocked HTTP)
- Frontend components — ≥ 60% (vitest)
- Overall backend — ≥ 80%

---

## 2. Test Environments

| Environment | Tools | When |
|---|---|---|
| Local (dev) | `pytest` (backend), `vitest` (frontend) | Before every commit |
| CI (future) | GitHub Actions | On every push to `main` and PRs |
| Calibration | DuckDB query + manual review | Weekly, once Phase 3 is live |

**Rule:** Tests must never hit real external APIs. All HTTP calls are mocked. Real API calls happen only in manual dev sessions.

---

## 3. Test Types

| Type | Scope | Tools | Notes |
|---|---|---|---|
| Unit | Edge calc, Kelly formula, thesis matching logic | `pytest` | Pure math; no mocks needed |
| Integration | API connectors (Polymarket, Claude, scraper) with mocked HTTP | `pytest` + `httpx_mock` or `respx` | Never hit real endpoints |
| Contract | FastAPI endpoint schema validation | `pytest` + `httpx.AsyncClient` | Request/response shape matches OpenAPI spec |
| Calibration | P_model vs actual resolution outcomes | DuckDB + manual query | Weekly review; see §8 |
| Performance smoke | LLM estimate < 15s; market list < 2s | Manual timing in dev | Run against real APIs in dev only |
| E2E | Full dashboard flow | Playwright (Phase 4) | Not in MVP scope |

---

## 4. Red-Green-Refactor Workflow
1. Write a failing test capturing the acceptance criterion (from `REQ.md`)
2. Implement minimal code to make it pass
3. Refactor — improve structure/naming without breaking tests
4. Update `STATE.md` — mark task done, update risk register

---

## 5. Feature Test Cases

### FR-003 — Edge Calculation (`backend/engine/edge.py`)

| Case | P_model | P_market | Expected edge | Expected direction |
|---|---|---|---|---|
| Positive edge | 0.70 | 0.55 | +0.15 | YES |
| Negative edge | 0.40 | 0.60 | -0.20 | NO |
| Below threshold | 0.60 | 0.58 | +0.02 | NONE |
| Exact threshold (inclusive) | 0.55 | 0.50 | +0.05 | YES |
| P_model out of range | 1.1 | 0.50 | — | ValueError |
| P_market out of range | 0.50 | -0.1 | — | ValueError |

**Exit criteria:** All 6 cases green; ValueError raised (not swallowed) for invalid inputs.

---

### FR-004 — Kelly Criterion (`backend/engine/kelly.py`)

| Case | P_model | P_market | Bankroll | Expected full_kelly | Expected recommended_size |
|---|---|---|---|---|---|
| Happy path | 0.70 | 0.55 | 1000 | 0.333 | $83.33 (full × 0.25) |
| Zero edge | 0.55 | 0.55 | 1000 | 0.0 | $0.00 |
| Negative edge | 0.40 | 0.60 | 1000 | 0.0 | $0.00 — never recommend a bet against Kelly |
| Large edge | 0.90 | 0.50 | 1000 | 0.80 | $200.00 (80% × 0.25 × 1000) |
| P_market = 0 | 0.70 | 0.00 | 1000 | — | ValueError (division by zero guard) |
| P_market = 1 | 0.70 | 1.00 | 1000 | — | ValueError |

**Exit criteria:** All 6 cases green; recommended_size is always ≥ $0.

---

### FR-001 — Market Feed (`backend/data/polymarket.py`)

**Cases:**
1. Happy path: mock Gamma API 200 response with sample JSON → `fetch_markets()` returns list of `PolymarketMarket` with correct fields
2. API 5xx: mock 503 three times → raises `httpx.HTTPStatusError` after MAX_RETRIES exhausted
3. Missing `outcomePrices` field → falls back to `(0.5, 0.5)` without crashing
4. Empty market list: mock empty array `[]` → returns `[]` with no error
5. Malformed JSON: mock invalid JSON → raises appropriate error

**Fixtures:** `tests/fixtures/gamma_markets_response.json` — sample Gamma API response

**Exit criteria:** All 5 cases green; no real network calls in test suite.

---

### FR-002 — LLM Estimation (`backend/data/llm.py`)

**Cases:**
1. Happy path (no tweet context): mock Anthropic API → returns valid `LLMEstimate` with `p_model`, `confidence_low/high`, `factors[]`
2. Happy path (with tweet context): prompt includes tweet text → same return shape; tweet text appears in logged prompt
3. LLM returns malformed JSON → `ValueError` raised with descriptive message
4. LLM returns `p_model` outside [0, 1] → `ValueError` raised
5. LLM wraps JSON in markdown code fences → parser strips fences, parses correctly
6. Anthropic API timeout → `anthropic.APITimeoutError` propagated (not swallowed)

**Fixtures:** `tests/fixtures/claude_valid.json`, `tests/fixtures/claude_malformed.json`

**Exit criteria:** All 6 cases green; real Anthropic API never called in test suite.

---

### FR-007/FR-008 — Tweet Feed + Market Matching (Phase 3)

**Cases (musk_feed.py):**
1. Happy path: mock aggregator HTML → returns `[{text, timestamp, url}]` list; 15-min DuckDB cache written
2. Aggregator 5xx: mock error → returns last cached tweets with `stale: true` flag; does not crash
3. No new tweets since last fetch: returns cached result without hitting aggregator again
4. HTML structure changes (no tweets found): returns empty list with warning log; does not crash

**Cases (thesis.py — market matching):**
1. Tweet mentions "border" + "immigration" → matched to market "Will border crossings fall by Q3?" with confidence > 0.7
2. Tweet with no Polymarket-relevant content → returns empty match list with `no_match: true`
3. Multiple relevant markets → returns top 3 sorted by confidence score

**Fixtures:** `tests/fixtures/aggregator_page.html` (sample scraped HTML), `tests/fixtures/tweet_no_match.txt`

---

### FR-010 — Adversarial Counterpoint (Phase 3)

**Cases:**
1. Happy path: given P_model + thesis → Claude returns `adversarial_counterpoint` string arguing against the thesis
2. Counterpoint is substantively different from the main thesis → assertion that they don't duplicate each other
3. Adversarial call fails → estimate returned without counterpoint field; warning logged; endpoint does not fail

**Exit criteria:** Main estimate never blocked by adversarial call failure.

---

## 6. Regression Checklist (run before every merge)

- [ ] `edge.py` returns NONE for `|edge| < threshold` — must not break when threshold changes
- [ ] `kelly.py` output is always ≥ 0 regardless of input
- [ ] Market list endpoint never exposes raw API errors — always wraps in typed error response
- [ ] All API keys read from environment — test suite passes with no real keys set
- [ ] Model in `llm.py` is `claude-sonnet-4-6` — not Opus (cost guardrail)
- [ ] Tweet feed cache is checked before hitting aggregator (no redundant requests)
- [ ] `POST /api/signals` endpoint (not GET) — `client.ts` mismatch is fixed

---

## 7. Risk Analysis

### Signal Quality Risks (affect profitability)

**RISK-S1 — Poor LLM calibration without real-time context**
- Description: Claude estimates P_model from market question text alone, without news or current context. Training knowledge is frozen at August 2025.
- Impact: P_model systematically wrong → edges are noise → negative expected value on trades
- Probability: High (for MVP without tweet feed); Medium (once tweet feed is live)
- Mitigation: Phase 3 tweet context injection; DuckDB calibration tracking; halt signal use if 30-day hit rate < 55%
- Test: Calibration test (§8) — track P_model vs resolution for 30 days before trusting signals

**RISK-S2 — Tweet misinterpretation (sarcasm, context-dependent meaning)**
- Description: Musk's posts are frequently sarcastic, ironic, or require background context the LLM lacks. A sarcastic "The border is totally secure" gets read as bullish.
- Impact: Signal direction inverted → position entered in wrong direction
- Probability: High (Musk tweets sarcastically often)
- Mitigation: Adversarial counterpoint pass (FR-010) to challenge the first reading; user reviews both before acting
- Test: Manual review log of all sarcasm-adjacent tweets; flag for misread rate

**RISK-S3 — Market already repriced before estimate runs**
- Description: Fast-moving markets reprice within minutes of a Musk tweet. By the time the user runs an estimate and enters manually, P_market has moved to absorb the information.
- Impact: The edge detected at estimate time no longer exists at entry time
- Mitigation: Staleness indicator (show time since P_market was fetched); warn if P_market has moved >3% since estimate
- Test: Integration test — simulate market price change between estimate and signal display

**RISK-S4 — Wrong market matched to tweet**
- Description: Market matching algorithm selects a loosely related market instead of the most relevant one.
- Impact: Signal is for the wrong market; trade is irrelevant to the tweet
- Probability: Medium
- Mitigation: Show match confidence score; show top 3 matches; user selects correct market manually if needed
- Test: Unit test `thesis.py` with diverse tweet/market pairs; validate matching accuracy on 20 hand-labeled examples

---

### Data Risks

**RISK-D1 — Aggregator site HTML structure changes**
- Description: The website used to scrape Musk's tweets changes its HTML markup, breaking the parser.
- Impact: No tweet feed → fall back to tweet-free estimation (lower signal quality)
- Probability: High over 12-month horizon
- Mitigation: Abstract parser behind interface; maintain 2 fallback source URLs; daily smoke test with alert
- Test: Unit test parser against pinned HTML fixture; smoke test in CI (Phase 3+)

**RISK-D2 — Aggregator site goes offline or blocks scraper**
- Description: Site goes down or implements bot detection (Cloudflare, rate limiting).
- Impact: Same as RISK-D1; tweet feed unavailable
- Mitigation: 2 fallback sources; graceful degradation to tweet-free mode
- Test: Mock 5xx / connection refused → verify fallback behavior

**RISK-D3 — DuckDB data loss**
- Description: Local DuckDB file deleted, corrupted, or machine fails. Calibration history lost.
- Impact: Can no longer track signal hit rate; lose basis for confidence in the system
- Mitigation: Weekly DuckDB export to CSV in Phase 3; store in version-controlled `data/processed/`

---

### Financial Risks

**RISK-F1 — Kelly oversizing on a bad signal**
- Description: A high-confidence but wrong P_model produces a large recommended position. User follows recommendation without skepticism.
- Impact: Outsized loss on a single trade
- Mitigation: 25% fractional Kelly cap (already implemented); cap recommended_size at 10% of bankroll as additional hard limit; user must enter manually — system never auto-executes
- Test: `kelly.py` safety cap test (FR-004 case 4); add hard cap unit test at 10% of bankroll

**RISK-F2 — API cost spike**
- Description: Usage grows beyond estimates, or a bug causes runaway LLM calls.
- Impact: Unexpected Claude API bill
- Mitigation: Estimate caching by `(market_id, tweet_id)` hash with 1-hour TTL; Anthropic account spend alerts; Sonnet (not Opus) model in all calls
- Test: Integration test — same market+tweet inputs within TTL must not trigger a second API call

**RISK-F3 — Negative expected value over time (system doesn't work)**
- Description: After 60+ signals, calibration accuracy stays below 55% (effectively random).
- Impact: Systematic losses; the tool generates noise, not alpha
- Mitigation: Track `resolved_yes` in DuckDB for every YES signal; review after 30 days; suspend signals if hit rate < 55% after 60 observations
- Test: Calibration test (§8) — this is the north star metric

---

### Operational Risks

**RISK-O1 — Team API contract mismatch**
- Description: Teammates building separate backend/frontend don't align on the API contract documented in CONTEXT.md §6 before building UI.
- Impact: Integration in Phase 4 requires significant rework on both sides
- Mitigation: Share CONTEXT.md §6 with teammates now; get written agreement on endpoint shapes before Phase 3 starts; version all endpoints
- Test: Contract tests in Phase 4 — validate teammate's endpoints against the agreed schema

**RISK-O2 — Polymarket account flagged for pattern behavior**
- Description: Manual trades placed systematically after each Musk tweet could trigger Polymarket's abuse detection.
- Impact: Account restricted or banned
- Mitigation: Read-only API in all phases; no bot signature; vary trade timing; diversify markets
- Note: This is a behavioral risk, not a code risk. No automated execution means this risk is low but not zero.

---

## 8. Calibration Test (Signal Profitability Tracking)

This is the most important test in the project. It runs weekly, not in CI.

### Process
1. Every estimate generated by the system is stored in DuckDB (`estimates` table) with `p_model`, `p_market`, `direction`, `timestamp`
2. When a market closes, manually update `resolved_yes = TRUE/FALSE` in the estimates table
3. Run calibration query weekly:

```sql
-- Hit rate on YES signals
SELECT
  COUNT(*) AS total_yes_signals,
  SUM(CASE WHEN resolved_yes = TRUE THEN 1 ELSE 0 END) AS correct,
  ROUND(AVG(CASE WHEN resolved_yes = TRUE THEN 1.0 ELSE 0.0 END), 3) AS hit_rate,
  AVG(p_model) AS avg_p_model,
  AVG(p_market) AS avg_p_market
FROM estimates
WHERE direction = 'YES'
  AND resolved_yes IS NOT NULL;
```

### Pass criteria
| Observations | Min hit rate to continue | Action if below |
|---|---|---|
| < 20 | No gate — too early | Continue, monitor |
| 20–60 | ≥ 52% | Warn; review signal logic |
| > 60 | ≥ 55% | Halt signal use; review fundamentals |

### What "working" looks like
- 60-day hit rate > 60% on directional signals = the system has positive expected value
- Average P_model meaningfully different from P_market on signals = the LLM is not just echoing the market
- Standard deviation of edge on triggered signals > 0.08 = system is finding real discrepancies, not noise

---

## 9. Quality Gates (before closing any task)

- [ ] No implementation without acceptance criterion in `REQ.md`
- [ ] No architecture change without ADR entry in `CONTEXT.md`
- [ ] No task closed without `STATE.md` updated
- [ ] No new feature without test case in this file
- [ ] No API keys in code — only via `.env`
- [ ] `claude-sonnet-4-6` used in all LLM calls — never `claude-opus-4-7`
- [ ] No automated order execution in any code path

---

## 10. Defect Log

| Bug ID | Found in | Test added? | Root cause | Preventive action |
|---|---|---|---|---|
| BUG-001 | `client.ts:73` | Pending | `calculateSignal` calls `GET /signals/:id` but backend implements `POST /api/signals` with body | Fix in Phase 2 TASK-FIX-01 |

---

## 11. Flakiness Protocol
- **Quarantine:** Mark flaky test `@pytest.mark.skip(reason="flaky: <description>")` + create issue
- **Max quarantine:** 5 working days before fix required
- **Owner:** Whoever introduced the test
