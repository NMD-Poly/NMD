import { describe, expect, it } from 'vitest';
import { Market } from '../api/client';
import {
  eventToSelect,
  filterEventsForTab,
  groupByEvent,
  resolveActiveTab,
  visibleTabsForEvents,
} from './EventPicker';

function market(overrides: Partial<Market>): Market {
  return {
    id: '0xmarket',
    question: 'Will Elon Musk post 0-19 tweets from June 19 to June 26, 2026?',
    yes_price: 0.5,
    no_price: 0.5,
    volume: 100,
    volume_24h: 10,
    close_date: '2026-06-26T16:00:00Z',
    slug: 'elon-musk-of-tweets-june-19-june-26',
    token_id: null,
    polymarket_url: null,
    last_trade_price: null,
    start_date: '2026-06-19T16:00:00Z',
    fee_rate: null,
    fee_exponent: null,
    best_bid: null,
    best_ask: null,
    spread: null,
    active: true,
    closed: false,
    accepting_orders: true,
    uma_resolution_status: null,
    closed_time: null,
    is_tradable: true,
    ...overrides,
  };
}

describe('groupByEvent', () => {
  it('keeps current active event labels readable from event dates', () => {
    const events = groupByEvent([
      market({
        id: '0xactive-0',
        question: 'Will Elon Musk post 0-19 tweets from June 19 to June 26, 2026?',
      }),
      market({
        id: '0xactive-1',
        question: 'Will Elon Musk post 20-39 tweets from June 19 to June 26, 2026?',
      }),
    ]);

    expect(events).toHaveLength(1);
    expect(events[0].periodKey).toBe('elon-musk-of-tweets-june-19-june-26');
    expect(events[0].periodLabel).toBe('June 19 – June 26, 2026');
    expect(events[0].windowDays).toBe(7);
    expect(events[0].markets.map((m) => m.id)).toEqual(['0xactive-0', '0xactive-1']);
  });

  it('keeps monthly question parsing as a fallback when slug and dates are missing', () => {
    const events = groupByEvent([
      market({
        id: '0xmonthly',
        question: 'Will Elon Musk post 400 or more tweets in June 2026?',
        close_date: '2026-07-01T16:00:00Z',
        start_date: null,
        slug: null,
      }),
    ]);

    expect(events).toHaveLength(1);
    expect(events[0].periodKey).toBe('monthly-june-2026');
    expect(events[0].periodLabel).toBe('All of June 2026');
  });

  it('groups older closed-style bracket questions by shared event slug', () => {
    const events = groupByEvent([
      market({
        id: '0xclosed-less',
        question: 'Will Elon tweet less than 40 times?',
        close_date: '2026-06-07T16:00:00Z',
        start_date: '2026-05-31T16:00:00Z',
        slug: 'of-elon-musk-tweets-between-may-31-and-june-7',
        active: false,
        closed: true,
        accepting_orders: false,
        is_tradable: false,
      }),
      market({
        id: '0xclosed-between',
        question: 'Will Elon tweet between 40 and 49 times?',
        close_date: '2026-06-07T16:00:00Z',
        start_date: '2026-05-31T16:00:00Z',
        slug: 'of-elon-musk-tweets-between-may-31-and-june-7',
        active: false,
        closed: true,
        accepting_orders: false,
        is_tradable: false,
      }),
    ]);

    expect(events).toHaveLength(1);
    expect(events[0].periodKey).toBe('of-elon-musk-tweets-between-may-31-and-june-7');
    expect(events[0].periodLabel).toBe('May 31 – June 7, 2026');
    expect(events[0].windowDays).toBe(7);
    expect(events[0].markets.map((m) => m.id)).toEqual([
      '0xclosed-less',
      '0xclosed-between',
    ]);
  });

  it('keeps active events before recent closed events and auto-selects active first', () => {
    const events = groupByEvent([
      market({
        id: '0xclosed-less',
        question: 'Will Elon tweet less than 40 times?',
        close_date: '2026-06-07T16:00:00Z',
        start_date: '2026-05-31T16:00:00Z',
        slug: 'of-elon-musk-tweets-between-may-31-and-june-7',
        active: false,
        closed: true,
        accepting_orders: false,
        is_tradable: false,
      }),
      market({
        id: '0xactive-0',
        question: 'Will Elon Musk post 0-19 tweets from June 27 to July 4, 2026?',
        close_date: '2026-07-04T16:00:00Z',
        start_date: '2026-06-27T16:00:00Z',
        slug: 'elon-musk-of-tweets-june-27-july-4',
        active: true,
        closed: false,
        accepting_orders: true,
        is_tradable: true,
      }),
    ]);

    expect(events.map((event) => event.periodKey)).toEqual([
      'elon-musk-of-tweets-june-27-july-4',
      'of-elon-musk-tweets-between-may-31-and-june-7',
    ]);
    expect(eventToSelect('missing-event', events)?.periodKey).toBe(
      'elon-musk-of-tweets-june-27-july-4',
    );
  });

  it('falls back to a visible tab when the active tab disappears after refetch', () => {
    const weeklyEvents = groupByEvent([
      market({
        id: '0xweekly',
        question: 'Will Elon Musk post 0-19 tweets from June 19 to June 26, 2026?',
        close_date: '2026-06-26T16:00:00Z',
        start_date: '2026-06-19T16:00:00Z',
        slug: 'elon-musk-of-tweets-june-19-june-26',
      }),
    ]);

    const visibleTabs = visibleTabsForEvents(weeklyEvents);
    const effectiveTab = resolveActiveTab('2d', visibleTabs);

    expect(visibleTabs.map((tab) => tab.id)).toEqual(['all', '7d']);
    expect(effectiveTab).toBe('all');
    expect(filterEventsForTab(weeklyEvents, effectiveTab)).toHaveLength(1);
  });

  it('selects the first filtered event when the current selection disappeared', () => {
    const weeklyEvents = groupByEvent([
      market({
        id: '0xweekly',
        close_date: '2026-06-26T16:00:00Z',
        start_date: '2026-06-19T16:00:00Z',
        slug: 'elon-musk-of-tweets-june-19-june-26',
      }),
    ]);

    expect(eventToSelect('missing-event', weeklyEvents)?.periodKey).toBe(
      'elon-musk-of-tweets-june-19-june-26',
    );
    expect(eventToSelect('elon-musk-of-tweets-june-19-june-26', weeklyEvents)).toBeNull();
  });
});
