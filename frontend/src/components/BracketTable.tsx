import { CountSignal, Market } from '../api/client';
import { formatProbabilityPrice } from '../utils/formatters';

interface BracketRow {
  market: Market;
  signal: CountSignal | null;
  isLoading: boolean;
  error: boolean;
}

interface Props {
  rows: BracketRow[];
  selectedMarketId: string | null;
  onSelect: (market: Market) => void;
}

function directionColor(direction: string) {
  if (direction === 'YES') return 'text-mint';
  if (direction === 'NO') return 'text-danger';
  return 'text-gray-500';
}

function edgeColor(edge: number) {
  if (edge > 0.02) return 'text-mint';
  if (edge < -0.02) return 'text-danger';
  return 'text-gray-500';
}

export function probabilityDisplay(signal: Pick<CountSignal, 'p_model' | 'p_final'>): {
  primary: string;
  secondary: string | null;
} {
  const primary = `${(signal.p_final * 100).toFixed(1)}%`;
  const roundedModel = `${(signal.p_model * 100).toFixed(1)}%`;
  if (primary === roundedModel) {
    return { primary, secondary: null };
  }
  return { primary, secondary: `model ${roundedModel}` };
}

function hasMarketPrice(signal: CountSignal | null, market: Market) {
  const price = signal ? signal.p_market : market.yes_price;
  return price !== null && price > 0;
}

function reasonLabel(signal: CountSignal, market: Market): string {
  if (market.closed || signal.blocked_reasons.includes('market_closed')) return 'Closed';
  if (market.accepting_orders === false || signal.blocked_reasons.includes('orders_closed')) {
    return 'Orders off';
  }
  if (!market.is_tradable || signal.blocked_reasons.includes('not_tradable')) return 'Read-only';
  if (signal.window_status === 'not_started') return 'Not started';
  if (signal.blocked_reasons.includes('book_unavailable')) return 'No book';
  if (signal.blocked_reasons.includes('high_slippage')) return 'Slippage';
  if (signal.blocked_reasons.includes('missing_price')) return 'No quote';
  if (signal.blocked_reasons.includes('wide_spread')) return 'Wide spread';
  if (
    signal.blocked_reasons.includes('low_liquidity') ||
    signal.blocked_reasons.includes('low_depth')
  ) {
    return 'Low liquidity';
  }
  if (signal.blocked_reasons.includes('short_horizon')) return 'Horizon';
  if (signal.blocked_reasons.includes('insufficient_observation')) return 'Low obs';
  if (signal.blocked_reasons.includes('degraded_count')) return 'Count';
  if (signal.blocked_reasons.includes('price_floor')) return 'Floor';
  if (signal.blocked_reasons.includes('delta_cap')) return 'Delta cap';
  if (signal.blocked_reasons.includes('ev_below_threshold')) return 'EV low';
  return signal.direction;
}

function bracketLabel(signal: CountSignal | null, market: Market) {
  if (signal) {
    const max = signal.bracket_max === null ? '∞' : signal.bracket_max;
    return `${signal.bracket_min}–${max}`;
  }
  // Fallback: parse from question
  const m = market.question.match(/post\s+(\d+)[–\-](\d+)/i);
  if (m) return `${m[1]}–${m[2]}`;
  const o = market.question.match(/post\s+(\d+)\+/i);
  if (o) return `${o[1]}+`;
  return '?';
}

export function BracketTable({ rows, selectedMarketId, onSelect }: Props) {
  if (rows.length === 0) {
    return (
      <p className="py-4 text-center font-mono text-xs text-gray-600">No brackets available</p>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-white/[0.08] bg-white/[0.015]">
      <table className="w-full border-separate border-spacing-0 text-xs font-mono">
        <thead className="sticky top-0 z-10 bg-slate">
          <tr className="text-gray-600 uppercase tracking-[0.14em]">
            <th className="border-b border-white/[0.08] px-3 py-2.5 text-left">Bracket</th>
            <th className="border-b border-white/[0.08] px-3 py-2.5 text-right">P_final</th>
            <th className="border-b border-white/[0.08] px-3 py-2.5 text-right">Market</th>
            <th className="border-b border-white/[0.08] px-3 py-2.5 text-right">Edge</th>
            <th className="border-b border-white/[0.08] px-3 py-2.5 text-right">Kelly</th>
            <th className="border-b border-white/[0.08] px-3 py-2.5 text-right">Action</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ market, signal, isLoading, error }) => {
            const isSelected = market.id === selectedMarketId;
            const hasPrice = hasMarketPrice(signal, market);
            const label = bracketLabel(signal, market);
            return (
              <tr
                key={market.id}
                id={`bracket-row-${label}`}
                onClick={() => onSelect(market)}
                className={`cursor-pointer transition-colors ${
                  isSelected ? 'bg-mint/[0.08] text-white' : 'text-gray-300 hover:bg-white/[0.035]'
                }`}
              >
                <td className="border-b border-white/[0.06] px-3 py-3">
                  <span className={isSelected ? 'text-mint font-bold' : ''}>
                    {isSelected ? '• ' : '  '}
                    {label}
                  </span>
                </td>
                <td className="border-b border-white/[0.06] px-3 text-right">
                  {isLoading ? (
                    <span className="text-gray-600 animate-pulse">…</span>
                  ) : error ? (
                    <span className="text-danger">ERR</span>
                  ) : signal ? (
                    (() => {
                      const display = probabilityDisplay(signal);
                      return (
                        <span
                          className={signal.direction !== 'NONE' ? 'text-white' : 'text-gray-500'}
                        >
                          <span>{display.primary}</span>
                          {display.secondary ? (
                            <span className="block text-[10px] text-gray-600">
                              {display.secondary}
                            </span>
                          ) : null}
                        </span>
                      );
                    })()
                  ) : (
                    <span className="text-gray-600">–</span>
                  )}
                </td>
                <td className="border-b border-white/[0.06] px-3 text-right text-gray-400">
                  {formatProbabilityPrice(signal ? signal.p_market : market.yes_price)}
                </td>
                <td className="border-b border-white/[0.06] px-3 text-right">
                  {signal && hasPrice && signal.edge !== null ? (
                    <span className={edgeColor(signal.edge)}>
                      {signal.edge > 0 ? '+' : ''}
                      {(signal.edge * 100).toFixed(1)}%
                    </span>
                  ) : (
                    <span className="text-gray-600">–</span>
                  )}
                </td>
                <td className="border-b border-white/[0.06] px-3 text-right text-gray-400">
                  {signal && hasPrice && signal.kelly_fraction !== null && signal.kelly_fraction > 0
                    ? `${(signal.kelly_fraction * 100).toFixed(1)}%`
                    : '–'}
                </td>
                <td className="border-b border-white/[0.06] px-3 text-right">
                  {signal && hasPrice ? (
                    <span className={`font-bold ${directionColor(signal.direction)}`}>
                      {signal.is_actionable ? signal.direction : reasonLabel(signal, market)}
                    </span>
                  ) : signal ? (
                    <span className="text-gray-600">{reasonLabel(signal, market)}</span>
                  ) : (
                    <span className="text-gray-600">–</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
