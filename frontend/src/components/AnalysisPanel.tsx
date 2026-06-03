import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { CountSignal, Market, api } from '../api/client';
import { formatProbabilityPrice } from '../utils/formatters';

interface BracketRow {
  market: Market;
  signal: CountSignal | null;
  isLoading: boolean;
}

interface Props {
  selectedSignal: CountSignal | null;
  selectedMarket: Market | null;
  allRows: BracketRow[];
  bankroll: number;
  isLoading: boolean;
  periodLabel: string;
}

interface SignalHistoryPoint {
  recorded_at: string;
  p_model: number;
  p_final: number;
  p_market: number | null;
  tweets_so_far: number;
}

function bracketLabel(s: CountSignal): string {
  return s.bracket_max === null ? `${s.bracket_min}+` : `${s.bracket_min}–${s.bracket_max}`;
}

function historyBracketParam(s: CountSignal): string {
  return bracketLabel(s).replace('–', '-');
}

function formatHistoryTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function formatPriceHistoryTick(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString('en', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function blockedReasonLabel(reason: string): string {
  const labels: Record<string, string> = {
    window_not_started: 'Not started',
    window_closed: 'Window closed',
    market_closed: 'Market closed',
    orders_closed: 'Orders closed',
    market_inactive: 'Market inactive',
    not_tradable: 'Read-only market',
    book_unavailable: 'CLOB book unavailable',
    missing_price: 'No executable quote',
    price_floor: 'Price outside floor',
    wide_spread: 'Wide spread',
    low_liquidity: 'Low liquidity',
    low_depth: 'Low depth',
    high_slippage: 'High slippage',
    insufficient_observation: 'Insufficient observation',
    short_horizon: 'Short horizon',
    degraded_count: 'Degraded count',
    missing_window_bounds: 'Missing window bounds',
    invalid_window_bounds: 'Invalid window bounds',
    delta_cap: 'Delta cap',
    ev_below_threshold: 'EV below threshold',
    no_edge: 'No edge',
    adams_gap: 'Adams gap',
  };
  return labels[reason] ?? reason.replace(/_/g, ' ');
}

async function getSignalHistory(signal: CountSignal): Promise<SignalHistoryPoint[]> {
  return api.get<SignalHistoryPoint[]>('/signal-history', {
    market_id: signal.market_id,
    bracket: historyBracketParam(signal),
  });
}

function ProbBar({
  value,
  label,
  color,
  subLabel,
}: {
  value: number;
  label: string;
  color: string;
  subLabel?: string;
}) {
  const pct = Math.min(100, Math.max(0, value * 100));
  return (
    <div>
      <div className="flex items-baseline justify-between mb-1.5">
        <span className="font-mono text-[10px] text-gray-500 uppercase tracking-widest">{label}</span>
        <div className="text-right">
          <span className="font-mono text-xl font-bold text-white">{pct.toFixed(1)}</span>
          <span className="font-mono text-sm text-gray-400">%</span>
          {subLabel && <span className="font-mono text-[10px] text-gray-600 ml-1">{subLabel}</span>}
        </div>
      </div>
      <div className="h-1 bg-slate-light rounded-full overflow-hidden">
        <div
          className="h-full rounded-full transition-all duration-700"
          style={{ width: `${pct}%`, backgroundColor: color }}
        />
      </div>
    </div>
  );
}

function MetricTile({
  label,
  value,
  valueColor = 'text-white',
}: {
  label: string;
  value: string;
  valueColor?: string;
}) {
  return (
    <div className="bg-slate rounded-[12px] px-3 py-2.5">
      <p className="font-mono text-[9px] text-gray-500 uppercase tracking-widest mb-1">{label}</p>
      <p className={`font-mono font-bold text-sm ${valueColor}`}>{value}</p>
    </div>
  );
}

function DecisionButtons({
  signal,
  periodLabel,
  selectedMarket,
}: {
  signal: CountSignal;
  periodLabel: string;
  selectedMarket: Market | null;
}) {
  const [logged, setLogged] = useState<'BUY' | 'SKIP' | null>(null);
  const [logging, setLogging] = useState(false);
  const [paperLogging, setPaperLogging] = useState(false);
  const [paperToast, setPaperToast] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const hasMarketPrice = signal.p_market !== null && signal.p_market > 0;
  const paperSize = signal.size_final ?? signal.recommended_size;
  const canPaperBuy =
    signal.is_actionable &&
    paperSize !== null &&
    paperSize > 0;
  const canSkip = signal.window_status === 'live' && hasMarketPrice;

  async function handleDecision(d: 'BUY' | 'SKIP') {
    const pMarket = signal.p_market;
    if (pMarket === null) return;
    const evRoi = signal.ev_roi ?? undefined;
    const recommendedSize = signal.recommended_size ?? undefined;
    setLogging(true);
    setError(null);
    try {
      await api.logDecision({
        market_id: signal.market_id,
        question: signal.question,
        direction: d,
        p_model: signal.p_model,
        p_market: pMarket,
        ev_roi: evRoi,
        recommended_size: recommendedSize,
        decision: d,
      });
      setLogged(d);
    } catch (err) {
      console.error('Decision log failed:', err);
      setError('Save failed');
    } finally {
      setLogging(false);
    }
  }

  async function handlePaperBuy() {
    const pMarket = signal.p_market;
    if (!canPaperBuy || pMarket === null || paperSize === null) return;

    const entryPrice = signal.direction === 'NO' ? 1 - pMarket : pMarket;

    setPaperLogging(true);
    setPaperToast(null);
    setError(null);
    try {
      await api.post('/paper-trades', {
        market_id: signal.market_id,
        bracket: bracketLabel(signal),
        question: signal.question,
        period_label: periodLabel,
        market_close_date: selectedMarket?.close_date ?? null,
        tweets_so_far: signal.tweets_so_far,
        direction: signal.direction,
        entry_price: entryPrice,
        size: paperSize,
        p_model: signal.p_model,
        p_market: pMarket,
        kelly: signal.kelly_fraction,
      });
      setPaperToast('Paper trade opened ✓');
    } catch (err) {
      console.error('Paper trade failed:', err);
      setError('Paper trade failed');
    } finally {
      setPaperLogging(false);
    }
  }

  return (
    <div className="space-y-2">
      {signal.polymarket_url && (
        <a
          href={signal.polymarket_url}
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center justify-center gap-1.5 w-full py-2 rounded-pill border border-slate-light text-gray-300 font-mono text-xs uppercase tracking-wider hover:border-gray-500 hover:text-white transition-colors"
        >
          Open in Polymarket ↗
        </a>
      )}
      <div className="flex gap-2">
        <button
          onClick={() => handleDecision('BUY')}
          disabled={logging || !signal.is_actionable}
          className="flex-1 py-2.5 rounded-pill bg-mint text-canvas font-bold font-mono uppercase tracking-wider text-xs disabled:opacity-30 hover:opacity-90 transition-opacity"
        >
          BUY
        </button>
        <button
          onClick={() => handleDecision('SKIP')}
          disabled={logging || !canSkip}
          className="flex-1 py-2.5 rounded-pill border border-slate-light text-gray-300 font-bold font-mono uppercase tracking-wider text-xs hover:border-gray-400 transition-colors"
        >
          SKIP
        </button>
      </div>
      <button
        onClick={handlePaperBuy}
        disabled={paperLogging || !canPaperBuy}
        className="w-full py-2.5 rounded-pill bg-ultraviolet text-white font-bold font-mono uppercase tracking-wider text-xs disabled:opacity-30 hover:opacity-90 transition-opacity"
      >
        {paperLogging ? 'Opening…' : 'Paper BUY'}
      </button>
      {logged && (
        <div className="text-center font-mono text-[10px] text-gray-500 uppercase tracking-widest py-1.5 border border-slate-light rounded-pill">
          Logged:{' '}
          <span className={logged === 'BUY' ? 'text-mint font-bold' : 'text-gray-400 font-bold'}>
            {logged}
          </span>
        </div>
      )}
      {paperToast && (
        <p className="text-center font-mono text-[10px] text-ultraviolet uppercase tracking-widest">
          {paperToast}
        </p>
      )}
      {error && (
        <p className="text-center font-mono text-[10px] text-danger uppercase tracking-widest">
          {error}
        </p>
      )}
    </div>
  );
}

export function AnalysisPanel({ selectedSignal, selectedMarket, allRows, isLoading, periodLabel }: Props) {
  const historyQuery = useQuery({
    queryKey: [
      'signal-history',
      selectedSignal?.market_id ?? '',
      selectedSignal ? historyBracketParam(selectedSignal) : '',
    ],
    queryFn: () => getSignalHistory(selectedSignal!),
    enabled: selectedSignal !== null,
    staleTime: 30_000,
    retry: false,
  });
  const chartData = allRows
    .filter((r) => r.signal !== null)
    .map((r) => ({
      name: bracketLabel(r.signal!),
      model: +(r.signal!.p_model * 100).toFixed(1),
      market: r.signal!.p_market !== null ? +(r.signal!.p_market * 100).toFixed(1) : null,
      selected: r.signal!.market_id === selectedSignal?.market_id,
    }));

  if (!selectedSignal && !isLoading) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-4 text-center px-6">
        <div className="w-12 h-12 rounded-full border border-slate-light flex items-center justify-center">
          <span className="text-gray-600 text-lg">←</span>
        </div>
        <div>
          <p className="text-gray-500 font-mono text-xs uppercase tracking-widest mb-1">
            Select a bracket
          </p>
          <p className="text-gray-700 font-mono text-[11px] leading-relaxed">
            Click any row in the table to see the trading analysis and signal.
          </p>
        </div>
      </div>
    );
  }

  if (isLoading && !selectedSignal) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <div className="w-5 h-5 border-2 border-mint border-t-transparent rounded-full animate-spin" />
        <span className="text-gray-600 font-mono text-xs">Computing signal…</span>
      </div>
    );
  }

  const s = selectedSignal!;
  const hasMarketPrice = s.p_market !== null && s.p_market > 0;
  const edgeColor =
    s.edge !== null && s.edge > 0.02
      ? 'text-mint'
      : s.edge !== null && s.edge < -0.02
        ? 'text-danger'
        : 'text-gray-400';
  const evColor = s.ev_roi !== null && s.ev_roi > 0 ? 'text-mint' : 'text-danger';
  const directionBg =
    s.direction === 'YES'
      ? 'bg-mint text-canvas'
      : s.direction === 'NO'
        ? 'bg-danger text-white'
        : 'bg-slate-light text-gray-400';
  const historyData = (historyQuery.data ?? [])
    .filter((point) => Number.isFinite(point.p_final))
    .map((point) => ({
      time: formatHistoryTime(point.recorded_at),
      p_model: point.p_final,
      p_market: point.p_market,
    }));
  const showHistoryChart = !historyQuery.isError && historyData.length >= 2;
  const priceHistoryData = (historyQuery.data ?? [])
    .filter((point) => Number.isFinite(point.p_final))
    .map((point) => ({
      recorded_at: point.recorded_at,
      p_model: point.p_final,
      p_market: point.p_market,
    }));
  const showPriceHistoryBlock = !historyQuery.isError;
  const showPriceHistoryChart = priceHistoryData.length >= 2;

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Panel header */}
      <div className="px-4 pt-4 pb-3 border-b border-slate-light shrink-0">
        <p className="font-mono text-[10px] text-gray-600 uppercase tracking-widest mb-1">
          Analysis & Action
        </p>
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-mono font-bold text-white text-sm leading-tight">
            {bracketLabel(s)} TWEETS
          </h3>
          <span className={`font-mono font-bold text-xs px-2.5 py-1 rounded-pill shrink-0 ${directionBg}`}>
            {s.direction}
          </span>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-5">
        {/* Probability comparison */}
        <div className="space-y-3">
          <ProbBar value={s.p_model} label="Model Probability" color="#3cffd0" />
          {hasMarketPrice ? (
            <ProbBar value={s.p_market!} label="Market Price" color="#5200ff" subLabel={formatProbabilityPrice(s.p_market)} />
          ) : (
            <MetricTile label="Market Price" value="–" valueColor="text-gray-500" />
          )}
          <div className="flex justify-between text-xs font-mono pt-0.5">
            <span className="text-gray-500">Edge</span>
            <span className={`font-bold ${edgeColor}`}>
              {s.edge !== null ? `${s.edge > 0 ? '+' : ''}${(s.edge * 100).toFixed(2)}%` : '–'}
            </span>
          </div>
        </div>

        {s.blocked_reasons.length > 0 && (
          <div className="rounded-[12px] border border-slate-light px-3 py-2">
            <p className="font-mono text-[9px] text-gray-500 uppercase tracking-widest mb-1">
              Blocked
            </p>
            <div className="flex flex-wrap gap-1">
              {s.blocked_reasons.map((reason) => (
                <span
                  key={reason}
                  className="rounded-pill bg-slate px-2 py-0.5 font-mono text-[10px] text-gray-400"
                >
                  {blockedReasonLabel(reason)}
                </span>
              ))}
            </div>
          </div>
        )}

        {/* Probability history */}
        {showHistoryChart && (
          <div>
            <p className="font-mono text-[10px] text-gray-500 uppercase tracking-widest mb-2">
              Model vs Market
            </p>
            <div className="h-[120px]">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={historyData} margin={{ top: 6, right: 4, left: -16, bottom: 0 }}>
                  <XAxis
                    dataKey="time"
                    tick={{ fill: '#6b7280', fontSize: 9, fontFamily: 'monospace' }}
                    axisLine={false}
                    tickLine={false}
                    minTickGap={16}
                  />
                  <YAxis
                    domain={[0, 1]}
                    tick={{ fill: '#6b7280', fontSize: 9, fontFamily: 'monospace' }}
                    axisLine={false}
                    tickLine={false}
                    width={30}
                  />
                  <Tooltip
                    contentStyle={{
                      background: '#2d2d2d',
                      border: '1px solid #3d3d3d',
                      borderRadius: 8,
                      fontFamily: 'monospace',
                      fontSize: 11,
                      padding: '6px 10px',
                    }}
                    labelStyle={{ color: '#fff', marginBottom: 4 }}
                    formatter={(val: number, name: string) => [
                      `${((val as number) * 100).toFixed(1)}%`,
                      name === 'p_model' ? 'Model' : 'Market',
                    ]}
                  />
                  <Line
                    type="monotone"
                    dataKey="p_model"
                    stroke="#00ff9d"
                    strokeWidth={2}
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="p_market"
                    stroke="#6b7280"
                    strokeWidth={2}
                    dot={false}
                    connectNulls
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {/* Price history */}
        {showPriceHistoryBlock && (
          <div>
            <p className="font-mono text-xs text-gray-500 uppercase tracking-widest mb-2">
              PRICE HISTORY
            </p>
            {showPriceHistoryChart ? (
              <div className="h-[160px]">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart
                    data={priceHistoryData}
                    margin={{ top: 8, right: 6, left: -6, bottom: 0 }}
                  >
                    <XAxis
                      dataKey="recorded_at"
                      tickFormatter={formatPriceHistoryTick}
                      tick={{ fontSize: 9, fill: '#6b7280' }}
                      interval="preserveStartEnd"
                      axisLine={false}
                      tickLine={false}
                      minTickGap={20}
                    />
                    <YAxis
                      domain={[0, 1]}
                      ticks={[0, 0.25, 0.5, 0.75, 1]}
                      tickFormatter={(value: number) => `${(value * 100).toFixed(0)}%`}
                      tick={{ fontSize: 9, fill: '#6b7280' }}
                      width={32}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      formatter={(value: number, name: string) => [
                        `${(value * 100).toFixed(1)}%`,
                        name === 'p_model' ? 'Model' : 'Market',
                      ]}
                      labelFormatter={(label: string) => new Date(label).toLocaleString()}
                      contentStyle={{
                        background: '#0a1628',
                        border: '1px solid #1e3a5f',
                        fontSize: 11,
                      }}
                    />
                    <ReferenceLine
                      y={0.5}
                      strokeDasharray="4 4"
                      stroke="#374151"
                      label={{
                        value: '50%',
                        position: 'insideTopRight',
                        fill: '#6b7280',
                        fontSize: 10,
                      }}
                    />
                    <Area
                      type="monotone"
                      dataKey="p_market"
                      fill="rgba(99,102,241,0.25)"
                      stroke="#6366f1"
                      strokeWidth={1.5}
                      connectNulls
                      isAnimationActive={false}
                    />
                    <Area
                      type="monotone"
                      dataKey="p_model"
                      fillOpacity={0}
                      stroke="#00ff9d"
                      strokeWidth={2}
                      isAnimationActive={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <p className="py-6 text-center font-mono text-[10px] text-gray-600">
                Chart appears after first signal
              </p>
            )}
          </div>
        )}

        {/* Distribution chart across all brackets */}
        {chartData.length > 1 && (
          <div>
            <p className="font-mono text-[10px] text-gray-500 uppercase tracking-widest mb-2">
              All Brackets
            </p>
            <div className="h-[88px]">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 0, right: 0, left: 0, bottom: 0 }} barGap={1}>
                  <XAxis
                    dataKey="name"
                    tick={{ fill: '#6b7280', fontSize: 8, fontFamily: 'monospace' }}
                    axisLine={false}
                    tickLine={false}
                    interval={0}
                    angle={-30}
                    textAnchor="end"
                    height={28}
                  />
                  <Tooltip
                    contentStyle={{
                      background: '#2d2d2d',
                      border: '1px solid #3d3d3d',
                      borderRadius: 8,
                      fontFamily: 'monospace',
                      fontSize: 11,
                      padding: '6px 10px',
                    }}
                    labelStyle={{ color: '#fff', marginBottom: 4 }}
                    formatter={(val: number, name: string) => [
                      `${(val as number).toFixed(1)}%`,
                      name === 'model' ? 'Model' : 'Market',
                    ]}
                    cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                  />
                  <Bar dataKey="model" radius={[2, 2, 0, 0]} maxBarSize={18}>
                    {chartData.map((entry, i) => (
                      <Cell key={i} fill={entry.selected ? '#3cffd0' : '#1a8f74'} />
                    ))}
                  </Bar>
                  {chartData.some((entry) => entry.market !== null) && (
                    <Bar dataKey="market" fill="#3d00bf" radius={[2, 2, 0, 0]} maxBarSize={18} />
                  )}
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="flex gap-3 mt-1">
              <span className="flex items-center gap-1 text-[10px] font-mono text-gray-500">
                <span className="inline-block w-2 h-2 rounded-sm bg-mint" />
                Model
              </span>
              <span className="flex items-center gap-1 text-[10px] font-mono text-gray-500">
                <span className="inline-block w-2 h-2 rounded-sm" style={{ backgroundColor: '#3d00bf' }} />
                Market
              </span>
            </div>
          </div>
        )}

        {/* Advanced metrics */}
        <div>
          <p className="font-mono text-[10px] text-gray-500 uppercase tracking-widest mb-2">
            Advanced Metrics
          </p>
          <div className="grid grid-cols-3 gap-1.5 mb-2">
            <MetricTile
              label="EV Bet"
              value={s.ev_roi !== null ? `${s.ev_roi > 0 ? '+' : ''}${(s.ev_roi * 100).toFixed(1)}%` : '–'}
              valueColor={evColor}
            />
            <MetricTile label="γ Factor" value={s.gamma_factor.toFixed(3)} />
            <MetricTile
              label="Size"
              value={s.size_final !== null ? `$${s.size_final.toFixed(0)}` : '–'}
              valueColor={s.size_final !== null ? 'text-mint' : 'text-gray-500'}
            />
          </div>

          <div className="grid grid-cols-2 gap-x-4 text-[11px] font-mono">
            {[
              { label: 'Kelly', value: s.kelly_fraction !== null ? `${(s.kelly_fraction * 100).toFixed(1)}%` : '–' },
              { label: 'Fee', value: s.fee !== null ? `${(s.fee * 100).toFixed(2)}%` : '–' },
              {
                label: 'EV net',
                value: s.ev_roi_net !== null ? `${s.ev_roi_net > 0 ? '+' : ''}${(s.ev_roi_net * 100).toFixed(1)}%` : '–',
                color: s.ev_roi_net !== null && s.ev_roi_net > 0 ? 'text-mint' : 'text-danger',
              },
              { label: 'Horizon', value: s.horizon_label },
              { label: 'Book', value: s.tradeability.book_ok ? 'OK' : 'Blocked', color: s.tradeability.book_ok ? 'text-mint' : 'text-danger' },
              { label: 'Depth', value: s.tradeability.depth_ok ? 'OK' : 'Thin', color: s.tradeability.depth_ok ? 'text-mint' : 'text-danger' },
              { label: 'Slippage', value: s.tradeability.slippage_ok ? 'OK' : 'High', color: s.tradeability.slippage_ok ? 'text-mint' : 'text-danger' },
              { label: 'Window', value: s.window_status === 'not_started' ? `Starts in ${s.hours_until_start.toFixed(1)}h` : s.window_status },
              { label: 'Quote', value: hasMarketPrice ? formatProbabilityPrice(s.p_market) : 'No executable quote' },
            ].map(({ label, value, color }) => (
              <div key={label} className="flex justify-between py-1.5 border-b border-slate-light">
                <span className="text-gray-500">{label}</span>
                <span className={color ?? 'text-gray-300'}>{value}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Action buttons */}
        <DecisionButtons signal={s} periodLabel={periodLabel} selectedMarket={selectedMarket} />
      </div>
    </div>
  );
}
