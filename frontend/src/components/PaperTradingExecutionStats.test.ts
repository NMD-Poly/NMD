import { describe, expect, it } from 'vitest';
import { executionDetails } from './PaperTradingPanel';

describe('paper trade execution statistics', () => {
  it('derives shares, payout, and profit from entry price and stake', () => {
    const details = executionDetails({
      direction: 'YES',
      entry_price: 0.25,
      size: 50,
      p_model: 0.4,
      p_final: 0.36,
      p_market: 0.25,
      kelly: 0.08,
      bankroll_before: 1000,
      tweets_so_far: 42,
    });

    expect(details.shares).toBeCloseTo(200);
    expect(details.maxPayout).toBeCloseTo(200);
    expect(details.maxProfit).toBeCloseTo(150);
    expect(details.stakePctBankroll).toBeCloseTo(0.05);
    expect(details.finalEdge).toBeCloseTo(0.11);
  });
});
