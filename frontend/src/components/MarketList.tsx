import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, Market } from '../api/client';
import { MarketCard } from './MarketCard';

interface Props {
  selectedMarket: Market | null;
  onSelect: (market: Market) => void;
}

export function MarketList({ selectedMarket, onSelect }: Props) {
  const [muskOnly, setMuskOnly] = useState(true);
  const [search, setSearch]     = useState('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['markets', muskOnly, search],
    queryFn: () => api.getMarkets({
      musk_only: muskOnly,
      q: search.trim() || undefined,
      limit: 50,
    }),
    staleTime: 2 * 60 * 1000,
  });

  return (
    <div className="flex flex-col h-full">
      {/* Filter bar */}
      <div className="px-4 pt-3 pb-2 border-b border-slate-light space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-xs font-mono uppercase tracking-wider text-gray-500">Markets</span>
          <button
            onClick={() => setMuskOnly(!muskOnly)}
            className={`text-[11px] font-mono px-2 py-0.5 rounded-pill border transition-colors ${
              muskOnly
                ? 'border-mint text-mint bg-mint/10'
                : 'border-slate-light text-gray-500 hover:border-gray-500'
            }`}
          >
            {muskOnly ? '⚡ Musk' : 'All markets'}
          </button>
        </div>
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search markets…"
          className="w-full bg-canvas border border-slate-light rounded-card px-3 py-1.5 text-xs font-mono text-white placeholder-gray-600 focus:outline-none focus:border-gray-500"
        />
      </div>

      {/* Market list */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2">
        {isLoading && (
          <>
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-28 rounded-card bg-slate animate-pulse" />
            ))}
          </>
        )}

        {error && (
          <div className="p-4 rounded-card border border-danger bg-slate text-center">
            <p className="text-danger text-sm font-mono">Failed to load markets</p>
            <button
              onClick={() => refetch()}
              className="mt-2 text-xs text-gray-400 underline font-mono"
            >
              Retry
            </button>
          </div>
        )}

        {!isLoading && !error && (data ?? []).length === 0 && (
          <p className="text-center text-gray-600 text-xs font-mono pt-8">
            No markets found
          </p>
        )}

        {(data ?? []).map((market) => (
          <MarketCard
            key={market.id}
            market={market}
            isSelected={selectedMarket?.id === market.id}
            onClick={onSelect}
          />
        ))}

        {data && data.length > 0 && (
          <p className="text-center text-gray-700 text-[10px] font-mono pt-1 pb-2">
            {data.length} markets · sorted by volume
          </p>
        )}
      </div>
    </div>
  );
}
