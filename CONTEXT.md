# CONTEXT.md

## Meta
- Last updated: 2026-04-30
- Owner: Maksym
- Status: active

---

## 1. System Overview
- **Product domain:** Prediction market trading intelligence — Musk-tweet-driven signal generation and position sizing on Polymarket
- **High-level architecture:** React SPA ↔ FastAPI REST server ↔ External APIs (Polymarket Gamma, Claude Sonnet) + Public web scraper (Musk tweet aggregator)
- **Core modules:**
  - `backend/data/polymarket.py` — Gamma API connector (market prices, metadata)
  - `backend/data/musk_feed.py` — scrape public Musk tweet aggregator (Phase 3)
  - `backend/models/thesis.py` — match tweet to market, build LLM prompt (Phase 3)
  - `backend/data/llm.py` — Claude Sonnet API connector (probability estimation)
  - `backend/engine/edge.py` — edge calculation
  - `backend/engine/kelly.py` — Kelly Criterion position sizing
  - `frontend/src/` — React dashboard UI

---

## 2. Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React 18 + TypeScript, Vite, TanStack Query, Recharts, Tailwind CSS |
| Backend | Python 3.12, FastAPI, Uvicorn, httpx (async HTTP) |
| Scraping | httpx + BeautifulSoup4 (for Musk tweet aggregator) |
| Database | DuckDB (local dev + calibration history) |
| LLM | Claude Sonnet (`claude-sonnet-4-6`) via Anthropic SDK |
| Market API | Polymarket Gamma API (public, no auth) |
| Infra | Docker Compose (local dev); local-only for MVP |
| CI/CD | Not configured in MVP — manual test runs |

---

## 3. Repository Map
```
/
├── REQ.md              ← product requirements, acceptance criteria, scope
├── CONTEXT.md          ← this file — architecture, API contracts, coding rules
├── STATE.md            ← task status, backlog, decisions, next actions
├── TDD.md              ← test strategy, risk analysis, test cases
├── DESIGN.md           ← UI design system (The Verge-inspired)
├── agent.md            ← Claude working loop and quality gates
├── CLAUDE.md           ← project instructions for Claude
├── .env                ← secrets (gitignored) — ANTHROPIC_API_KEY
├── backend/
│   ├── main.py         ← FastAPI app entry point, route registration
│   ├── data/
│   │   ├── polymarket.py   ← Gamma API connector
│   │   ├── llm.py          ← Claude Sonnet connector (estimation + adversarial)
│   │   └── musk_feed.py    ← [Phase 3] Musk tweet scraper + 15-min DuckDB cache
│   ├── models/
│   │   ├── schemas.py      ← Pydantic request/response types
│   │   └── thesis.py       ← [Phase 3] tweet→market matching, prompt builder
│   ├── engine/
│   │   ├── edge.py         ← edge = P_model - P_market
│   │   └── kelly.py        ← fractional Kelly position sizing
│   ├── routes/
│   │   ├── markets.py      ← GET /api/markets, GET /api/markets/{id}
│   │   ├── estimates.py    ← POST /api/estimates
│   │   └── signals.py      ← POST /api/signals
│   └── tests/
│       └── unit/           ← test_edge.py, test_kelly.py
├── frontend/
│   └── src/
│       ├── components/     ← MarketList, ProbabilityGauge, EdgeBadge, KellyOutput
│       └── api/
│           └── client.ts   ← typed FastAPI client
├── data/
│   └── migrations/
│       └── 001_init.sql    ← DuckDB schema
└── docs/
    └── decisions/          ← ADR files
```

---

## 4. Global Rules
- **Coding standards:** Python — PEP 8, type hints required, Black formatter; TypeScript — ESLint + Prettier, strict mode
- **Branching strategy:** `main` = stable; feature branches = `feat/<name>`; fixes = `fix/<name>`
- **Versioning:** Semantic versioning; v0.x.x during MVP phase
- **Error handling:** Backend — raise typed `HTTPException`; never swallow exceptions silently; Frontend — error boundaries + retry UI
- **Logging:** Backend — structured logging via Python `logging`; log level via `LOG_LEVEL` env var; Frontend — `console.error` in dev only
- **Secrets:** All keys in `.env` — `ANTHROPIC_API_KEY`; never in source code or client-side bundles

---

## 5. Domain Model

