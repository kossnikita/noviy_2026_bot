import { describe, expect, it } from 'vitest';

import {
  formatDateTime,
  formatDurationMs,
  toLocalDateTimeInput,
  toUnixSeconds,
} from './format';

describe('miniapp format helpers', () => {
  it('formats durations', () => {
    expect(formatDurationMs(0)).toBe('0:00');
    expect(formatDurationMs(180000)).toBe('3:00');
    expect(formatDurationMs(270500)).toBe('4:31');
  });

  it('round-trips local datetime input to Unix seconds', () => {
    const local = '2026-12-28T19:45';
    const ts = toUnixSeconds(local);
    expect(ts).not.toBeNull();
    expect(toLocalDateTimeInput(ts)).toBe(local);
  });

  it('rejects invalid dates and empty values', () => {
    expect(toUnixSeconds('')).toBeNull();
    expect(toUnixSeconds('2026-02-30T10:00')).toBeNull();
    expect(toUnixSeconds('not-a-date')).toBeNull();
    expect(toLocalDateTimeInput(null)).toBe('');
    expect(toLocalDateTimeInput(undefined)).toBe('');
    expect(formatDateTime(null)).toBe('—');
    expect(formatDateTime('bad')).toBe('—');
  });

  it('formats ISO dates for display', () => {
    const formatted = formatDateTime('2026-12-28T10:15:00Z');
    expect(formatted).not.toBe('—');
    expect(formatted.length).toBeGreaterThan(8);
    expect(formatDateTime('2026-12-28T10:15:00')).not.toBe('—');
  });
});
