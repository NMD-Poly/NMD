import { useState } from 'react';
import { Market, CountSignal, api } from '../api/client';
import { useCountSignals } from '../hooks/useCountSignal';
import { LiveCountBar } from './LiveCountBar';
import { BracketTable } from './BracketTable';

interface Props {
  periodLabel: string;
  markets: Market[];
  bankroll: number;
}

function CountSignalCard({ signal, onDecision }: { signal: CountSignal; onDecision?: (d: 'BUY' | 'SKIP') => void }) {
  const [logged, setLogged] = useState<'BUY' | 'SKIP' | null>(null);
  const [logging, setLogging] = useState(false);

  async function handleDecision(d: 'BUY' | 'SKIP') {
    setLogging(true);
    try {
      await api.logDecision({
        market_id: signal.market_id,
        question: signal.question,
        direction: signal.direction,
        p_model: signal.p_model,
        p_market: signal.p_market,
        ev_roi: signal.ev_roi,
        recommended_size: signal.recommended_size,
        decision: d,
      });
      setLogged(d);
      onDecision?.(d);
    } catch {
      setLogged(d);
    } finally {
      setLogging(false);
    }
  }

  const max = signal.bracket_max === null ? '∞' : signal.bracket_max;
  const directionColor = signal.direction === 'YES' ? 'text-mint' : signal.direction === 'NO' ? 'text-danger' : 'text-gray-500';

  return (
    <div className="border border-slate-light rounded-feature p-4 space-y-3 bg-slate">
      <div className="flex items-center justify-between">
        <span className="font-mono text-white font-bold">{signal.bracket_min}–{max} tweets</span>
        <span className={`font-mono font-bold text-sm ${directionColor}`}>{signal.direction}</span>
      </div>

      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs font-mono">
        <div className="flex justify-between text-gray-400">
          <span>P_model</span>
          <span className="text-white">{(signal.p_model * 100).toFixed(1)}%</span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>P_market</span>
          <span>{(signal.p_market * 100).toFixed(0)}¢</span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>Edge</span>
          <span className={signal.edge > 0 ? 'text-mint' : signal.edge < 0 ? 'text-danger' : 'text-gray-500'}>
            {signal.edge > 0 ? '+' : ''}{(signal.edge * 100).toFixed(1)}%
          </span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>EV net</span>
          <span>{(signal.ev_roi_net * 100).toFixed(1)}%</span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>Fee</span>
          <span>{(signal.fee * 100).toFixed(2)}%</span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>γ factor</span>
          <span>{signal.gamma_factor.toFixed(3)}</span>
        </div>
        <div className="flex justify-between text-gray-300 col-span-2 pt-1 border-t border-slate-light">
          <span>Size (γ-reduced)</span>
          <span className="text-mint">${signal.size_final.toFixed(2)}</span>
        </div>
      </div>

      {signal.polymarket_url && (
        <a
          href={signal.polymarket_url}
          target="_blank"
          rel="noopener noreferrer"
          className="block w-full py-1.5 text-center rounded-pill bg-slate border border-mint-dim text-mint font-mono text-xs uppercase tracking-wider hover:border-mint transition-colors"
        >
          Open in Polymarket ↗
        </a>
      )}

      {logged ? (
        <div className="text-center font-mono text-xs text-gray-400 uppercase tracking-wider">
          Logged: <span className={logged === 'BUY' ? 'text-mint' : 'text-gray-500'}>{logged}</span>
        </div>
      ) : (
        <div className="flex gap-2">
          <button
            onClick={() => handleDecision('BUY')}
            disabled={logging || signal.direction === 'NONE'}
            className="flex-1 py-2 rounded-pill bg-mint text-canvas font-bold font-mono uppercase tracking-wider text-xs disabled:opacity-40 hover:opacity-90 transition-opacity"
          >
            BUY
          </button>
          <button
            onClick={() => handleDecision('SKIP')}
            disabled={logging}
            className="flex-1 py-2 rounded-pill bg-slate border border-slate-light text-gray-300 font-bold font-mono uppercase tracking-wider text-xs hover:border-gray-400 transition-colors"
          >
            SKIP
          </button>
        </div>
      )}
    </div>
  );
}

export function EventDetail({ periodLabel, markets, bankroll }: Props) {
  const [selectedMarketId, setSelectedMarketId] = useState<string | null>(null);
  const signalResults = useCountSignals(markets, bankroll);

  // First successful signal provides the shared live-count context
  const liveSignal = signalResults.find((r) => r.data)?.data ?? null;
  const selectedSignal = selectedMarketId
    ? signalResults[markets.findIndex((m) => m.id === selectedMarketId)]?.data ?? null
    : null;

  const rows = markets.map((m, i) => ({
    market: m,
    signal: signalResults[i]?.data ?? null,
    isLoading: signalResults[i]?.isLoading ?? false,
    error: !!signalResults[i]?.error,
  }));

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Period header */}
      <div className="px-5 pt-4 pb-3 border-b border-slate-light shrink-0">
        <h2 className="text-white font-mono text-sm font-bold uppercase tracking-wide">
          {periodLabel}
        </h2>
        {liveSignal ? (
          <div className="mt-3">
            <LiveCountBar
              tweetsSoFar={liveSignal.tweets_so_far}
              expectedTotal={liveSignal.expected_total}
              ciLow={liveSignal.ci_low}
              ciHigh={liveSignal.ci_high}
              ratePerHour={liveSignal.rate_per_hour}
              hoursRemaining={liveSignal.hours_remaining}
              hoursElapsed={liveSignal.hours_elapsed}
            />
          </div>
        ) : (
          <div className="mt-3 h-8 flex items-center">
            <div className="flex gap-1">
              {[0, 1, 2].map((i) => (
                <div key={i} className="w-1.5 h-1.5 rounded-full bg-mint animate-pulse" style={{ animationDelay: `${i * 200}ms` }} />
              ))}
            </div>
            <span className="text-gray-600 font-mono text-xs ml-2">Loading live count…</span>
          </div>
        )}
      </div>

      {/* Bracket table — capped height with scroll so signal card stays visible */}
      <div className="px-5 py-3 border-b border-slate-light shrink-0 max-h-[48vh] overflow-y-auto">
        <p className="text-gray-600 font-mono text-xs uppercase tracking-wider mb-2">Brackets</p>
        <BracketTable
          rows={rows}
          selectedMarketId={selectedMarketId}
          onSelect={(m) => setSelectedMarketId(m.id === selectedMarketId ? null : m.id)}
        />
      </div>

      {/* Signal card for selected bracket */}
      <div className="flex-1 overflow-y-auto px-5 py-3">
        {selectedMarketId && !selectedSignal && (
          <div className="flex items-center gap-2 text-gray-600 font-mono text-xs">
            <div className="w-3 h-3 border border-mint border-t-transparent rounded-full animate-spin" />
            Computing signal…
          </div>
        )}
        {selectedSignal && (
          <CountSignalCard
            signal={selectedSignal}
            onDecision={() => {}}
          />
        )}
        {!selectedMarketId && (
          <p className="text-gray-600 font-mono text-xs text-center mt-4">
            Click a bracket to see the full signal
          </p>
        )}
      </div>
    </div>
  );
}
