import { describe, expect, it } from 'vitest';
import { probabilityDisplay } from './BracketTable';

describe('BracketTable probability display', () => {
  it('uses p_final as the primary probability compared with market price', () => {
    const display = probabilityDisplay({
      p_model: 0.0001,
      p_final: 0.1211,
    });

    expect(display.primary).toBe('12.1%');
    expect(display.secondary).toBe('model 0.0%');
  });

  it('omits diagnostic model text when p_final and p_model are effectively equal', () => {
    const display = probabilityDisplay({
      p_model: 0.4822,
      p_final: 0.48224,
    });

    expect(display.primary).toBe('48.2%');
    expect(display.secondary).toBeNull();
  });
});
