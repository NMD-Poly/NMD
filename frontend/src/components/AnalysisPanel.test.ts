import { describe, expect, it } from 'vitest';
import type { CountSignal } from '../api/client';
import { bracketLabel, paperTradeBracketKey } from './AnalysisPanel';

describe('AnalysisPanel bracket keys', () => {
  it('keeps display labels separate from persisted source-link keys', () => {
    const signal = {
      bracket: '<40',
      bracket_min: 0,
      bracket_max: 39,
    } as CountSignal;

    expect(bracketLabel(signal)).toBe('0–39');
    expect(paperTradeBracketKey(signal)).toBe('<40');
  });
});