### Entities
- **Market** — Polymarket event: `id, question, yes_price, no_price, volume, close_date`
- **Tweet** — Musk post: `id, text, timestamp, url, fetched_at`
- **Estimate** — probability assessment: `market_id, tweet_id (optional), P_model, confidence_low, confidence_high, factors[], adversarial_counterpoint, created_at`
- **Signal** — trading signal: `estimate_id, edge, direction (YES/NO/NONE), kelly_fraction, bankroll_input, recommended_size`

### Relationships
- One Market → many Estimates (calibration history)
- One Estimate → zero or one Tweet (tweet context is optional)
- One Estimate → one Signal

### Invariants (never break these)
- `0 ≤ P_model ≤ 1` always — validate on input
- `0 ≤ P_market ≤ 1` always — from Gamma API prices
- `kelly_fraction ≤ 0.25 × full_kelly` always (fractional Kelly safety cap)
- `direction = NONE` if `|edge| < 0.05` (default threshold)
- No automated order placement — **ever**

---

## 6. API Contracts

### Public endpoints (FastAPI → Frontend)

| Method | Path | Request | Response |
|---|---|---|---|
| GET | `/api/markets` | — | `[{id, question, yes_price, no_price, volume, close_date}]` |
| GET | `/api/markets/{id}` | — | `{...market, order_book_snapshot}` |
| POST | `/api/estimates` | `{market_id, tweet_id?}` | `{p_model, confidence_low, confidence_high, factors[], adversarial_counterpoint?, created_at}` |
| POST | `/api/signals` | `{p_model, p_market, bankroll}` | `{edge, direction, kelly_fraction, recommended_size}` |
| GET | `/api/tweets/latest` | — | `[{id, text, timestamp, url}]` (Phase 3) |
| GET | `/health` | — | `{status, version}` |

**Important:** `/api/signals` is `POST` with body `{p_model, p_market, bankroll}` — not `GET /signals/{estimate_id}`. The frontend `client.ts:73` has a known mismatch that must be fixed in Phase 2 before any Signal UI is built.

### External API calls (Backend → Polymarket)
- `GET https://gamma-api.polymarket.com/markets` — market metadata + outcome prices (public, no auth)
- `GET https://gamma-api.polymarket.com/markets/{id}` — single market detail

### External API calls (Backend → Claude)
- `POST https://api.anthropic.com/v1/messages` — model: `claude-sonnet-4-6`
- Used twice per tweet-contextual estimate: (1) primary estimation, (2) adversarial counterpoint

### Scraping (Backend → Musk tweet aggregator)
- `GET <aggregator_url>/elonmusk` — public HTML page; parsed with BeautifulSoup
- Cache result in DuckDB for 15 minutes; do not hit aggregator on every request
- Must have at least one fallback source configured

### Backward compatibility rules
- Breaking changes to internal API require version prefix bump (`/v2/...`)
- Frontend degrades gracefully if optional fields (`adversarial_counterpoint`, `tweet_id`) are absent

---

## 7. Data & Storage (DuckDB)

### Schema
```sql
-- markets: snapshot cache
CREATE TABLE markets (
  id TEXT PRIMARY KEY,
  question TEXT,
  yes_price FLOAT,
  no_price FLOAT,
  volume FLOAT,
  close_date DATE,
  fetched_at TIMESTAMP
);

-- tweets: Musk post cache (Phase 3)
CREATE TABLE tweets (
  id TEXT PRIMARY KEY,
  text TEXT,
  timestamp TIMESTAMP,
  url TEXT,
  fetched_at TIMESTAMP
);

-- estimates: calibration history (Phase 3)
CREATE TABLE estimates (
  id TEXT PRIMARY KEY,
  market_id TEXT REFERENCES markets(id),
  tweet_id TEXT REFERENCES tweets(id),
  p_model FLOAT,
  confidence_low FLOAT,
  confidence_high FLOAT,
  factors JSON,
  adversarial_counterpoint TEXT,
  created_at TIMESTAMP,
  resolved_yes BOOLEAN  -- filled in after market closes
);
```

### Cache TTLs
- Tweet feed: 15 minutes
- Market prices: 2 minutes
- Estimates: 1 hour per (market_id, tweet_id) pair (no re-calling LLM for same inputs within TTL)

### Migration policy
- DuckDB schema managed via SQL migration files in `/data/migrations/`
- PostgreSQL via Alembic if multi-user is ever needed (not in MVP scope)

### Retention
- Tweets: 30 days
- Estimates: indefinitely (calibration data)
- Market snapshots: 90 days

---

## 8. Cost Model

