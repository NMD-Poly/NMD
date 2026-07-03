import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CountSignal, Market } from '../api/client';

const hookMocks = vi.hoisted(() => ({
  bracketRows: [] as unknown[][],
  useCountSignals: vi.fn(),
  useQuery: vi.fn(),
}));

vi.mock('@tanstack/react-query', () => ({
  useQuery: hookMocks.useQuery,
}));

vi.mock('../hooks/useCountSignal', () => ({
  useCountSignals: hookMocks.useCountSignals,
}));

vi.mock('./AnalysisPanel', () => ({
  AnalysisPanel: () => <div>ANALYSIS_PANEL</div>,
}));

vi.mock('./BracketTable', () => ({
  BracketTable: ({ rows }: { rows: Array<{ signal: CountSignal | null }> }) => {
    hookMocks.bracketRows.push(rows);
    return (
      <div>
        {rows.map((row, idx) => (
          <span key={idx}>
            {row.signal ? `signal:${(row.signal.p_final * 100).toFixed(1)}%` : 'signal:none'}
          </span>
        ))}
      </div>
    );
  },
}));

vi.mock('./LiveCountBar', () => ({
  LiveCountBar: () => <div>LIVE_COUNT_BAR</div>,
}));

import { EventDetail } from './EventDetail';

function market(overrides: Partial<Market>): Market {
  return {
    id: 'closed-market',
    question: 'Will Elon tweet less than 100 times April 11-18?',
    yes_price: 0.5,
    no_price: 0.5,
    volume: 100,
    volume_24h: 10,
    close_date: '2026-04-18T16:00:00Z',
    slug: 'of-elon-musk-tweets-between-april-11-and-april-18',
    token_id: null,
    polymarket_url: null,
    last_trade_price: null,
    start_date: '2026-04-11T16:00:00Z',
    fee_rate: null,
    fee_exponent: null,
    best_bid: null,
    best_ask: null,
    spread: null,
    active: false,
    closed: true,
    accepting_orders: false,
    uma_resolution_status: null,
    closed_time: '2026-04-18T16:00:00Z',
    is_tradable: false,
    ...overrides,
  };
}

function countSignal(m: Market): CountSignal {
  return {
    market_id: m.id,
    question: m.question,
    bracket: '<100',
    bracket_min: 0,
    bracket_max: 99,
    tweets_so_far: 54,
    hours_elapsed: 168,
    hours_remaining: 0,
    rate_per_hour: 0.32,
    expected_total: 54,
    ci_low: 45,
    ci_high: 63,
    p_model: 0.71,
    p_final: 0.73,
    execution_mode: 'paper_only',
    sizing_mode: 'simulation',
    p_market: 0.5,
    edge: null,
    direction: 'NONE',
    fee: null,
    net_edge: null,
    ev_roi: null,
    ev_roi_net: null,
    ev_threshold: null,
    kelly_fraction: 0,
    recommended_size: 0,
    size_final: 0,
    gamma_factor: 1,
    horizon_hours: 0,
    horizon_label: 'closed',
    polymarket_url: m.polymarket_url,
    slug: m.slug,
    count_source: 'market_status',
    count_quality: 'ok',
    degrade_reason: null,
    window_status: 'closed',
    hours_until_start: 0,
    blocked_reasons: ['market_closed', 'orders_closed', 'window_closed'],
    is_actionable: false,
    tradeability: {
      spread_ok: true,
      depth_ok: true,
      liquidity_ok: true,
      book_ok: true,
      slippage_ok: true,
    },
    microstructure: null,
    signal_recorded_at: '2026-04-18T16:00:00Z',
    quote_snapshot_id: null,
  };
}

describe('EventDetail closed readonly count signals', () => {
  beforeEach(() => {
    hookMocks.bracketRows.length = 0;
    hookMocks.useCountSignals.mockReset();
    hookMocks.useQuery.mockReset();
    hookMocks.useQuery.mockReturnValue({ data: { recent_decisions: [] } });
    hookMocks.useCountSignals.mockImplementation((markets: Market[]) =>
      markets.map((m) => ({
        data: countSignal(m),
        isLoading: false,
        error: null,
      }))
    );
  });

  it('keeps closed markets in the readonly count-signal request and table rows', () => {
    const closedMarket = market({});

    const html = renderToStaticMarkup(
      <EventDetail
        periodLabel="April 11 - April 18, 2026"
        markets={[closedMarket]}
        bankroll={1000}
      />
    );

    expect(hookMocks.useCountSignals).toHaveBeenCalledWith([closedMarket], 1000);
    expect(hookMocks.bracketRows[0]?.[0]).toMatchObject({
      market: closedMarket,
      signal: expect.objectContaining({
        market_id: closedMarket.id,
        window_status: 'closed',
        p_final: 0.73,
      }),
      isLoading: false,
      error: false,
    });
    expect(html).toContain('signal:73.0%');
    expect(html).toContain('Readonly');
    expect(html).not.toContain('ANALYSIS_PANEL');
    expect(html).not.toContain('Paper BUY');
  });
});
