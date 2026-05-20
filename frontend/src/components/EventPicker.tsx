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

function bracketSortKey(question: string): number {
  const m = question.match(/post\s+(\d+)/i);
  return m ? parseInt(m[1]) : 0;
}

function detectWindowDays(markets: Market[]): number {
  const m = markets[0];
  if (!m) return 0;

  if (m.start_date && m.close_date) {
    const close = m.close_date.includes('T') ? m.close_date : `${m.close_date}T16:00:00Z`;
    const diffMs = new Date(close).getTime() - new Date(m.start_date).getTime();
    return Math.round(diffMs / (1000 * 3600 * 24));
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
    const key = parsePeriodKey(m.question);
    if (!map.has(key)) {
      map.set(key, {
        periodKey: key,
        periodLabel: parsePeriodLabel(m.question),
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

const TABS: { id: FilterTab; label: string; matchDays: number | null; minDays?: number }[] = [
  { id: 'all',     label: 'All',     matchDays: null },
  { id: '2d',      label: '2-Day',   matchDays: 2 },
  { id: '7d',      label: '7-Day',   matchDays: 7 },
  { id: '8d',      label: '8-Day',   matchDays: 8 },
  { id: 'monthly', label: 'Monthly', matchDays: 30, minDays: 20 },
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
    if (tab.matchDays === null) return true;
    const lo = tab.minDays ?? tab.matchDays - 1;
    const hi = tab.matchDays + 1;
    return e.windowDays >= lo && e.windowDays <= hi;
  }

  // Only show tabs that have matching events
  const visibleTabs = TABS.filter(
    (t) => t.matchDays === null || allEvents.some((e) => matchesTab(e, t)),
  );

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
        <div className="flex gap-1 px-3 pt-3 pb-2 border-b border-slate-light shrink-0 flex-wrap">
          {visibleTabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`px-2.5 py-1 rounded-pill font-mono text-[10px] uppercase tracking-wider transition-colors ${
                activeTab === tab.id
                  ? 'bg-mint text-canvas font-bold'
                  : 'text-gray-500 hover:text-gray-300'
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
              <div key={i} className="h-14 rounded-[12px] bg-slate animate-pulse" />
            ))}
          </div>
        )}

        {error && (
          <div className="px-1">
            <p className="text-danger font-mono text-xs">Failed to load markets</p>
            <p className="text-gray-500 font-mono text-[10px] mt-1 break-all">
              {error instanceof Error ? error.message : String(error)}
            </p>
          </div>
        )}

        {!isLoading && !error && filtered.length === 0 && (
          <p className="text-gray-600 font-mono text-xs text-center pt-4">
            No active markets
          </p>
        )}

        {!isLoading && !error && (
          <div className="flex flex-col gap-1.5">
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

              const windowLabel =
                event.windowDays > 0 ? `${event.windowDays}d window` : null;

              return (
                <button
                  key={event.periodKey}
                  onClick={() => onSelect(event)}
                  className={`w-full text-left px-3 py-2.5 rounded-[12px] border transition-colors ${
                    isSelected
                      ? 'bg-slate border-mint'
                      : 'bg-transparent border-slate-light hover:border-gray-500 hover:bg-slate/40'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-1.5 min-w-0">
                      {isSelected && (
                        <span className="mt-1 w-1.5 h-1.5 rounded-full bg-mint shrink-0" />
                      )}
                      <span
                        className={`font-mono text-xs font-medium leading-tight ${
                          isSelected ? 'text-white' : 'text-gray-300'
                        }`}
                      >
                        {event.periodLabel}
                      </span>
                    </div>
                    <span className={`font-mono text-[10px] shrink-0 ${urgencyColor}`}>
                      {badgeText}
                    </span>
                  </div>

                  <div
                    className={`flex items-center gap-2 mt-1 font-mono text-[10px] ${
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
