import { describe, expect, it } from 'vitest';
import { actualBracketDisplay, resultLabel } from './PaperTradingPanel';

describe('paper trade resolved display helpers', () => {
  it('keeps actual bracket neutral while result shows a winning NO trade', () => {
    const trade = {
      actual_bracket: '180-199',
      bracket: '140-159',
      direction: 'NO',
      pnl: 1.47,
      resolved_yes: false,
    };

    const actual = actualBracketDisplay(trade);
    const result = resultLabel(trade);

    expect(actual.label).toBe('180-199');
    expect(actual.className).not.toContain('text-danger');
    expect(actual.className).not.toContain('text-mint');
    expect(result).toEqual({ label: 'WIN', className: 'text-mint' });
  });

  it('keeps actual bracket neutral while result shows a losing YES trade', () => {
    const trade = {
      actual_bracket: '180-199',
      bracket: '140-159',
      direction: 'YES',
      pnl: -10,
      resolved_yes: false,
    };

    const actual = actualBracketDisplay(trade);
    const result = resultLabel(trade);

    expect(actual.label).toBe('180-199');
    expect(actual.className).not.toContain('text-danger');
    expect(actual.className).not.toContain('text-mint');
    expect(result).toEqual({ label: 'LOSS', className: 'text-danger' });
  });
});
