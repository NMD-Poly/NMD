# REQ.md

## Meta
- Last updated: 2026-04-26
- Owner: Maksym
- Status: active

---

## 1. Product Brief
- **Product/Feature:** Polymarket Prediction System — web dashboard for trading signal generation
- **One-line value proposition:** Estimate true event probability from multiple sources, compare against the market price, size positions optimally via Kelly Criterion
- **Why now:** Polymarket has become a major prediction market; retail participants lack structured tooling to systematically identify mispricings and avoid emotional decision-making

---

## 2. Target Audience (ICP)
- **Primary segment:** Individual quantitative-minded trader with domain knowledge in specific event categories (politics, crypto, sports, macro)
- **Secondary segment:** Researcher who wants to track calibration of personal probability estimates vs. market outcomes over time
- **Context of use:** Daily session — review active markets, check generated edge signals, decide on new positions or exit existing ones
- **Pain points:**
  - Manual probability estimation is slow, inconsistent, and hard to document
  - No tool to compare personal estimate vs. market price in a structured way
  - No systematic position sizing — usually gut-feel or flat stakes

---

## 3. Business Goals
- Goal 1: Build a personal edge-detection tool for Polymarket trading
- Goal 2: Improve probability calibration over time by tracking P_model vs. actual outcomes
- Goal 3: Enforce disciplined risk management via Kelly Criterion, preventing position-sizing mistakes

---

## 4. Jobs To Be Done
- **Core functional job:** When I see a Polymarket event, I want to quickly get a structured probability estimate with supporting reasoning, so I can decide whether there is an exploitable edge vs. market price
- **Emotional/social job:** When I enter a position, I want confidence that the decision was systematic and documented, not impulsive

---

## 5. Scope

### In scope (MVP)
- Polymarket market list with live YES/NO prices (CLOB + Gamma API)
- LLM-based probability estimation (Claude API) with structured reasoning output
- Edge calculation: `edge = P_model - P_market`
- Kelly Criterion position size recommendation (fractional Kelly × 0.25)
- Single-page dashboard: market list, probability gauge, edge badge, Kelly output
- Market detail view: probability breakdown, order book snapshot

### Out of scope (v1)
- Automated trading or order execution
- News API integration (post-MVP)
- ML / statistical models beyond LLM evaluation (post-MVP)
- Multi-user / SaaS features
- Portfolio tracking and PnL accounting

---

## 6. Functional Requirements

1. **FR-001 — Market Feed:** Fetch and display active Polymarket markets with current YES/NO prices, volume, and closing date
2. **FR-002 — Probability Engine (LLM):** For a selected market, call Claude API with structured prompt → return P_model + confidence interval + key supporting factors
3. **FR-003 — Edge Calculation:** Compute `edge = P_model - P_market`; flag signal when `|edge| > 0.05` (configurable threshold)
4. **FR-004 — Kelly Sizing:** Given P_model, P_market, and user bankroll → compute recommended position: `f* = (P_model - P_market) / (1 - P_market)`, apply fractional Kelly (× 0.25)
5. **FR-005 — Dashboard:** Single-page view with market list + probability comparison gauge + edge badge + Kelly output
6. **FR-006 — Market Detail:** Expanded view for a single market showing probability breakdown and live order book snapshot

---

## 7. Non-Functional Requirements
- **Performance:** Market list load < 2s; LLM estimate response < 15s (streaming preferred)
- **Reliability:** Graceful fallback when Polymarket API is unavailable — show last cached price with staleness timestamp
- **Security:** All API keys in `.env` only; no secrets in client-side code; no user authentication required in MVP
- **Accessibility:** WCAG AA on core dashboard (color contrast ≥ 4.5:1, keyboard navigation)
- **Localization:** English only in MVP

---

## 8. User Scenarios

1. **Happy path:** User opens dashboard → sees market list → selects "Will X happen by Y?" → clicks "Estimate" → gets P_model = 0.71 vs P_market = 0.58 → edge = +0.13 → Kelly recommends 3.2% of bankroll → user enters YES position manually on Polymarket

2. **Edge case:** P_model and P_market are within threshold (`|edge| < 0.05`) → system shows "No edge detected" badge, suppresses Kelly recommendation to avoid overtrading

3. **Failure / recovery:** Polymarket CLOB API returns 5xx → UI shows last cached price with staleness indicator; LLM call fails → UI shows error state with retry button

---

## 9. Acceptance Criteria

1. Given a market ID, when the user clicks "Estimate", then P_model is returned within 15 seconds with at least 3 structured supporting factors
2. Given P_model and P_market, when `|edge| ≥ 0.05`, then an edge badge is displayed with direction (YES / NO) and magnitude in percentage points
3. Given edge ≥ threshold and a user-provided bankroll, when Kelly is calculated, the output is capped at 25% of full Kelly (fractional Kelly safety cap)

---

## 10. Success Metrics
- **North star metric:** Calibration accuracy — % of YES signals where P_model > P_market that resolve YES (tracked over time)
- **Leading indicators:** Estimates generated per week; edge detection rate per session
- **Guardrail metrics:** Average recommended position size stays below 5% of bankroll

---

## 11. Risks and Assumptions
- **Assumption 1:** Polymarket CLOB API remains publicly accessible without a paid tier requirement
- **Assumption 2:** LLM probability estimates are meaningfully calibrated for prediction market event types
- **Risk 1:** Claude API cost per estimate could grow at scale → mitigation: cache estimates by market ID + date (TTL 1h)
- **Risk 2:** Market prices shift between estimate generation and position entry → mitigation: show price staleness indicator, prompt re-estimate before entry if > 30 min old

---

## 12. Open Questions
1. Should the LLM prompt include fetched news headlines as context, or rely on training knowledge only in MVP?
2. What is the UX for bankroll input — free text field, saved preference, or session-only?
3. Should bid/ask spread from the order book factor into the Kelly calculation as a transaction cost?
