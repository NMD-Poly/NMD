# STRATEGY — Polymarket Musk-Tweet Trading System

> **Mode:** Manual / Semi-automatic Signal Engine (primary).
> **Long-term goal:** Keep the door open for full automation (CLOB auto-execution) without rewriting math or pipelines.

This document is the single source of truth for the trading logic. All implementation code (backend math, API endpoints, frontend cards) must conform to the formulas and rules defined here. When code disagrees with this document, fix the code.

---

## Table of contents

1. [Mathematical core](#1-mathematical-core)
   1. [Bayesian update of P_model](#11-bayesian-update-of-p_model)
   2. [Fractional Kelly sizing](#12-fractional-kelly-sizing)
   3. [Market microstructure (OBI / VAMP)](#13-market-microstructure-obi--vamp)
2. [Exit logic and risk management](#2-exit-logic-and-risk-management)
   1. [Taker fees](#21-taker-fees)
   2. [Gamma reduction (terminal-risk decay)](#22-gamma-reduction)
   3. [Adams Gap (insider protection)](#23-adams-gap)
   4. [Horizon-aware EV thresholds](#24-horizon-aware-ev-thresholds)
3. [Trading modes](#3-trading-modes)
   1. [Mode B — Manual (PRIMARY)](#mode-b--manual-trading-primary)
   2. [Mode A — Semi-automatic (future)](#mode-a--semi-automatic-future)
   3. [Mode AUTO — Fully automated (long-term)](#mode-auto--fully-automated-long-term)
4. [System architecture](#4-system-architecture)
   1. [Data ingestion layer](#41-data-ingestion-layer)
   2. [Signal layer (FastAPI)](#42-signal-layer-fastapi)
   3. [Execution layer (decoupled, manual now)](#43-execution-layer-decoupled-manual-now)
   4. [Frontend dashboard (React)](#44-frontend-dashboard-react)
5. [End-to-end pipeline](#5-end-to-end-pipeline)
6. [Pluggable tweet source registry](#6-pluggable-tweet-source-registry)
7. [Project audit (state vs strategy)](#7-project-audit)
8. [Implementation roadmap](#8-implementation-roadmap)

---

## 1. Mathematical core

The pipeline solves three problems for every (tweet × market) pair:

1. **What is the true probability** of YES resolution given the tweet?
2. **How much capital** should we allocate?
3. **At what entry price** can we actually fill, after slippage and fees?

### 1.1 Bayesian update of P_model

A tweet from Musk is **evidence (E)** that updates a prior **H** = "market resolves YES". Instead of repeatedly applying Bayes' rule on raw probabilities, we work in **log-odds** so multiple pieces of evidence compose by addition.

**Prior log-odds:**
```
L₀ = ln( P_market / (1 − P_market) )
```

**Bayes factor for evidence E:**
```
BF(E) = P(E | YES) / P(E | NO)
```

`BF > 1` → evidence supports YES; `BF < 1` → evidence supports NO; `BF = 1` → no information.

**Posterior log-odds:**
```
L₁ = L₀ + ln(BF₁) + ln(BF₂) + … + ln(BFₙ)
```

**Posterior probability:**
```
P_model = σ(L₁) = 1 / (1 + e^(−L₁))
```

**How we estimate `BF` for a Musk tweet:**

`ln(BF) = w_sentiment · sentiment · recency  +  w_entity · entity_match · recency  +  w_volatility · volatility_multiplier`

- `sentiment ∈ [−1, +1]` from a calibrated lexicon (positive vs negative tokens).
- `entity_match ∈ {0, 1}` if a Musk-specific entity (DOGE, Tesla, SpaceX, …) appears in **both** tweet and market question.
- `recency ∈ [0, 1]` — decays linearly from 1.0 (tweet just posted) to 0.0 (older than the market horizon).
- `volatility_multiplier` — a calibrated coefficient (per entity) that captures Musk's historical hit rate on that topic. Until we have backtest data: default `1.0`. After backtest: tune so out-of-sample Brier score is minimized.
- `w_sentiment`, `w_entity`, `w_volatility` are global weights. Initial values: `0.6`, `1.2`, `0.8`. Recalibrate weekly against resolved markets.

**Hard clamps** to avoid degenerate priors / posteriors:
- `P_market` is clipped to `[0.02, 0.98]` before taking log-odds.
- `P_model` is clipped to `[0.05, 0.95]`.
- If the tweet has zero entity match AND `|sentiment| < 0.2` → return `P_model = P_market` (no update).

> **Why log-odds, not Bayes on raw probabilities?**
> Adding `ln(BF)` is symmetric, numerically stable, and lets us layer multiple tweets within the same market window without compounding rounding errors.

---

### 1.2 Fractional Kelly sizing

Once we have `P_model = p` and the YES contract trades at `P_market = q`:

**Full Kelly fraction:**
```
f* = (p − q) / (1 − q)        when buying YES
f* = (q − p) / q              when buying NO
```

If `f* ≤ 0` → there is no edge → **f = 0** → SKIP.

**Fractional Kelly** (we never bet full Kelly; that's bankruptcy in finite time):
```
f_safe = α · f*
```

`α` is the **safety factor**. It scales with **two** independent factors:

| Factor | Effect on `α` | Why |
|---|---|---|
| Market horizon (`h`) | `< 48h → 0.15`; `< 168h → 0.20`; `≥ 168h → 0.25` | Short markets give no time for mispricing to revert. |
| Historical model accuracy (Brier score) | better Brier → larger `α` | Reward proven calibration. |

**Brier-score adjustment** (on the last 50 resolved decisions):
```
brier = mean( (p_model − outcome)² )
α_brier = clip( 0.40 − brier , 0.10 , 0.40 )
```
We use `α = min(α_horizon, α_brier)` — the more conservative of the two.

**Recommended size:**
```
size = bankroll · f_safe
```

After applying [gamma reduction](#22-gamma-reduction) the final size is:
```
size_final = bankroll · f_safe · √(T_remaining / T_initial)
```

---

### 1.3 Market microstructure (OBI / VAMP)

Polymarket runs a CLOB. The mid-price misrepresents real entry cost when the book is thin. Before recommending an entry we compute two book metrics from the top-of-book.

**Order Book Imbalance (OBI)** — leading indicator:
```
OBI = (Q_bid − Q_ask) / (Q_bid + Q_ask)
```

`OBI` is in `[−1, +1]`. `OBI → +1` after a Musk tweet means the crowd is already eating offers — we either fire a market order **immediately** or skip (we are about to buy the top tick).

**Volume-Adjusted Mid-Price (VAMP)** — true entry price:
```
VAMP = (P_bid · Q_ask + P_ask · Q_bid) / (Q_bid + Q_ask)
```

We compare `P_model` against `VAMP`, **not** the naive mid. Then we estimate slippage cost:
```
slippage = max(0, P_ask − VAMP)        for YES buys
edge_after_slippage = (P_model − VAMP) − slippage − taker_fee
```

If `edge_after_slippage / VAMP < 0.5 · raw_edge_ROI` → split the order into iceberg slices (or skip in manual mode and warn the user).

---

## 2. Exit logic and risk management

### 2.1 Taker fees

Polymarket charges a **dynamic taker fee** that peaks near `q = 0.5` and falls toward 0 at the extremes. Conservative model:
```
fee(q) = fee_max · 4 · q · (1 − q)        with fee_max = 0.018
```

This bell shape gives 1.8% at `q = 0.5` and ≤ 0.5% past `q = 0.85` or `q ≤ 0.15`.

Subtract the fee from gross edge **before** the EV threshold check:
```
ev_net = (p − q) − fee(q)
ev_roi_net = ev_net / q
```

A 2% raw edge can flip negative after fees — don't recommend it.

### 2.2 Gamma reduction

The closer to resolution, the more a single late tweet can flip the outcome. We decay position size from `T_initial` (horizon when we first sized) down to `T_remaining`:
```
position(t) = initial_size · √(T_remaining / T_initial)
```

A market originally sized at $100 with 168 h horizon, now at 24 h remaining:
`size = 100 · √(24/168) ≈ $37.80`.

**Hard block:** never open a new position with `T_remaining < 6 h`. Existing positions are not auto-closed (we trade manually) but the dashboard surfaces a `CLOSE-NOW` warning.

### 2.3 Adams Gap (insider protection)

**Rule:** if a market's 10-minute trading volume exceeds **5×** its trailing 1-hour average, **and** there has been no Musk tweet (or other public news) in that window — pause all new BUYs on that market for 30 minutes.

Mathematical check on every poll:
```
v_short    = volume in last 10 min
v_baseline = volume in the prior 50 min  (NOT including the short window)
expected_short = v_baseline · (10 / 50)   # what we'd expect in a normal 10 min
spike   = v_short / expected_short
adams_gap_active = spike >= 5  AND  no_tweet_in_last_15_min
```

> **Note on the baseline window.** The intuition "v_short / (v_long / 6)" is
> tempting but flawed: a large spike contaminates `v_long` itself, capping the
> achievable ratio at 6 even for arbitrarily large spikes. We use the prior
> 50 minutes as a clean baseline instead, which gives unbounded ratios for
> truly anomalous bursts.

When `adams_gap_active` is true, `/api/signals` returns `direction = NONE` with the reason `INSIDER_RISK`.

### 2.4 Horizon-aware EV thresholds

Because expiring markets carry irreducible noise, the EV threshold (the minimum edge that escalates a tweet to the LLM and the UI) scales with horizon:

| Horizon | EV_ROI threshold | Kelly safety α (horizon component) |
|---|---|---|
| `< 6h` | ∞ (always blocked) | 0 |
| `6–48h` | 12% | 0.15 |
| `48–168h` | 9% | 0.20 |
| `≥ 168h` | 7% | 0.25 |

These numbers are calibrated against historical Polymarket volatility and may be retuned after we collect 50+ resolved decisions.

---

## 3. Trading modes

The math layer is identical across all modes. Only the **execution adapter** changes.

### Mode B — Manual trading (PRIMARY)

This is the current target. The backend never holds a private key.

- The signal engine emits a `Signal` object with: `direction`, `p_model`, `p_market`, `f_safe`, `size_final`, `OBI`, `VAMP`, `fee`, `ev_net`, `adversarial_counterpoint`, `polymarket_url`.
- The frontend renders a **Trade Alert** card with a **"Open in Polymarket"** deep link.
- The user clicks through to the official Polymarket UI and places the trade by hand.
- The user comes back and clicks **BUY** (logged in `decisions` table) or **SKIP**. After resolution the user records the outcome via `PATCH /decisions/{id}/resolve`.
- **Optional:** the same alert is mirrored to a Telegram bot (one-way push) for off-screen notifications.

**Why this mode:** zero auto-execution risk, full audit trail of every decision, bug in code can never drain the wallet.

### Mode A — Semi-automatic (future)

The frontend opens the user's Web3 wallet (MetaMask). The user sees the EIP-712 order, **manually** signs, and the signed order is forwarded to CLOB by the backend. Saves the seconds it takes to navigate Polymarket UI; user still has final approval per trade.

This requires a JS wallet integration in React but the backend stays read-only. Reuses the same `Signal` payload from Mode B.

### Mode AUTO — Fully automated (long-term)

Backend holds the private key, signs EIP-712 orders, calls `client.createAndPostOrder()`, listens to `wss://ws-subscriptions-clob.polymarket.com/ws/market` for fills, and confirms on-chain via Goldsky/The Graph subgraphs.

**Activation criteria:**
- ≥ 50 resolved BUY decisions in Mode B.
- Out-of-sample Brier score `≤ 0.18`.
- Win rate `≥ 0.58` on settled BUYs.
- All risk modules (gamma reduction, Adams Gap, fee math, OBI/VAMP) running for ≥ 4 weeks without override.

---

## 4. System architecture

```
                 ┌───────────────┐
                 │ Tweet Sources │  pluggable: nitter / xcancel / X API / webhook
                 └───────┬───────┘
                         │
                 ┌───────▼───────┐
                 │ Signal Engine │  FastAPI backend
                 │  (THIS REPO)  │
                 └───┬───────┬───┘
                     │       │
        Polymarket Gamma     Polymarket CLOB (book)
              REST           REST + WebSocket (future)
                     │       │
                 ┌───▼───────▼───┐
                 │ React Dashboard│
                 │  Trade Alerts  │
                 └───────┬───────┘
                         │
                 Mode B  │  user clicks "Open in Polymarket"
                         ▼
                  Polymarket UI (manual entry)
```

### 4.1 Data ingestion layer

- **Tweet sources** — pluggable registry (see [§6](#6-pluggable-tweet-source-registry)). Adding a new source means dropping a class into `backend/data/tweet_sources/` and registering it. No core code changes.
- **Polymarket Gamma API** (`backend/data/polymarket.py`): poll `/markets?active=true&closed=false` to discover relevant markets. Filter by Musk-related keywords. Resolve `condition_id`.
- **Polymarket CLOB** (`backend/data/clob.py`): fetch `/book/{token_id}` per signal evaluation to compute OBI / VAMP. WebSocket subscription is reserved for Mode AUTO.

### 4.2 Signal layer (FastAPI)

```
backend/
├── data/
│   ├── polymarket.py          ← Gamma API client
│   ├── clob.py                ← NEW: CLOB book client
│   ├── llm.py                 ← Claude API
│   └── tweet_sources/         ← NEW: pluggable registry
│       ├── __init__.py        ← Protocol + registry
│       ├── nitter.py          ← refactored from musk_feed.py
│       ├── x_api.py           ← stub
│       └── webhook.py         ← stub
├── engine/
│   ├── bayesian.py            ← NEW: log-odds Bayesian update
│   ├── edge.py
│   ├── kelly.py
│   ├── ev.py
│   ├── fees.py                ← NEW: Polymarket fee curve
│   ├── gamma_reduction.py     ← NEW: terminal-risk decay
│   ├── microstructure.py      ← NEW: OBI, VAMP, slippage
│   ├── anomaly.py             ← NEW: Adams Gap detector
│   └── executor.py            ← NEW: stub for Mode AUTO
├── models/
│   ├── thesis.py              ← keeps rule-based pre-screen for LLM gating
│   └── schemas.py             ← Pydantic
└── routes/
    ├── markets.py
    ├── tweets.py
    ├── orderbook.py           ← NEW: GET /api/orderbook/{token_id}
    ├── estimates.py           ← UPDATED: uses bayesian.py
    ├── signals.py             ← UPDATED: fees + gamma + microstructure
    └── decisions.py
```

### 4.3 Execution layer (decoupled, manual now)

`engine/executor.py` exposes a single function:
```python
def submit_order(signal: Signal) -> OrderReceipt:
    raise NotImplementedError("Auto-execution is disabled (Mode B). "
                              "User executes trades manually via the Polymarket UI.")
```

When Mode AUTO is activated, this is the **only** function we change. All math, ingestion, and routing stays untouched.

### 4.4 Frontend dashboard (React)

The dashboard surfaces every quantity from the math layer. The user makes the final decision.

- `TweetFeed` — live Musk feed, click to analyze against selected market.
- `MarketList` — Musk-relevant markets sorted by volume.
- `SignalCard` — Trade Alert with: P_model, P_market, edge_net, OBI, VAMP, fee, gamma-adjusted size, adversarial counterpoint, **"Open in Polymarket" button**, BUY/SKIP buttons.
- `PnLDashboard` — calibration alerts, win rate, daily P&L chart.

---

## 5. End-to-end pipeline

1. **Tweet ingestion** — pluggable source emits a new `Tweet`.
2. **Market discovery** — Gamma API yields candidate markets.
3. **Rule pre-screen** — sentiment + entity match × recency. If raw EV_ROI below horizon threshold → STOP (no LLM call, no UI alert).
4. **Bayesian update** — `bayesian.py` produces `P_model` from `P_market` plus weighted Bayes factors.
5. **LLM refinement (optional)** — Claude Sonnet refines `P_model` with full tweet context + adversarial counterpoint.
6. **Microstructure check** — `clob.py` fetches the book; `microstructure.py` computes OBI and VAMP.
7. **Fee + gamma adjustment** — `fees.py` and `gamma_reduction.py` shrink the edge and the size.
8. **Adams Gap check** — `anomaly.py` runs the volume-spike rule. If active → return `NONE`.
9. **Final signal** — `/api/signals` returns the full payload with `ev_roi_net`, `direction`, `size_final`, `polymarket_url`.
10. **Frontend Trade Alert** — user reviews, clicks **Open in Polymarket**, executes manually.
11. **Decision log** — user clicks BUY / SKIP → `POST /api/decisions`.
12. **Resolution** — after market closes, `PATCH /api/decisions/{id}/resolve` records outcome. Brier and win-rate stats feed back into the Kelly safety factor.

---

## 6. Pluggable tweet source registry

Adding a new tweet API must be a **drop-in**, never a refactor.

```python
# backend/data/tweet_sources/__init__.py
class TweetSource(Protocol):
    name: str
    enabled: bool
    def fetch(self) -> list[Tweet]: ...

REGISTRY: dict[str, TweetSource] = {}

def register(source: TweetSource) -> None:
    REGISTRY[source.name] = source
```

Sources self-register at import time. The aggregator (`fetch_musk_tweets`) iterates over the registry, dedupes, and writes the union to DuckDB.

**Built-in sources at MVP:**
- `nitter` — refactored from current `musk_feed.py`, scrapes xcancel + nitter mirrors.
- `x_api` — stub that reads `X_API_BEARER_TOKEN` from `.env` and returns `[]` if missing.
- `webhook` — stub for receiving pushed tweets via a future inbound endpoint.

Enable / disable sources via `.env`:
```
TWEET_SOURCES=nitter,x_api
```

---

## 7. Project audit

**Date of audit:** 2026-05-04. **Mode:** B (manual). Codebase reviewed live, line by line, against the strategy above.

| Strategy section | Component | Status | File |
|---|---|---|---|
| 1.1 Bayesian update | log-odds engine | ❌ MISSING — current code does linear shift `p_market + sentiment·0.15·recency + entity_boost` | `models/thesis.py:202–208` |
| 1.2 Kelly | full + fractional formula | ✅ correct | `engine/kelly.py` |
| 1.2 Kelly | horizon-scaled α | ✅ correct (0.15 / 0.20 / 0.25) | `engine/ev.py:52–59` |
| 1.2 Kelly | Brier-based α | ❌ MISSING — α is horizon-only | — |
| 1.3 Microstructure | CLOB book fetch | ❌ MISSING — only Gamma API used | — |
| 1.3 Microstructure | OBI | ❌ MISSING | — |
| 1.3 Microstructure | VAMP | ❌ MISSING | — |
| 2.1 Taker fees | fee curve | ❌ MISSING — fees not subtracted from EV | — |
| 2.2 Gamma reduction | sqrt(T_remaining / T_initial) | ❌ MISSING — only hard block at < 6h | `routes/estimates.py:74–89` |
| 2.3 Adams Gap | volume-spike detector | ❌ MISSING | — |
| 2.4 Horizon thresholds | per-horizon EV | ✅ correct (12% / 9% / 7%) | `engine/ev.py:36–49` |
| 3 Mode B | "Open in Polymarket" link | ❌ MISSING from `SignalCard` | `frontend/src/components/SignalCard.tsx` |
| 3 Mode B | BUY/SKIP logging | ✅ working | `routes/decisions.py` |
| 3 Mode B | resolution + P&L | ✅ working | `routes/decisions.py:68–86` |
| 3 Mode A | wallet integration | ⚪️ deferred (future) | — |
| 3 Mode AUTO | executor stub | ❌ MISSING — no placeholder, hard to flip later | — |
| 4.1 Data ingestion | tweet sources pluggable | ❌ MISSING — sources hard-coded inside `musk_feed.py` | `data/musk_feed.py:27–38` |
| 4.1 Data ingestion | nitter scraper | ✅ working with 15-min cache | `data/musk_feed.py` |
| 4.2 Signal layer | LLM gating by EV | ✅ working | `routes/estimates.py` |
| 4.2 Signal layer | adversarial pass | ✅ working | `data/llm.py:146–168` |
| 4.4 Frontend | TweetFeed / MarketList / SignalCard / PnL | ✅ working | `frontend/src/components/` |
| 5 Pipeline | end-to-end runs | ✅ working but missing math from §1.1, §1.3, §2.1, §2.2, §2.3 | — |
| 6 Pluggable sources | registry | ❌ MISSING | — |

### Top 5 mistakes / mismatches

1. **The "Bayesian update" is not Bayesian.** `models/thesis.py:202–208` performs a flat linear shift of `P_market` by `sentiment × 0.15 + signed_boost`. This is not Bayes' rule and does not compose across multiple tweets. Fix: rewrite as log-odds update with explicit Bayes factors (§1.1).
2. **Fees are silently ignored.** A 2% edge survives all checks even though Polymarket may charge 1.5–1.8%. Fix: add `engine/fees.py`, subtract from EV before threshold check (§2.1).
3. **No microstructure check.** The recommendation is based on `yes_price` from Gamma, which is a ~lagged mid; real fills happen on the CLOB book. Fix: `data/clob.py` + `engine/microstructure.py` (§1.3).
4. **No gamma reduction.** A position sized for a 7-day horizon is held at full size until the 6-hour cliff. Fix: scale by `√(T_remaining / T_initial)` in `engine/gamma_reduction.py` and apply in `/signals` (§2.2).
5. **Tweet sources are hard-coded.** Adding "X API" or "webhook" today would require touching `musk_feed.py`. Fix: pluggable `TweetSource` protocol + registry (§6).

---

## 8. Implementation roadmap

This section is the **plan of record** for the upcoming changes. Each step is atomic, testable, and reversible. Implemented in the order below.

### Step 1 — Bayesian log-odds engine `[backend]`
**File:** `backend/engine/bayesian.py` (new) + `backend/models/thesis.py` (update `rule_estimate` to call new engine instead of doing the linear shift).
**API:**
```python
def bayesian_update(
    p_market: float,
    bayes_factors: list[float],   # individual ln(BF) terms (already weighted)
) -> float
```
**Tests:** `tests/unit/test_bayesian.py` — invariants (no evidence → unchanged; large +BF → P_model > P_market; symmetric −BF; clamping at 0.05/0.95).

### Step 2 — Polymarket fee module `[backend]`
**File:** `backend/engine/fees.py`.
**API:**
```python
def taker_fee(p: float, fee_max: float = 0.018) -> float    # bell curve
def apply_fees(edge: float, p_market: float) -> float        # edge - fee
```
**Tests:** `tests/unit/test_fees.py` — peak at 0.5; 0 at extremes; monotone on each side.

### Step 3 — Gamma reduction `[backend]`
**File:** `backend/engine/gamma_reduction.py`.
**API:**
```python
def gamma_factor(t_remaining_h: float, t_initial_h: float) -> float    # sqrt-decay
def reduce_size(size: float, t_remaining_h: float, t_initial_h: float) -> float
```
**Tests:** `tests/unit/test_gamma_reduction.py` — sqrt shape; size = 0 when t_remaining = 0; never grows.

### Step 4 — CLOB book + microstructure `[backend]`
**Files:**
- `backend/data/clob.py` — `async def fetch_book(token_id) -> OrderBook`.
- `backend/engine/microstructure.py` — `compute_obi`, `compute_vamp`, `compute_slippage`.
- `backend/routes/orderbook.py` — `GET /api/orderbook/{token_id}` for the frontend.
**Tests:** `tests/unit/test_microstructure.py` — fixture book with known bids/asks; OBI matches formula; VAMP matches.

### Step 5 — Adams Gap detector `[backend]`
**File:** `backend/engine/anomaly.py`.
**API:**
```python
def adams_gap_active(
    market_id: str,
    last_tweet_at: datetime | None,
    volume_history: list[VolumePoint],   # 60+ minutes of 1-min buckets
    now: datetime,
) -> AdamsGapResult     # active: bool, spike: float, reason: str
```
**Tests:** `tests/unit/test_anomaly.py` — synthetic volume series with / without tweet within 15 min.

### Step 6 — Pluggable tweet sources `[backend]`
**Refactor:**
- New `backend/data/tweet_sources/__init__.py` exposing `TweetSource` Protocol + `REGISTRY` + `register()`.
- `nitter.py` — extracted from current `musk_feed.py`.
- `x_api.py` — stub honouring `X_API_BEARER_TOKEN`.
- `webhook.py` — stub.
- `fetch_musk_tweets(db)` becomes a thin aggregator over `REGISTRY` filtered by `TWEET_SOURCES` env var.
**Tests:** `tests/unit/test_tweet_sources.py` — registry add/list, aggregator dedups, missing source returns empty.
**Backwards compatibility:** `musk_feed.py` keeps re-exporting `fetch_musk_tweets` for the existing `routes/tweets.py` import.

### Step 7 — Wire upgraded math into `/signals` `[backend]`
**Updates:**
- `backend/models/schemas.py` — extend `SignalRequest` with optional `token_id` (for book fetch); extend `SignalResponse` with `fee`, `obi`, `vamp`, `slippage`, `ev_roi_net`, `size_final`, `gamma_factor`, `adams_gap`, `polymarket_url`.
- `backend/routes/signals.py` — orchestrate: edge → bayes → fee → gamma → microstructure → anomaly → final response.
- `backend/routes/estimates.py` — replace linear shift with bayesian engine call (keep rule-based pre-screen behaviour identical at the gating layer).
**Tests:** integration test in `tests/integration/test_signal_flow.py` — synthetic market + tweet → expected payload.

### Step 8 — Automation stub `[backend]`
**File:** `backend/engine/executor.py` with `submit_order(signal) -> OrderReceipt` raising `NotImplementedError`. Documented as the only thing to change when flipping to Mode AUTO. Frontend never calls it; `/signals` never calls it.

### Step 9 — Frontend touch-up `[frontend, minimal]`
**Updates:**
- `SignalCard.tsx` — add **Open in Polymarket** link (`https://polymarket.com/event/{slug}` or `?market={condition_id}`); render fee, OBI, VAMP, gamma_factor.
- `api/client.ts` — extend `Signal` interface to match new payload.
- `App.tsx` — bankroll input is left for a separate task (not in scope).

### Step 10 — Tests pass + sanity run `[verify]`
- `pytest backend/tests` — all green.
- `npm run typecheck` (frontend) — 0 errors.
- Manual smoke: backend up, `GET /api/markets`, `POST /api/signals` with a known market — payload contains all new fields.

### Out of scope (deferred)

- WebSocket subscription to CLOB (`wss://ws-subscriptions-clob.polymarket.com/ws/market`). Required only for Mode AUTO.
- The Graph / Goldsky on-chain confirmation. Required only for Mode AUTO.
- MetaMask / wallet integration. Required only for Mode A (semi-auto).
- Telegram bot fan-out for Trade Alerts. Optional — depends on user request.
- Brier-score-driven α tuning. Hooked structurally but the calibration job runs offline; defer until ≥ 50 resolved BUYs.

---