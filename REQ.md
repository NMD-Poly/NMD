# REQ.md

## Meta
- Last updated: 2026-04-30
- Owner: Maksym
- Status: active

---

## 1. Product Brief
- **Product/Feature:** Polymarket Prediction System — web dashboard for tweet-driven trading signal generation
- **One-line value proposition:** Parse Elon Musk's public posts, match them to open Polymarket markets, and generate Kelly-sized position recommendations backed by structured LLM reasoning
- **Why now:** Polymarket has become a major prediction market; Musk's posts demonstrably move political and crypto odds; retail participants lack a tool to systematically capture that signal before the market reprices

---

## 2. Target Audience (ICP)
- **Primary segment:** Individual trader with some domain knowledge (politics, crypto, macro) who follows Musk's activity and wants to turn that attention into structured, documented trade decisions
- **Secondary segment:** Researcher tracking how named-actor posts correlate with prediction market outcomes over time
- **Context of use:** Daily session — scan latest Musk tweets, see which open markets they're relevant to, review generated signal, decide on position
- **Pain points:**
  - Manually cross-referencing tweets with open markets is slow and error-prone
  - No structured way to estimate whether a tweet genuinely shifts the probability or is noise
  - No systematic position sizing — usually gut-feel after reading a tweet

---

## 3. Business Goals
- Goal 1: Turn Musk tweet activity into a systematic, documented trading edge on Polymarket
- Goal 2: Measure and improve signal calibration over time by tracking P_model vs actual market outcomes
- Goal 3: Enforce disciplined risk management via Kelly Criterion, preventing impulsive oversizing after a viral tweet

---

## 4. Jobs To Be Done
- **Core functional job:** When Musk posts something that might be relevant to a Polymarket market, I want a structured signal — with reasoning and counterpoint — so I can decide whether to enter a position and how large to size it
- **Emotional/social job:** When I enter a position after a tweet, I want confidence that the decision was systematic, not a reflex reaction

---

## 5. Scope

### In scope (MVP — Phases 1 + 2)
- Polymarket market list with live YES/NO prices (Gamma API)
- Single-page dashboard: market list, probability gauge, edge badge, Kelly output
- LLM-based probability estimation via Claude Sonnet (contextual, not tweet-fed yet — tweet feed is Phase 3)
- Edge calculation: `edge = P_model - P_market`
- Kelly Criterion position size recommendation (fractional Kelly × 0.25)

### In scope (Phase 3 — Tweet Feed)
- Scrape public Musk tweet aggregator sites (httpx + BeautifulSoup — no X API cost)
- Match tweet to relevant open Polymarket markets by keyword/entity
- Feed tweet text + market question to Claude Sonnet: structured probability estimate with adversarial counterpoint
- "Latest Signal" card in dashboard showing which tweet triggered the signal
- DuckDB storage for tweets and estimates (calibration history)

### Out of scope (v1 / all phases)
- Automated trading or order execution — **never**
- Paid X API access — using public aggregator scraping instead
- News API integration (separate from tweet feed — post-MVP)
- ML / statistical models beyond LLM evaluation (Phase 4)
- Multi-user / SaaS features
- Portfolio tracking and PnL accounting

---

## 6. Functional Requirements

### MVP (Phases 1 + 2)
1. **FR-001 — Market Feed:** Fetch and display active Polymarket markets with current YES/NO prices, volume, and closing date
2. **FR-002 — Probability Engine (LLM):** For a selected market, call Claude Sonnet API → return P_model + confidence interval + key supporting factors
3. **FR-003 — Edge Calculation:** Compute `edge = P_model - P_market`; flag signal when `|edge| > 0.05` (configurable)
4. **FR-004 — Kelly Sizing:** Given P_model, P_market, and user bankroll → `f* = (P_model - P_market) / (1 - P_market)` × 0.25 fractional Kelly
5. **FR-005 — Dashboard:** Single-page view with market list + probability gauge + edge badge + Kelly output
6. **FR-006 — Market Detail:** Expanded view with probability breakdown and order book snapshot

### Phase 3 (Tweet Feed)
7. **FR-007 — Tweet Feed:** Scrape latest Musk posts from public aggregator; cache 15 min; surface in dashboard
8. **FR-008 — Market Matching:** Given a tweet, identify relevant open markets by keyword/entity; return top 3 matches with confidence score
9. **FR-009 — Tweet-Contextual Estimate:** LLM call with tweet text + market question as joint input; return P_model + adversarial counterpoint
10. **FR-010 — Adversarial Check:** Second Sonnet call argues the strongest counterpoint to the generated thesis; output shown alongside signal
11. **FR-011 — Calibration Storage:** Every estimate stored in DuckDB with market_id, tweet_id, P_model, P_market, timestamp; track resolution

