# STATE.md

## Meta
- Last updated: 2026-04-30
- Owner: Maksym
- Current phase: Phase 2 — Frontend Dashboard

---

## 1. Current Objective
- **Sprint/iteration goal:** Build the React frontend components (MarketList, ProbabilityGauge, EdgeBadge, KellyOutput) wired to the Phase 1 backend. Fix the known signals endpoint mismatch in `client.ts` before building UI against it.
- **Deadline:** No fixed deadline — personal project
- **Definition of done:** Dashboard loads a live Polymarket market list, user can click a market to trigger a tweet-contextual estimate, see edge badge and Kelly output.

---

## 2. Status Snapshot
- **Overall:** on-track
- **Completion:** 55% (backend core done; frontend todo; tweet feed module todo)
- **Main blocker:** None — next is Phase 2 (frontend) + tweet feed module

---

## 3. Strategic Pivot (decided 2026-04-30)

### From → To
**Before:** General LLM probability estimation. Claude is asked to estimate market probability from the question text alone, with no real-time context. This produces poorly calibrated P_model because Claude's knowledge is frozen (cutoff August 2025) and current events drive Polymarket markets.

**After:** Musk tweet parsing as the primary signal source. Public websites aggregate @elonmusk posts and display them without login. Scrape those with `httpx` + `BeautifulSoup` (no X API cost). Feed the tweet text + market question to Claude Sonnet for structured adversarial analysis. The LLM now has a specific real-time anchor, not a vague prior.

### Why this is better
- Musk's posts have a documented track record of moving prediction market odds
- Gives the LLM a concrete real-time fact to reason from, not just training knowledge
- Eliminates the need for paid X API access ($0 vs $100+/month)
- Sonnet adversarial step (argue both sides) filters noise and documents reasoning

### Cost reduction applied (2026-04-30)
- **Model switched:** `claude-opus-4-7` → `claude-sonnet-4-6` in `backend/data/llm.py`
- **Savings:** 5× cheaper. Opus costs ~$0.04/estimate; Sonnet costs ~$0.008/estimate
- **Monthly at 20 estimates/day:** Opus = ~$24/mo → Sonnet = ~$5/mo
- No quality loss for this task — structured JSON generation from a short prompt does not require Opus

---

## 4. Phases

### Phase 1 — Backend Core ✅ DONE (2026-04-30)

| ID | Task | Status | Notes |
|---|---|---|---|
| TASK-001 | FastAPI scaffold (main.py, docker-compose, Dockerfile) | ✅ done | |
| TASK-002 | Polymarket connector (`backend/data/polymarket.py`) | ✅ done | Gamma API via httpx; no auth needed |
| TASK-003 | LLM estimation (`backend/data/llm.py`) | ✅ done | Model switched to `claude-sonnet-4-6` |
| TASK-004 | Edge engine (`backend/engine/edge.py`) | ✅ done | Pure math; unit-tested |
| TASK-005 | Kelly engine (`backend/engine/kelly.py`) | ✅ done | Pure math; unit-tested |
| TASK-008 | Pydantic schemas (`backend/models/schemas.py`) | ✅ done | |
| TASK-009 | FastAPI routes (`backend/routes/`) | ✅ done | /markets, /estimates, /signals |
| TASK-010 | Unit tests (`backend/tests/unit/`) | ✅ done | test_edge.py + test_kelly.py |

**How to run:**
```bash
cd backend
pip install -r requirements.txt
# Set ANTHROPIC_API_KEY in .env
uvicorn main:app --reload --port 8000
# Open http://localhost:8000/docs
```

---

### Phase 2 — Frontend Dashboard (current)

| ID | Task | Status | Notes |
|---|---|---|---|
| TASK-005 | React + Vite scaffold | ✅ done | TanStack Query, Tailwind |
| TASK-FIX-01 | Fix signals endpoint mismatch in `client.ts` | **todo — do first** | `calculateSignal` calls wrong endpoint; backend uses `POST /api/signals` not `GET /signals/:id` |
| TASK-006 | MarketList component | todo | Calls `GET /api/markets`; show question, yes_price, volume |
| TASK-007 | ProbabilityGauge component | todo | Visual gauge: P_model vs P_market |
| TASK-011 | EdgeBadge component | todo | YES / NO / NONE badge with edge magnitude |
| TASK-012 | KellyOutput component | todo | Shows kelly_fraction + recommended_size |
| TASK-013 | Market detail page + Estimate button | todo | Triggers `POST /api/estimates` → `POST /api/signals` |
| TASK-014 | Fix Docker VITE_API_URL | todo | Change to `http://localhost:8000/api` |

**Rule: fix TASK-FIX-01 before building any UI component that calls signals.**

---

### Phase 3 — Tweet Feed Module (new, follows Phase 2)

