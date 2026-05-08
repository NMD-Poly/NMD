import { Tweet } from '../api/client';

interface Props {
  tweet: Tweet;
  onAnalyze: (tweet: Tweet) => void;
  isActive: boolean;
}

function relativeTime(ts: string): string {
  const diff = (Date.now() - new Date(ts).getTime()) / 1000;
  if (diff < 60)   return `${Math.floor(diff)}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

export function TweetCard({ tweet, onAnalyze, isActive }: Props) {
  return (
    <div className={`relative pl-4 py-3 border-l-2 transition-colors ${
      isActive ? 'border-mint' : 'border-uv-dim'
    }`}>
      <div className="flex items-start justify-between gap-2">
        <p className="text-white text-sm leading-relaxed flex-1">{tweet.text}</p>
      </div>
      <div className="flex items-center justify-between mt-2">
        <span className="text-gray-500 font-mono text-xs uppercase tracking-wider">
          {relativeTime(tweet.timestamp)}
          {tweet.stale && <span className="ml-2 text-yellow-600">STALE</span>}
        </span>
        <button
          onClick={() => onAnalyze(tweet)}
          className="text-xs font-mono uppercase tracking-wider px-3 py-1 rounded-pill bg-uv-dim text-mint hover:bg-ultraviolet transition-colors"
        >
          Analyze
        </button>
      </div>
    </div>
  );
}
