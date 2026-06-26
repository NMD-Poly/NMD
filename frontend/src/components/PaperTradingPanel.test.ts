import { describe, expect, it } from 'vitest';
import { actualBracketDisplay, fillActionState, resultLabel } from './PaperTradingPanel';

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

describe('paper trade fill action state', () => {
  it('flags pending fill metadata as requiring operator action', () => {
    const state = fillActionState({
      fill_status: 'pending',
      actual_fill_price: null,
      filled_size: null,
      manual_filled_at: null,
      fill_failure_reason: null,
    });

    expect(state).toEqual({
      actionRequired: true,
      label: 'Needs fill/no-fill',
      tone: 'bad',
    });
  });

  it('treats filled and no-fill rows as closed evidence states', () => {
    expect(
      fillActionState({
        fill_status: 'filled',
        actual_fill_price: 0.61,
        filled_size: 24.5,
        manual_filled_at: '2026-06-26T18:40:00Z',
        fill_failure_reason: null,
      })
    ).toEqual({
      actionRequired: false,
      label: 'Fill captured',
      tone: 'good',
    });

    expect(
      fillActionState({
        fill_status: 'no_fill',
        actual_fill_price: null,
        filled_size: null,
        manual_filled_at: null,
        fill_failure_reason: 'spread moved',
      })
    ).toEqual({
      actionRequired: false,
      label: 'No-fill captured',
      tone: 'neutral',
    });
  });

  it('keeps filled rows actionable until the fill timestamp is present', () => {
    const state = fillActionState({
      fill_status: 'filled',
      actual_fill_price: 0.61,
      filled_size: 24.5,
      manual_filled_at: null,
      fill_failure_reason: null,
    });

    expect(state.actionRequired).toBe(true);
    expect(state.label).toBe('Needs fill/no-fill');
  });
});
