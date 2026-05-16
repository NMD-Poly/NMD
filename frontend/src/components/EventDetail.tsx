import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, Market } from '../api/client';
import { useCountSignals } from '../hooks/useCountSignal';
import { LiveCountBar } from './LiveCountBar';
import { BracketTable } from './BracketTable';
import { AnalysisPanel } from './AnalysisPanel';

interface Props {
  periodLabel: string;
  markets: Market[];
  bankroll: number;
}

function isClosedMarket(market: Market | undefined): boolean {
  if (!market) return false;
  return new Date(market.close_date) < new Date();
}

function formatMoney(value: number): string {
  const sign = value > 0 ? '+' : '';
  return `${sign}$${value.toFixed(2)}`;
}

export function EventDetail({ periodLabel, markets, bankroll }: Props) {
  const [selectedMarketId, setSelectedMarketId] = useState<string | null>(null);
  const visibleMarkets = markets;
  const isClosed = isClosedMarket(visibleMarkets[0]);
  const signalResults = useCountSignals(isClosed ? [] : visibleMarkets, bankroll);
  const { data: decisionSummary } = useQuery({
    queryKey: ['pnl-summary'],
    queryFn: () => api.getPnLSummary(),
    staleTime: 30_000,
    enabled: isClosed,
  });
  const marketIds = new Set(visibleMarkets.map((m) => m.id));
  const periodDecisions =
    decisionSummary?.recent_decisions.filter((d) => marketIds.has(d.market_id)) ?? [];
  const selectedDecision = selectedMarketId
    ? periodDecisions.find((d) => d.market_id === selectedMarketId) ?? null
    : null;
  const periodPnl = periodDecisions.reduce((sum, d) => sum + (d.pnl ?? 0), 0);
  const resolvedCount = periodDecisions.filter((d) => d.resolved_yes !== null).length;

  const liveSignal = signalResults.find((r) => r.data)?.data ?? null;
  const isLoadingLive = signalResults.some((r) => r.isLoading);

  const rows = visibleMarkets.map((m, i) => ({
    market: m,
    signal: signalResults[i]?.data ?? null,
    isLoading: signalResults[i]?.isLoading ?? false,
    error: !!signalResults[i]?.error,
  }));

  const selectedIdx = selectedMarketId
    ? visibleMarkets.findIndex((m) => m.id === selectedMarketId)
    : -1;
  const selectedSignal = selectedIdx >= 0 ? (signalResults[selectedIdx]?.data ?? null) : null;
  const selectedMarket = selectedIdx >= 0 ? visibleMarkets[selectedIdx] : null;
  const isLoadingSelected =
    selectedIdx >= 0 ? (signalResults[selectedIdx]?.isLoading ?? false) : false;

  function handleSelect(market: Market) {
    setSelectedMarketId((prev) => (prev === market.id ? null : market.id));
  }

  return (
    <div className="flex h-full overflow-hidden">
      {/* ── Center: live bar + bracket table ── */}
      <div className="flex flex-col flex-1 min-w-0 overflow-hidden border-r border-slate-light">
        {/* Period header */}
        <div className="px-5 pt-4 pb-3 border-b border-slate-light shrink-0">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-white font-mono text-sm font-bold uppercase tracking-wide">
              {periodLabel}
            </h2>
            {isClosed && (
              <span className="rounded-pill bg-slate-light px-2.5 py-1 font-mono text-[10px] font-bold uppercase tracking-wider text-gray-400">
                Закрыт
              </span>
            )}
          </div>

          {isClosed ? (
            <div className="mt-3 grid grid-cols-3 gap-2">
              <div className="rounded-[12px] bg-slate px-3 py-2">
                <p className="font-mono text-[9px] uppercase tracking-widest text-gray-600">
                  PnL
                </p>
                <p className={`mt-1 font-mono text-sm font-bold ${
                  periodPnl > 0 ? 'text-mint' : periodPnl < 0 ? 'text-danger' : 'text-gray-400'
                }`}>
                  {formatMoney(periodPnl)}
                </p>
              </div>
              <div className="rounded-[12px] bg-slate px-3 py-2">
                <p className="font-mono text-[9px] uppercase tracking-widest text-gray-600">
                  Resolved
                </p>
                <p className="mt-1 font-mono text-sm font-bold text-gray-300">
                  {resolvedCount}/{periodDecisions.length}
                </p>
              </div>
              <div className="rounded-[12px] bg-slate px-3 py-2">
                <p className="font-mono text-[9px] uppercase tracking-widest text-gray-600">
                  Mode
                </p>
                <p className="mt-1 font-mono text-sm font-bold text-gray-400">
                  Readonly
                </p>
              </div>
            </div>
          ) : liveSignal ? (
            <div className="mt-3">
              <LiveCountBar
                tweetsSoFar={liveSignal.tweets_so_far}
                expectedTotal={liveSignal.expected_total}
                ciLow={liveSignal.ci_low}
                ciHigh={liveSignal.ci_high}
                ratePerHour={liveSignal.rate_per_hour}
                hoursRemaining={liveSignal.hours_remaining}
                hoursElapsed={liveSignal.hours_elapsed}
                bracketMin={selectedSignal?.bracket_min}
                bracketMax={selectedSignal?.bracket_max}
              />
            </div>
          ) : (
            <div className="mt-3 h-10 flex items-center gap-2">
              {isLoadingLive ? (
                <>
                  {[0, 1, 2].map((i) => (
                    <div
                      key={i}
                      className="w-1.5 h-1.5 rounded-full bg-mint animate-pulse"
                      style={{ animationDelay: `${i * 200}ms` }}
                    />
                  ))}
                  <span className="text-gray-600 font-mono text-xs">Loading live count...</span>
                </>
              ) : (
                <span className="text-gray-600 font-mono text-xs">No live signal available</span>
              )}
            </div>
          )}
        </div>

        {/* Bracket table */}
        <div className="flex-1 overflow-y-auto px-5 py-3">
          <div className="flex items-center justify-between mb-2">
            <p className="text-gray-600 font-mono text-[10px] uppercase tracking-widest">
              Brackets
            </p>
            <p className="text-gray-600 font-mono text-[10px]">{markets.length} brackets</p>
          </div>
          <BracketTable
            rows={rows}
            selectedMarketId={selectedMarketId}
            onSelect={handleSelect}
          />
        </div>
      </div>

      {/* ── Right: analysis panel ── */}
      <div className="w-72 shrink-0 overflow-hidden">
        {isClosed ? (
          <ClosedPeriodPanel
            periodPnl={periodPnl}
            resolvedCount={resolvedCount}
            decisionCount={periodDecisions.length}
            selectedMarket={selectedMarket}
            selectedDecision={selectedDecision}
          />
        ) : (
          <AnalysisPanel
            selectedSignal={selectedSignal}
            selectedMarket={selectedMarket}
            allRows={rows}
            bankroll={bankroll}
            isLoading={isLoadingSelected}
            periodLabel={periodLabel}
          />
        )}
      </div>
    </div>
  );
}

