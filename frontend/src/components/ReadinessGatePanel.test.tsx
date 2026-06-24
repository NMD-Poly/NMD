import { describe, expect, it } from 'vitest';
import { readinessStatusTone, readinessSummary } from './ReadinessGatePanel';

describe('readiness gate helpers', () => {
  it('maps BLOCKED status to the danger tone', () => {
    expect(readinessStatusTone('BLOCKED')).toContain('text-danger');
  });

  it('summarizes green locks against the total lock count', () => {
    expect(
      readinessSummary({
        process: {
          status: 'green',
          label: 'Process',
          required: {},
          observed: {},
          blocking_reasons: [],
        },
        system: {
          status: 'green',
          label: 'System',
          required: {},
          observed: {},
          blocking_reasons: [],
        },
        evidence_a: {
          status: 'green',
          label: 'Evidence A',
          required: {},
          observed: {},
          blocking_reasons: [],
        },
        evidence_b: {
          status: 'red',
          label: 'Evidence B',
          required: {},
          observed: {},
          blocking_reasons: ['Needs more fills'],
        },
        gemini_review: {
          status: 'yellow',
          label: 'Gemini/math review',
          required: {},
          observed: {},
          blocking_reasons: [],
        },
        maksym_approval: {
          status: 'red',
          label: 'Maksym approval',
          required: {},
          observed: {},
          blocking_reasons: ['Manual approval missing'],
        },
      }),
    ).toBe('3/6 locks green');
  });
});
