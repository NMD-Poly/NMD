import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client';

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
  p_market: number;
  kelly: number | null;
  bankroll_before: number;
  created_at: string;
  status: PaperTradeStatus;
  resolved_yes: boolean | null;
  pnl: number | null;
}

interface PaperSummary {
  paper_bankroll: number;
  total_pnl: number;
  open_count: number;
  resolved_count: number;
  win_rate: number | null;
}

function money(value: number): string {
  const sign = value > 0 ? '+' : value < 0 ? '-' : '';
  return `${sign}$${Math.abs(value).toFixed(2)}`;
}

function price(value: number): string {
  return `${(value * 100).toFixed(0)}¢`;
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

async function getPaperTrades(): Promise<PaperTrade[]> {
  return api.get<PaperTrade[]>('/paper-trades', { status: 'all' });
}

async function getPaperSummary(): Promise<PaperSummary> {
  return api.get<PaperSummary>('/paper-trades/summary');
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

async function autoResolvePaperTrades(): Promise<{ resolved_count: number; debug?: unknown[] }> {
  return api.post<{ resolved_count: number; debug?: unknown[] }>('/paper-trades/auto-resolve');
}

export function PaperTradingPanel() {
  const queryClient = useQueryClient();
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
      void invalidatePaperQueries();
    },
  });

  const trades = tradesQuery.data ?? [];
  const openTrades = trades.filter((trade) => trade.status === 'open');
  const resolvedTrades = trades.filter((trade) => trade.status === 'resolved');
  const summary = summaryQuery.data;
  const loading = tradesQuery.isLoading || summaryQuery.isLoading;
  const error = tradesQuery.error || summaryQuery.error;

  function handleResolve(trade: PaperTrade) {
    const resolvedYes = window.confirm('Resolved YES or NO?\n\nOK = YES, Cancel = NO');
    resolveMutation.mutate({ id: trade.id, resolvedYes });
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
                onClick={() => autoResolveMutation.mutate()}
                disabled={autoResolveMutation.isPending}
                className="rounded-pill border border-mint-dim px-3 py-1 font-mono text-[10px] font-bold uppercase tracking-wider text-mint transition-colors hover:border-mint disabled:opacity-40"
              >
                {autoResolveMutation.isPending ? 'Resolving...' : '🔄 Auto-Resolve All'}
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
    </div>
  );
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

function TradeSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <p className="mb-2 font-mono text-[10px] uppercase tracking-widest text-gray-600">
        {title}
      </p>
      {children}
    </section>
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
      <table className="w-full min-w-[760px] text-xs font-mono">
        <thead>
          <tr className="bg-slate text-gray-600 uppercase tracking-wider">
            <th className="px-3 py-2 text-left">Market</th>
            <th className="px-3 py-2 text-left">Bracket</th>
            <th className="px-3 py-2 text-left">Direction</th>
            <th className="px-3 py-2 text-right">Entry</th>
            <th className="px-3 py-2 text-right">Size</th>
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
              <td className="px-3 py-2 text-right">{price(trade.entry_price)}</td>
              <td className="px-3 py-2 text-right">${trade.size.toFixed(2)}</td>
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
      <table className="w-full min-w-[760px] text-xs font-mono">
        <thead>
          <tr className="bg-slate text-gray-600 uppercase tracking-wider">
            <th className="px-3 py-2 text-left">Market</th>
            <th className="px-3 py-2 text-left">Bracket</th>
            <th className="px-3 py-2 text-left">Direction</th>
            <th className="px-3 py-2 text-right">Entry</th>
            <th className="px-3 py-2 text-right">P&L</th>
            <th className="px-3 py-2 text-right">Actual</th>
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
              <td className="px-3 py-2 text-right">{price(trade.entry_price)}</td>
              <td className={`px-3 py-2 text-right font-bold ${pnlClass(trade.pnl)}`}>
                {trade.pnl === null ? '–' : money(trade.pnl)}
              </td>
              <td className="px-3 py-2 text-right font-mono text-xs">
                {trade.actual_bracket ? (
                  <span
                    className={
                      trade.actual_bracket === trade.bracket
                        ? 'text-mint font-bold'
                        : 'text-danger'
                    }
                  >
                    {trade.actual_bracket}
                  </span>
                ) : (
                  '—'
                )}
              </td>
              <td className="px-3 py-2 text-right text-base leading-none">
                {trade.pnl !== null && trade.pnl > 0 ? '✓' : '✕'}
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

function DirectionBadge({ direction }: { direction: PaperTradeDirection }) {
  const className = direction === 'YES' ? 'bg-mint text-canvas' : 'bg-danger text-white';
  return (
    <span className={`rounded-pill px-2 py-0.5 text-[10px] font-bold ${className}`}>
      {direction}
    </span>
  );
}

function EmptyTable({ message }: { message: string }) {
  return (
    <div className="rounded-[12px] border border-slate-light px-3 py-6 text-center font-mono text-xs text-gray-600">
      {message}
    </div>
  );
}