The core pivot: replace blind LLM estimation with Musk-tweet-contextual analysis.

| ID | Task | Status | Notes |
|---|---|---|---|
| TASK-T01 | `backend/data/musk_feed.py` — scrape aggregator site | todo | httpx + BeautifulSoup; 15-min cache in DuckDB; return `[{text, timestamp, url}]` |
| TASK-T02 | `backend/models/thesis.py` — match tweet to market | todo | Keyword/entity matching; build context string for LLM prompt |
| TASK-T03 | Update `llm.py` prompt — inject tweet context | todo | Prompt: "Musk posted: [tweet]. Does this shift the probability that [market question] resolves YES?" |
| TASK-T04 | Sonnet adversarial step | todo | Second LLM call: "argue the strongest counterpoint to this thesis" |
| TASK-T05 | Update `/estimates` endpoint | todo | Accept optional `tweet_id`; attach tweet context when available |
| TASK-T06 | DuckDB storage for tweets + estimates | todo | Cache tweets 15 min; store estimates indefinitely for calibration |
| TASK-T07 | "Latest Signal" card in dashboard | todo | Show which tweet triggered the signal |

---

### Phase 4 — Post-MVP Backlog

| Priority | Item | Impact | Effort |
|---|---|---|---|
| P1 | DuckDB calibration history — track P_model vs actual outcomes | High | Low |
| P1 | WebSocket live price stream (`/api/markets/live`) | Medium | Medium |
| P2 | Additional tweet sources (broader political/crypto influencer set) | High | Medium |
| P2 | ML / Bayesian model layer (scipy, PyMC) — replaces LLM in hot path | High | High |
| P3 | Team integration — merge with teammates' backend + frontend | High | TBD |
| P3 | Order book microstructure (OBI, VWAP) for entry timing | Low | High |

---

## 5. API Notes (important for teammates)
- **Signals endpoint is `POST /api/signals`** — body: `{p_model, p_market, bankroll}` — not a GET with estimate ID
- **Estimates endpoint is `POST /api/estimates`** — body: `{market_id}` — calls LLM, returns inline (no DB yet)
- **ANTHROPIC_API_KEY** required in `.env` for `/estimates`; `/markets` and `/signals` work without it
- **No automated order execution** — ever. Read-only Polymarket API in all phases.

---

## 6. Risks

| Risk | Probability | Impact | Mitigation |
|---|---|---|---|
| Aggregator site changes HTML structure → scraper breaks | High | High | Abstract parser; monitor with a daily smoke test; have 2 fallback sources |
| LLM misreads tweet intent (sarcasm, context-dependent) | High | Medium | Sonnet adversarial step catches obvious misreadings; log all mismatches |
| Polymarket market matching is wrong (wrong market for tweet) | Medium | High | Manual review of matched pairs during Phase 3; add confidence score |
| Poor signal calibration despite tweet context | Medium | High | Track outcomes in DuckDB; measure hit rate; halt if <55% on YES signals |
| Claude API cost spikes | Low | Low | Estimate caching by market+tweet hash (TTL 1h); current Sonnet cost ~$5/mo |
| Team integration friction | Medium | Medium | Share and lock API contract (CONTEXT.md §6) with teammates before Phase 4 |
| Polymarket account restrictions for pattern trading | Low | Medium | Read-only API in MVP; manual order entry only; no bot signature |

---

## 7. Key Decisions Log

| Date | Decision | Reason |
|---|---|---|
| 2026-04-26 | Stack: React + FastAPI | ML-friendly backend + reactive frontend |
| 2026-04-26 | Database: DuckDB for MVP | No separate DB server; fast analytical queries |
| 2026-04-26 | No automated execution | Compliance + safety; EIP-712 signing deferred |
| 2026-04-26 | LLM-only estimator for MVP | Faster path; ML layer added in Phase 4 |
| 2026-04-30 | **Pivot: Musk tweet feed as primary signal source** | LLM alone has stale knowledge; tweet gives real-time anchor; no X API cost needed |
| 2026-04-30 | **Model: Opus → Sonnet** | 5× cost reduction; no quality loss for this task |

---

## 8. Next Actions (Phase 2 start)
1. Fix `client.ts:73` — `calculateSignal` must call `POST /api/signals` with `{p_model, p_market, bankroll}`
2. Run `pytest backend/tests/unit/ -v` to verify unit tests still pass
3. Start backend: `uvicorn main:app --reload` → test at `http://localhost:8000/docs`
4. Build `frontend/src/components/MarketList.tsx` (TASK-006)
5. Build ProbabilityGauge, EdgeBadge, KellyOutput (TASK-007/011/012)
6. After Phase 2: begin `backend/data/musk_feed.py` (TASK-T01)
