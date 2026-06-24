import { useEffect, useState } from 'react';
import { QueryProvider } from './providers/QueryProvider';
import { EventPicker, TweetCountEvent } from './components/EventPicker';
import { EventDetail } from './components/EventDetail';
import { PaperTradingPanel } from './components/PaperTradingPanel';
import { ReadinessGatePanel } from './components/ReadinessGatePanel';

const DEFAULT_BANKROLL = 1000;

function Dashboard() {
  const [selectedEvent, setSelectedEvent] = useState<TweetCountEvent | null>(null);
  const [bankroll, setBankroll] = useState<number>(() => {
    const stored = localStorage.getItem('polymarket_bankroll');
    return stored ? Math.max(0, Number(stored)) : DEFAULT_BANKROLL;
  });
  const [editingBankroll, setEditingBankroll] = useState(false);
  const [activeView, setActiveView] = useState<'signals' | 'paper' | 'readiness'>('signals');

  useEffect(() => {
    localStorage.setItem('polymarket_bankroll', String(bankroll));
  }, [bankroll]);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-canvas text-white">
      {/* ── Header ── */}
      <header className="shrink-0 border-b border-white/[0.08] bg-canvas/95 px-3 py-3 backdrop-blur sm:px-5">
        <div className="flex items-center justify-between gap-3 sm:gap-4">
          <div className="flex min-w-0 items-center gap-3">
            {/* Logo mark */}
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-mint/40 bg-mint/15">
              <span className="text-sm font-semibold leading-none text-mint">P</span>
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-sm font-semibold tracking-[0.01em] text-white">
                <span className="hidden sm:inline">Polymarket Signal Desk</span>
                <span className="sm:hidden">Signal Desk</span>
              </h1>
              <p className="hidden truncate font-mono text-[10px] uppercase tracking-[0.18em] text-gray-500 sm:block">
                Musk tweet-count markets · Mode B
              </p>
            </div>
          </div>

          <div className="flex min-w-0 items-center gap-3">
            <div className="hidden items-center gap-2 rounded-pill border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.16em] text-gray-400 lg:flex">
              <span className="h-1.5 w-1.5 rounded-full bg-mint" />
              Read-only exchange APIs
            </div>

            <div className="flex rounded-pill border border-white/[0.1] bg-white/[0.035] p-0.5">
              <button
                type="button"
                onClick={() => setActiveView('signals')}
                className={`rounded-pill px-2.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] transition-colors sm:px-3 ${
                  activeView === 'signals'
                    ? 'bg-white text-canvas'
                    : 'text-gray-500 hover:text-gray-200'
                }`}
              >
                Signals
              </button>
              <button
                type="button"
                onClick={() => setActiveView('paper')}
                className={`rounded-pill px-2.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] transition-colors sm:px-3 ${
                  activeView === 'paper'
                    ? 'bg-mint text-canvas'
                    : 'text-gray-500 hover:text-gray-200'
                }`}
              >
                Paper
              </button>
              <button
                type="button"
                onClick={() => setActiveView('readiness')}
                className={`rounded-pill px-2.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] transition-colors sm:px-3 ${
                  activeView === 'readiness'
                    ? 'bg-danger text-white'
                    : 'text-gray-500 hover:text-gray-200'
                }`}
              >
                Gate
              </button>
            </div>

            {editingBankroll ? (
              <div className="hidden items-center gap-1.5 sm:flex">
                <span className="text-gray-500 font-mono text-xs">$</span>
                <input
                  type="number"
                  value={bankroll}
                  onChange={(e) => setBankroll(Math.max(0, Number(e.target.value)))}
                  onBlur={() => setEditingBankroll(false)}
                  onKeyDown={(e) => e.key === 'Enter' && setEditingBankroll(false)}
                  autoFocus
                  className="w-24 rounded-md border border-mint bg-slate px-2 py-1 font-mono text-xs text-white focus:outline-none"
                />
              </div>
            ) : (
              <button
                onClick={() => setEditingBankroll(true)}
                className="group hidden items-center gap-1.5 rounded-pill border border-transparent px-2 py-1 font-mono text-xs text-gray-400 transition-colors hover:border-white/[0.08] hover:bg-white/[0.03] hover:text-white sm:flex"
              >
                <span className="text-[10px] uppercase tracking-[0.14em] text-gray-600 transition-colors group-hover:text-gray-400">
                  Bankroll
                </span>
                <span className="text-white font-medium">${bankroll.toLocaleString()}</span>
                <span className="text-gray-600 text-[10px]">✎</span>
              </button>
            )}
          </div>
        </div>
      </header>

      {/* ── Body: sidebar + main ── */}
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden md:flex-row">
        {/* Left sidebar — event picker */}
        <div
          className={`${activeView === 'signals' ? 'flex' : 'hidden'} h-64 w-full shrink-0 flex-col overflow-hidden border-b border-white/[0.08] bg-white/[0.015] md:h-auto md:w-60 md:border-b-0 md:border-r`}
        >
          <p className="shrink-0 px-4 pb-2 pt-4 font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
            Active Events
          </p>
          <div className="flex-1 overflow-hidden">
            <EventPicker
              selectedKey={selectedEvent?.periodKey ?? null}
              onSelect={setSelectedEvent}
            />
          </div>
        </div>

        {/* Main area — event detail (center + right panel) */}
        <div className="min-h-0 min-w-0 flex-1 overflow-hidden">
          {activeView === 'paper' ? (
            <PaperTradingPanel />
          ) : activeView === 'readiness' ? (
            <ReadinessGatePanel />
          ) : selectedEvent ? (
            <EventDetail
              key={selectedEvent.periodKey}
              periodLabel={selectedEvent.periodLabel}
              markets={selectedEvent.markets}
              bankroll={bankroll}
            />
          ) : (
            <EmptyState />
          )}
        </div>
      </div>
    </div>
  );
}

function EmptyState() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-4 px-8 text-center">
      <div className="flex h-16 w-16 items-center justify-center rounded-2xl border border-white/[0.08] bg-white/[0.03]">
        <span className="font-mono text-lg font-semibold text-mint">P</span>
      </div>
      <div>
        <p className="mb-2 font-mono text-xs uppercase tracking-[0.18em] text-gray-400">
          Select an event
        </p>
        <p className="max-w-sm text-sm leading-6 text-gray-600">
          Choose a Musk tweet-count period from the left panel to see bracket probabilities,
          Gamma-Poisson signals, and trading recommendations.
        </p>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <QueryProvider>
      <Dashboard />
    </QueryProvider>
  );
}
