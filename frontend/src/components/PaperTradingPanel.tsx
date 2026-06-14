import { useState } from 'react';
import type { ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, PaperTradeSummary } from '../api/client';
import { formatProbabilityPrice } from '../utils/formatters';

type PaperTradeDirection = 'YES' | 'NO';
type PaperTradeStatus = 'open' | 'resolved';

interface PaperTrade {
  id: string;
  market_id: string;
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
  bankroll_before: number;
  created_at: string;
  status: PaperTradeStatus;
  resolved_yes: boolean | null;
  pnl: number | null;
}

interface AutoResolveResult {
  resolved_count: number;
  skipped_count: number;
  voided_count: number;
  results: unknown[];
  debug?: unknown[];
}

function money(value: number): string {
  const sign = value > 0 ? '+' : value < 0 ? '-' : '';
  return `${sign}$${Math.abs(value).toFixed(2)}`;
}

function price(value: number): string {
  return formatProbabilityPrice(value);
}

function executionPrice(value: number): string {
  return `${(value * 100).toFixed(2)}¢`;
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
type ExecutionBucketInput = Pick<PaperTrade, 'direction' | 'entry_price' | 'size' | 'status'>;

interface ExecutionDetails {
  shares: number;
  maxPayout: number;
  maxProfit: number;
  stakePctBankroll: number | null;
  modelEdge: number;
  finalEdge: number;
}

interface ExecutionBucket {
  key: string;
  direction: PaperTradeDirection;
  entryPrice: number;
  tradeCount: number;
  openCount: number;
  resolvedCount: number;
  totalStake: number;
  totalShares: number;
  totalMaxPayout: number;
  totalMaxProfit: number;
}

export function resultLabel(trade: PaperTradeResultInput): { label: string; className: string } {
  if (trade.resolved_yes === null) {
    return { label: 'VOID', className: 'text-gray-500' };
  }
  if (trade.pnl !== null && trade.pnl > 0) {
    return { label: 'WIN', className: 'text-mint' };
  }
  return { label: 'LOSS', className: 'text-danger' };
}

export function actualBracketDisplay(trade: ActualBracketInput): { label: string; className: string } {
  if (!trade.actual_bracket) {
    return { label: '—', className: 'text-gray-500' };
  }
  return { label: trade.actual_bracket, className: 'text-gray-300' };
}

export function executionDetails(trade: ExecutionTradeInput): ExecutionDetails {
  const shares = trade.size / trade.entry_price;
  const maxPayout = shares;
  return {
    shares,
    maxPayout,
    maxProfit: maxPayout - trade.size,
    stakePctBankroll: trade.bankroll_before > 0 ? trade.size / trade.bankroll_before : null,
    modelEdge: trade.p_model - trade.p_market,
    finalEdge: (trade.p_final ?? trade.p_model) - trade.p_market,
  };
}

export function executionBuckets(trades: ExecutionBucketInput[]): ExecutionBucket[] {
  const buckets = new Map<string, ExecutionBucket>();

  for (const trade of trades) {
    const entryPrice = Number(trade.entry_price.toFixed(4));
    const key = `${trade.direction}:${entryPrice.toFixed(4)}`;
    const shares = trade.size / trade.entry_price;
    const existing = buckets.get(key) ?? {
      key,
      direction: trade.direction,
      entryPrice,
      tradeCount: 0,
      openCount: 0,
      resolvedCount: 0,
      totalStake: 0,
      totalShares: 0,
      totalMaxPayout: 0,
      totalMaxProfit: 0,
    };

    existing.tradeCount += 1;
    existing.openCount += trade.status === 'open' ? 1 : 0;
    existing.resolvedCount += trade.status === 'resolved' ? 1 : 0;
    existing.totalStake += trade.size;
    existing.totalShares += shares;
    existing.totalMaxPayout += shares;
    existing.totalMaxProfit += shares - trade.size;
    buckets.set(key, existing);
  }

  return Array.from(buckets.values()).sort((a, b) => {
    if (a.direction !== b.direction) return a.direction === 'YES' ? -1 : 1;
    return a.entryPrice - b.entryPrice;
  });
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

async function autoResolvePaperTrades(): Promise<AutoResolveResult> {
  return api.post<AutoResolveResult>('/paper-trades/auto-resolve');
}

export function PaperTradingPanel() {
  const queryClient = useQueryClient();
  const [resolveTarget, setResolveTarget] = useState<PaperTrade | null>(null);
  const [autoConfirmOpen, setAutoConfirmOpen] = useState(false);
  const [autoResult, setAutoResult] = useState<AutoResolveResult | null>(null);
  const [showAutoDebug, setShowAutoDebug] = useState(false);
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
  const executionStats = executionBuckets(trades);
  const summary = summaryQuery.data;
  const loading = tradesQuery.isLoading || summaryQuery.isLoading;
  const error = tradesQuery.error || summaryQuery.error;

  function handleResolve(trade: PaperTrade) {
    setResolveTarget(trade);
  }

  function submitResolve(resolvedYes: boolean) {
    if (!resolveTarget) return;
    resolveMutation.mutate(
      { id: resolveTarget.id, resolvedYes },
      { onSuccess: () => setResolveTarget(null) },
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

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="shrink-0 border-b border-slate-light px-5 py-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-widest text-gray-600">
              Paper Trading
            </p>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <h2 className="font-mono text-sm font-bold uppercase tracking-wide text-white">
                Simulated Positions
              </h2>
              <button
                type="button"
                onClick={() => setAutoConfirmOpen(true)}
                disabled={autoResolveMutation.isPending}
                className="rounded-pill border border-mint-dim px-3 py-1 font-mono text-[10px] font-bold uppercase tracking-wider text-mint transition-colors hover:border-mint disabled:opacity-40"
              >
                {autoResolveMutation.isPending ? 'Resolving...' : 'Auto-Resolve All'}
              </button>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <Metric
              label="Paper Bankroll"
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
              value={summary?.win_rate === null || summary?.win_rate === undefined
                ? '–'
                : `${(summary.win_rate * 100).toFixed(0)}%`}
              className="text-white"
            />
          </div>
        </div>
      </div>

      <div className="flex-1 space-y-6 overflow-y-auto px-5 py-4">
        {loading && (
          <div className="flex items-center gap-2 font-mono text-xs text-gray-600">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-mint border-t-transparent" />
            Loading paper trades...
          </div>
        )}

        {error && (
          <div className="rounded-[12px] border border-danger/60 px-3 py-2 font-mono text-xs text-danger">
            Paper trading data failed to load.
          </div>
        )}

        {!loading && !error && (
          <>
            {autoResult && (
              <div className="rounded-[12px] border border-slate-light bg-slate/40 px-3 py-2 font-mono text-xs text-gray-300">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Auto-resolve: {autoResult.resolved_count} resolved, {autoResult.skipped_count} skipped, {autoResult.voided_count} voided
                  </span>
                  {autoResult.debug && autoResult.debug.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setShowAutoDebug((value) => !value)}
                      className="text-[10px] uppercase tracking-wider text-mint"
                    >
                      {showAutoDebug ? 'Hide debug' : 'Show debug'}
                    </button>
                  )}
                </div>
                {showAutoDebug && autoResult.debug && (
                  <pre className="mt-2 max-h-44 overflow-auto whitespace-pre-wrap rounded-[8px] bg-canvas p-2 text-[10px] text-gray-500">
                    {JSON.stringify(autoResult.debug, null, 2)}
                  </pre>
                )}
              </div>
            )}
            <TradeSection title={`Execution by Price (${executionStats.length})`}>
              <ExecutionByPriceTable buckets={executionStats} />
            </TradeSection>
            <TradeSection title={`Open Positions (${openTrades.length})`}>
              <OpenTradesTable
                trades={openTrades}
                resolvingId={resolveMutation.variables?.id ?? null}
                deletingId={deleteMutation.variables ?? null}
                onResolve={handleResolve}
                onDelete={handleDelete}
              />
            </TradeSection>

            <TradeSection title={`Resolved Positions (${resolvedTrades.length})`}>
              <ResolvedTradesTable
                trades={resolvedTrades}
                unresolvingId={unresolveMutation.variables ?? null}
                deletingId={deleteMutation.variables ?? null}
                onUnresolve={handleUnresolve}
                onDelete={handleDelete}
              />
            </TradeSection>
          </>
        )}
      </div>
      {resolveTarget && (
        <ResolveModal
          trade={resolveTarget}
          isSaving={resolveMutation.isPending}
          onResolve={submitResolve}
          onCancel={() => setResolveTarget(null)}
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

function Metric({
  label,
  value,
  className,
}: {
  label: string;
  value: string;
  className: string;
}) {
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
      <p className="mb-2 font-mono text-[10px] uppercase tracking-widest text-gray-600">
        {title}
      </p>
      {children}
    </section>
  );
}

function ExecutionByPriceTable({ buckets }: { buckets: ExecutionBucket[] }) {
  if (buckets.length === 0) {
    return <EmptyTable message="No paper execution history" />;
  }

  return (
    <div className="overflow-x-auto rounded-[12px] border border-slate-light">
      <table className="w-full min-w-[820px] text-xs font-mono">
        <thead>
          <tr className="bg-slate text-gray-600 uppercase tracking-wider">
            <th className="px-3 py-2 text-left">Direction</th>
            <th className="px-3 py-2 text-right">Entry</th>
            <th className="px-3 py-2 text-right">Trades</th>
            <th className="px-3 py-2 text-right">Shares Bought</th>
            <th className="px-3 py-2 text-right">Stake</th>
            <th className="px-3 py-2 text-right">Max Payout</th>
            <th className="px-3 py-2 text-right">Max Profit</th>
            <th className="px-3 py-2 text-right">Status Mix</th>
          </tr>
        </thead>
        <tbody>
          {buckets.map((bucket) => (
            <tr key={bucket.key} className="border-t border-slate-light text-gray-300">
              <td className="px-3 py-2">
                <DirectionBadge direction={bucket.direction} />
              </td>
              <td className="px-3 py-2 text-right text-white">
                {executionPrice(bucket.entryPrice)}
              </td>
              <td className="px-3 py-2 text-right">{bucket.tradeCount}</td>
              <td className="px-3 py-2 text-right text-white">
                {shares(bucket.totalShares)}
              </td>
              <td className="px-3 py-2 text-right">${bucket.totalStake.toFixed(2)}</td>
              <td className="px-3 py-2 text-right">${bucket.totalMaxPayout.toFixed(2)}</td>
              <td className="px-3 py-2 text-right text-mint">
                {money(bucket.totalMaxProfit)}
              </td>
              <td className="px-3 py-2 text-right text-gray-500">
                {bucket.openCount} open / {bucket.resolvedCount} resolved
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OpenTradesTable({
  trades,
  resolvingId,
  deletingId,
  onResolve,
  onDelete,
}: {
  trades: PaperTrade[];
  resolvingId: string | null;
  deletingId: string | null;
  onResolve: (trade: PaperTrade) => void;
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
              <td className="px-3 py-2 text-gray-500">{formatCreated(trade.created_at)}</td>
              <td className="px-3 py-2 text-right">
                <div className="flex justify-end gap-2">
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
          ))}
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
                <span className={`font-mono text-[10px] font-bold uppercase tracking-wider ${resultLabel(trade).className}`}>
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
