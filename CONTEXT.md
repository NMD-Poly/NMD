# CONTEXT.md

## Meta
- Last updated: 2026-04-26
- Owner: Maksym
- Status: active

---

## 1. System Overview
- **Product domain:** Prediction market trading intelligence — Polymarket signal generation and position sizing
- **High-level architecture:** React SPA (frontend) ↔ FastAPI REST/WebSocket server (backend) ↔ External APIs (Polymarket CLOB, Gamma, Claude API)
- **Core modules:**
  - `backend/data/` — API connectors (Polymarket, Claude)
  - `backend/models/` — probability estimation logic
  - `backend/engine/` — edge calculation, Kelly Criterion
  - `frontend/src/` — React dashboard UI

---

## 2. Tech Stack
- **Frontend:** React 18 + TypeScript, Vite, TanStack Query, Recharts
- **Backend:** Python 3.12, FastAPI, Uvicorn, httpx (async HTTP), websockets
- **Database:** DuckDB (local dev + analytics); PostgreSQL (production, future)
- **Infra/Hosting:** Local only for MVP; Docker Compose for environment reproducibility
- **CI/CD:** GitHub Actions (future — not configured in MVP)

---

## 3. Repository Map
- `/` — project root: CLAUDE.md, REQ.md, CONTEXT.md, STATE.md, TDD.md, DESIGN.md, agent.md, .gitignore
- `/frontend/` — React app (Vite project)
  - `/frontend/src/components/` — UI components (MarketList, ProbabilityGauge, EdgeBadge, KellyOutput)
  - `/frontend/src/api/` — typed API client calling FastAPI
- `/backend/` — Python FastAPI application
  - `/backend/data/` — connectors: `polymarket.py` (CLOB + Gamma), `llm.py` (Claude API)
  - `/backend/models/` — `probability.py` (estimation logic, calibration)
  - `/backend/engine/` — `edge.py` (edge calc), `kelly.py` (Kelly Criterion)
  - `/backend/main.py` — FastAPI app entry point, route registration
- `/docs/` — architecture docs, ADRs (from Gemini/NotebookLM research)
  - `/docs/decisions/` — ADR files (001-project-init.md, ...)
- `/data/` — datasets, calibration data (gitignored raw data)

---

## 4. Global Rules
- **Coding standards:** Python — PEP 8, type hints required, Black formatter; TypeScript — ESLint + Prettier, strict mode
- **Branching strategy:** `main` = stable; feature branches = `feat/<name>`; fixes = `fix/<name>`
- **Versioning policy:** Semantic versioning; v0.x.x during MVP phase
- **Error handling policy:** Backend — raise typed `HTTPException`; never swallow exceptions silently; Frontend — error boundaries + retry UI
- **Logging/observability policy:** Backend — structured logging via `structlog`; log level configurable via `LOG_LEVEL` env var; Frontend — console.error only in dev

---

## 5. Domain Model
- **Entities:**
  - `Market` — Polymarket event: id, question, YES price, NO price, volume, close date
  - `Estimate` — probability assessment: market_id, P_model, confidence_interval, factors[], created_at
  - `Signal` — trading signal: estimate_id, edge, direction (YES/NO/NONE), kelly_fraction, bankroll_input
- **Relationships:** One Market → many Estimates (history); one Estimate → one Signal
- **Invariants:**
  - `0 ≤ P_model ≤ 1` always
  - `0 ≤ P_market ≤ 1` always (from CLOB prices)
  - Kelly fraction is always capped: `kelly_fraction ≤ 0.25 × full_kelly`
  - Signal direction = NONE if `|edge| < threshold` (default 0.05)

---

## 6. API Contracts

### Public endpoints (FastAPI → Frontend)
- `GET /markets` — list active markets `[{id, question, yes_price, no_price, volume, close_date}]`
- `GET /markets/{id}` — single market with order book snapshot
- `POST /estimates` — body: `{market_id}` → returns `{P_model, confidence, factors[]}`
- `GET /signals/{estimate_id}` — body: `{bankroll}` → returns `{edge, direction, kelly_fraction, recommended_size}`
- `WS /markets/live` — WebSocket stream of price updates

### External API calls (Backend → Polymarket)
- `GET https://gamma-api.polymarket.com/markets` — market metadata
- `GET https://clob.polymarket.com/markets/{condition_id}` — order book
- `GET https://clob.polymarket.com/prices` — current YES/NO prices

