import { useMemo, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, PaperTradeSummary } from '../api/client';
import { formatProbabilityPrice } from '../utils/formatters';

type PaperTradeDirection = 'YES' | 'NO';
type PaperTradeStatus = 'open' | 'resolved';
type PaperTradeFillStatus = 'pending' | 'opened' | 'submitted' | 'filled' | 'no_fill';

interface PaperTrade {
  id: string;
  market_id: string;
  event_slug?: string | null;
  bracket: string;
  question?: string;
  period_label?: string;
  actual_bracket?: string | null;
  tweets_so_far?: number | null;
  direction: PaperTradeDirection;
  entry_price: number;
  size: number;
  p_model: number;
  p_final: number | null;
  p_market: number;
  kelly: number | null;
  signal_recorded_at?: string | null;
  quote_snapshot_id?: string | null;
  bankroll_before: number;
  created_at: string;
  status: PaperTradeStatus;
  resolved_yes: boolean | null;
  pnl: number | null;
  manual_opened_at?: string | null;
  manual_submitted_at?: string | null;
  manual_filled_at?: string | null;
  intended_size?: number | null;
  filled_size?: number | null;
  actual_fill_price?: number | null;
  fill_status?: PaperTradeFillStatus;
  fill_failure_reason?: string | null;
}

interface PaperTradeFillUpdate {
  manual_opened_at?: string | null;
  manual_submitted_at?: string | null;
  manual_filled_at?: string | null;
  intended_size?: number | null;
  filled_size?: number | null;
  actual_fill_price?: number | null;
  fill_status?: PaperTradeFillStatus;
  fill_failure_reason?: string | null;
}

interface AutoResolveResult {
  resolved_count: number;
  skipped_count: number;
  voided_count: number;
  results: unknown[];
  debug?: unknown[];
}

type FillActionTone = 'neutral' | 'good' | 'bad';
type FillModalMode = 'filled' | 'no_fill';

type FillActionInput = Pick<
  PaperTrade,
  'fill_status' | 'actual_fill_price' | 'filled_size' | 'manual_filled_at' | 'fill_failure_reason'
>;

interface FillActionState {
  actionRequired: boolean;
  label: string;
  tone: FillActionTone;
}

function money(value: number): string {
  const sign = value > 0 ? '+' : value < 0 ? '-' : '';
  return `${sign}$${Math.abs(value).toFixed(2)}`;
}

function dollars(value: number): string {
  return `$${value.toFixed(2)}`;
}

function price(value: number): string {
  return formatProbabilityPrice(value);
}

function executionPrice(value: number): string {
  return `${(value * 100).toFixed(2)}¢`;
}

function fillEvidenceLabel(trade: PaperTrade): string {
  if (trade.fill_status === 'filled') {
    const fillPrice =
      trade.actual_fill_price === null || trade.actual_fill_price === undefined
        ? 'FILLED'
        : executionPrice(trade.actual_fill_price);
    const fillSize =
      trade.filled_size === null || trade.filled_size === undefined
        ? ''
        : ` / ${dollars(trade.filled_size)}`;
    return `${fillPrice}${fillSize}`;
  }
  if (trade.fill_status === 'no_fill') {
    return trade.fill_failure_reason ? `NO FILL · ${trade.fill_failure_reason}` : 'NO FILL';
  }
  if (trade.fill_status === 'submitted') return 'SUBMITTED';
  if (trade.fill_status === 'opened') return 'OPENED';
  return 'PENDING';
}

export function fillActionState(trade: FillActionInput): FillActionState {
  const status = trade.fill_status ?? 'pending';
  const hasFilledEvidence =
    status === 'filled' &&
    trade.actual_fill_price !== null &&
    trade.actual_fill_price !== undefined &&
    trade.filled_size !== null &&
    trade.filled_size !== undefined &&
    Boolean(trade.manual_filled_at);
  if (hasFilledEvidence) {
    return {
      actionRequired: false,
      label: 'Fill captured',
      tone: 'good',
    };
  }

  const hasNoFillEvidence = status === 'no_fill' && Boolean(trade.fill_failure_reason?.trim());
  if (hasNoFillEvidence) {
    return {
      actionRequired: false,
      label: 'No-fill captured',
      tone: 'neutral',
    };
  }

  return {
    actionRequired: true,
    label: 'Needs fill/no-fill',
    tone: 'bad',
  };
}

