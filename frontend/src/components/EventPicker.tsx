import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, Market } from '../api/client';

export interface TweetCountEvent {
  periodKey: string;
  periodLabel: string;
  closeDate: string;
  windowDays: number;
  markets: Market[];
}

function parsePeriodKey(question: string): string {
  // "from May 7 to May 9" style
  const m1 = question.match(/from\s+(.+?)\s+to\s+(.+?)(?:\?|,\s*\d{4})/i);
  if (m1) return `${m1[1]}-${m1[2]}`.toLowerCase().replace(/\s+/g, '-');
  // "in May 2026" style (monthly bracket market)
  const m2 = question.match(/in\s+([A-Za-z]+\s+\d{4})/i);
  if (m2) return `monthly-${m2[1].toLowerCase().replace(/\s+/g, '-')}`;
  return question.slice(0, 40).toLowerCase();
}

function parsePeriodLabel(question: string): string {
  const m1 = question.match(/from\s+(.+?)\s+to\s+(.+?)(?:\?|$)/i);
  if (m1) return `${m1[1].trim()} – ${m1[2].trim().replace(/[?,]$/, '')}`;
  const m2 = question.match(/in\s+([A-Za-z]+\s+\d{4})/i);
  if (m2) return `All of ${m2[1].trim()}`;
  return 'Unknown period';
}

function eventKey(market: Market): string {
  return market.slug || parsePeriodKey(market.question);
}

const MONTH_NAMES = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

function parseMarketDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const normalized = value.includes('T') ? value : `${value}T16:00:00Z`;
  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function monthDay(date: Date): string {
  return `${MONTH_NAMES[date.getUTCMonth()]} ${date.getUTCDate()}`;
}

function dateRangeLabel(start: Date, close: Date): string {
  const startYear = start.getUTCFullYear();
  const closeYear = close.getUTCFullYear();
  if (startYear !== closeYear) {
    return `${monthDay(start)}, ${startYear} – ${monthDay(close)}, ${closeYear}`;
  }
  return `${monthDay(start)} – ${monthDay(close)}, ${closeYear}`;
}

function periodLabel(market: Market): string {
  const start = parseMarketDate(market.start_date);
  const close = parseMarketDate(market.close_date);
  if (start && close) {
    return dateRangeLabel(start, close);
  }
  return parsePeriodLabel(market.question);
}

function bracketSortKey(question: string): number {
  const m = question.match(/post\s+(\d+)/i);
  return m ? parseInt(m[1]) : 0;
}

function detectWindowDays(markets: Market[]): number {
  const m = markets[0];
  if (!m) return 0;

  if (m.start_date && m.close_date) {
    const start = parseMarketDate(m.start_date);
    const close = parseMarketDate(m.close_date);
    if (start && close) {
      const diffMs = close.getTime() - start.getTime();
      return Math.round(diffMs / (1000 * 3600 * 24));
    }
  }

  // Fallback: rough count from question "from May 7 to May 9" → ~2 days
  const q = markets[0]?.question ?? '';
  const match = q.match(/from\s+(\w+\s+\d+)\s+to\s+(\w+\s+\d+)/i);
  if (match) {
    const a = new Date(`${match[1]} 2026`).getTime();
    const b = new Date(`${match[2]} 2026`).getTime();
    if (!isNaN(a) && !isNaN(b)) return Math.round(Math.abs(b - a) / (1000 * 3600 * 24));
  }
  return 0;
}

export function groupByEvent(markets: Market[]): TweetCountEvent[] {
  const map = new Map<string, TweetCountEvent>();
  for (const m of markets) {
    const key = eventKey(m);
    if (!map.has(key)) {
      map.set(key, {
        periodKey: key,
        periodLabel: periodLabel(m),
        closeDate: m.close_date,
        windowDays: 0,
        markets: [],
      });
    }
    map.get(key)!.markets.push(m);
  }
  for (const event of map.values()) {
    event.markets.sort((a, b) => bracketSortKey(a.question) - bracketSortKey(b.question));
    event.windowDays = detectWindowDays(event.markets);
  }
  return [...map.values()].sort((a, b) => a.closeDate.localeCompare(b.closeDate));
}

function hoursUntil(closeDate: string): number {
  const normalized = closeDate.includes('T') ? closeDate : `${closeDate}T16:00:00Z`;
  return (new Date(normalized).getTime() - Date.now()) / 3_600_000;
}

type FilterTab = 'all' | '2d' | '7d' | '8d' | 'monthly';

