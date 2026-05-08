# Polymarket Prediction System

## How to work in this project

Before starting any task, read these documents in order:
1. `REQ.md` — what we're building and why (acceptance criteria, scope)
2. `CONTEXT.md` — system architecture, tech stack, API contracts, coding rules
3. `STATE.md` — current task status, backlog, next actions
4. `TDD.md` — test strategy and test cases for each feature
5. `DESIGN.md` — UI design system for the dashboard

Full working loop is described in `agent.md`.

---

## Project Overview

Web application for predicting event probabilities on Polymarket, comparing estimated probability against market prices, and identifying optimal position entry points.

**Workflow split:**
- **Gemini + NotebookLM** — research, documentation structuring, data preparation
- **Claude (this tool)** — web application development, code implementation

---

## Core Features

1. **Probability Engine** — estimate true probability of an event using LLM (Claude API) with structured reasoning
2. **Market Comparison** — compare P_model vs current Polymarket price (P_market)
3. **Edge Detection** — flag when `|P_model - P_market| > 0.05`
4. **Optimal Entry** — Kelly Criterion position sizing: `f* = (P_model - P_market) / (1 - P_market)`, capped at fractional Kelly (× 0.25)

---

## Tech Stack (decided 2026-04-26)

| Layer | Technology |
|-------|-----------|
| Frontend | React 18 + TypeScript, Vite, TanStack Query, Recharts |
| Backend | Python 3.12, FastAPI, Uvicorn, httpx |
| Database | DuckDB (local dev), PostgreSQL (future production) |
| ML/Stats | NumPy, pandas, scipy.stats (v2: PyMC) |
| APIs | Polymarket CLOB + Gamma, Anthropic Claude API |

---

## Project Structure

```
/                    ← root: all primitive docs live here
├── REQ.md           ← product requirements & acceptance criteria
├── CONTEXT.md       ← architecture, API contracts, domain model
├── STATE.md         ← current tasks, backlog, decisions
├── TDD.md           ← test strategy and test case templates
├── DESIGN.md        ← UI design system
├── agent.md         ← Claude working loop and quality gates
├── CLAUDE.md        ← this file
├── frontend/        ← React app (Vite + TypeScript)
│   └── src/
│       ├── components/   ← MarketList, ProbabilityGauge, EdgeBadge, KellyOutput
│       └── api/          ← typed FastAPI client
├── backend/         ← Python FastAPI
│   ├── main.py
│   ├── data/        ← polymarket.py, llm.py (API connectors)
│   ├── models/      ← probability.py (estimation logic)
│   └── engine/      ← edge.py, kelly.py
├── docs/
│   └── decisions/   ← ADR files
└── data/
    ├── raw/         ← gitignored
    └── processed/
```

---

## Key Concepts

### Probability vs Market Price
- `P_market` = Polymarket YES price (e.g. 0.62) = market-implied probability
- `P_model` = LLM-derived probability estimate
- `edge = P_model - P_market`
- Positive edge → consider YES position; negative edge → consider NO position

### Entry Signal Logic
1. Estimate `P_model` via Claude API
2. Get `P_market` from Polymarket CLOB
3. If `|P_model - P_market| > 0.05` → generate signal
4. Kelly Criterion: `f* = (P_model - P_market) / (1 - P_market)` × 0.25 (fractional)

### Invariants (never break these)
- `0 ≤ P_model ≤ 1` and `0 ≤ P_market ≤ 1` — validate on input
- Kelly fraction ≤ 25% of full Kelly
- Signal direction = NONE if `|edge| < 0.05`
- No automated order execution (read-only API in MVP)

---

## Development Conventions

- All code comments and docstrings in **English**
- Git commits in English, imperative mood (`Add`, `Fix`, `Refactor`)
- API keys in `.env` only — never committed
- Python: PEP 8, type hints required, Black formatter
- TypeScript: ESLint + Prettier, strict mode

---

## Polymarket API Reference

- **CLOB API**: `https://clob.polymarket.com` — order book, prices, markets
- **Gamma API**: `https://gamma-api.polymarket.com` — markets metadata, categories
- **py-clob-client**: official Python SDK
- Docs: https://docs.polymarket.com

---

## Current Status (see STATE.md for details)

- [x] Tech stack decided — React + FastAPI
- [x] Project scaffolded — folder structure + all primitive docs
- [ ] FastAPI backend scaffold
- [ ] Polymarket CLOB connector
- [ ] LLM probability engine (MVP)
- [ ] Frontend dashboard (MVP)
- [ ] Kelly Criterion position sizing
- [ ] News API integration (post-MVP)
- [ ] ML model layer (post-MVP)
