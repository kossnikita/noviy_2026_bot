import { describe, expect, it } from 'vitest';

import {
  formatDateTime,
  formatDurationMs,
  formatFileSize,
  formatFullName,
  formatMoney,
  pluralize,
  toLocalDateTimeInput,
  toUnixSeconds,
  userDisplayName,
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

  it('formats money from minor units', () => {
    expect(formatMoney(500000, 'KZT')).toContain('5');
    expect(formatMoney(500000, 'KZT')).toContain('₸');
    expect(formatMoney(null, 'KZT')).toBe('—');
    expect(formatMoney(1000, null)).toBe('—');
  });

  it('formats user names and falls back to username or id', () => {
    expect(
      formatFullName({ first_name: ' Alice ', last_name: 'Smith' }),
    ).toBe('Alice Smith');
    expect(
      userDisplayName({ first_name: null, last_name: null, username: 'alice', id: 1 }),
    ).toBe('@alice');
    expect(
      userDisplayName({ first_name: null, last_name: null, username: null, id: 2 }),
    ).toBe('ID 2');
  });

  it('pluralizes Russian nouns and formats file size', () => {
    expect(pluralize(1, ['трек', 'трека', 'треков'])).toBe('трек');
    expect(pluralize(2, ['трек', 'трека', 'треков'])).toBe('трека');
    expect(pluralize(5, ['трек', 'трека', 'треков'])).toBe('треков');
    expect(pluralize(11, ['трек', 'трека', 'треков'])).toBe('треков');
    expect(formatFileSize(1024)).toBe('1 КБ');
    expect(formatFileSize(2 * 1024 * 1024)).toBe('2,0 МиБ');
  });
});
