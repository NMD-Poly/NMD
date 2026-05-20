# ADR-001: Local Trading-Support Architecture

**Date:** 2026-04-19
**Updated:** 2026-05-11
**Status:** Accepted

## Context

The project started as a general Polymarket prediction dashboard. It has since pivoted to a narrower and more testable edge: Elon Musk tweet-count bracket markets.

The system needs a local frontend, a Python backend for statistical modeling, and durable decision logs for validating whether the strategy has positive expectancy.

## Decision

- Use React + TypeScript + Vite for the local dashboard.
- Use Python FastAPI for the backend.
- Use DuckDB for local decision and calibration data.
- Use Polymarket Gamma/CLOB public data for markets and prices.
- Use XTracker for live Elon Musk post counts.
- Use Gamma-Poisson as the primary probability engine.
- Keep execution manual in Mode B; no automated order placement.

## Consequences

- The main product is a trading-support and research tool, not an automated bot.
- Profitability must be proven through logged BUY/SKIP decisions and resolved outcomes.
- LLM endpoints may remain as legacy/secondary features, but they are not the active source of trading edge.
- The next architecture decisions should focus on calibration data quality, live decision logging, and execution-friction measurement.
