# ADR-001: Project Initialization

**Date:** 2026-04-19  
**Status:** Accepted

## Context

Starting a Polymarket prediction web application. Need to establish folder structure and conventions before choosing a concrete tech stack.

## Decision

- Split work: Gemini + NotebookLM for research/docs, Claude for code
- Use language-agnostic folder structure (`frontend/`, `backend/`, `docs/`, `data/`)
- Defer stack decision until core architecture is clearer

## Data Sources Decided

- Polymarket CLOB API (market prices)
- News APIs (event context)
- ML / statistical models (base-rate forecasting)
- LLM evaluation layer (Claude / Gemini reasoning)

## Consequences

- Tech stack TBD — React+FastAPI or Next.js fullstack are top candidates
- Next decision (ADR-002) should cover stack choice and initial scaffolding
