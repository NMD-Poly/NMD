"""Bayesian log-odds update for P_model.

Strategy reference: STRATEGY.md §1.1.

We work in log-odds because pieces of evidence (Musk tweets, news, etc.) compose
by addition rather than chained multiplications on raw probabilities. This is
both numerically stable and mathematically correct under the Bayes rule.

Public API:
    bayesian_update(p_market, log_bayes_factors)   -> p_model
    musk_tweet_log_bf(sentiment, entity_match, recency,
                      volatility_multiplier, weights)  -> ln(BF)

The thesis layer (rule pre-screen) calls `musk_tweet_log_bf` to turn lexicon
features into a single log Bayes factor, then `bayesian_update` to fold that
factor into the prior `P_market`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Numerical guards. P_market = 0 or 1 makes log-odds infinite; clip both ends.
P_MARKET_CLIP_LOW = 0.02
P_MARKET_CLIP_HIGH = 0.98
# After the update we never report extreme posteriors — keeps Kelly stable.
P_MODEL_CLIP_LOW = 0.05
P_MODEL_CLIP_HIGH = 0.95


@dataclass(frozen=True)
class BayesWeights:
    """Tunable weights on the three Musk-tweet evidence channels.

    Initial values (STRATEGY §1.1). Recalibrate weekly against resolved markets.
    """
    sentiment: float = 0.6
    entity: float = 1.2
    volatility: float = 0.8


DEFAULT_WEIGHTS = BayesWeights()


def _clip(x: float, low: float, high: float) -> float:
    if x < low:
        return low
    if x > high:
        return high
    return x


def _logit(p: float) -> float:
    p = _clip(p, P_MARKET_CLIP_LOW, P_MARKET_CLIP_HIGH)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    # Numerically stable sigmoid. log-odds magnitudes above ~700 saturate float64.
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def bayesian_update(p_market: float, log_bayes_factors: list[float]) -> float:
    """Apply a sequence of log Bayes factors to a prior probability.

    Args:
        p_market: prior probability of YES, i.e. current market price.
        log_bayes_factors: list of `ln(BF)` terms. Each term is the
            log-likelihood ratio P(E | YES) / P(E | NO) for one piece of
            evidence. Already include any per-channel weighting.

    Returns:
        Posterior probability `P_model`, clamped to [P_MODEL_CLIP_LOW,
        P_MODEL_CLIP_HIGH].

    Raises:
        ValueError: if `p_market` is outside [0, 1].
    """
    if not 0.0 <= p_market <= 1.0:
        raise ValueError(f"p_market must be in [0, 1], got {p_market}")

    posterior_logit = _logit(p_market) + sum(log_bayes_factors)
    p_model = _sigmoid(posterior_logit)
    return round(_clip(p_model, P_MODEL_CLIP_LOW, P_MODEL_CLIP_HIGH), 6)


def musk_tweet_log_bf(
    sentiment: float,
    entity_match: float,
    recency: float,
    volatility_multiplier: float = 1.0,
    weights: BayesWeights = DEFAULT_WEIGHTS,
) -> float:
    """Build the log Bayes factor for a single Musk tweet.

    ln(BF) = w_sent · sentiment · recency
           + w_ent  · entity_match · recency
           + w_vol  · (volatility_multiplier - 1)   # zero when calibrated to 1.0

    `entity_match` is signed: +1 when tweet entity matches market in the
    direction of YES, -1 when opposed, 0 when there is no match. The caller
    decides the sign by inspecting sentiment polarity vs market wording.

    Args:
        sentiment: lexicon score in [-1, +1].
        entity_match: signed indicator in {-1, 0, +1}.
        recency: decay factor in [0, 1] (1.0 = tweet just posted).
        volatility_multiplier: per-entity historical hit rate calibration.
            Default 1.0 means "no calibration data yet, neutral".
        weights: BayesWeights dataclass.

    Returns:
        ln(BF) — pass directly to `bayesian_update`.

    Raises:
        ValueError: if any input is out of its declared range.
    """
    if not -1.0 <= sentiment <= 1.0:
        raise ValueError(f"sentiment must be in [-1, 1], got {sentiment}")
    if entity_match not in (-1.0, 0.0, 1.0) and not -1.0 <= entity_match <= 1.0:
        raise ValueError(f"entity_match must be in [-1, 1], got {entity_match}")
    if not 0.0 <= recency <= 1.0:
        raise ValueError(f"recency must be in [0, 1], got {recency}")
    if volatility_multiplier < 0.0:
        raise ValueError(
            f"volatility_multiplier must be non-negative, got {volatility_multiplier}"
        )

    sentiment_term = weights.sentiment * sentiment * recency
    entity_term = weights.entity * entity_match * recency
    volatility_term = weights.volatility * (volatility_multiplier - 1.0)

    return sentiment_term + entity_term + volatility_term


def is_evidence_negligible(
    sentiment: float,
    entity_match: float,
    sentiment_floor: float = 0.2,
) -> bool:
    """Return True if the tweet carries no useful information.

    The rule pre-screen uses this to short-circuit: when the tweet has zero
    entity match AND only weak sentiment, don't even compute a Bayes factor —
    just set P_model = P_market (no update).
    """
    return entity_match == 0.0 and abs(sentiment) < sentiment_floor
