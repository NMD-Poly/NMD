import { useQuery, useQueries } from '@tanstack/react-query';
import { api, CountSignal, Market } from '../api/client';

export function useCountSignal(market: Market | null, bankroll: number) {
  return useQuery<CountSignal>({
    queryKey: ['count-signal', market?.id, bankroll],
    queryFn: () => api.getCountSignal(market!, bankroll),
    enabled: market !== null,
    staleTime: 60_000,
    retry: 1,
  });
}

export function useCountSignals(markets: Market[], bankroll: number) {
  return useQueries({
    queries: markets.map((m) => ({
      queryKey: ['count-signal', m.id, bankroll] as const,
      queryFn: () => api.getCountSignal(m, bankroll),
      staleTime: 60_000,
      retry: 1,
    })),
  });
}