| Item | Cost | Notes |
|---|---|---|
| Polymarket Gamma API | $0 | Public, no auth required |
| Musk tweet scraping | $0 | Public HTML pages, no API key |
| Claude Sonnet (`claude-sonnet-4-6`) | ~$0.008/estimate | 700 input + 400 output tokens at $3/$15 per MTok |
| Claude Sonnet (adversarial pass) | ~$0.008/estimate | Second call for counterpoint |
| **Total per estimate** | **~$0.016** | Both LLM passes |
| **Monthly at 20 estimates/day** | **~$9.60** | Within $10/month target |

**Never use `claude-opus-4-7` for this task** — it costs 5× more ($0.04/estimate) for no meaningful quality gain on structured JSON generation from a short prompt.

---

## 9. Security & Compliance
- **AuthN/AuthZ:** No authentication in MVP — single-user local tool
- **Secrets:** `ANTHROPIC_API_KEY` in `.env` (gitignored); never in source code
- **PII:** None collected; all data is public market data and public posts
- **Polymarket ToS:** Read-only API only; no automated order placement; no wallet signing in any phase of MVP
- **Scraping:** Target public, unauthenticated HTML pages; respect `robots.txt`; apply 30s minimum request interval

---

## 10. Performance Constraints
- **Market list:** < 2s response
- **LLM estimate (single pass):** < 15s; streaming acceptable
- **LLM estimate (with adversarial):** < 25s total
- **Tweet feed refresh:** ≤ 15 minutes behind live
- **Target throughput:** Single user, ~20 estimates/day — no scaling requirement in MVP

---

## 11. Architecture Decision Log (ADR-lite)

### ADR-001 — Stack: React + FastAPI
- **Context:** Need ML-friendly backend + modern reactive frontend
- **Choice:** Python FastAPI (scipy, numpy, LLM integration), React + TypeScript
- **Consequences:** Two separate processes in dev; Docker Compose for unified local startup

### ADR-002 — Database: DuckDB for MVP
- **Context:** Need fast analytical queries for calibration; no separate DB server overhead
- **Choice:** DuckDB embedded database
- **Consequences:** Easy local dev; single-writer only; migrate to PostgreSQL if multi-user ever needed

### ADR-003 — No automated execution in any phase
- **Context:** Execution on Polymarket is manual; regulatory and safety risk
- **Choice:** Read-only API usage; no wallet signing
- **Consequences:** Simpler, safer; EIP-712 signing can be added as explicit opt-in later

### ADR-004 — LLM as primary estimator in MVP (no ML model)
- **Context:** ML/statistical models (PyMC, scikit-learn) are higher complexity
- **Choice:** Claude Sonnet as probability engine
- **Consequences:** Faster to MVP; calibration depends on LLM quality + context quality; ML layer deferred to Phase 4

### ADR-005 — Musk tweet feed via public scraping, not X API (2026-04-30)
- **Context:** X API Basic costs $100/month; public aggregator sites display @elonmusk timeline without authentication
- **Choice:** httpx + BeautifulSoup scraping of public aggregator site(s); 15-min DuckDB cache
- **Consequences:** Zero API cost; fragile to HTML structure changes (mitigation: 2 fallback sources, daily smoke test); covers Phase 3 needs without recurring cost

### ADR-006 — Model: claude-sonnet-4-6, not claude-opus-4-7 (2026-04-30)
- **Context:** Original implementation used Opus; structured JSON generation from short prompts does not require Opus-level capability
- **Choice:** Sonnet — 5× cheaper ($3/$15 vs $15/$75 per MTok), response quality sufficient for this task
- **Consequences:** ~$5-10/month instead of ~$25-60/month at expected usage

### ADR-007 — Adversarial Sonnet pass before signal generation (2026-04-30)
- **Context:** Single-pass LLM estimation is overconfident; tweet intent can be sarcastic or context-dependent
- **Choice:** Second Claude call argues the strongest counterpoint; output shown to user alongside signal
- **Consequences:** Doubles LLM cost per estimate (~$0.016 total); significantly reduces false signal rate; user makes final decision

---

## 12. Operational Runbook

### Start (dev)
```bash
# Backend
cd backend && uvicorn main:app --reload --port 8000

# Frontend
cd frontend && npm run dev
```

### Test
```bash
# Backend unit tests (no API keys needed)
pytest backend/tests/unit/ -v

# Frontend type check
cd frontend && npx tsc --noEmit
```

### Environment variables (.env)
```
ANTHROPIC_API_KEY=sk-ant-...
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
LOG_LEVEL=INFO
```

### Deploy
Not configured in MVP — local only. Docker Compose available for reproducible local env.

### Rollback
`git checkout main` + restart dev servers
