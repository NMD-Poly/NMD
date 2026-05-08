"""Rule-based tweet → market matcher and probability estimator.

Strategy reference: STRATEGY.md §1.1, §4.2.

No LLM calls. Produces a rough P_model by:
  1. Tokenizing the tweet and the market question.
  2. Scoring sentiment from a lexicon and matching Musk-specific entities.
  3. Folding those signals into a single log Bayes factor.
  4. Updating the prior P_market in log-odds space (`engine.bayesian`).

`requires_llm=True` is set when the resulting EV_ROI clears the horizon
threshold — that's the gating signal for `routes/estimates.py` to escalate to
Claude Sonnet for a refined estimate.
"""

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from backend.engine.bayesian import (
    bayesian_update,
    is_evidence_negligible,
    musk_tweet_log_bf,
)
from backend.engine.ev import ev_threshold_for_horizon, kelly_safety_for_horizon

logger = logging.getLogger(__name__)

MIN_MATCH_CONFIDENCE = 0.3

POSITIVE_WORDS = {
    "approve", "approved", "pass", "passed", "win", "won", "victory", "yes",
    "confirm", "confirmed", "sign", "signed", "agree", "agreed", "support",
    "surge", "gain", "gains", "growth", "increase", "higher", "beat",
    "exceed", "exceeded", "reach", "reached", "achieve", "achieved", "done",
    "success", "successful", "positive", "strong", "bullish",
    "launch", "launched", "announce", "announced", "complete", "completed",
    "great", "good", "huge", "massive", "record",
}

NEGATIVE_WORDS = {
    "reject", "rejected", "fail", "failed", "lose", "lost", "defeat", "defeated",
    "deny", "denied", "cancel", "cancelled", "stop", "stopped", "block",
    "blocked", "oppose", "opposed", "veto", "vetoed", "delay", "delayed",
    "postpone", "postponed", "drop", "dropped", "decline", "declined",
    "crash", "miss", "missed", "fall", "fallen", "reverse", "reversed",
    "ban", "banned", "suspend", "suspended", "negative", "weak", "bearish",
    "wrong", "bad", "worse", "worst", "terrible", "disaster", "collapsed",
}

# Musk-specific entity → market keyword → directional strength
# Strength is the max probability shift (multiplied by recency)
ENTITY_BOOSTS: dict[str, dict[str, float]] = {
    "doge":      {"doge": 0.08, "dogecoin": 0.08, "efficiency": 0.05, "government": 0.04},
    "tesla":     {"tesla": 0.07, "tsla": 0.07, "ev": 0.04, "electric": 0.04},
    "spacex":    {"spacex": 0.06, "rocket": 0.05, "starship": 0.06, "launch": 0.05},
    "twitter":   {"twitter": 0.07, "social": 0.04, "platform": 0.03},
    "bitcoin":   {"bitcoin": 0.08, "btc": 0.08, "crypto": 0.06, "cryptocurrency": 0.06},
    "tariff":    {"tariff": 0.08, "trade": 0.05, "import": 0.04, "export": 0.04},
    "ukraine":   {"ukraine": 0.07, "zelensky": 0.07, "russia": 0.05, "war": 0.04},
    "border":    {"border": 0.06, "immigration": 0.06, "migrant": 0.05},
    "fired":     {"fired": 0.06, "layoff": 0.06, "job": 0.03, "employment": 0.04},
    "ai":        {"ai": 0.05, "grok": 0.07, "artificial intelligence": 0.05},
}

STOP_WORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "to", "of", "in", "for",
    "on", "with", "at", "by", "from", "as", "this", "that", "it", "its",
    "and", "or", "but", "not", "if", "so", "we", "you", "he", "she",
    "they", "my", "our", "your", "their", "what", "how", "when", "where",
    "which", "who", "why", "just", "very", "more", "most", "all", "any",
    "some", "about", "out", "into", "than", "up",
}


@dataclass
class MatchResult:
    market_id: str
    question: str
    yes_price: float
    close_date: str
    keyword_score: float
    entity_score: float
    match_confidence: float


@dataclass
class RuleEstimate:
    p_model: float
    sentiment: float       # -1 to +1
    recency_weight: float  # 0-1
    entity_boost: float    # net shift from ENTITY_BOOSTS
    horizon_hours: float
    kelly_safety: float    # horizon-scaled safety factor
    source: str
    requires_llm: bool


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {t for t in tokens if t not in STOP_WORDS and len(t) > 2}


def _horizon_hours(close_date_str: str) -> float:
    now = datetime.now(timezone.utc)
    try:
        close_dt = datetime.fromisoformat(close_date_str.replace("Z", "+00:00"))
        if close_dt.tzinfo is None:
            close_dt = close_dt.replace(tzinfo=timezone.utc)
        return max((close_dt - now).total_seconds() / 3600, 0.0)
    except (ValueError, AttributeError):
        return 720.0  # default 30 days if unparseable


