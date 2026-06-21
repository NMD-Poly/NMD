import { describe, expect, it } from 'vitest';
import { paperDeskStats, resolvedBrierScore, tradeDecisionNotes } from './PaperTradingPanel';

describe('paper desk evidence helpers', () => {
  const baseTrade = {
    id: 'trade-1',
    market_id: 'market-1',
    bracket: '180-199',
    period_label: 'Jun 19-Jun 26',
    actual_bracket: null,
    tweets_so_far: 88,
    direction: 'YES' as const,
    entry_price: 0.42,
    size: 24,
    p_model: 0.58,
    p_final: 0.54,
    p_market: 0.42,
    kelly: 0.07,
    bankroll_before: 1000,
    created_at: '2026-06-21T12:00:00Z',
    status: 'open' as const,
    resolved_yes: null,
    pnl: null,
  };

  it('computes resolved Brier from the YES probability, independent of direction', () => {
    expect(
      resolvedBrierScore({
        p_model: 0.58,
        p_final: 0.6,
        resolved_yes: true,
      }),
    ).toBeCloseTo(0.16);

    expect(
      resolvedBrierScore({
        p_model: 0.58,
        p_final: 0.6,
        resolved_yes: false,
      }),
    ).toBeCloseTo(0.36);

    expect(
      resolvedBrierScore({
        p_model: 0.58,
        p_final: 0.6,
        resolved_yes: null,
      }),
    ).toBeNull();
  });

  it('summarizes exposure, Brier, directed edge, and Kelly across the paper desk', () => {
    const stats = paperDeskStats([
      baseTrade,
      {
        ...baseTrade,
        id: 'trade-2',
        status: 'resolved' as const,
        resolved_yes: true,
        pnl: 18,
        p_final: 0.7,
        p_market: 0.5,
        kelly: 0.1,
      },
      {
        ...baseTrade,
        id: 'trade-3',
        status: 'resolved' as const,
        direction: 'NO' as const,
        resolved_yes: false,
        pnl: 12,
        p_final: 0.3,
        p_market: 0.45,
        kelly: null,
      },
    ]);

    expect(stats.openExposure).toBe(24);
    expect(stats.openShares).toBeCloseTo(57.1428);
    expect(stats.averageBrier).toBeCloseTo(0.09);
    expect(stats.averageDirectedEdge).toBeCloseTo(0.1566666);
    expect(stats.averageKelly).toBeCloseTo(0.085);
    expect(stats.largestStake).toBe(24);
  });

  it('turns a trade into decision notes for the Why view', () => {
    const notes = tradeDecisionNotes({
      ...baseTrade,
      p_final: 0.54,
      p_market: 0.42,
      kelly: 0.07,
      bankroll_before: 1000,
      size: 24,
    });

    expect(notes.positive).toContain('final edge +12.0% vs market');
    expect(notes.positive).toContain('Kelly 7.0% before caps');
    expect(notes.positive).toContain('stake 2.4% of bankroll');
    expect(notes.cautions).toContain('paper mark-to-market not available');
  });
});
