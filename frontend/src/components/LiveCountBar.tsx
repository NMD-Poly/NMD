interface Props {
  tweetsSoFar: number;
  expectedTotal: number;
  ciLow: number;
  ciHigh: number;
  ratePerHour: number;
  hoursRemaining: number;
  hoursElapsed: number;
}

export function LiveCountBar({
  tweetsSoFar,
  expectedTotal,
  ciLow,
  ciHigh,
  ratePerHour,
  hoursRemaining,
  hoursElapsed,
}: Props) {
  const total = hoursElapsed + hoursRemaining;
  const progressPct = total > 0 ? Math.min(100, (hoursElapsed / total) * 100) : 0;

  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between">
        <div>
          <span className="text-2xl font-mono font-bold text-white">{tweetsSoFar}</span>
          <span className="text-gray-500 font-mono text-sm ml-2">
            tweets · {ratePerHour.toFixed(1)}/hr
          </span>
        </div>
        <div className="text-right">
          <span className="text-mint font-mono text-sm">~{Math.round(expectedTotal)} projected</span>
          <span className="text-gray-600 font-mono text-xs ml-2">
            [{Math.round(ciLow)}–{Math.round(ciHigh)}]
          </span>
        </div>
      </div>

      {/* Time progress bar */}
      <div className="relative h-2 bg-slate-light rounded-full overflow-hidden">
        <div
          className="absolute inset-y-0 left-0 bg-mint-dim rounded-full transition-all duration-500"
          style={{ width: `${progressPct}%` }}
        />
      </div>

      <div className="flex justify-between text-xs font-mono text-gray-600">
        <span>{hoursElapsed.toFixed(0)}h elapsed</span>
        <span>{hoursRemaining.toFixed(1)}h remaining</span>
      </div>
    </div>
  );
}