def _recency_weight(tweet_timestamp: datetime, horizon_hours: float) -> float:
    now = datetime.now(timezone.utc)
    if tweet_timestamp.tzinfo is None:
        tweet_timestamp = tweet_timestamp.replace(tzinfo=timezone.utc)
    tweet_age_hours = max((now - tweet_timestamp).total_seconds() / 3600, 0.0)
    time_relevance = tweet_age_hours / max(horizon_hours, 1.0)
    return max(0.0, 1.0 - time_relevance)


def _sentiment(tweet_tokens: set[str]) -> float:
    pos = sum(1 for t in tweet_tokens if t in POSITIVE_WORDS)
    neg = sum(1 for t in tweet_tokens if t in NEGATIVE_WORDS)
    total = pos + neg
    if total == 0:
        return 0.0
    return (pos - neg) / total


def _entity_boost(tweet_lower: str, market_lower: str, recency: float) -> float:
    """Return a signed probability boost based on Musk-specific entity matches.

    Boost is positive when entity appears in both tweet and market question;
    sign is applied by the caller based on sentiment direction.
    """
    max_boost = 0.0
    for entity, market_keywords in ENTITY_BOOSTS.items():
        if entity in tweet_lower:
            for mk, strength in market_keywords.items():
                if mk in market_lower:
                    max_boost = max(max_boost, strength * recency)
    return max_boost


def match_tweet_to_markets(tweet_text: str, markets: list) -> list[MatchResult]:
    """Return top-3 markets most relevant to the tweet, sorted by confidence desc."""
    tweet_tokens = _tokenize(tweet_text)
    tweet_lower = tweet_text.lower()
    results: list[MatchResult] = []

    for market in markets:
        market_tokens = _tokenize(market.question)
        market_lower = market.question.lower()

        if not market_tokens:
            continue

        kw = len(tweet_tokens & market_tokens) / len(market_tokens)
        ent = 1.0 if any(
            e in tweet_lower and e in market_lower for e in ENTITY_BOOSTS
        ) else 0.0
        confidence = 0.4 * kw + 0.6 * ent

        if confidence >= MIN_MATCH_CONFIDENCE:
            results.append(MatchResult(
                market_id=market.id,
                question=market.question,
                yes_price=market.yes_price,
                close_date=market.close_date,
                keyword_score=round(kw, 3),
                entity_score=round(ent, 3),
                match_confidence=round(confidence, 3),
            ))

    results.sort(key=lambda r: r.match_confidence, reverse=True)
    return results[:3]


def rule_estimate(
    tweet_text: str,
    tweet_timestamp: datetime,
    p_market: float,
    close_date_str: str,
    market_question: str = "",
) -> RuleEstimate:
    """Estimate P_model from a tweet without any LLM call (STRATEGY §1.1).

    Pipeline:
      1. Compute sentiment, recency, entity match.
      2. If evidence is negligible → no update, P_model = P_market.
      3. Otherwise build a log Bayes factor and apply `bayesian_update`.
      4. Mark `requires_llm=True` when EV_ROI exceeds the horizon threshold.

    Returns a `RuleEstimate` with the probability AND the diagnostic features
    that fed it (so the API response can show the user *why* the model moved).
    """
    tweet_tokens = _tokenize(tweet_text)
    tweet_lower = tweet_text.lower()

    horizon_h = _horizon_hours(close_date_str)
    recency = _recency_weight(tweet_timestamp, horizon_h)
    sentiment = _sentiment(tweet_tokens)

    # Raw entity strength (non-negative max boost). We turn it into a signed
    # entity_match in {-1, 0, +1} for the Bayesian log-BF: positive when
    # sentiment supports YES, negative when it argues against.
    entity_strength = _entity_boost(tweet_lower, market_question.lower(), recency)
    if entity_strength == 0.0:
        entity_match = 0.0
    elif sentiment >= 0:
        entity_match = 1.0
    else:
        entity_match = -1.0

    # Short-circuit: nothing to update.
    if is_evidence_negligible(sentiment=sentiment, entity_match=entity_match):
        p_model = round(p_market, 4)
        signed_boost = 0.0
    else:
        log_bf = musk_tweet_log_bf(
            sentiment=sentiment,
            entity_match=entity_match,
            recency=recency,
            volatility_multiplier=1.0,  # uncalibrated until backtest data exists
        )
        p_model = round(bayesian_update(p_market, [log_bf]), 4)
        # We expose the directional boost magnitude for the UI / response.
        signed_boost = entity_strength if sentiment >= 0 else -entity_strength

    edge = abs(p_model - p_market)
    ev_roi = edge / p_market if p_market > 0 else 0.0
    ev_threshold = ev_threshold_for_horizon(horizon_h)
    kelly_safety = kelly_safety_for_horizon(horizon_h)

    requires_llm = (ev_roi >= ev_threshold) and (horizon_h >= 6.0)

    return RuleEstimate(
        p_model=p_model,
        sentiment=round(sentiment, 3),
        recency_weight=round(recency, 3),
        entity_boost=round(signed_boost, 3),
        horizon_hours=round(horizon_h, 1),
        kelly_safety=kelly_safety,
        source="rule_based",
        requires_llm=requires_llm,
    )
