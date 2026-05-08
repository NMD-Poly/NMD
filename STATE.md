# STATE.md

## Meta
- Last updated: 2026-04-26
- Owner: Maksym
- Current phase: discovery → build

---

## 1. Current Objective
- **Sprint/iteration goal:** Set up full project documentation scaffold (primitives) + decide tech stack
- **Deadline:** No fixed deadline — personal project
- **Definition of done:** All 5 primitive documents filled; folder structure created; ready to scaffold first code module

---

## 2. Status Snapshot
- **Overall:** on-track
- **Completion:** 15% (documentation done; no application code yet)
- **Main blocker:** None — next step is code scaffolding

---

## 3. Active Tasks

| ID | Task | Owner | Status | ETA | Notes |
|---|---|---|---|---|---|
| TASK-001 | Scaffold FastAPI backend (main.py, routes, .env) | Maksym | todo | — | First code milestone |
| TASK-002 | Implement Polymarket CLOB connector (`backend/data/polymarket.py`) | Maksym | todo | — | Use `py-clob-client` |
| TASK-003 | Implement LLM estimation endpoint (`backend/data/llm.py`) | Maksym | todo | — | Claude API, structured prompt |
| TASK-004 | Implement edge + Kelly engine (`backend/engine/`) | Maksym | todo | — | Depends on TASK-003 |
| TASK-005 | Scaffold React + Vite frontend | Maksym | todo | — | TypeScript, TanStack Query |
| TASK-006 | Build MarketList component | Maksym | todo | — | Depends on TASK-001, TASK-005 |
| TASK-007 | Build ProbabilityGauge + EdgeBadge + KellyOutput components | Maksym | todo | — | Depends on TASK-004 |

---

## 4. Backlog (Long Horizon)

| Priority | Item | Impact | Effort | Status |
|---|---|---|---|---|
| P0 | Polymarket market feed + live prices | High | Medium | todo |
| P0 | LLM probability engine (MVP) | High | Medium | todo |
| P0 | Edge + Kelly calculation | High | Low | todo |
| P0 | React dashboard MVP | High | High | todo |
| P1 | News API integration (NewsAPI / GDELT) | Medium | Medium | backlog |
| P1 | DuckDB storage for estimates (calibration history) | Medium | Low | backlog |
| P2 | ML / Bayesian model layer (scipy, PyMC) | High | High | backlog |
| P2 | WebSocket live price stream | Medium | Medium | backlog |
| P3 | Order book microstructure (OBI, VWAP) | Low | High | backlog |
| P3 | Docker Compose dev environment | Low | Low | backlog |

---

## 5. Recently Completed
- 2026-04-19: Project initialized — folder structure created, CLAUDE.md written
- 2026-04-26: Tech stack decided — React + FastAPI (Python)
- 2026-04-26: Primitives implemented — REQ.md, CONTEXT.md, STATE.md, TDD.md filled with project content

---

## 6. Risks

| Risk | Probability | Impact | Mitigation | Owner |
|---|---|---|---|---|
| Polymarket API rate limiting | med | med | Add exponential backoff + request cache | Maksym |
| LLM estimate calibration is poor | high | med | Track P_model vs. outcomes; add calibration score over time | Maksym |
| Claude API cost spikes | low | low | TTL cache per market+date (1h); log token usage | Maksym |
| DuckDB concurrency issues | low | low | Single-writer pattern; no concurrent API calls on DB | Maksym |

---

## 7. Decisions Since Last Update
- **Decision:** Use React + FastAPI as the tech stack
  - **Why:** Python is essential for ML/stats libraries (scipy, PyMC, pandas); React gives modern reactive UI
  - **Tradeoff:** Two separate processes vs. Next.js monolith — accepted for Python flexibility

- **Decision:** LLM-only probability engine for MVP (no ML models yet)
  - **Why:** Faster path to working signal; PyMC/scikit-learn add significant complexity
  - **Tradeoff:** Lower calibration accuracy initially; ML layer added in v2

---

## 8. Next 3 Actions
1. Scaffold FastAPI backend: `backend/main.py` + `.env` template + `requirements.txt`
2. Implement `backend/data/polymarket.py` — fetch market list and prices from CLOB + Gamma APIs
3. Implement `backend/data/llm.py` — Claude API call with structured probability estimation prompt

---

## 9. Handoff Notes
- **What the next contributor should do first:** Read `CONTEXT.md` → `REQ.md` → start with TASK-001 (FastAPI scaffold)
- **What to avoid:** Do not implement ML models or news API before the LLM estimation endpoint is working end-to-end
