import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';

export function PnLDashboard() {
  const { data } = useQuery({
    queryKey: ['pnl-summary'],
    queryFn: () => api.getPnLSummary(),
    staleTime: 60 * 1000,
  });

  if (!data) return null;

  const winRatePct = data.win_rate != null ? (data.win_rate * 100).toFixed(1) : '—';
  const pnlColor = data.total_pnl >= 0 ? 'text-mint' : 'text-danger';
  const winRateColor = data.win_rate != null && data.win_rate >= 0.55 ? 'text-mint' : 'text-danger';

  return (
    <div className="border-t border-slate-light bg-canvas px-6 py-3">
      {data.calibration_alert && (
        <div className="mb-2 px-3 py-1 bg-danger bg-opacity-20 border border-danger rounded text-danger text-xs font-mono uppercase tracking-wider">
          ⚠ Calibration alert — win rate below 55% over last 20 resolved signals
        </div>
      )}
      <div className="flex items-center gap-8">
        <Stat label="Win Rate" value={`${winRatePct}%`} color={winRateColor} />
        <Stat label="Total P&L" value={`$${data.total_pnl.toFixed(2)}`} color={pnlColor} />
        <Stat label="Signals Taken" value={String(data.total_buys)} color="text-white" />
        <Stat label="Resolved" value={`${data.wins}W / ${data.losses}L`} color="text-gray-400" />
        {data.avg_ev_roi != null && (
          <Stat label="Avg EV ROI" value={`${(data.avg_ev_roi * 100).toFixed(1)}%`} color="text-gray-400" />
        )}
      </div>
    </div>
  );
}

function Stat({ label, value, color }: { label: string; value: string; color: string }) {
  return (
    <div className="text-center">
      <p className={`text-base font-bold font-mono ${color}`}>{value}</p>
      <p className="text-xs font-mono uppercase tracking-wider text-gray-600">{label}</p>
    </div>
  );
}
