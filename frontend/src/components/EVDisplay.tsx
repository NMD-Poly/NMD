interface Props {
  evRoi: number;
  evThreshold: number;
  horizonLabel: string;
  horizonHours: number;
}

const HORIZON_COLORS: Record<string, string> = {
  'EXPIRES TODAY': 'text-danger',
  SHORT:           'text-orange-400',
  MEDIUM:          'text-yellow-400',
  LONG:            'text-gray-400',
};

export function EVDisplay({ evRoi, evThreshold, horizonLabel, horizonHours }: Props) {
  const pct = (evRoi * 100).toFixed(1);
  const thresholdPct = (evThreshold * 100).toFixed(0);
  const exceedsThreshold = evRoi >= evThreshold;
  const horizonColor = HORIZON_COLORS[horizonLabel] ?? 'text-gray-400';

  const evColor = evRoi > 0.10 ? 'text-mint'
    : evRoi > 0.07            ? 'text-yellow-400'
    : exceedsThreshold        ? 'text-yellow-600'
    :                           'text-gray-500';

  return (
    <div className="space-y-1">
      <div className="flex items-baseline gap-2">
        <span className={`text-3xl font-bold font-mono ${evColor}`}>
          {evRoi >= 0 ? '+' : ''}{pct}%
        </span>
        <span className="text-gray-400 text-sm font-mono">EV ROI</span>
      </div>

      {!exceedsThreshold && (
        <p className="text-xs font-mono uppercase text-gray-500 tracking-wider">
          Below {thresholdPct}% threshold — no signal
        </p>
      )}

      <div className={`text-xs font-mono uppercase tracking-wider ${horizonColor}`}>
        {horizonLabel} · {horizonHours.toFixed(0)}h remaining
      </div>
    </div>
  );
}
