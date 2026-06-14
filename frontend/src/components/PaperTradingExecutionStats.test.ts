import { describe, expect, it } from 'vitest';
import { executionBuckets, executionDetails } from './PaperTradingPanel';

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

  it('groups total shares bought by direction and entry price', () => {
    const buckets = executionBuckets([
      {
        direction: 'YES',
        entry_price: 0.25,
        size: 50,
        status: 'open',
      },
      {
        direction: 'YES',
        entry_price: 0.25,
        size: 25,
        status: 'resolved',
      },
      {
        direction: 'NO',
        entry_price: 0.7,
        size: 35,
        status: 'open',
      },
    ]);

    expect(buckets).toEqual([
      {
        key: 'YES:0.2500',
        direction: 'YES',
        entryPrice: 0.25,
        tradeCount: 2,
        openCount: 1,
        resolvedCount: 1,
        totalStake: 75,
        totalShares: 300,
        totalMaxPayout: 300,
        totalMaxProfit: 225,
      },
      {
        key: 'NO:0.7000',
        direction: 'NO',
        entryPrice: 0.7,
        tradeCount: 1,
        openCount: 1,
        resolvedCount: 0,
        totalStake: 35,
        totalShares: 50,
        totalMaxPayout: 50,
        totalMaxProfit: 15,
      },
    ]);
  });
});
