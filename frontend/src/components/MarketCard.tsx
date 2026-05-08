import { Market } from '../api/client';

interface Props {
  market: Market;
  isSelected: boolean;
  onClick: (market: Market) => void;
}

function horizonBadge(closeDate: string): { label: string; color: string } {
  const hoursLeft = (new Date(closeDate).getTime() - Date.now()) / 36e5;
  if (hoursLeft < 24)  return { label: 'TODAY',  color: 'text-danger border-danger' };
  if (hoursLeft < 72)  return { label: '< 3d',   color: 'text-orange-400 border-orange-400' };
  if (hoursLeft < 168) return { label: '< 7d',   color: 'text-yellow-400 border-yellow-400' };
  return                      { label: 'LONG',   color: 'text-gray-500 border-gray-700' };
}

function fmtVolume(v: number): string {
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000)     return `$${(v / 1_000).toFixed(0)}K`;
  return `$${v.toFixed(0)}`;
}

export function MarketCard({ market, isSelected, onClick }: Props) {
  const { label, color } = horizonBadge(market.close_date);
  const yesPercent = Math.round(market.yes_price * 100);
  const noPercent  = 100 - yesPercent;

  return (
    <div
      className={`rounded-card border transition-colors ${
        isSelected
          ? 'border-mint bg-slate'
          : 'border-slate-light bg-slate hover:border-gray-500'
      }`}
    >
      {/* Main click area */}
      <button
        onClick={() => onClick(market)}
        className="w-full text-left p-4 pb-3"
      >
        <p className="text-white font-medium text-sm leading-snug line-clamp-2 mb-3 pr-1">
          {market.question}
        </p>

        {/* YES / NO price bar */}
        <div className="flex rounded-full overflow-hidden h-1.5 mb-2">
          <div className="bg-mint transition-all" style={{ width: `${yesPercent}%` }} />
          <div className="bg-ultraviolet transition-all" style={{ width: `${noPercent}%` }} />
        </div>

        {/* Price pills + meta */}
        <div className="flex items-center justify-between">
          <div className="flex gap-2">
            <span className={`text-xs font-mono font-bold px-2 py-0.5 rounded-pill ${
              yesPercent >= 50
                ? 'bg-mint/10 text-mint border border-mint/30'
                : 'bg-slate-light text-gray-400 border border-slate-light'
            }`}>
              YES {yesPercent}¢
            </span>
            <span className={`text-xs font-mono font-bold px-2 py-0.5 rounded-pill ${
              noPercent >= 50
                ? 'bg-ultraviolet/10 text-ultraviolet border border-ultraviolet/30'
                : 'bg-slate-light text-gray-400 border border-slate-light'
            }`}>
              NO {noPercent}¢
            </span>
          </div>

          <div className="flex items-center gap-2 text-xs font-mono text-gray-500">
            {market.volume_24h > 0 && (
              <span title="24h volume">{fmtVolume(market.volume_24h)}/24h</span>
            )}
            <span className={`border rounded px-1 uppercase tracking-wider text-[10px] ${color}`}>
              {label}
            </span>
          </div>
        </div>
      </button>

      {/* Polymarket link — separate from the select action */}
      {market.polymarket_url && (
        <div className="px-4 pb-3">
          <a
            href={market.polymarket_url}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1 text-[11px] font-mono text-gray-600 hover:text-mint transition-colors"
          >
            <span>↗</span>
            <span className="truncate">polymarket.com/event/{market.slug}</span>
          </a>
        </div>
      )}
    </div>
  );
}
