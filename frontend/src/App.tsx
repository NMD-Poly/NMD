import { useEffect, useState } from 'react';
import { QueryProvider } from './providers/QueryProvider';
import { EventPicker, TweetCountEvent } from './components/EventPicker';
import { EventDetail } from './components/EventDetail';
import { PaperTradingPanel } from './components/PaperTradingPanel';

const DEFAULT_BANKROLL = 1000;

function Dashboard() {
  const [selectedEvent, setSelectedEvent] = useState<TweetCountEvent | null>(null);
  const [bankroll, setBankroll] = useState<number>(() => {
    const stored = localStorage.getItem('polymarket_bankroll');
    return stored ? Math.max(0, Number(stored)) : DEFAULT_BANKROLL;
  });
  const [editingBankroll, setEditingBankroll] = useState(false);
  const [activeView, setActiveView] = useState<'signals' | 'paper'>('signals');

  useEffect(() => {
    localStorage.setItem('polymarket_bankroll', String(bankroll));
  }, [bankroll]);

  return (
    <div className="flex flex-col h-screen bg-canvas text-white overflow-hidden">
      {/* ── Header ── */}
      <header className="flex items-center justify-between px-5 py-3 border-b border-slate-light shrink-0">
        <div className="flex items-center gap-3">
          {/* Logo mark */}
          <div className="w-6 h-6 rounded-md bg-mint flex items-center justify-center shrink-0">
            <span className="text-canvas font-bold text-xs leading-none">P</span>
          </div>
          <div>
            <h1 className="font-mono text-xs font-bold uppercase tracking-widest text-white">
              Polymarket Analytics
            </h1>
            <p className="font-mono text-[10px] text-gray-600 uppercase tracking-widest">
              Musk Tweet Signals
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex rounded-pill border border-slate-light p-0.5">
            <button
              type="button"
              onClick={() => setActiveView('signals')}
              className={`rounded-pill px-3 py-1.5 font-mono text-[10px] font-bold uppercase tracking-wider transition-colors ${
                activeView === 'signals'
                  ? 'bg-mint text-canvas'
                  : 'text-gray-500 hover:text-white'
              }`}
            >
              Signals
            </button>
            <button
              type="button"
              onClick={() => setActiveView('paper')}
              className={`rounded-pill px-3 py-1.5 font-mono text-[10px] font-bold uppercase tracking-wider transition-colors ${
                activeView === 'paper'
                  ? 'bg-ultraviolet text-white'
                  : 'text-gray-500 hover:text-white'
              }`}
            >
              Paper
            </button>
          </div>

          {editingBankroll ? (
            <div className="flex items-center gap-1.5">
              <span className="text-gray-500 font-mono text-xs">$</span>
              <input
                type="number"
                value={bankroll}
                onChange={(e) => setBankroll(Math.max(0, Number(e.target.value)))}
                onBlur={() => setEditingBankroll(false)}
                onKeyDown={(e) => e.key === 'Enter' && setEditingBankroll(false)}
                autoFocus
                className="w-24 bg-slate border border-mint rounded px-2 py-1 font-mono text-xs text-white focus:outline-none"
              />
            </div>
          ) : (
            <button
              onClick={() => setEditingBankroll(true)}
              className="flex items-center gap-1.5 font-mono text-xs text-gray-400 hover:text-white transition-colors group"
            >
              <span className="text-gray-600 group-hover:text-gray-400 transition-colors text-[10px] uppercase tracking-wider">
                Bankroll
              </span>
              <span className="text-white font-medium">${bankroll.toLocaleString()}</span>
              <span className="text-gray-600 text-[10px]">✎</span>
            </button>
          )}
        </div>
      </header>

      {/* ── Body: sidebar + main ── */}
      <div className="flex flex-1 overflow-hidden">
        {/* Left sidebar — event picker */}
        <div className={`${activeView === 'paper' ? 'hidden' : 'flex'} w-52 shrink-0 border-r border-slate-light overflow-hidden flex-col`}>
          <p className="font-mono text-[10px] uppercase tracking-widest text-gray-600 px-4 pt-4 pb-2 shrink-0">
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
        <div className="flex-1 overflow-hidden">
          {activeView === 'paper' ? (
            <PaperTradingPanel />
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
    <div className="flex flex-col items-center justify-center h-full gap-4 text-center px-8">
      <div className="w-16 h-16 rounded-full border border-slate-light flex items-center justify-center">
        <span className="text-3xl text-gray-700">📊</span>
      </div>
      <div>
        <p className="text-gray-400 font-mono text-sm uppercase tracking-widest mb-2">
          Select an event
        </p>
        <p className="text-gray-600 font-mono text-xs max-w-xs leading-relaxed">
          Choose a Musk tweet-count period from the left panel to see bracket probabilities,
          Bayesian signals, and trading recommendations.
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
