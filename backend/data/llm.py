"""LLM probability estimation via Claude API.

Sends a structured prompt to Claude and parses the JSON response
into a calibrated probability estimate with supporting factors.
"""

import json
import logging
from dataclasses import dataclass, field

import anthropic

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 1024

SYSTEM_PROMPT = """You are a calibrated probability forecaster specializing in prediction markets.
Your job is to estimate the probability that a given event resolves YES.

Rules:
- Base your estimate on base rates and reference classes, not just surface features
- If you say 0.7, events like this should resolve YES roughly 70% of the time
- Be conservative: avoid extreme probabilities (< 0.05 or > 0.95) unless truly warranted
- Account for uncertainty in your confidence interval
- Always respond with valid JSON only — no extra text"""

ESTIMATION_TEMPLATE = """Estimate the probability for this prediction market question:

"{question}"

Respond ONLY with this JSON structure:
{{
  "p_model": <float 0-1, your best probability estimate>,
  "confidence_low": <float 0-1, lower bound of your 80% confidence interval>,
  "confidence_high": <float 0-1, upper bound of your 80% confidence interval>,
  "factors": [<3 to 5 key factors that most influence your estimate, as short strings>],
  "reasoning": "<one or two sentence explanation of your estimate>"
}}"""

TWEET_ESTIMATION_TEMPLATE = """A Polymarket prediction market asks:
"{question}"

Current market price (P_market): {p_market:.2f}

Elon Musk just posted:
"{tweet_text}"

A rule-based pre-analysis gives:
- Sentiment score: {sentiment:+.2f}
- Initial P_model estimate: {rule_p_model:.2f}

Your task: estimate the TRUE probability this market resolves YES, given Musk's post.
Consider whether the tweet is sarcastic, context-dependent, or not actually related.

Respond ONLY with this JSON structure:
{{
  "p_model": <float 0-1, your best probability estimate>,
  "confidence_low": <float 0-1, lower bound of your 80% confidence interval>,
  "confidence_high": <float 0-1, upper bound of your 80% confidence interval>,
  "factors": [<3 to 5 key factors, including the tweet's relevance and reliability>],
  "reasoning": "<one or two sentence explanation>"
}}"""

ADVERSARIAL_TEMPLATE = """A trading signal was generated for this Polymarket question:
"{question}"

The signal says: P_model = {p_model:.2f} (market is at {p_market:.2f}).
This was triggered by Musk's post: "{tweet_text}"

Your job: argue the STRONGEST counterpoint to this signal.
Why might this be WRONG? Consider: sarcasm, misreading, unrelated context, opposite resolution.

Respond in 2-3 sentences only. Be specific and critical."""


@dataclass
class LLMEstimate:
    p_model: float
    confidence_low: float
    confidence_high: float
    factors: list[str] = field(default_factory=list)
    reasoning: str = ""


def _parse_response(text: str) -> LLMEstimate:
    """Parse Claude's JSON response into an LLMEstimate. Raises ValueError on bad output."""
    text = text.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])

    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"LLM returned invalid JSON: {e}\nRaw output: {text[:200]}") from e

    p_model = float(data["p_model"])
    if not 0 <= p_model <= 1:
        raise ValueError(f"LLM returned p_model={p_model} outside [0, 1]")

    confidence_low = float(data.get("confidence_low", max(0.0, p_model - 0.1)))
    confidence_high = float(data.get("confidence_high", min(1.0, p_model + 0.1)))

    return LLMEstimate(
        p_model=round(p_model, 4),
        confidence_low=round(confidence_low, 4),
        confidence_high=round(confidence_high, 4),
        factors=data.get("factors", []),
        reasoning=data.get("reasoning", ""),
    )


def estimate_with_tweet_context(
    question: str,
    tweet_text: str,
    p_market: float,
    rule_p_model: float,
    sentiment: float,
) -> LLMEstimate:
    """Call Claude with tweet context to produce a refined P_model estimate."""
    client = anthropic.Anthropic()
    prompt = TWEET_ESTIMATION_TEMPLATE.format(
        question=question,
        p_market=p_market,
        tweet_text=tweet_text,
        sentiment=sentiment,
        rule_p_model=rule_p_model,
    )
    logger.info("Calling LLM (tweet context) for: %s", question[:80])
    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    if not response.content:
        raise ValueError("LLM returned empty content array")
    raw_text = response.content[0].text
    estimate = _parse_response(raw_text)
    logger.info("LLM (tweet) estimate: p_model=%.3f", estimate.p_model)
    return estimate


def adversarial_pass(question: str, p_model: float, p_market: float, tweet_text: str) -> str:
    """Run a second Claude call that argues against the signal.

    Returns a short counterpoint string. On any failure returns empty string
    so the main estimate is never blocked by the adversarial step.
    """
    client = anthropic.Anthropic()
    prompt = ADVERSARIAL_TEMPLATE.format(
        question=question,
        p_model=p_model,
        p_market=p_market,
        tweet_text=tweet_text,
    )
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text.strip()
    except Exception as exc:
        logger.warning("Adversarial pass failed: %s", exc)
        return ""


def estimate_probability(question: str) -> LLMEstimate:
    """Call Claude to estimate the probability of a market question resolving YES.

    Uses synchronous client (FastAPI route will run this in a thread pool via asyncio).
    Raises ValueError if the response cannot be parsed.
    Raises anthropic.APIError on API failures.
    """
    client = anthropic.Anthropic()

    prompt = ESTIMATION_TEMPLATE.format(question=question)

    logger.info("Calling LLM for question: %s", question[:80])

    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )

    if not response.content:
        raise ValueError("LLM returned empty content array")
    raw_text = response.content[0].text
    logger.debug("LLM raw response: %s", raw_text[:200])

    estimate = _parse_response(raw_text)
    logger.info("LLM estimate: p_model=%.3f (%.3f–%.3f)", estimate.p_model, estimate.confidence_low, estimate.confidence_high)

    return estimate