function formatCreated(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function pnlClass(value: number | null): string {
  if (value === null || value === 0) return 'text-gray-400';
  return value > 0 ? 'text-mint' : 'text-danger';
}

type PaperTradeResultInput = Pick<PaperTrade, 'pnl' | 'resolved_yes'>;
type ActualBracketInput = Pick<PaperTrade, 'actual_bracket'>;
type ExecutionTradeInput = Pick<
  PaperTrade,
  | 'direction'
  | 'entry_price'
  | 'size'
  | 'p_model'
  | 'p_final'
  | 'p_market'
  | 'kelly'
  | 'bankroll_before'
  | 'tweets_so_far'
>;

interface ExecutionDetails {
  shares: number;
  maxPayout: number;
  maxProfit: number;
  stakePctBankroll: number | null;
  modelEdge: number;
  finalEdge: number;
  directedEdge: number;
}

interface PaperDeskStats {
  openExposure: number;
  openShares: number;
  openMaxPayout: number;
  openMaxProfit: number;
  averageBrier: number | null;
  brierSamples: number;
  averageDirectedEdge: number | null;
  averageKelly: number | null;
  largestStake: number | null;
}

interface DecisionNotes {
  positive: string[];
  cautions: string[];
}

type PaperDeskView = 'overview' | 'positions' | 'why' | 'logs';

type BrierTradeInput = Pick<PaperTrade, 'p_model' | 'p_final' | 'resolved_yes'>;

type PaperDeskTradeInput = Pick<
  PaperTrade,
  | 'status'
  | 'entry_price'
  | 'direction'
  | 'size'
  | 'p_model'
  | 'p_final'
  | 'p_market'
  | 'kelly'
  | 'resolved_yes'
>;

type DecisionNotesInput = ExecutionTradeInput & Pick<PaperTrade, 'status' | 'resolved_yes' | 'pnl'>;

export function resultLabel(trade: PaperTradeResultInput): { label: string; className: string } {
  if (trade.resolved_yes === null) {
    return { label: 'VOID', className: 'text-gray-500' };
  }
  if (trade.pnl !== null && trade.pnl > 0) {
    return { label: 'WIN', className: 'text-mint' };
  }
  return { label: 'LOSS', className: 'text-danger' };
}

export function actualBracketDisplay(trade: ActualBracketInput): {
  label: string;
  className: string;
} {
  if (!trade.actual_bracket) {
    return { label: '—', className: 'text-gray-500' };
  }
  return { label: trade.actual_bracket, className: 'text-gray-300' };
}

export function executionDetails(trade: ExecutionTradeInput): ExecutionDetails {
  const shares = trade.entry_price > 0 ? trade.size / trade.entry_price : 0;
  const maxPayout = shares;
  const finalEdge = (trade.p_final ?? trade.p_model) - trade.p_market;
  const directedEdge = trade.direction === 'NO' ? -finalEdge : finalEdge;
  return {
    shares,
    maxPayout,
    maxProfit: maxPayout - trade.size,
    stakePctBankroll: trade.bankroll_before > 0 ? trade.size / trade.bankroll_before : null,
    modelEdge: trade.p_model - trade.p_market,
    finalEdge,
    directedEdge,
  };
}

function average(values: number[]): number | null {
  if (values.length === 0) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function clampProbability(value: number): number {
  return Math.min(1, Math.max(0, value));
}

export function resolvedBrierScore(trade: BrierTradeInput): number | null {
  if (trade.resolved_yes === null) return null;
  const probability = clampProbability(trade.p_final ?? trade.p_model);
  const outcome = trade.resolved_yes ? 1 : 0;
  return (probability - outcome) ** 2;
}

export function paperDeskStats<T extends PaperDeskTradeInput>(trades: T[]): PaperDeskStats {
  const openTrades = trades.filter((trade) => trade.status === 'open');
  const brierScores = trades
    .map((trade) => resolvedBrierScore(trade))
    .filter((value): value is number => value !== null);
  const directedEdges = trades.map((trade) => {
    const finalEdge = (trade.p_final ?? trade.p_model) - trade.p_market;
    return trade.direction === 'NO' ? -finalEdge : finalEdge;
  });
  const kellyValues = trades
    .map((trade) => trade.kelly)
    .filter((value): value is number => value !== null);
  const stakes = trades.map((trade) => trade.size);

  return {
    openExposure: openTrades.reduce((sum, trade) => sum + trade.size, 0),
    openShares: openTrades.reduce(
      (sum, trade) => sum + (trade.entry_price > 0 ? trade.size / trade.entry_price : 0),
      0
    ),
    openMaxPayout: openTrades.reduce(
      (sum, trade) => sum + (trade.entry_price > 0 ? trade.size / trade.entry_price : 0),
      0
    ),
    openMaxProfit: openTrades.reduce(
      (sum, trade) =>
        sum + (trade.entry_price > 0 ? trade.size / trade.entry_price - trade.size : 0),
      0
    ),
    averageBrier: average(brierScores),
    brierSamples: brierScores.length,
    averageDirectedEdge: average(directedEdges),
    averageKelly: average(kellyValues),
    largestStake: stakes.length ? Math.max(...stakes) : null,
  };
}

export function tradeDecisionNotes(trade: DecisionNotesInput): DecisionNotes {
  const details = executionDetails(trade);
  const positive: string[] = [];
  const cautions: string[] = [];

  if (details.directedEdge > 0) {
    positive.push(`final edge ${signedPct(details.directedEdge)} vs market`);
  } else if (details.directedEdge < 0) {
    cautions.push(`negative directed edge ${signedPct(details.directedEdge)}`);
  } else {
    cautions.push('no directed edge vs market');
  }

  if (trade.kelly !== null && trade.kelly > 0) {
    positive.push(`Kelly ${pct(trade.kelly)} before caps`);
  } else {
    cautions.push('Kelly unavailable or zero');
  }

  if (details.stakePctBankroll !== null) {
    const stakeText = `stake ${pct(details.stakePctBankroll)} of bankroll`;
    if (details.stakePctBankroll <= 0.1) {
      positive.push(stakeText);
    } else {
      cautions.push(stakeText);
    }
  } else {
    cautions.push('bankroll baseline unavailable');
  }

  if (trade.status === 'open') {
    cautions.push('paper mark-to-market not available');
  }

  if (trade.resolved_yes !== null && trade.pnl !== null) {
    const outcome = trade.pnl > 0 ? 'resolved profitable' : 'resolved unprofitable';
    (trade.pnl > 0 ? positive : cautions).push(`${outcome}: ${money(trade.pnl)}`);
  }

  return { positive, cautions };
}

async function getPaperTrades(): Promise<PaperTrade[]> {
  return api.get<PaperTrade[]>('/paper-trades', { status: 'all' });
}

async function getPaperSummary(): Promise<PaperTradeSummary> {
  return api.get<PaperTradeSummary>('/paper-trades/summary');
}

async function resolvePaperTrade(id: string, resolvedYes: boolean): Promise<PaperTrade> {
  return api.post<PaperTrade>(`/paper-trades/${id}/resolve`, { resolved_yes: resolvedYes });
}

async function unresolvePaperTrade(id: string): Promise<PaperTrade> {
  return api.post<PaperTrade>(`/paper-trades/${id}/unresolve`);
}

async function deletePaperTrade(id: string): Promise<{ deleted: boolean; trade_id: string }> {
  return api.delete<{ deleted: boolean; trade_id: string }>(`/paper-trades/${id}`);
}

async function updatePaperTradeFill(id: string, update: PaperTradeFillUpdate): Promise<PaperTrade> {
  return api.patch<PaperTrade>(`/paper-trades/${id}/fill`, update);
}

async function autoResolvePaperTrades(): Promise<AutoResolveResult> {
  return api.post<AutoResolveResult>('/paper-trades/auto-resolve');
}

export function PaperTradingPanel() {
  const queryClient = useQueryClient();
  const [resolveTarget, setResolveTarget] = useState<PaperTrade | null>(null);
  const [autoConfirmOpen, setAutoConfirmOpen] = useState(false);
  const [autoResult, setAutoResult] = useState<AutoResolveResult | null>(null);
  const [showAutoDebug, setShowAutoDebug] = useState(false);
  const [activeView, setActiveView] = useState<PaperDeskView>('overview');
  const [fillTarget, setFillTarget] = useState<{
    trade: PaperTrade;
    mode: FillModalMode;
  } | null>(null);
  const tradesQuery = useQuery({
    queryKey: ['paper-trades'],
    queryFn: getPaperTrades,
    staleTime: 15_000,
  });
  const summaryQuery = useQuery({
    queryKey: ['paper-summary'],
    queryFn: getPaperSummary,
    staleTime: 15_000,
  });
  const invalidatePaperQueries = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['paper-trades'] }),
      queryClient.invalidateQueries({ queryKey: ['paper-summary'] }),
    ]);
  };
  const resolveMutation = useMutation({
    mutationFn: ({ id, resolvedYes }: { id: string; resolvedYes: boolean }) =>
      resolvePaperTrade(id, resolvedYes),
    onSuccess: invalidatePaperQueries,
  });
  const unresolveMutation = useMutation({
    mutationFn: (id: string) => unresolvePaperTrade(id),
    onSuccess: invalidatePaperQueries,
  });
  const deleteMutation = useMutation({
    mutationFn: (id: string) => deletePaperTrade(id),
    onSuccess: invalidatePaperQueries,
  });
  const fillMutation = useMutation({
    mutationFn: ({ id, update }: { id: string; update: PaperTradeFillUpdate }) =>
      updatePaperTradeFill(id, update),
    onSuccess: async () => {
      setFillTarget(null);
      await invalidatePaperQueries();
    },
  });
  const autoResolveMutation = useMutation({
    mutationFn: autoResolvePaperTrades,
    onError: (err) => console.error('Auto-resolve failed:', err),
    onSuccess: (data) => {
      console.info('Auto-resolve:', data);
      setAutoResult(data);
      setShowAutoDebug(false);
      void invalidatePaperQueries();
    },
  });

  const trades = tradesQuery.data ?? [];
  const openTrades = trades.filter((trade) => trade.status === 'open');
  const resolvedTrades = trades.filter((trade) => trade.status === 'resolved');
  const summary = summaryQuery.data;
  const loading = tradesQuery.isLoading || summaryQuery.isLoading;
  const error = tradesQuery.error || summaryQuery.error;
  const stats = useMemo(() => paperDeskStats(trades), [trades]);
  const recentTrades = useMemo(
    () =>
      [...trades].sort(
        (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
      ),
    [trades]
  );

  function handleResolve(trade: PaperTrade) {
    setResolveTarget(trade);
  }

  function submitResolve(resolvedYes: boolean) {
    if (!resolveTarget) return;
    resolveMutation.mutate(
      { id: resolveTarget.id, resolvedYes },
      { onSuccess: () => setResolveTarget(null) }
    );
  }

  function handleUnresolve(id: string) {
    if (!window.confirm('Revert this trade to open?')) return;
    unresolveMutation.mutate(id);
  }

  function handleDelete(trade: PaperTrade) {
    if (!window.confirm('Delete this paper trade?')) return;
    deleteMutation.mutate(trade.id);
  }

  function submitFillEvidence(update: PaperTradeFillUpdate) {
    if (!fillTarget) return;
    fillMutation.mutate({ id: fillTarget.trade.id, update });
  }

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden lg:flex-row">
      <aside className="flex shrink-0 flex-col border-b border-white/[0.08] bg-white/[0.012] lg:w-64 lg:border-b-0 lg:border-r">
        <div className="border-b border-white/[0.08] px-4 py-4">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
            Paper Trading
          </p>
          <div className="mt-1 flex items-center justify-between gap-3">
            <h2 className="text-sm font-semibold text-white">Evidence desk</h2>
            <span className="rounded-pill border border-ultraviolet/40 px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.12em] text-ultraviolet">
              Simulation
            </span>
          </div>
          <button
            type="button"
            onClick={() => setAutoConfirmOpen(true)}
            disabled={autoResolveMutation.isPending}
            className="mt-4 w-full rounded-pill border border-mint-dim px-3 py-2 font-mono text-[10px] font-bold uppercase tracking-[0.14em] text-mint transition-colors hover:border-mint hover:bg-mint/10 disabled:opacity-40"
          >
            {autoResolveMutation.isPending ? 'Resolving...' : 'Auto-resolve all'}
          </button>
        </div>

        <nav className="flex gap-1 overflow-x-auto px-3 py-3 lg:flex-col lg:overflow-visible">
          <PaperNavButton
            label="Overview"
            value={activeView === 'overview'}
            meta={summary ? money(summary.total_pnl) : 'P&L'}
            onClick={() => setActiveView('overview')}
          />
          <PaperNavButton
            label="Positions"
            value={activeView === 'positions'}
            meta={`${openTrades.length} open`}
            onClick={() => setActiveView('positions')}
          />
          <PaperNavButton
            label="Why / Why not"
            value={activeView === 'why'}
            meta={`${recentTrades.length} signals`}
            onClick={() => setActiveView('why')}
          />
          <PaperNavButton
            label="Logs"
            value={activeView === 'logs'}
            meta={autoResult ? 'new run' : `${trades.length} rows`}
            onClick={() => setActiveView('logs')}
          />
        </nav>

        <div className="hidden border-t border-white/[0.08] px-4 py-4 lg:block">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
            Exposure
          </p>
          <p className="mt-1 font-mono text-lg font-bold text-white">
            ${stats.openExposure.toFixed(2)}
          </p>
          <p className="mt-1 font-mono text-[10px] text-gray-500">
            {shares(stats.openShares)} open shares
          </p>
        </div>
      </aside>

      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <div className="shrink-0 border-b border-white/[0.08] px-5 py-4">
          <div className="flex flex-col gap-3 xl:flex-row xl:items-end xl:justify-between">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
                {activeView === 'overview'
                  ? 'Overview'
                  : activeView === 'positions'
                    ? 'Positions'
                    : activeView === 'why'
                      ? 'Decision reasons'
                      : 'Operational logs'}
              </p>
              <h3 className="mt-1 text-lg font-semibold text-white">
                {activeView === 'overview'
                  ? 'Paper evidence overview'
                  : activeView === 'positions'
                    ? 'Open and resolved paper positions'
                    : activeView === 'why'
                      ? 'Why take or skip the setup'
                      : 'Paper trading event log'}
              </h3>
            </div>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              <Metric
                label="Bankroll"
                value={summary ? `$${summary.paper_bankroll.toFixed(2)}` : '...'}
                className="text-ultraviolet"
              />
              <Metric
                label="Total P&L"
                value={summary ? money(summary.total_pnl) : '...'}
                className={summary ? pnlClass(summary.total_pnl) : 'text-gray-400'}
              />
              <Metric
                label="Win Rate"
                value={
                  summary?.win_rate === null || summary?.win_rate === undefined
                    ? '–'
                    : `${(summary.win_rate * 100).toFixed(0)}%`
                }
                className="text-white"
              />
              <Metric
                label="Avg Brier"
                value={stats.averageBrier === null ? '–' : stats.averageBrier.toFixed(3)}
                className={
                  stats.averageBrier === null
                    ? 'text-gray-400'
                    : stats.averageBrier <= 0.2
                      ? 'text-mint'
                      : 'text-danger'
                }
              />
            </div>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {loading && (
            <div className="flex items-center gap-2 font-mono text-xs text-gray-600">
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-mint border-t-transparent" />
              Loading paper trades...
            </div>
          )}

          {error && (
            <div className="rounded-[10px] border border-danger/60 px-3 py-2 font-mono text-xs text-danger">
              Paper trading data failed to load.
            </div>
          )}

          {!loading && !error && (
            <div className="space-y-5">
              {autoResult && (
                <AutoResultBanner
                  result={autoResult}
                  showDebug={showAutoDebug}
                  onToggleDebug={() => setShowAutoDebug((value) => !value)}
                />
              )}

              {activeView === 'overview' && (
                <OverviewView
                  summary={summary}
                  stats={stats}
                  openTrades={openTrades}
                  resolvedTrades={resolvedTrades}
                  recentTrades={recentTrades}
                />
              )}
              {activeView === 'positions' && (
                <PositionsView
                  openTrades={openTrades}
                  resolvedTrades={resolvedTrades}
                  resolvingId={resolveMutation.variables?.id ?? null}
                  fillUpdatingId={fillMutation.variables?.id ?? null}
                  unresolvingId={unresolveMutation.variables ?? null}
                  deletingId={deleteMutation.variables ?? null}
                  onResolve={handleResolve}
                  onMarkFilled={(trade) => setFillTarget({ trade, mode: 'filled' })}
                  onMarkNoFill={(trade) => setFillTarget({ trade, mode: 'no_fill' })}
                  onUnresolve={handleUnresolve}
                  onDelete={handleDelete}
                />
              )}
              {activeView === 'why' && <WhyView trades={recentTrades} />}
              {activeView === 'logs' && <LogsView trades={recentTrades} autoResult={autoResult} />}
            </div>
          )}
        </div>
      </main>

      {resolveTarget && (
        <ResolveModal
          trade={resolveTarget}
          isSaving={resolveMutation.isPending}
          onResolve={submitResolve}
          onCancel={() => setResolveTarget(null)}
        />
      )}
      {fillTarget && (
        <FillEvidenceModal
          trade={fillTarget.trade}
          mode={fillTarget.mode}
          isSaving={fillMutation.isPending}
          onSubmit={submitFillEvidence}
          onCancel={() => setFillTarget(null)}
        />
      )}
      {autoConfirmOpen && (
        <AutoResolveModal
          openCount={openTrades.length}
          isSaving={autoResolveMutation.isPending}
          onConfirm={() => {
            setAutoConfirmOpen(false);
            autoResolveMutation.mutate();
          }}
          onCancel={() => setAutoConfirmOpen(false)}
        />
      )}
    </div>
  );
}

