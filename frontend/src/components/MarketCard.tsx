import { Market } from '../api/client';

interface Props {
  market: Market;
  isSelected: boolean;
  onClick: (market: Market) => void;
}

function horizonLabel(closeDate: string): { label: string; color: string } {
  const hoursLeft = (new Date(closeDate).getTime() - Date.now()) / 36e5;
  if (hoursLeft < 24)  return { label: 'EXPIRES TODAY', color: 'text-danger' };
  if (hoursLeft < 72)  return { label: 'SHORT',         color: 'text-orange-400' };
  if (hoursLeft < 336) return { label: 'MEDIUM',        color: 'text-yellow-400' };
  return                      { label: 'LONG',          color: 'text-gray-500' };
}

function priceColor(price: number): string {
  if (price > 0.60) return 'bg-mint text-canvas';
  if (price < 0.40) return 'bg-ultraviolet text-white';
  return 'bg-slate text-gray-300';
}

export function MarketCard({ market, isSelected, onClick }: Props) {
  const { label, color } = horizonLabel(market.close_date);
  const vol = market.volume >= 1000
    ? `$${(market.volume / 1000).toFixed(0)}K`
    : `$${market.volume.toFixed(0)}`;

  return (
    <button
      onClick={() => onClick(market)}
      className={`w-full text-left p-4 rounded-card border transition-colors ${
        isSelected
          ? 'border-mint bg-slate'
          : 'border-slate-light bg-slate hover:border-gray-500'
      }`}
    >
      <p className="text-white font-medium text-sm leading-snug line-clamp-2 mb-3">
        {market.question}
      </p>
      <div className="flex items-center justify-between">
        <span className={`text-xs font-mono px-2 py-0.5 rounded-pill ${priceColor(market.yes_price)}`}>
          YES {(market.yes_price * 100).toFixed(0)}¢
        </span>
        <div className="flex items-center gap-3">
          <span className="text-xs font-mono text-gray-500">{vol}</span>
          <span className={`text-xs font-mono uppercase tracking-wider ${color}`}>{label}</span>
        </div>
      </div>
    </button>
  );
}