---

## 7. Non-Functional Requirements
- **Performance:** Market list load < 2s; LLM estimate < 15s (streaming preferred); tweet feed refresh ≤ 15 min
- **Reliability:** Graceful fallback when Polymarket API is unavailable — show last cached price with staleness timestamp; if tweet feed fails, fall back to tweet-free estimation
- **Security:** All API keys in `.env` only; no secrets in client-side code; no user authentication in MVP
- **Cost:** Claude API < $10/month at 20 estimates/day using `claude-sonnet-4-6`; scraping has zero API cost
- **Accessibility:** WCAG AA on core dashboard (color contrast ≥ 4.5:1, keyboard navigation)
- **Localization:** English only in MVP

---

## 8. User Scenarios

1. **Happy path (Phase 3):** Musk tweets "The border is secure" at 9AM → system matches it to "Will border policy change by Q3?" (P_market = 0.42) → Claude estimates P_model = 0.28 (tweet signals NO) → adversarial step: "counterpoint: tweet was sarcastic" → user reviews, disagrees with counterpoint, enters NO position → Kelly recommends 3.5% of bankroll

2. **No relevant tweet:** No Musk tweet in last 4 hours relevant to open markets → dashboard shows "No tweet signal — manual estimate mode" → user can still trigger LLM estimate without tweet context

3. **Edge below threshold:** P_model = 0.60, P_market = 0.58 → `|edge| = 0.02 < 0.05` → "No edge detected" badge, Kelly output suppressed

4. **Scraper failure:** Aggregator site returns 5xx → dashboard shows last cached tweets with staleness indicator; estimate still available in tweet-free mode

5. **Calibration review:** After 30 days, user opens calibration view — sees that 14 of 18 YES signals resolved YES (78% hit rate) → confirms positive edge; adjusts bankroll upward

---

## 9. Acceptance Criteria

1. Given a market ID (and optional tweet context), when user clicks "Estimate", P_model is returned within 15s with ≥ 3 structured supporting factors
2. When tweet context is present, the estimate response includes an `adversarial_counterpoint` field with the strongest opposing argument
3. Given P_model and P_market, when `|edge| ≥ 0.05`, an edge badge is shown with direction (YES / NO) and magnitude in percentage points
4. Given edge ≥ threshold and a user-provided bankroll, Kelly output is capped at 25% of full Kelly
5. Tweet feed refreshes within 15 minutes of a new Musk post appearing on the aggregator site
6. All estimates stored in DuckDB with market resolution tracked for calibration

---

## 10. Success Metrics
- **North star:** Calibration accuracy — % of YES signals (P_model > P_market) that resolve YES, tracked weekly
- **Target:** >60% hit rate on directional signals after 30 days (random baseline = 50%)
- **Leading indicators:** Estimates generated per week; tweet-triggered signals vs manual estimates ratio
- **Guardrail:** Average recommended position size stays below 5% of bankroll; no single position > 10%
- **Cost guardrail:** Claude API spend stays below $10/month

---

## 11. Risks and Assumptions
- **Assumption 1:** Public Musk tweet aggregator sites remain accessible and maintain parseable HTML structure
- **Assumption 2:** Musk's tweets continue to correlate with Polymarket market movements
- **Assumption 3:** Claude Sonnet is calibrated enough to directionally assess tweet impact on event probability
- **Risk 1:** Aggregator site changes HTML → scraper breaks → mitigation: maintain 2 fallback sources, daily smoke test
- **Risk 2:** Tweet is sarcastic or context-dependent → LLM misreads intent → mitigation: adversarial step, manual review flag
- **Risk 3:** Market is already repriced before estimate runs → mitigation: staleness indicator; reprice alert if P_market changes >3% since estimate
- **Risk 4:** Claude API cost spike → mitigation: estimate caching by market+tweet hash (TTL 1h); Sonnet is 5× cheaper than Opus
- **Risk 5:** Polymarket restricts accounts showing pattern behavior → mitigation: read-only API, manual order entry only, no bot signature

---

## 12. Open Questions
1. Should tweet matching use keyword search or embedding similarity? (keyword is simpler; embeddings catch paraphrased content)
2. What is the UX for bankroll input — saved preference or session-only?
3. Should bid/ask spread from order book factor into Kelly as a transaction cost?
4. Which aggregator site(s) to use as primary and fallback sources for Musk's feed?
5. Should sarcasm detection be a separate LLM pass before the thesis step, or part of the adversarial prompt?
