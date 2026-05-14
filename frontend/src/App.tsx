import { useState } from 'react';
import { QueryProvider } from './providers/QueryProvider';
import { EventPicker, TweetCountEvent } from './components/EventPicker';
import { EventDetail } from './components/EventDetail';
import { PaperTradingPanel } from './components/PaperTradingPanel';

const DEFAULT_BANKROLL = 1000;

function Dashboard() {
  const [selectedEvent, setSelectedEvent] = useState<TweetCountEvent | null>(null);
  const [bankroll, setBankroll] = useState(DEFAULT_BANKROLL);
  const [showBankrollInput, setShowBankrollInput] = useState(false);
  const [activeView, setActiveView] = useState<'signals' | 'paper'>('signals');

  return (
    <div className="flex flex-col h-screen bg-canvas text-white overflow-hidden">
      {/* Header */}
      <header className="flex items-center justify-between px-5 py-3 border-b border-slate-light shrink-0">
        <div>
          <h1 className="font-mono text-sm uppercase tracking-widest text-mint">
            Musk Tweet Tracker
          </h1>
          <p className="text-xs text-gray-600 font-mono">Polymarket bracket signals</p>
        </div>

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

        {/* Bankroll control */}
        <div className="flex items-center gap-2">
          {showBankrollInput ? (
            <div className="flex items-center gap-2">
              <span className="text-gray-500 font-mono text-xs">$</span>
              <input
                type="number"
                value={bankroll}
                onChange={(e) => setBankroll(Math.max(0, Number(e.target.value)))}
                onBlur={() => setShowBankrollInput(false)}
                onKeyDown={(e) => e.key === 'Enter' && setShowBankrollInput(false)}
                autoFocus
                className="w-24 bg-slate border border-mint rounded px-2 py-1 font-mono text-xs text-white focus:outline-none"
              />
            </div>
          ) : (
            <button
              onClick={() => setShowBankrollInput(true)}
              className="font-mono text-xs text-gray-400 hover:text-white transition-colors"
            >
              Bankroll: ${bankroll.toLocaleString()}
            </button>
          )}
          <button
            onClick={() => setShowBankrollInput(!showBankrollInput)}
            className="text-gray-600 hover:text-gray-400 transition-colors text-base leading-none"
            title="Edit bankroll"
          >
            ⚙
          </button>
        </div>
      </header>

      {/* Two-panel body */}
      <div className="flex flex-1 overflow-hidden">
        {/* Left panel — event list */}
        <div className={`${activeView === 'paper' ? 'hidden' : 'block'} w-56 shrink-0 border-r border-slate-light overflow-y-auto`}>
          <p className="text-gray-600 font-mono text-xs uppercase tracking-widest px-4 pt-4 pb-2">
            Events
          </p>
          <EventPicker
            selectedKey={selectedEvent?.periodKey ?? null}
            onSelect={setSelectedEvent}
          />
        </div>

        {/* Right panel — event detail */}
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
            <div className="flex flex-col items-center justify-center h-full gap-3 text-center px-8">
              <p className="text-gray-500 font-mono text-sm uppercase tracking-widest">
                Select an event
              </p>
              <p className="text-gray-700 font-mono text-xs max-w-xs">
                Choose a Musk tweet-count period from the left panel to see bracket probabilities and signals.
              </p>
            </div>
          )}
        </div>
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
