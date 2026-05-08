"""Estimate endpoint: full pipeline.

Flow:
  1. Fetch market → parse horizon_hours → hard-block if < 6h
  2. Fetch tweet from DB (if tweet_id provided)
  3. Rule-based scorer → rough P_model + requires_llm flag
  4. If EV_ROI < threshold → return early (no LLM cost)
  5. If EV_ROI >= threshold and use_llm=True → LLM with tweet context + adversarial pass
"""

import asyncio
import logging
import uuid

import anthropic
import duckdb
from fastapi import APIRouter, Depends, HTTPException

from backend.data.llm import (
    adversarial_pass,
    estimate_probability,
    estimate_with_tweet_context,
)
from backend.data.polymarket import fetch_market_by_id, fetch_markets
from backend.db import get_db
from backend.engine.ev import compute_ev, horizon_label
from backend.models.schemas import EstimateRequest, EstimateResponse
from backend.models.thesis import rule_estimate, _horizon_hours
from datetime import datetime, timezone

logger = logging.getLogger(__name__)
router = APIRouter()


async def _find_market(market_id: str):
    market = await fetch_market_by_id(market_id)
    if market:
        return market
    markets = await fetch_markets(limit=100)
    for m in markets:
        if m.id == market_id:
            return m
    raise HTTPException(status_code=404, detail=f"Market {market_id!r} not found")


def _fetch_tweet(db: duckdb.DuckDBPyConnection, tweet_id: str) -> dict | None:
    try:
        row = db.execute(
            "SELECT id, text, timestamp, source FROM tweets WHERE id = ?",
            [tweet_id],
        ).fetchone()
        if row:
            ts = row[2]
            if not isinstance(ts, datetime):
                ts = datetime.fromisoformat(str(ts))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            return {"id": row[0], "text": row[1], "timestamp": ts, "source": row[3]}
    except Exception as exc:
        logger.warning("Tweet lookup failed: %s", exc)
    return None


@router.post("/estimates", response_model=EstimateResponse)
async def create_estimate(
    body: EstimateRequest,
    db: duckdb.DuckDBPyConnection = Depends(get_db),
):
    market = await _find_market(body.market_id)
    horizon_h = _horizon_hours(market.close_date)
    h_label = horizon_label(horizon_h)

    # Hard block: never signal on markets expiring within 6 hours
    if horizon_h < 6.0:
        return EstimateResponse(
            market_id=body.market_id,
            question=market.question,
            p_model=market.yes_price,
            confidence_low=market.yes_price,
            confidence_high=market.yes_price,
            factors=["market expiring in < 6 hours — no reliable signal possible"],
            reasoning="Market is expiring too soon. Skip.",
            source="blocked",
            ev_roi=0.0,
            ev_threshold=float("inf"),
            requires_llm=False,
            horizon_hours=round(horizon_h, 1),
            horizon_label=h_label,
        )

    tweet = _fetch_tweet(db, body.tweet_id) if body.tweet_id else None

    # --- Rule-based scorer ---
    if tweet:
        rule = rule_estimate(
            tweet_text=tweet["text"],
            tweet_timestamp=tweet["timestamp"],
            p_market=market.yes_price,
            close_date_str=market.close_date,
            market_question=market.question,
        )
        p_model_rule = rule.p_model
        sentiment = rule.sentiment
    else:
        # No tweet: use market price as prior; LLM always required
        rule = None
        p_model_rule = market.yes_price
        sentiment = 0.0

    ev = compute_ev(p_model_rule, market.yes_price, horizon_h)
    requires_llm = (rule.requires_llm if rule else True)

    rule_details = (
        {
            "p_model": rule.p_model,
            "sentiment": rule.sentiment,
            "recency_weight": rule.recency_weight,
            "entity_boost": rule.entity_boost,
        }
        if rule
        else None
    )

    # --- Early return (below EV threshold, no LLM) ---
    if not requires_llm or not body.use_llm:
        return EstimateResponse(
            market_id=body.market_id,
            question=market.question,
            p_model=p_model_rule,
            confidence_low=round(max(0.0, p_model_rule - 0.10), 4),
            confidence_high=round(min(1.0, p_model_rule + 0.10), 4),
            factors=["rule-based estimate; EV below LLM escalation threshold"],
            reasoning=f"Rule scorer gave P_model={p_model_rule:.2f} (EV_ROI={ev.ev_roi:.1%}). Below {ev.ev_threshold:.0%} threshold for this market horizon.",
            source="rule_based",
            ev_roi=ev.ev_roi,
            ev_threshold=ev.ev_threshold,
            requires_llm=False,
            horizon_hours=round(horizon_h, 1),
            horizon_label=h_label,
            rule_estimate_details=rule_details,
        )

    # --- LLM escalation ---
    try:
        if tweet:
            llm_estimate = await asyncio.get_event_loop().run_in_executor(
                None,
                estimate_with_tweet_context,
                market.question,
                tweet["text"],
                market.yes_price,
                p_model_rule,
                sentiment,
            )
        else:
            llm_estimate = await asyncio.get_event_loop().run_in_executor(
                None, estimate_probability, market.question
            )
    except anthropic.APIError as e:
        logger.error("Claude API error: %s", e)
        raise HTTPException(status_code=502, detail=f"LLM API error: {e}")
    except ValueError as e:
        logger.error("LLM parse error: %s", e)
        raise HTTPException(status_code=502, detail=f"LLM returned unparseable response: {e}")

    # Adversarial pass (best-effort, never blocks the response)
    counterpoint = ""
    if tweet:
        counterpoint = await asyncio.get_event_loop().run_in_executor(
            None,
            adversarial_pass,
            market.question,
            llm_estimate.p_model,
            market.yes_price,
            tweet["text"],
        )

    ev_final = compute_ev(llm_estimate.p_model, market.yes_price, horizon_h)

    return EstimateResponse(
        market_id=body.market_id,
        question=market.question,
        p_model=llm_estimate.p_model,
        confidence_low=llm_estimate.confidence_low,
        confidence_high=llm_estimate.confidence_high,
        factors=llm_estimate.factors,
        reasoning=llm_estimate.reasoning,
        source="llm",
        ev_roi=ev_final.ev_roi,
        ev_threshold=ev_final.ev_threshold,
        requires_llm=True,
        horizon_hours=round(horizon_h, 1),
        horizon_label=h_label,
        adversarial_counterpoint=counterpoint or None,
        rule_estimate_details=rule_details,
    )