function shares(value: number): string {
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function signedPct(value: number): string {
  const sign = value > 0 ? '+' : value < 0 ? '-' : '';
  return `${sign}${(Math.abs(value) * 100).toFixed(1)}%`;
}

function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function Metric({ label, value, className }: { label: string; value: string; className: string }) {
  return (
    <div className="min-w-[128px] rounded-[12px] bg-slate px-3 py-2">
      <p className="font-mono text-[9px] uppercase tracking-widest text-gray-600">{label}</p>
      <p className={`mt-1 font-mono text-sm font-bold ${className}`}>{value}</p>
    </div>
  );
}

function TradeSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <p className="mb-2 font-mono text-[10px] uppercase tracking-widest text-gray-600">{title}</p>
      {children}
    </section>
  );
}

function PaperNavButton({
  label,
  meta,
  value,
  onClick,
}: {
  label: string;
  meta: string;
  value: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex min-w-[156px] items-center justify-between gap-3 rounded-[8px] border px-3 py-2 text-left transition-colors lg:min-w-0 ${
        value
          ? 'border-mint/40 bg-mint/[0.08] text-white'
          : 'border-transparent text-gray-500 hover:border-white/[0.08] hover:bg-white/[0.03] hover:text-gray-200'
      }`}
    >
      <span className="text-xs font-medium">{label}</span>
      <span className="font-mono text-[10px] uppercase tracking-[0.12em]">{meta}</span>
    </button>
  );
}

function AutoResultBanner({
  result,
  showDebug,
  onToggleDebug,
}: {
  result: AutoResolveResult;
  showDebug: boolean;
  onToggleDebug: () => void;
}) {
  return (
    <div className="rounded-[10px] border border-slate-light bg-slate/40 px-3 py-2 font-mono text-xs text-gray-300">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>
          Auto-resolve: {result.resolved_count} resolved, {result.skipped_count} skipped,{' '}
          {result.voided_count} voided
        </span>
        {result.debug && result.debug.length > 0 && (
          <button
            type="button"
            onClick={onToggleDebug}
            className="text-[10px] uppercase tracking-wider text-mint"
          >
            {showDebug ? 'Hide debug' : 'Show debug'}
          </button>
        )}
      </div>
      {showDebug && result.debug && (
        <pre className="mt-2 max-h-44 overflow-auto whitespace-pre-wrap rounded-[8px] bg-canvas p-2 text-[10px] text-gray-500">
          {JSON.stringify(result.debug, null, 2)}
        </pre>
      )}
    </div>
  );
}

function OverviewView({
  summary,
  stats,
  openTrades,
  resolvedTrades,
  recentTrades,
}: {
  summary: PaperTradeSummary | undefined;
  stats: PaperDeskStats;
  openTrades: PaperTrade[];
  resolvedTrades: PaperTrade[];
  recentTrades: PaperTrade[];
}) {
  const openStakes = summary?.open_stakes ?? stats.openExposure;
  const bankrollDelta = summary?.bankroll_delta ?? null;
  const expectedBankroll = summary?.expected_bankroll ?? null;
  const recent = recentTrades.slice(0, 5);

  return (
    <div className="space-y-5">
      <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4">
        <Metric label="Open Stakes" value={dollars(openStakes)} className="text-white" />
        <Metric
          label="Max Open Profit"
          value={money(stats.openMaxProfit)}
          className={stats.openMaxProfit > 0 ? 'text-mint' : 'text-gray-400'}
        />
        <Metric
          label="Expected Bankroll"
          value={expectedBankroll === null ? '–' : dollars(expectedBankroll)}
          className="text-ultraviolet"
        />
        <Metric
          label="Bankroll Delta"
          value={bankrollDelta === null ? '–' : money(bankrollDelta)}
          className={bankrollDelta === null ? 'text-gray-400' : pnlClass(bankrollDelta)}
        />
      </div>

      <div className="grid gap-5 xl:grid-cols-[1fr_1fr]">
        <section className="rounded-[10px] border border-white/[0.08] bg-white/[0.02]">
          <div className="border-b border-white/[0.08] px-4 py-3">
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
              Evidence scorecard
            </p>
          </div>
          <div className="grid gap-px bg-white/[0.06] md:grid-cols-2">
            <ScoreRow label="Open positions" value={String(openTrades.length)} />
            <ScoreRow label="Resolved positions" value={String(resolvedTrades.length)} />
            <ScoreRow
              label="Resolved Brier"
              value={
                stats.averageBrier === null
                  ? '–'
                  : `${stats.averageBrier.toFixed(3)} / ${stats.brierSamples} samples`
              }
            />
            <ScoreRow
              label="Avg directed edge"
              value={
                stats.averageDirectedEdge === null ? '–' : signedPct(stats.averageDirectedEdge)
              }
              tone={
                stats.averageDirectedEdge === null
                  ? 'neutral'
                  : stats.averageDirectedEdge >= 0
                    ? 'good'
                    : 'bad'
              }
            />
            <ScoreRow
              label="Avg Kelly"
              value={stats.averageKelly === null ? '–' : pct(stats.averageKelly)}
            />
            <ScoreRow
              label="Largest stake"
              value={stats.largestStake === null ? '–' : dollars(stats.largestStake)}
            />
          </div>
        </section>

        <section className="rounded-[10px] border border-white/[0.08] bg-white/[0.02]">
          <div className="border-b border-white/[0.08] px-4 py-3">
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
              Latest activity
            </p>
          </div>
          <div className="divide-y divide-white/[0.06]">
            {recent.length === 0 ? (
              <div className="px-4 py-5 font-mono text-xs text-gray-600">No paper activity</div>
            ) : (
              recent.map((trade) => <TradeLogRow key={trade.id} trade={trade} compact />)
            )}
          </div>
        </section>
      </div>

      {summary && !summary.bankroll_reconciled && (
        <div className="rounded-[10px] border border-danger/50 bg-danger/[0.06] px-4 py-3 font-mono text-xs text-danger">
          Bankroll reconciliation is off by {money(summary.bankroll_delta)}.
        </div>
      )}
    </div>
  );
}

function ScoreRow({
  label,
  value,
  tone = 'neutral',
}: {
  label: string;
  value: string;
  tone?: 'neutral' | 'good' | 'bad';
}) {
  const valueClass = tone === 'good' ? 'text-mint' : tone === 'bad' ? 'text-danger' : 'text-white';
  return (
    <div className="bg-canvas px-4 py-3">
      <p className="font-mono text-[9px] uppercase tracking-[0.16em] text-gray-600">{label}</p>
      <p className={`mt-1 font-mono text-sm font-bold ${valueClass}`}>{value}</p>
    </div>
  );
}

function PositionsView({
  openTrades,
  resolvedTrades,
  resolvingId,
  fillUpdatingId,
  unresolvingId,
  deletingId,
  onResolve,
  onMarkFilled,
  onMarkNoFill,
  onUnresolve,
  onDelete,
}: {
  openTrades: PaperTrade[];
  resolvedTrades: PaperTrade[];
  resolvingId: string | null;
  fillUpdatingId: string | null;
  unresolvingId: string | null;
  deletingId: string | null;
  onResolve: (trade: PaperTrade) => void;
  onMarkFilled: (trade: PaperTrade) => void;
  onMarkNoFill: (trade: PaperTrade) => void;
  onUnresolve: (id: string) => void;
  onDelete: (trade: PaperTrade) => void;
}) {
  return (
    <div className="space-y-6">
      <TradeSection title={`Open Positions (${openTrades.length})`}>
        <OpenTradesTable
          trades={openTrades}
          resolvingId={resolvingId}
          fillUpdatingId={fillUpdatingId}
          deletingId={deletingId}
          onResolve={onResolve}
          onMarkFilled={onMarkFilled}
          onMarkNoFill={onMarkNoFill}
          onDelete={onDelete}
        />
      </TradeSection>

      <TradeSection title={`Resolved Positions (${resolvedTrades.length})`}>
        <ResolvedTradesTable
          trades={resolvedTrades}
          unresolvingId={unresolvingId}
          deletingId={deletingId}
          onUnresolve={onUnresolve}
          onDelete={onDelete}
        />
      </TradeSection>
    </div>
  );
}

function WhyView({ trades }: { trades: PaperTrade[] }) {
  const reviewTrades = trades.slice(0, 8);
  if (reviewTrades.length === 0) {
    return <EmptyTable message="No paper trades to analyze" />;
  }

  return (
    <div className="grid gap-3 xl:grid-cols-2">
      {reviewTrades.map((trade) => {
        const notes = tradeDecisionNotes(trade);
        const details = executionDetails(trade);
        return (
          <section
            key={trade.id}
            className="rounded-[10px] border border-white/[0.08] bg-white/[0.02] px-4 py-3"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-gray-600">
                  {trade.period_label || 'Unknown period'}
                </p>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm font-bold text-white">{trade.bracket}</span>
                  <DirectionBadge direction={trade.direction} />
                  <span className="font-mono text-[10px] text-gray-500">
                    {formatCreated(trade.created_at)}
                  </span>
                </div>
              </div>
              <div className="text-right font-mono">
                <p className={details.directedEdge >= 0 ? 'text-mint' : 'text-danger'}>
                  {signedPct(details.directedEdge)}
                </p>
                <p className="text-[10px] text-gray-600">directed edge</p>
              </div>
            </div>

            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <ReasonList title="Why take" items={notes.positive} tone="good" />
              <ReasonList title="Why not" items={notes.cautions} tone="bad" />
            </div>
          </section>
        );
      })}
    </div>
  );
}

function ReasonList({
  title,
  items,
  tone,
}: {
  title: string;
  items: string[];
  tone: 'good' | 'bad';
}) {
  return (
    <div>
      <p
        className={`mb-2 font-mono text-[10px] uppercase tracking-[0.16em] ${
          tone === 'good' ? 'text-mint' : 'text-danger'
        }`}
      >
        {title}
      </p>
      <div className="space-y-1.5">
        {items.length === 0 ? (
          <p className="font-mono text-xs text-gray-600">–</p>
        ) : (
          items.map((item) => (
            <p key={item} className="font-mono text-xs leading-5 text-gray-300">
              {item}
            </p>
          ))
        )}
      </div>
    </div>
  );
}

function LogsView({
  trades,
  autoResult,
}: {
  trades: PaperTrade[];
  autoResult: AutoResolveResult | null;
}) {
  const rows = trades.slice(0, 14);

  return (
    <div className="space-y-4">
      {autoResult && (
        <section className="rounded-[10px] border border-white/[0.08] bg-white/[0.02] px-4 py-3">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
            Last auto-resolve run
          </p>
          <div className="mt-3 grid gap-2 md:grid-cols-3">
            <Metric
              label="Resolved"
              value={String(autoResult.resolved_count)}
              className="text-mint"
            />
            <Metric
              label="Skipped"
              value={String(autoResult.skipped_count)}
              className="text-white"
            />
            <Metric
              label="Voided"
              value={String(autoResult.voided_count)}
              className="text-danger"
            />
          </div>
        </section>
      )}

      <section className="rounded-[10px] border border-white/[0.08] bg-white/[0.02]">
        <div className="border-b border-white/[0.08] px-4 py-3">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
            Position log
          </p>
        </div>
        <div className="divide-y divide-white/[0.06]">
          {rows.length === 0 ? (
            <div className="px-4 py-5 font-mono text-xs text-gray-600">No log rows</div>
          ) : (
            rows.map((trade) => <TradeLogRow key={trade.id} trade={trade} />)
          )}
        </div>
      </section>
    </div>
  );
}

function TradeLogRow({ trade, compact = false }: { trade: PaperTrade; compact?: boolean }) {
  const result = trade.status === 'resolved' ? resultLabel(trade).label : 'OPEN';
  const details = executionDetails(trade);
  const fillEvidence = fillEvidenceLabel(trade);
  return (
    <div className={`grid gap-3 px-4 ${compact ? 'py-3' : 'py-3.5'} md:grid-cols-[1fr_auto]`}>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs font-bold text-white">{trade.bracket}</span>
          <DirectionBadge direction={trade.direction} />
          <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-gray-500">
            {result}
          </span>
        </div>
        <p className="mt-1 truncate font-mono text-[10px] text-gray-500">
          {trade.period_label || 'Unknown period'} · {formatCreated(trade.created_at)}
        </p>
      </div>
      <div className="grid grid-cols-4 gap-4 text-right font-mono text-[10px]">
        <div>
          <p className="text-gray-600">Entry</p>
          <p className="text-white">{executionPrice(trade.entry_price)}</p>
        </div>
        <div>
          <p className="text-gray-600">Stake</p>
          <p className="text-white">{dollars(trade.size)}</p>
        </div>
        <div>
          <p className="text-gray-600">Edge</p>
          <p className={details.directedEdge >= 0 ? 'text-mint' : 'text-danger'}>
            {signedPct(details.directedEdge)}
          </p>
        </div>
        <div className="max-w-[140px]">
          <p className="text-gray-600">Fill</p>
          <p
            className={
              trade.fill_status === 'no_fill' ? 'truncate text-danger' : 'truncate text-white'
            }
          >
            {fillEvidence}
          </p>
        </div>
      </div>
    </div>
  );
}

function OpenTradesTable({
  trades,
  resolvingId,
  fillUpdatingId,
  deletingId,
  onResolve,
  onMarkFilled,
  onMarkNoFill,
  onDelete,
}: {
  trades: PaperTrade[];
  resolvingId: string | null;
  fillUpdatingId: string | null;
  deletingId: string | null;
  onResolve: (trade: PaperTrade) => void;
  onMarkFilled: (trade: PaperTrade) => void;
  onMarkNoFill: (trade: PaperTrade) => void;
  onDelete: (trade: PaperTrade) => void;
}) {
  if (trades.length === 0) {
    return <EmptyTable message="No open paper positions" />;
  }

  return (
    <div className="overflow-x-auto rounded-[12px] border border-slate-light">
      <table className="w-full min-w-[1060px] text-xs font-mono">
        <thead>
          <tr className="bg-slate text-gray-600 uppercase tracking-wider">
            <th className="px-3 py-2 text-left">Market</th>
            <th className="px-3 py-2 text-left">Bracket</th>
            <th className="px-3 py-2 text-left">Direction</th>
            <th className="px-3 py-2 text-right">Execution</th>
            <th className="px-3 py-2 text-right">Payout</th>
            <th className="px-3 py-2 text-right">Signal</th>
            <th className="px-3 py-2 text-left">Created</th>
            <th className="px-3 py-2 text-right">Actions</th>
          </tr>
        </thead>
        <tbody>
          {trades.map((trade) => {
            const fillState = fillActionState(trade);
            return (
              <tr key={trade.id} className="border-t border-slate-light text-gray-300">
                <td className="px-3 py-2 text-gray-400">{trade.period_label || '—'}</td>
                <td className="px-3 py-2">
                  <div className="text-white">{trade.bracket}</div>
                  <div className="mt-0.5 max-w-[240px] truncate text-[10px] text-gray-500">
                    {trade.question ? trade.question.slice(0, 40) : '—'}
                  </div>
                </td>
                <td className="px-3 py-2">
                  <DirectionBadge direction={trade.direction} />
                </td>
                <td className="px-3 py-2 text-right">
                  <ExecutionCell trade={trade} />
                </td>
                <td className="px-3 py-2 text-right">
                  <PayoutCell trade={trade} />
                </td>
                <td className="px-3 py-2 text-right">
                  <SignalCell trade={trade} />
                </td>
                <td className="px-3 py-2 text-gray-500">{formatCreated(trade.created_at)}</td>
                <td className="px-3 py-2 text-right">
                  <div className="flex flex-wrap justify-end gap-2">
                    {fillState.actionRequired ? (
                      <>
                        <button
                          type="button"
                          onClick={() => onMarkFilled(trade)}
                          disabled={fillUpdatingId === trade.id}
                          className="rounded-pill border border-mint-dim px-3 py-1 text-[10px] font-bold uppercase tracking-wider text-mint transition-colors hover:border-mint hover:bg-mint/10 disabled:opacity-40"
                        >
                          {fillUpdatingId === trade.id ? 'Saving' : 'Fill'}
                        </button>
                        <button
                          type="button"
                          onClick={() => onMarkNoFill(trade)}
                          disabled={fillUpdatingId === trade.id}
                          className="rounded-pill border border-danger/60 px-3 py-1 text-[10px] font-bold uppercase tracking-wider text-danger transition-colors hover:bg-danger/10 disabled:opacity-40"
                        >
                          No fill
                        </button>
                      </>
                    ) : (
                      <span
                        className={`rounded-pill border px-3 py-1 text-[10px] font-bold uppercase tracking-wider ${
                          fillState.tone === 'good'
                            ? 'border-mint-dim text-mint'
                            : 'border-slate-light text-gray-400'
                        }`}
                      >
                        {fillState.label}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => onResolve(trade)}
                      disabled={resolvingId === trade.id}
                      className="rounded-pill border border-ultraviolet px-3 py-1 text-[10px] font-bold uppercase tracking-wider text-white transition-colors hover:bg-ultraviolet disabled:opacity-40"
                    >
                      {resolvingId === trade.id ? 'Saving' : 'Resolve'}
                    </button>
                    <button
                      type="button"
                      aria-label="Delete paper trade"
                      title="Delete"
                      onClick={() => onDelete(trade)}
                      disabled={deletingId === trade.id}
                      className="h-6 w-6 rounded-full border border-danger/70 text-[12px] font-bold leading-none text-danger transition-colors hover:bg-danger hover:text-white disabled:opacity-40"
                    >
                      {deletingId === trade.id ? '...' : '✕'}
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ResolvedTradesTable({
  trades,
  unresolvingId,
  deletingId,
  onUnresolve,
  onDelete,
}: {
  trades: PaperTrade[];
  unresolvingId: string | null;
  deletingId: string | null;
  onUnresolve: (id: string) => void;
  onDelete: (trade: PaperTrade) => void;
}) {
  if (trades.length === 0) {
    return <EmptyTable message="No resolved paper positions" />;
  }

  return (
    <div className="overflow-x-auto rounded-[12px] border border-slate-light">
      <table className="w-full min-w-[1120px] text-xs font-mono">
        <thead>
          <tr className="bg-slate text-gray-600 uppercase tracking-wider">
            <th className="px-3 py-2 text-left">Market</th>
            <th className="px-3 py-2 text-left">Bracket</th>
            <th className="px-3 py-2 text-left">Direction</th>
            <th className="px-3 py-2 text-right">Execution</th>
            <th className="px-3 py-2 text-right">Payout</th>
            <th className="px-3 py-2 text-right">Signal</th>
            <th className="px-3 py-2 text-right">P&L</th>
            <th className="px-3 py-2 text-right">Actual bracket</th>
            <th className="px-3 py-2 text-right">Result</th>
            <th className="px-3 py-2 text-right">Actions</th>
          </tr>
        </thead>
        <tbody>
          {trades.map((trade) => (
            <tr key={trade.id} className="border-t border-slate-light text-gray-300">
              <td className="px-3 py-2 text-gray-400">{trade.period_label || '—'}</td>
              <td className="px-3 py-2">
                <div className="text-white">{trade.bracket}</div>
                <div className="mt-0.5 max-w-[240px] truncate text-[10px] text-gray-500">
                  {trade.question ? trade.question.slice(0, 40) : '—'}
                </div>
              </td>
              <td className="px-3 py-2">
                <DirectionBadge direction={trade.direction} />
              </td>
              <td className="px-3 py-2 text-right">
                <ExecutionCell trade={trade} />
              </td>
              <td className="px-3 py-2 text-right">
                <PayoutCell trade={trade} />
              </td>
              <td className="px-3 py-2 text-right">
                <SignalCell trade={trade} />
              </td>
              <td className={`px-3 py-2 text-right font-bold ${pnlClass(trade.pnl)}`}>
                {trade.pnl === null ? '–' : money(trade.pnl)}
              </td>
              <td className="px-3 py-2 text-right font-mono text-xs">
                <ActualBracketText trade={trade} />
              </td>
              <td className="px-3 py-2 text-right text-base leading-none">
                <span
                  className={`font-mono text-[10px] font-bold uppercase tracking-wider ${resultLabel(trade).className}`}
                >
                  {resultLabel(trade).label}
                </span>
              </td>
              <td className="px-3 py-2 text-right">
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => onUnresolve(trade.id)}
                    disabled={unresolvingId === trade.id}
                    className="rounded-pill border border-slate-light px-3 py-1 text-[10px] font-bold uppercase tracking-wider text-gray-300 transition-colors hover:border-gray-400 hover:text-white disabled:opacity-40"
                  >
                    {unresolvingId === trade.id ? 'Saving' : '↩ Undo'}
                  </button>
                  <button
                    type="button"
                    aria-label="Delete paper trade"
                    title="Delete"
                    onClick={() => onDelete(trade)}
                    disabled={deletingId === trade.id}
                    className="h-6 w-6 rounded-full border border-danger/70 text-[12px] font-bold leading-none text-danger transition-colors hover:bg-danger hover:text-white disabled:opacity-40"
                  >
                    {deletingId === trade.id ? '...' : '✕'}
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ExecutionCell({ trade }: { trade: ExecutionTradeInput }) {
  const details = executionDetails(trade);
  return (
    <div className="space-y-0.5">
      <div className="text-white">
        {shares(details.shares)} sh @ {executionPrice(trade.entry_price)}
      </div>
      <div className="text-[10px] text-gray-500">
        stake ${trade.size.toFixed(2)}
        {details.stakePctBankroll !== null && ` · ${pct(details.stakePctBankroll)} bankroll`}
      </div>
    </div>
  );
}

function PayoutCell({ trade }: { trade: ExecutionTradeInput }) {
  const details = executionDetails(trade);
  return (
    <div className="space-y-0.5">
      <div className="text-white">${details.maxPayout.toFixed(2)} max payout</div>
      <div className="text-[10px] text-mint">{money(details.maxProfit)} max profit</div>
    </div>
  );
}

function SignalCell({ trade }: { trade: ExecutionTradeInput }) {
  const details = executionDetails(trade);
  return (
    <div className="space-y-0.5 text-[10px]">
      <div className="text-gray-300">
        model {price(trade.p_model)} / market {price(trade.p_market)}
      </div>
      <div className={details.finalEdge >= 0 ? 'text-mint' : 'text-danger'}>
        final edge {signedPct(details.finalEdge)}
      </div>
      <div className="text-gray-600">
        kelly {trade.kelly === null ? '–' : signedPct(trade.kelly)}
        {trade.tweets_so_far !== null && trade.tweets_so_far !== undefined
          ? ` · ${trade.tweets_so_far} tweets`
          : ''}
      </div>
    </div>
  );
}

function ActualBracketText({ trade }: { trade: ActualBracketInput }) {
  const actual = actualBracketDisplay(trade);
  return <span className={actual.className}>{actual.label}</span>;
}

function DirectionBadge({ direction }: { direction: PaperTradeDirection }) {
  const className = direction === 'YES' ? 'bg-mint text-canvas' : 'bg-danger text-white';
  return (
    <span className={`rounded-pill px-2 py-0.5 text-[10px] font-bold ${className}`}>
      {direction}
    </span>
  );
}

function localDateTimeValue(value?: string | null): string {
  const date = value ? new Date(value) : new Date();
  const safeDate = Number.isNaN(date.getTime()) ? new Date() : date;
  const offsetMs = safeDate.getTimezoneOffset() * 60_000;
  return new Date(safeDate.getTime() - offsetMs).toISOString().slice(0, 16);
}

function localDateTimeToIso(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? new Date().toISOString() : date.toISOString();
}

function FillEvidenceModal({
  trade,
  mode,
  isSaving,
  onSubmit,
  onCancel,
}: {
  trade: PaperTrade;
  mode: FillModalMode;
  isSaving: boolean;
  onSubmit: (update: PaperTradeFillUpdate) => void;
  onCancel: () => void;
}) {
  const [actualFillPrice, setActualFillPrice] = useState(
    String(trade.actual_fill_price ?? trade.entry_price)
  );
  const [filledSize, setFilledSize] = useState(String(trade.filled_size ?? trade.size));
  const [submittedAt, setSubmittedAt] = useState(
    localDateTimeValue(trade.manual_submitted_at ?? trade.created_at)
  );
  const [filledAt, setFilledAt] = useState(localDateTimeValue(trade.manual_filled_at));
  const [reason, setReason] = useState(trade.fill_failure_reason ?? '');
  const [error, setError] = useState<string | null>(null);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    if (mode === 'no_fill') {
      const trimmedReason = reason.trim();
      if (!trimmedReason) {
        setError('No-fill reason is required.');
        return;
      }
      onSubmit({
        fill_status: 'no_fill',
        fill_failure_reason: trimmedReason,
      });
      return;
    }

    const fillPrice = Number(actualFillPrice);
    const size = Number(filledSize);
    if (!Number.isFinite(fillPrice) || fillPrice <= 0 || fillPrice >= 1) {
      setError('Fill price must be between 0 and 1.');
      return;
    }
    if (!Number.isFinite(size) || size <= 0) {
      setError('Filled size must be positive.');
      return;
    }
    if (!submittedAt || !filledAt) {
      setError('Submitted and filled timestamps are required.');
      return;
    }

    onSubmit({
      manual_opened_at: trade.manual_opened_at ?? trade.created_at,
      manual_submitted_at: localDateTimeToIso(submittedAt),
      manual_filled_at: localDateTimeToIso(filledAt),
      intended_size: trade.intended_size ?? trade.size,
      filled_size: size,
      actual_fill_price: fillPrice,
      fill_status: 'filled',
      fill_failure_reason: null,
    });
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-md rounded-[12px] border border-slate-light bg-canvas p-4 shadow-xl"
      >
        <p className="font-mono text-[10px] uppercase tracking-widest text-gray-600">
          Fill Evidence
        </p>
        <p className="mt-2 font-mono text-sm font-bold text-white">
          {mode === 'filled' ? 'Mark filled' : 'Mark no fill'} · {trade.bracket}
        </p>
        <p className="mt-1 font-mono text-xs text-gray-500">
          {trade.period_label || 'Unknown period'}
        </p>

        {mode === 'filled' ? (
          <div className="mt-4 grid gap-3">
            <label className="grid gap-1 font-mono text-[10px] uppercase tracking-[0.12em] text-gray-500">
              Actual fill price
              <input
                type="number"
                min="0.01"
                max="0.99"
                step="0.01"
                value={actualFillPrice}
                onChange={(event) => setActualFillPrice(event.target.value)}
                disabled={isSaving}
                className="rounded-[8px] border border-slate-light bg-slate px-3 py-2 text-xs text-white outline-none focus:border-mint"
              />
            </label>
            <label className="grid gap-1 font-mono text-[10px] uppercase tracking-[0.12em] text-gray-500">
              Filled size
              <input
                type="number"
                min="0.01"
                step="0.01"
                value={filledSize}
                onChange={(event) => setFilledSize(event.target.value)}
                disabled={isSaving}
                className="rounded-[8px] border border-slate-light bg-slate px-3 py-2 text-xs text-white outline-none focus:border-mint"
              />
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="grid gap-1 font-mono text-[10px] uppercase tracking-[0.12em] text-gray-500">
                Submitted at
                <input
                  type="datetime-local"
                  value={submittedAt}
                  onChange={(event) => setSubmittedAt(event.target.value)}
                  disabled={isSaving}
                  className="rounded-[8px] border border-slate-light bg-slate px-3 py-2 text-xs text-white outline-none focus:border-mint"
                />
              </label>
              <label className="grid gap-1 font-mono text-[10px] uppercase tracking-[0.12em] text-gray-500">
                Filled at
                <input
                  type="datetime-local"
                  value={filledAt}
                  onChange={(event) => setFilledAt(event.target.value)}
                  disabled={isSaving}
                  className="rounded-[8px] border border-slate-light bg-slate px-3 py-2 text-xs text-white outline-none focus:border-mint"
                />
              </label>
            </div>
          </div>
        ) : (
          <label className="mt-4 grid gap-1 font-mono text-[10px] uppercase tracking-[0.12em] text-gray-500">
            No-fill reason
            <textarea
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              disabled={isSaving}
              rows={3}
              className="resize-none rounded-[8px] border border-slate-light bg-slate px-3 py-2 text-xs normal-case tracking-normal text-white outline-none focus:border-danger"
            />
          </label>
        )}

        {error && <p className="mt-3 font-mono text-xs text-danger">{error}</p>}

        <div className="mt-4 flex gap-2">
          <button
            type="submit"
            disabled={isSaving}
            className="flex-1 rounded-pill bg-mint px-3 py-2 font-mono text-xs font-bold uppercase tracking-wider text-canvas disabled:opacity-40"
          >
            {isSaving ? 'Saving' : 'Save'}
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSaving}
            className="flex-1 rounded-pill border border-slate-light px-3 py-2 font-mono text-xs font-bold uppercase tracking-wider text-gray-300 disabled:opacity-40"
          >
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}

function ResolveModal({
  trade,
  isSaving,
  onResolve,
  onCancel,
}: {
  trade: PaperTrade;
  isSaving: boolean;
  onResolve: (resolvedYes: boolean) => void;
  onCancel: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
      <div className="w-full max-w-sm rounded-[12px] border border-slate-light bg-canvas p-4 shadow-xl">
        <p className="font-mono text-[10px] uppercase tracking-widest text-gray-600">
          Resolve Paper Trade
        </p>
        <p className="mt-2 font-mono text-sm font-bold text-white">
          Did {trade.bracket} resolve YES or NO?
        </p>
        <p className="mt-1 font-mono text-xs text-gray-500">
          Cancel closes this dialog without saving.
        </p>
        <div className="mt-4 flex gap-2">
          <button
            type="button"
            onClick={() => onResolve(true)}
            disabled={isSaving}
            className="flex-1 rounded-pill bg-mint px-3 py-2 font-mono text-xs font-bold uppercase tracking-wider text-canvas disabled:opacity-40"
          >
            YES
          </button>
          <button
            type="button"
            onClick={() => onResolve(false)}
            disabled={isSaving}
            className="flex-1 rounded-pill bg-danger px-3 py-2 font-mono text-xs font-bold uppercase tracking-wider text-white disabled:opacity-40"
          >
            NO
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSaving}
            className="flex-1 rounded-pill border border-slate-light px-3 py-2 font-mono text-xs font-bold uppercase tracking-wider text-gray-300 disabled:opacity-40"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}

function AutoResolveModal({
  openCount,
  isSaving,
  onConfirm,
  onCancel,
}: {
  openCount: number;
  isSaving: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
      <div className="w-full max-w-sm rounded-[12px] border border-slate-light bg-canvas p-4 shadow-xl">
        <p className="font-mono text-[10px] uppercase tracking-widest text-gray-600">
          Auto-Resolve All
        </p>
        <p className="mt-2 font-mono text-sm font-bold text-white">
          Check {openCount} open paper positions?
        </p>
        <p className="mt-1 font-mono text-xs text-gray-500">
          The backend may resolve, skip, or void each position based on market state.
        </p>
        <div className="mt-4 flex gap-2">
          <button
            type="button"
            onClick={onConfirm}
            disabled={isSaving || openCount === 0}
            className="flex-1 rounded-pill bg-mint px-3 py-2 font-mono text-xs font-bold uppercase tracking-wider text-canvas disabled:opacity-40"
          >
            Run
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSaving}
            className="flex-1 rounded-pill border border-slate-light px-3 py-2 font-mono text-xs font-bold uppercase tracking-wider text-gray-300 disabled:opacity-40"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}

function EmptyTable({ message }: { message: string }) {
  return (
    <div className="rounded-[12px] border border-slate-light px-3 py-6 text-center font-mono text-xs text-gray-600">
      {message}
    </div>
  );
}