const TABS: { id: FilterTab; label: string; matches: (days: number) => boolean }[] = [
  { id: 'all', label: 'All', matches: () => true },
  { id: '2d', label: '2-Day', matches: (days) => days === 2 },
  { id: '7d', label: '7-Day', matches: (days) => days === 7 },
  { id: '8d', label: '8-Day', matches: (days) => days === 8 },
  { id: 'monthly', label: 'Monthly', matches: (days) => days >= 20 },
];

interface Props {
  selectedKey: string | null;
  onSelect: (event: TweetCountEvent) => void;
}

export function EventPicker({ selectedKey, onSelect }: Props) {
  const [activeTab, setActiveTab] = useState<FilterTab>('all');

  const {
    data: markets = [],
    isLoading,
    error,
  } = useQuery<Market[]>({
    queryKey: ['markets', 'musk'],
    queryFn: () => api.getMarkets({ musk_only: true }),
    staleTime: 120_000,
    refetchInterval: 120_000,
  });

  const allEvents = groupByEvent(markets);

  function matchesTab(e: TweetCountEvent, tab: (typeof TABS)[number]): boolean {
    return tab.matches(e.windowDays);
  }

  // Only show tabs that have matching events
  const visibleTabs = TABS.filter((t) => t.id === 'all' || allEvents.some((e) => matchesTab(e, t)));

  const filtered =
    activeTab === 'all'
      ? allEvents
      : allEvents.filter((e) => {
          const tab = TABS.find((t) => t.id === activeTab);
          return tab ? matchesTab(e, tab) : false;
        });

  useEffect(() => {
    if (selectedKey === null && filtered.length > 0) {
      onSelect(filtered[0]);
    }
  }, [filtered, onSelect, selectedKey]);

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Filter tabs */}
      {visibleTabs.length > 1 && (
        <div className="flex shrink-0 flex-wrap gap-1 border-b border-white/[0.08] px-3 pb-2 pt-3">
          {visibleTabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`rounded-pill px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.14em] transition-colors ${
                activeTab === tab.id
                  ? 'bg-white text-canvas font-semibold'
                  : 'text-gray-500 hover:bg-white/[0.04] hover:text-gray-300'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {/* Event list */}
      <div className="flex-1 overflow-y-auto px-3 py-3">
        {isLoading && (
          <div className="flex flex-col gap-2">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-16 animate-pulse rounded-lg bg-white/[0.04]" />
            ))}
          </div>
        )}

        {error && (
          <div className="px-1">
            <p className="font-mono text-xs text-danger">Failed to load markets</p>
            <p className="mt-1 break-all font-mono text-[10px] text-gray-500">
              {error instanceof Error ? error.message : String(error)}
            </p>
          </div>
        )}

        {!isLoading && !error && filtered.length === 0 && (
          <p className="pt-4 text-center font-mono text-xs text-gray-600">No active markets</p>
        )}

        {!isLoading && !error && (
          <div className="flex flex-col gap-2">
            {filtered.map((event) => {
              const hours = hoursUntil(event.closeDate);
              const isSelected = event.periodKey === selectedKey;
              const urgencyColor =
                hours < 0
                  ? 'text-gray-600'
                  : hours < 24
                    ? 'text-danger'
                    : hours < 72
                      ? 'text-yellow-500'
                      : 'text-gray-600';
              const badgeText =
                hours < 0
                  ? 'CLOSED'
                  : hours < 24
                    ? `${Math.round(hours)}h`
                    : `${Math.round(hours / 24)}d`;

              const windowLabel = event.windowDays > 0 ? `${event.windowDays}d window` : null;

              return (
                <button
                  key={event.periodKey}
                  onClick={() => onSelect(event)}
                  className={`w-full rounded-lg border px-3 py-3 text-left transition-colors ${
                    isSelected
                      ? 'border-mint/50 bg-mint/[0.08]'
                      : 'border-white/[0.06] bg-white/[0.02] hover:border-white/[0.14] hover:bg-white/[0.04]'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-1.5 min-w-0">
                      {isSelected && (
                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-mint" />
                      )}
                      <span
                        className={`text-xs font-medium leading-5 ${
                          isSelected ? 'text-white' : 'text-gray-300'
                        }`}
                      >
                        {event.periodLabel}
                      </span>
                    </div>
                    <span className={`shrink-0 font-mono text-[10px] ${urgencyColor}`}>
                      {badgeText}
                    </span>
                  </div>

                  <div
                    className={`mt-1 flex items-center gap-2 font-mono text-[10px] ${
                      isSelected ? 'ml-3' : ''
                    }`}
                  >
                    <span className="text-gray-600">{event.markets.length} brackets</span>
                    {windowLabel && (
                      <>
                        <span className="text-gray-700">·</span>
                        <span className="text-gray-600">{windowLabel}</span>
                      </>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
