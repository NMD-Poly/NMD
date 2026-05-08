import { useState } from 'react';
import { api, Estimate, Signal } from '../api/client';

export interface SignalResult {
  estimate: Estimate;
  signal: Signal;
}

export function useSignal(bankroll: number) {
  const [data, setData] = useState<SignalResult | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // p_market = market.yes_price, passed from the calling component
  async function analyze(marketId: string, p_market: number, tweetId?: string) {
    setIsLoading(true);
    setError(null);
    setData(null);
    try {
      const estimate = await api.estimateProbability(marketId, tweetId, bankroll);
      const signal = await api.calculateSignal(
        estimate.p_model,
        p_market,
        bankroll,
        estimate.horizon_hours,
        { market_id: marketId },
      );
      setData({ estimate, signal });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setError(msg);
    } finally {
      setIsLoading(false);
    }
  }

  function reset() {
    setData(null);
    setError(null);
  }

  return { data, isLoading, error, analyze, reset };
}
