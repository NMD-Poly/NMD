import { useQuery } from '@tanstack/react-query';
import { api, Market } from '../api/client';

export interface TweetCountEvent {
  periodKey: string;
  periodLabel: string;
  closeDate: string;
  markets: Market[];
}

function parsePeriodKey(question: string): string {
  const m = question.match(/from\s+(.+?)\s+to\s+(.+?)(?:\?|,\s*\d{4})/i);
  return m ? `${m[1]}-${m[2]}`.toLowerCase().replace(/\s+/g, '-') : question.slice(0, 40).toLowerCase();
}

function parsePeriodLabel(question: string): string {
  const m = question.match(/from\s+(.+?)\s+to\s+(.+?)(?:\?|$)/i);
  if (!m) return 'Unknown period';
  // Trim trailing punctuation from group 2
  return `${m[1].trim()} – ${m[2].trim().replace(/[?,]$/, '')}`;
}

function bracketSortKey(question: string): number {
  const m = question.match(/post\s+(\d+)/i);
  return m ? parseInt(m[1]) : 0;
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
        markets: [],
      });
    }
    map.get(key)!.markets.push(m);
  }
  for (const event of map.values()) {
    event.markets.sort((a, b) => bracketSortKey(a.question) - bracketSortKey(b.question));
  }
  return [...map.values()].sort((a, b) => a.closeDate.localeCompare(b.closeDate));
}

function hoursUntil(closeDate: string): number {
  // Gamma returns date-only strings ("2026-05-09"). Polymarket closes at 12pm ET = 16:00 UTC.
  const normalized = closeDate.includes('T') ? closeDate : `${closeDate}T16:00:00Z`;
  const diff = new Date(normalized).getTime() - Date.now();
  return diff / 3_600_000;
}

function horizonBadge(hours: number): string {
  if (hours < 0) return 'CLOSED';
  if (hours < 24) return `${hours.toFixed(0)}h`;
  return `${(hours / 24).toFixed(0)}d`;
}

interface Props {
  selectedKey: string | null;
  onSelect: (event: TweetCountEvent) => void;
}

export function EventPicker({ selectedKey, onSelect }: Props) {
  const { data: markets = [], isLoading, error } = useQuery<Market[]>({
    queryKey: ['markets', 'musk'],
    queryFn: () => api.getMarkets({ musk_only: true }),
    staleTime: 120_000,
    refetchInterval: 120_000,
  });

  const events = groupByEvent(markets);

  if (isLoading) {
    return (
      <div className="flex flex-col gap-2 px-4 pt-4">
        {[1, 2, 3].map((i) => (
          <div key={i} className="h-14 rounded-card bg-slate animate-pulse" />
        ))}
      </div>
    );
  }

  if (error) {
    return (
      <div className="px-4 pt-4 text-danger font-mono text-xs">
        Failed to load markets
      </div>
    );
  }

  if (events.length === 0) {
    return (
      <div className="px-4 pt-4 text-gray-600 font-mono text-xs text-center">
        No active tweet-count markets
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-1.5 px-3 py-3 overflow-y-auto">
      {events.map((event) => {
        const hours = hoursUntil(event.closeDate);
        const isSelected = event.periodKey === selectedKey;
        return (
          <button
            key={event.periodKey}
            onClick={() => onSelect(event)}
            className={`w-full text-left px-3 py-2.5 rounded-card border transition-colors ${
              isSelected
                ? 'bg-slate border-mint text-white'
                : 'bg-transparent border-slate-light text-gray-400 hover:border-gray-500 hover:text-gray-300'
            }`}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                {isSelected && (
                  <span className="w-1.5 h-1.5 rounded-full bg-mint shrink-0" />
                )}
                <span className="font-mono text-xs font-medium leading-tight">
                  {event.periodLabel}
                </span>
              </div>
              <span
                className={`font-mono text-xs shrink-0 ml-2 ${
                  hours < 24 ? 'text-danger' : hours < 72 ? 'text-yellow-500' : 'text-gray-600'
                }`}
              >
                {horizonBadge(hours)} ▸
              </span>
            </div>
            <div className="font-mono text-xs text-gray-600 mt-0.5 ml-3">
              {event.markets.length} brackets
            </div>
          </button>
        );
      })}
    </div>
  );
}
