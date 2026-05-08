interface Props {
  kellyFraction: number;
  fullKelly: number;
  recommendedSize: number;
  bankroll: number;
}

export function KellyOutput({ kellyFraction, fullKelly, recommendedSize, bankroll }: Props) {
  const pct = (kellyFraction * 100).toFixed(1);
  const fullPct = (fullKelly * 100).toFixed(1);
  const isOverSized = recommendedSize > bankroll * 0.10;

  if (recommendedSize === 0) {
    return (
      <div className="text-gray-500 font-mono text-sm">No position — edge below threshold</div>
    );
  }

  return (
    <div className="space-y-1">
      <div className="flex items-baseline gap-2">
        <span className="text-2xl font-bold font-mono text-white">
          ${recommendedSize.toFixed(2)}
        </span>
        <span className="text-gray-400 text-sm font-mono">position size</span>
      </div>

      <p className="text-xs font-mono text-gray-500">
        {pct}% of bankroll · Full Kelly was {fullPct}% (capped at ¼)
      </p>

      {isOverSized && (
        <p className="text-xs font-mono text-yellow-400 uppercase tracking-wider">
          ⚠ Exceeds 10% of bankroll — consider sizing down
        </p>
      )}
    </div>
  );
}
