import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, CountSignal, Market } from '../api/client';
import { useCountSignals } from '../hooks/useCountSignal';
import { LiveCountBar } from './LiveCountBar';
import { BracketTable } from './BracketTable';
import { AnalysisPanel } from './AnalysisPanel';

const ALERT_EDGE_THRESHOLD = 0.15;
const ALERT_KELLY_MIN = 0;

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

function bracketLabel(signal: CountSignal): string {
  const max = signal.bracket_max === null ? '∞' : signal.bracket_max;
  return `${signal.bracket_min}–${max}`;
}

export function EventDetail({ periodLabel, markets, bankroll }: Props) {
  const [selectedMarketId, setSelectedMarketId] = useState<string | null>(null);
  const [showStrongSignalAlert, setShowStrongSignalAlert] = useState(false);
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
    ? (periodDecisions.find((d) => d.market_id === selectedMarketId) ?? null)
    : null;
  const periodPnl = periodDecisions.reduce((sum, d) => sum + (d.pnl ?? 0), 0);
  const resolvedCount = periodDecisions.filter((d) => d.resolved_yes !== null).length;

  const liveSignal = signalResults.find((r) => r.data)?.data ?? null;
  const isNotStarted = liveSignal?.window_status === 'not_started';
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

  const strongSignal = useMemo(() => {
    return (
      signalResults
        .map((r) => r.data ?? null)
        .filter((signal): signal is CountSignal => {
          if (!signal || signal.edge === null || signal.kelly_fraction === null) return false;
          if (sessionStorage.getItem(`dismissed-${signal.market_id}`) === '1') return false;
          return (
            signal.edge > ALERT_EDGE_THRESHOLD &&
            signal.kelly_fraction > ALERT_KELLY_MIN &&
            signal.is_actionable
          );
        })
        .sort((a, b) => (b.edge ?? 0) - (a.edge ?? 0))[0] ?? null
    );
  }, [signalResults]);

  useEffect(() => {
    setShowStrongSignalAlert(false);
    if (!strongSignal) return undefined;

    const timeoutId = window.setTimeout(() => {
      setShowStrongSignalAlert(true);
    }, 3000);

    return () => window.clearTimeout(timeoutId);
  }, [strongSignal]);

  function handleSelect(market: Market) {
    setSelectedMarketId((prev) => (prev === market.id ? null : market.id));
  }

  function handleDismissStrongSignal(signal: CountSignal) {
    sessionStorage.setItem(`dismissed-${signal.market_id}`, '1');
    setShowStrongSignalAlert(false);
  }

  function handleViewStrongSignal(signal: CountSignal) {
    document.getElementById(`bracket-row-${bracketLabel(signal)}`)?.scrollIntoView({
      behavior: 'smooth',
      block: 'center',
    });
    setSelectedMarketId(signal.market_id);
  }

  return (
    <div className="flex h-full flex-col overflow-hidden lg:flex-row">
      {/* ── Center: live bar + bracket table ── */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden border-b border-white/[0.08] lg:border-b-0 lg:border-r">
        {/* Period header */}
        <div className="shrink-0 border-b border-white/[0.08] bg-white/[0.012] px-5 pb-3 pt-4">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-base font-semibold tracking-[0.01em] text-white">{periodLabel}</h2>
            {isClosed && (
              <span className="rounded-pill border border-white/[0.08] bg-white/[0.04] px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-gray-400">
                Закрыт
              </span>
            )}
          </div>

          {isClosed ? (
            <div className="mt-3 grid grid-cols-3 gap-2">
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-3 py-2">
                <p className="font-mono text-[9px] uppercase tracking-[0.16em] text-gray-600">
                  PnL
                </p>
                <p
                  className={`mt-1 font-mono text-sm font-bold ${
                    periodPnl > 0 ? 'text-mint' : periodPnl < 0 ? 'text-danger' : 'text-gray-400'
                  }`}
                >
                  {formatMoney(periodPnl)}
                </p>
              </div>
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-3 py-2">
                <p className="font-mono text-[9px] uppercase tracking-[0.16em] text-gray-600">
                  Resolved
                </p>
                <p className="mt-1 font-mono text-sm font-bold text-gray-300">
                  {resolvedCount}/{periodDecisions.length}
                </p>
              </div>
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-3 py-2">
                <p className="font-mono text-[9px] uppercase tracking-[0.16em] text-gray-600">
                  Mode
                </p>
                <p className="mt-1 font-mono text-sm font-bold text-gray-400">Readonly</p>
              </div>
            </div>
          ) : liveSignal && !isNotStarted ? (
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
          ) : liveSignal && isNotStarted ? (
            <div className="mt-3 rounded-lg border border-white/[0.08] bg-white/[0.025] px-3 py-2">
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-gray-600">
                Not started
              </p>
              <p className="mt-1 font-mono text-xs text-gray-400">
                Prior preview only. Starts in {liveSignal.hours_until_start.toFixed(1)}h.
              </p>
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
                  <span className="font-mono text-xs text-gray-600">Loading live count...</span>
                </>
              ) : (
                <span className="font-mono text-xs text-gray-600">No live signal available</span>
              )}
            </div>
          )}
        </div>

        {/* Bracket table */}
        <div className="flex-1 overflow-y-auto px-5 py-3">
          <div className="flex items-center justify-between mb-2">
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
              Brackets
            </p>
            <p className="font-mono text-[10px] text-gray-600">{markets.length} brackets</p>
          </div>
          <BracketTable rows={rows} selectedMarketId={selectedMarketId} onSelect={handleSelect} />
        </div>
      </div>

      {/* ── Right: analysis panel ── */}
      <div className="h-80 shrink-0 overflow-hidden bg-white/[0.012] lg:h-auto lg:w-80">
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
      {showStrongSignalAlert && strongSignal && (
        <div className="fixed bottom-4 left-4 right-4 z-50 rounded-xl border border-mint/40 bg-slate/95 p-3 shadow-2xl shadow-black/30 backdrop-blur">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="min-w-0 flex-1 font-mono text-xs font-bold text-white">
              🎯 Strong signal: {bracketLabel(strongSignal)} — Edge{' '}
              {((strongSignal.edge ?? 0) * 100).toFixed(0)}% | Kelly{' '}
              {((strongSignal.kelly_fraction ?? 0) * 100).toFixed(1)}%
            </p>
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={() => handleViewStrongSignal(strongSignal)}
                className="rounded-pill border border-mint/50 px-3 py-1.5 font-mono text-[10px] font-bold uppercase tracking-[0.14em] text-mint transition-colors hover:bg-mint hover:text-canvas"
              >
                View
              </button>
              <button
                type="button"
                aria-label="Dismiss strong signal alert"
                onClick={() => handleDismissStrongSignal(strongSignal)}
                className="rounded-pill px-2.5 py-1.5 font-mono text-xs font-bold text-gray-400 transition-colors hover:bg-white/[0.06] hover:text-white"
              >
                ✕
              </button>
            </div>
          </div>
        </div>
      )}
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
      <div className="shrink-0 border-b border-white/[0.08] px-4 pb-3 pt-4">
        <p className="mb-1 font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
          Period Result
        </p>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold leading-tight text-white">Итог</h3>
          <span className="shrink-0 rounded-pill border border-white/[0.08] bg-white/[0.04] px-2.5 py-1 font-mono text-xs font-bold text-gray-400">
            Закрыт
          </span>
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        <div className="grid grid-cols-2 gap-1.5">
          <div className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-3 py-2.5">
            <p className="mb-1 font-mono text-[9px] uppercase tracking-[0.16em] text-gray-500">
              PnL
            </p>
            <p className={`font-mono text-sm font-bold ${pnlColor}`}>{formatMoney(periodPnl)}</p>
          </div>
          <div className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-3 py-2.5">
            <p className="mb-1 font-mono text-[9px] uppercase tracking-[0.16em] text-gray-500">
              Resolved
            </p>
            <p className="font-mono text-sm font-bold text-gray-300">
              {resolvedCount}/{decisionCount}
            </p>
          </div>
        </div>

        {selectedMarket ? (
          <div className="space-y-2 rounded-lg border border-white/[0.08] bg-white/[0.02] px-3 py-3">
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500">
              Selected Bracket
            </p>
            <p className="text-xs leading-snug text-gray-300">{selectedMarket.question}</p>
            <div className="grid grid-cols-2 gap-x-4 font-mono text-[11px]">
              <div className="flex justify-between border-b border-white/[0.06] py-1.5">
                <span className="text-gray-500">Decision</span>
                <span className="text-gray-300">{selectedDecision?.decision ?? '–'}</span>
              </div>
              <div className="flex justify-between border-b border-white/[0.06] py-1.5">
                <span className="text-gray-500">Resolved</span>
                <span className="text-gray-300">
                  {selectedDecision?.resolved_yes === null || !selectedDecision
                    ? '–'
                    : selectedDecision.resolved_yes
                      ? 'YES'
                      : 'NO'}
                </span>
              </div>
              <div className="col-span-2 flex justify-between border-b border-white/[0.06] py-1.5">
                <span className="text-gray-500">PnL</span>
                <span
                  className={
                    selectedDecision?.pnl && selectedDecision.pnl > 0
                      ? 'text-mint'
                      : selectedDecision?.pnl && selectedDecision.pnl < 0
                        ? 'text-danger'
                        : 'text-gray-300'
                  }
                >
                  {selectedDecision?.pnl === null || !selectedDecision
                    ? '–'
                    : formatMoney(selectedDecision.pnl)}
                </span>
              </div>
            </div>
          </div>
        ) : (
          <p className="pt-4 text-center font-mono text-xs uppercase tracking-[0.18em] text-gray-600">
            Select a bracket
          </p>
        )}
      </div>
    </div>
  );
}
