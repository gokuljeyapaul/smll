// @vitest-environment node
/** #162: the opt-in cleanup's visible progress (no time limit) — the
 *  status line names the phase and the elapsed time, and says what an
 *  applied or cancelled run did. Pure copy logic; the Cancel button itself
 *  is driven in real browsers by e2e/a21_model_cleanup_flow.spec.ts. */
import { describe, expect, it } from 'vitest';
import { formatElapsed, llmStatusMessage } from './Review';

describe('llmStatusMessage (#162)', () => {
  it('shows the phase and the elapsed time while running', () => {
    const t0 = 1_000_000;
    expect(llmStatusMessage('running', { phase: 'loading', lines: 0, startedAt: t0 }, null, t0 + 5_000)).toBe(
      'Loading the on-device model… 0:05',
    );
    expect(llmStatusMessage('running', { phase: 'checking', lines: 2, startedAt: t0 }, null, t0 + 75_000)).toBe(
      'Checking 2 uncertain lines with the on-device model… 1:15',
    );
  });

  it('says what an applied run did, and that a cancelled run kept the rules result', () => {
    expect(llmStatusMessage('applied', null, { checkedLines: 3, droppedLines: 1 })).toContain(
      'checked 3 uncertain lines and removed 1',
    );
    expect(llmStatusMessage('applied', null, { checkedLines: 0, droppedLines: 0 })).toContain('nothing to check');
    expect(llmStatusMessage('cancelled')).toContain('cancelled');
  });

  it('formats elapsed time as m:ss', () => {
    expect(formatElapsed(0)).toBe('0:00');
    expect(formatElapsed(61_500)).toBe('1:01');
    expect(formatElapsed(3_600_000)).toBe('60:00');
  });
});