### External API calls (Backend → Claude)
- `POST https://api.anthropic.com/v1/messages` — structured probability estimation prompt

### Backward compatibility rules
- All breaking changes to internal API require bumping version prefix (`/v2/...`)
- Frontend should degrade gracefully if new optional fields are absent

---

## 7. Data & Storage
- **Schemas:**
  - `markets` table: `id TEXT PK, question TEXT, yes_price FLOAT, no_price FLOAT, volume FLOAT, close_date DATE, fetched_at TIMESTAMP`
  - `estimates` table: `id UUID PK, market_id TEXT FK, p_model FLOAT, confidence_low FLOAT, confidence_high FLOAT, factors JSON, created_at TIMESTAMP`
- **Migration policy:** DuckDB schema managed via SQL migration files in `/data/migrations/`; PostgreSQL via Alembic (future)
- **Retention policy:** Estimates kept indefinitely for calibration tracking; raw market snapshots retained 90 days
- **Backup/recovery:** Local DuckDB — manual backup; production PostgreSQL — daily dump (future)

---

## 8. Security & Compliance
- **AuthN/AuthZ:** No authentication in MVP — single-user local tool
- **Secrets handling:** All API keys in `.env` (`ANTHROPIC_API_KEY`, `POLYMARKET_API_KEY` if needed); `.env` is gitignored; never in source code
- **PII/data classification:** No PII collected; all data is public market data
- **Compliance constraints:** Polymarket ToS compliance — read-only API usage in MVP; no automated order placement

---

## 9. Performance Constraints
- **Latency SLO:** Market list endpoint < 2s; LLM estimate < 15s (streaming acceptable)
- **Throughput target:** Single user, ~10 estimates/day — no scaling requirement in MVP
- **Cost constraints:** Claude API cost target < $5/day during development; use caching (TTL 1h per market+date)

---

## 10. Architecture Decision Log (ADR-lite)

1. **ADR-001 — Stack: React + FastAPI**
   - Context: Need ML-friendly backend + modern reactive frontend
   - Choice: Python FastAPI for backend (scipy, numpy, LLM integration), React + TypeScript for frontend
   - Consequences: Two separate processes in dev; Docker Compose for unified local startup

2. **ADR-002 — Database: DuckDB for MVP**
   - Context: Need fast analytical queries; no separate DB server overhead in MVP
   - Choice: DuckDB embedded database
   - Consequences: Easy local dev; migrate to PostgreSQL for production if multi-user needed

3. **ADR-003 — No automated execution in MVP**
   - Context: Building estimation and signal tooling; execution on Polymarket is manual
   - Choice: Read-only API usage; no wallet signing in MVP
   - Consequences: Simpler, safer; EIP-712 signing can be added later via `eth-account`

4. **ADR-004 — LLM as primary estimator in MVP**
   - Context: ML/statistical models (PyMC, scikit-learn) are higher complexity
   - Choice: Start with Claude LLM structured prompt as the probability engine
   - Consequences: Faster to MVP; calibration will be worse than proper Bayesian model; ML layer added in v2

---

## 11. Dependencies
- **External services:** Polymarket CLOB API (`clob.polymarket.com`), Gamma API (`gamma-api.polymarket.com`), Anthropic Claude API
- **Third-party SDKs:**
  - `py-clob-client` — official Polymarket Python client
  - `anthropic` — official Anthropic Python SDK
  - `httpx` — async HTTP for custom calls
  - `duckdb` — embedded analytics database
  - `pandas`, `numpy` — data manipulation
- **Known limitations:**
  - Polymarket CLOB API rate limits not fully documented; apply backoff
  - Claude API cost scales with prompt length; keep system prompt concise
  - DuckDB has no concurrent write support — single-writer only

---

## 12. Operational Runbook
- **Start (dev):**
  ```bash
  # Backend
  cd backend && python -m uvicorn main:app --reload --port 8000
  # Frontend
  cd frontend && npm run dev
  ```
- **Build:**
  ```bash
  cd frontend && npm run build
  ```
- **Test:**
  ```bash
  cd backend && pytest
  cd frontend && npm test
  ```
- **Deploy:** Not configured in MVP — local only
- **Rollback:** `git checkout main` + restart dev servers
