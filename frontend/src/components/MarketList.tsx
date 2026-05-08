import { useQuery } from '@tanstack/react-query';
import { api, Market } from '../api/client';
import { MarketCard } from './MarketCard';

interface Props {
  selectedMarket: Market | null;
  onSelect: (market: Market) => void;
}

export function MarketList({ selectedMarket, onSelect }: Props) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['markets'],
    queryFn: () => api.getMarkets(),
    staleTime: 2 * 60 * 1000,
  });

  if (isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="h-24 rounded-card bg-slate animate-pulse" />
        ))}
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-4 rounded-card border border-danger bg-slate text-center">
        <p className="text-danger text-sm font-mono">Failed to load markets</p>
        <button
          onClick={() => refetch()}
          className="mt-2 text-xs text-gray-400 underline font-mono"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-2 overflow-y-auto">
      {(data ?? []).map((market) => (
        <MarketCard
          key={market.id}
          market={market}
          isSelected={selectedMarket?.id === market.id}
          onClick={onSelect}
        />
      ))}
    </div>
  );
}
