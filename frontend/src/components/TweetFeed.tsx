import { useQuery } from '@tanstack/react-query';
import { api, Tweet } from '../api/client';
import { TweetCard } from './TweetCard';

interface Props {
  activeTweet: Tweet | null;
  onAnalyze: (tweet: Tweet) => void;
}

export function TweetFeed({ activeTweet, onAnalyze }: Props) {
  const { data, isLoading, dataUpdatedAt } = useQuery({
    queryKey: ['tweets'],
    queryFn: () => api.getLatestTweets(30),
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000,
  });

  const isLive = dataUpdatedAt > 0 && (Date.now() - dataUpdatedAt) < 15 * 60 * 1000;
  const hasStale = data?.some((t) => t.stale) ?? false;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-4 py-3 border-b border-slate-light">
        <span className="font-mono text-xs uppercase tracking-wider text-gray-400">
          @elonmusk feed
        </span>
        <div className="flex items-center gap-2">
          {hasStale && (
            <span className="text-xs font-mono text-yellow-600 uppercase">stale</span>
          )}
          <span className={`w-2 h-2 rounded-full ${isLive ? 'bg-mint' : 'bg-gray-600'}`} />
          <span className="text-xs font-mono text-gray-500 uppercase">
            {isLive ? 'live' : 'offline'}
          </span>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-2 space-y-1">
        {isLoading && (
          <div className="space-y-3 pt-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="h-16 bg-slate rounded animate-pulse" />
            ))}
          </div>
        )}
        {(data ?? []).map((tweet) => (
          <TweetCard
            key={tweet.id}
            tweet={tweet}
            isActive={activeTweet?.id === tweet.id}
            onAnalyze={onAnalyze}
          />
        ))}
      </div>
    </div>
  );
}
