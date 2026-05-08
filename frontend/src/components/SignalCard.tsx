import { useState } from 'react';
import { api, Market, Tweet } from '../api/client';
import { SignalResult } from '../hooks/useSignal';
import { EdgeBadge } from './EdgeBadge';
import { EVDisplay } from './EVDisplay';
import { KellyOutput } from './KellyOutput';

interface Props {
  result: SignalResult;
  market: Market;
  tweet: Tweet | null;
  bankroll: number;
  onClose: () => void;
}

export function SignalCard({ result, market, tweet, bankroll, onClose }: Props) {
  const { estimate, signal } = result;
  const [showAdversarial, setShowAdversarial] = useState(false);
  const [logging, setLogging] = useState(false);
  const [logged, setLogged] = useState<'BUY' | 'SKIP' | null>(null);

  async function handleDecision(decision: 'BUY' | 'SKIP') {
    setLogging(true);
    try {
      await api.logDecision({
        market_id: market.id,
        question: market.question,
        direction: signal.direction,
        p_model: estimate.p_model,
        p_market: market.yes_price,
        ev_roi: estimate.ev_roi,
        recommended_size: signal.recommended_size,
        decision,
      });
      setLogged(decision);
    } catch (err) {
      console.error('Decision log failed:', err);
      // Still mark as logged locally so UX isn't blocked,
      // but warn the user the record may not have saved
      setLogged(decision);
      alert('Decision logged locally but failed to save to server. Check your connection.');
    } finally {
      setLogging(false);
    }
  }

  const confidenceWidth = Math.round((estimate.confidence_high - estimate.confidence_low) * 100);

  return (
    <div className="bg-canvas border border-slate-light rounded-feature p-6 space-y-5">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div className="flex-1">
          <p className="text-white font-medium text-sm leading-snug">{market.question}</p>
          {tweet && (
            <p className="text-gray-500 text-xs font-mono mt-1 line-clamp-1">
              via: {tweet.text.slice(0, 80)}…
            </p>
          )}
        </div>
        <button onClick={onClose} className="text-gray-600 hover:text-white text-lg leading-none">×</button>
      </div>

      {/* Direction + EV */}
      <div className="flex items-start gap-6">
        <EdgeBadge direction={signal.direction} edge={signal.edge} />
        <EVDisplay
          evRoi={estimate.ev_roi}
          evThreshold={estimate.ev_threshold}
          horizonLabel={estimate.horizon_label}
          horizonHours={estimate.horizon_hours}
        />
      </div>

      {/* Probability breakdown */}
      <div className="space-y-1">
        <div className="flex justify-between text-xs font-mono text-gray-400">
          <span>P_model</span>
          <span>{(estimate.p_model * 100).toFixed(1)}%</span>
        </div>
        <div className="flex justify-between text-xs font-mono text-gray-400">
          <span>P_market (yes price)</span>
          <span>{(market.yes_price * 100).toFixed(1)}%</span>
        </div>
        <div className="flex justify-between text-xs font-mono text-gray-500">
          <span>Confidence interval</span>
          <span>
            [{(estimate.confidence_low * 100).toFixed(0)}% – {(estimate.confidence_high * 100).toFixed(0)}%]
            <span className="ml-1 text-gray-600">±{confidenceWidth}%</span>
          </span>
        </div>
        <div className="flex justify-between text-xs font-mono text-gray-500">
          <span>Source</span>
          <span className="uppercase">{estimate.source}</span>
        </div>
      </div>

      {/* Kelly sizing */}
      <KellyOutput
        kellyFraction={signal.kelly_fraction}
        fullKelly={signal.full_kelly}
        recommendedSize={signal.recommended_size}
        bankroll={bankroll}
      />

      {/* Fees + gamma decay (STRATEGY §2.1, §2.2) */}
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs font-mono">
        <div className="flex justify-between text-gray-400">
          <span>Taker fee</span>
          <span>{(signal.fee * 100).toFixed(2)}%</span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>Net edge</span>
          <span>{(signal.net_edge * 100).toFixed(2)}%</span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>EV ROI net</span>
          <span>{(signal.ev_roi_net * 100).toFixed(1)}%</span>
        </div>
        <div className="flex justify-between text-gray-400">
          <span>Gamma factor</span>
          <span>{signal.gamma_factor.toFixed(3)}</span>
        </div>
        <div className="flex justify-between text-gray-300 col-span-2 pt-1 border-t border-slate-light">
          <span>Final size (γ-reduced)</span>
          <span className="text-mint">${signal.size_final.toFixed(2)}</span>
        </div>
      </div>

      {/* Microstructure (STRATEGY §1.3) — only when CLOB book was fetched */}
      {signal.microstructure && (
        <div>
          <p className="text-xs font-mono uppercase tracking-wider text-gray-500 mb-1">
            Order book
          </p>
          <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs font-mono text-gray-400">
            <div className="flex justify-between">
              <span>OBI</span>
              <span className={signal.microstructure.obi >= 0 ? 'text-mint' : 'text-danger'}>
                {signal.microstructure.obi.toFixed(3)}
              </span>
            </div>
            <div className="flex justify-between">
              <span>VAMP</span>
              <span>{(signal.microstructure.vamp * 100).toFixed(2)}%</span>
            </div>
            <div className="flex justify-between">
              <span>Spread</span>
              <span>{(signal.microstructure.spread * 100).toFixed(2)}%</span>
            </div>
            <div className="flex justify-between">
              <span>Slippage</span>
              <span>{(signal.microstructure.slippage * 100).toFixed(2)}%</span>
            </div>
            {signal.microstructure.is_thin && (
              <div className="col-span-2 text-danger uppercase tracking-wider mt-1">
                ⚠ Book is thin — large size will eat the spread
              </div>
            )}
          </div>
        </div>
      )}

      {/* Blocked-by-strategy notice */}
      {signal.blocked_reason && (
        <div className="p-2 rounded-card border border-danger bg-slate text-xs font-mono text-danger uppercase tracking-wider text-center">
          BLOCKED · {signal.blocked_reason.replace(/_/g, ' ')}
        </div>
      )}

      {/* Open in Polymarket — Mode B manual entry */}
      {signal.polymarket_url && (
        <a
          href={signal.polymarket_url}
          target="_blank"
          rel="noopener noreferrer"
          className="block w-full py-2 text-center rounded-pill bg-slate border border-mint text-mint font-mono uppercase tracking-wider text-xs hover:bg-mint hover:text-canvas transition-colors"
        >
          Open in Polymarket ↗
        </a>
      )}

      {/* Factors */}
      {estimate.factors.length > 0 && (
        <div>
          <p className="text-xs font-mono uppercase tracking-wider text-gray-500 mb-1">Key factors</p>
          <ul className="space-y-0.5">
            {estimate.factors.map((f, i) => (
              <li key={i} className="text-xs text-gray-300 font-mono">· {f}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Adversarial counterpoint */}
      {estimate.adversarial_counterpoint && (
        <div>
          <button
            onClick={() => setShowAdversarial(!showAdversarial)}
            className="text-xs font-mono uppercase tracking-wider text-uv-dim hover:text-ultraviolet"
          >
            {showAdversarial ? '▲' : '▼'} Counterpoint
          </button>
          {showAdversarial && (
            <div className="mt-2 p-3 rounded-card border border-uv-dim bg-slate">
              <p className="text-xs text-gray-300 leading-relaxed">
                {estimate.adversarial_counterpoint}
              </p>
            </div>
          )}
        </div>
      )}

      {/* BUY / SKIP */}
      {logged ? (
        <div className="text-center font-mono text-sm text-gray-400 uppercase tracking-wider">
          Logged: <span className={logged === 'BUY' ? 'text-mint' : 'text-gray-500'}>{logged}</span>
        </div>
      ) : (
        <div className="flex gap-3">
          <button
            onClick={() => handleDecision('BUY')}
            disabled={logging || signal.direction === 'NONE'}
            className="flex-1 py-3 rounded-pill bg-mint text-canvas font-bold font-mono uppercase tracking-wider text-sm disabled:opacity-40 hover:opacity-90 transition-opacity"
          >
            BUY
          </button>
          <button
            onClick={() => handleDecision('SKIP')}
            disabled={logging}
            className="flex-1 py-3 rounded-pill bg-slate border border-slate-light text-gray-300 font-bold font-mono uppercase tracking-wider text-sm hover:border-gray-500 transition-colors"
          >
            SKIP
          </button>
        </div>
      )}
    </div>
  );
}
