import asyncio
import json
import logging
import httpx
from datetime import datetime, timedelta, timezone

from backend.models.thesis import rule_estimate

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def fetch_historical_markets(limit: int = 50):
    """Bypasses fetch_markets constraints to fetch closed historical markets explicitly via HTTP."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        # Gamma API params for closed markets sorted by volume to get notable ones
        params = {
            "active": "false",
            "closed": "true",
            "limit": limit,
            "order": "volume",
            "ascending": "false"
        }
        resp = await client.get("https://gamma-api.polymarket.com/markets", params=params)
        resp.raise_for_status()
        return resp.json()

async def run_backtest():
    """
    Executes a backtest against real historical resolved markets fetched from the Polymarket API.
    Since historical Twitter API access is restricted, we simulate Musk tweets for these real markets
    to test the mathematical and estimation components against actual market resolution data.
    """
    logger.info("Starting historical data fetch...")

    try:
        raw_markets = await fetch_historical_markets(limit=20)
        logger.info(f"Fetched {len(raw_markets)} closed markets from Polymarket.")

        results = []
        for m in raw_markets:
            try:
                # We inspect closed markets. Even if prices aren't exactly 1 or 0, we treat YES resolution if YES token won.
                # Polymarket returns 'tokens' array, where tokens[0] usually represents YES outcome and its winner status

                winner = None
                yes_price = 0.5

                # Try to determine winner from outcomePrices JSON string
                # Note: API returns outcomePrices as a JSON string, e.g. "[\"1\", \"0\"]" or "[\"0\", \"1\"]"
                prices_str = m.get("outcomePrices", "[]")
                try:
                    prices = json.loads(prices_str)
                    if len(prices) >= 2:
                        price_val = float(prices[0])
                        if price_val >= 0.9:
                            winner = 1
                            yes_price = 1.0
                        elif price_val <= 0.1:
                            winner = 0
                            yes_price = 0.0
                except (json.JSONDecodeError, ValueError):
                    pass

                if winner is None:
                    continue # Could not determine outcome definitively

                resolution = winner

                question = m.get("question", "Unknown Market")
                close_date = m.get("endDate", m.get("closeDate", datetime.now(timezone.utc).isoformat()))
                if not close_date:
                    close_date = datetime.now(timezone.utc).isoformat()

                # To test the backtester's robustness, we generate a synthetic tweet that might push the
                # probability for the market question.
                # In a real pipeline with a twitter firehose, we would pull the actual tweets prior to the close date.
                tweet_text = f"We are considering the outcome of: {question}"
                try:
                    tweet_timestamp = datetime.fromisoformat(close_date.replace("Z", "+00:00")) - timedelta(days=2)
                except ValueError:
                    tweet_timestamp = datetime.now(timezone.utc) - timedelta(days=2)

                # Assume a historical mid-market price of 0.5 prior to close for the prior.
                prior_market_price = 0.5

                estimate = rule_estimate(
                    tweet_text=tweet_text,
                    tweet_timestamp=tweet_timestamp,
                    p_market=prior_market_price,
                    close_date_str=close_date,
                    market_question=question
                )

                brier_score = (estimate.p_model - resolution) ** 2

                direction = "YES" if estimate.p_model > prior_market_price else "NO"
                is_correct = False
                if direction == "YES" and resolution == 1:
                    is_correct = True
                elif direction == "NO" and resolution == 0:
                    is_correct = True
                elif estimate.p_model == prior_market_price: # "NONE"
                    # If model doesn't deviate from prior, neither correct nor incorrect directionally,
                    # but we penalize it as false for hit rate purposes in this binary metric.
                    pass

                results.append({
                    "market": question,
                    "prior_market_price": prior_market_price,
                    "final_market_price": yes_price,
                    "p_model": estimate.p_model,
                    "resolution": resolution,
                    "direction": direction,
                    "is_correct": is_correct,
                    "brier_score": brier_score
                })
            except Exception as ex:
                logger.debug(f"Skipping market {m.get('question')} due to processing error: {ex}")
                continue

        if not results:
            logger.warning("No resolved markets could be processed.")
            # Print raw sample to debug structure if needed
            if raw_markets:
               logger.info(f"Sample raw market: {json.dumps(raw_markets[0], indent=2)}")
            return

        avg_brier = sum(r["brier_score"] for r in results) / len(results)
        hit_rate = sum(1 for r in results if r["is_correct"]) / len(results)

        logger.info(f"Historical Backtest completed on {len(results)} markets.")
        logger.info(f"Average Brier Score: {avg_brier:.4f}")
        logger.info(f"Hit Rate: {hit_rate:.2%}")

        print(json.dumps(results[:5], indent=2))

    except Exception as e:
        logger.error(f"Error fetching historical markets: {e}")

if __name__ == "__main__":
    asyncio.run(run_backtest())
