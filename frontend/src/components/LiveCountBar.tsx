interface Props {
  tweetsSoFar: number;
  expectedTotal: number;
  ciLow: number;
  ciHigh: number;
  ratePerHour: number;
  hoursRemaining: number;
  hoursElapsed: number;
  bracketMin?: number;
  bracketMax?: number | null;
}

export function LiveCountBar({
  tweetsSoFar,
  expectedTotal,
  ciLow,
  ciHigh,
  ratePerHour,
  hoursRemaining,
  hoursElapsed,
  bracketMin,
  bracketMax,
}: Props) {
  const totalHours = hoursElapsed + hoursRemaining;
  const timePct = totalHours > 0 ? Math.min(100, (hoursElapsed / totalHours) * 100) : 0;

  // Scale for the count progress bar: 0 → max(ciHigh * 1.1, bracketMax + 20)
  const scaleMax = Math.max(
    Math.round(ciHigh * 1.15),
    bracketMax != null ? bracketMax + 20 : 0,
    tweetsSoFar + 10
  );

  const nowPct = Math.min(100, (tweetsSoFar / scaleMax) * 100);
  const expectedPct = Math.min(100, (expectedTotal / scaleMax) * 100);
  const ciLoPct = Math.min(100, (ciLow / scaleMax) * 100);
  const ciHiPct = Math.min(100, (ciHigh / scaleMax) * 100);
  const bracketLoPct = bracketMin != null ? Math.min(100, (bracketMin / scaleMax) * 100) : null;
  const bracketHiPct =
    bracketMax != null && bracketMax != null ? Math.min(100, (bracketMax / scaleMax) * 100) : null;

  return (
    <div className="space-y-2.5">
      {/* Count headline */}
      <div className="flex items-baseline justify-between">
        <div className="flex items-baseline gap-2">
          <span className="font-mono text-2xl font-bold text-white">{tweetsSoFar}</span>
          <span className="font-mono text-xs text-gray-500">
            tweets · {ratePerHour.toFixed(1)}/hr
          </span>
        </div>
        <div className="text-right">
          <span className="font-mono text-sm font-semibold text-mint">
            ~{Math.round(expectedTotal)}
          </span>
          <span className="ml-1 font-mono text-xs text-gray-600">projected</span>
          <span className="ml-1.5 font-mono text-xs text-gray-600">
            [{Math.round(ciLow)}–{Math.round(ciHigh)}]
          </span>
        </div>
      </div>

      {/* Count progress bar with CI range and bracket overlay */}
      <div className="relative h-3 overflow-hidden rounded-full bg-white/[0.08]">
        {/* CI range band */}
        <div
          className="absolute inset-y-0 rounded-full bg-mint-dim opacity-30"
          style={{ left: `${ciLoPct}%`, width: `${ciHiPct - ciLoPct}%` }}
        />
        {/* Bracket range band */}
        {bracketLoPct != null && bracketHiPct != null && (
          <div
            className="absolute inset-y-0 border-x-2 border-ultraviolet opacity-60"
            style={{ left: `${bracketLoPct}%`, width: `${bracketHiPct - bracketLoPct}%` }}
          />
        )}
        {/* Expected marker */}
        <div
          className="absolute inset-y-0 w-0.5 bg-white opacity-70"
          style={{ left: `${expectedPct}%` }}
        />
        {/* Now fill */}
        <div
          className="absolute inset-y-0 left-0 rounded-full bg-mint transition-all duration-700"
          style={{ width: `${nowPct}%` }}
        />
      </div>

      {/* Count scale labels */}
      <div className="flex justify-between font-mono text-[10px] text-gray-600">
        <span>0</span>
        {bracketMin != null && (
          <span className="text-ultraviolet">
            {bracketMin}
            {bracketMax != null ? `–${bracketMax}` : '+'}
          </span>
        )}
        <span>{scaleMax}</span>
      </div>

      {/* Time progress bar */}
      <div className="relative h-1 overflow-hidden rounded-full bg-white/[0.08]">
        <div
          className="absolute inset-y-0 left-0 rounded-full bg-mint-dim transition-all duration-500"
          style={{ width: `${timePct}%` }}
        />
      </div>
      <div className="flex justify-between font-mono text-[10px] text-gray-600">
        <span>{hoursElapsed.toFixed(0)}h elapsed</span>
        <span>{hoursRemaining.toFixed(1)}h remaining</span>
      </div>
    </div>
  );
}