function ClosedPeriodPanel({
  periodPnl,
  resolvedCount,
  decisionCount,
  selectedMarket,
  selectedDecision,
}: {
  periodPnl: number;
  resolvedCount: number;
  decisionCount: number;
  selectedMarket: Market | null;
  selectedDecision: {
    decision: 'BUY' | 'SKIP';
    resolved_yes: boolean | null;
    pnl: number | null;
  } | null;
}) {
  const pnlColor = periodPnl > 0 ? 'text-mint' : periodPnl < 0 ? 'text-danger' : 'text-gray-400';
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="shrink-0 border-b border-slate-light px-4 pb-3 pt-4">
        <p className="mb-1 font-mono text-[10px] uppercase tracking-widest text-gray-600">
          Period Result
        </p>
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-mono text-sm font-bold leading-tight text-white">
            Итог
          </h3>
          <span className="shrink-0 rounded-pill bg-slate-light px-2.5 py-1 font-mono text-xs font-bold text-gray-400">
            Закрыт
          </span>
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        <div className="grid grid-cols-2 gap-1.5">
          <div className="rounded-[12px] bg-slate px-3 py-2.5">
            <p className="mb-1 font-mono text-[9px] uppercase tracking-widest text-gray-500">
              PnL
            </p>
            <p className={`font-mono text-sm font-bold ${pnlColor}`}>
              {formatMoney(periodPnl)}
            </p>
          </div>
          <div className="rounded-[12px] bg-slate px-3 py-2.5">
            <p className="mb-1 font-mono text-[9px] uppercase tracking-widest text-gray-500">
              Resolved
            </p>
            <p className="font-mono text-sm font-bold text-gray-300">
              {resolvedCount}/{decisionCount}
            </p>
          </div>
        </div>

        {selectedMarket ? (
          <div className="space-y-2 rounded-[12px] border border-slate-light px-3 py-3">
            <p className="font-mono text-[10px] uppercase tracking-widest text-gray-500">
              Selected Bracket
            </p>
            <p className="text-xs leading-snug text-gray-300">
              {selectedMarket.question}
            </p>
            <div className="grid grid-cols-2 gap-x-4 font-mono text-[11px]">
              <div className="flex justify-between border-b border-slate-light py-1.5">
                <span className="text-gray-500">Decision</span>
                <span className="text-gray-300">{selectedDecision?.decision ?? '–'}</span>
              </div>
              <div className="flex justify-between border-b border-slate-light py-1.5">
                <span className="text-gray-500">Resolved</span>
                <span className="text-gray-300">
                  {selectedDecision?.resolved_yes === null || !selectedDecision
                    ? '–'
                    : selectedDecision.resolved_yes
                      ? 'YES'
                      : 'NO'}
                </span>
              </div>
              <div className="col-span-2 flex justify-between border-b border-slate-light py-1.5">
                <span className="text-gray-500">PnL</span>
                <span className={
                  selectedDecision?.pnl && selectedDecision.pnl > 0
                    ? 'text-mint'
                    : selectedDecision?.pnl && selectedDecision.pnl < 0
                      ? 'text-danger'
                      : 'text-gray-300'
                }>
                  {selectedDecision?.pnl === null || !selectedDecision
                    ? '–'
                    : formatMoney(selectedDecision.pnl)}
                </span>
              </div>
            </div>
          </div>
        ) : (
          <p className="pt-4 text-center font-mono text-xs uppercase tracking-widest text-gray-600">
            Select a bracket
          </p>
        )}
      </div>
    </div>
  );
}
