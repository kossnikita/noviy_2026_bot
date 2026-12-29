import { describe, expect, it } from 'vitest';

import {
  financeSummaryText,
  trackAcceptanceState,
  trackTimerNote,
} from './domain';

describe('track acceptance state', () => {
  it('is open when the manual flag is on and the timer is in the future', () => {
    const closeAt = 1798490000;
    const view = trackAcceptanceState({
      accepting_enabled: true,
      closed: false,
      close_at_ts: closeAt,
    });
    expect(view.checked).toBe(true);
    expect(view.disabled).toBe(false);
    expect(view.lamp).toBe('on');
    expect(view.description).toContain('Открыт');
    expect(view.description).toContain('закроется');
  });

  it('shows manual pause without losing the timer note', () => {
    const view = trackAcceptanceState({
      accepting_enabled: false,
      closed: false,
      close_at_ts: 1798490000,
    });
    expect(view.checked).toBe(false);
    expect(view.disabled).toBe(false);
    expect(view.lamp).toBe('warn');
    expect(view.description).toContain('Приостановлен вручную');
    expect(view.description).toContain('закроется');
  });

  it('disables the switch when the timer already closed acceptance', () => {
    const view = trackAcceptanceState({
      accepting_enabled: true,
      closed: true,
      close_at_ts: 1,
    });
    expect(view.checked).toBe(false);
    expect(view.disabled).toBe(true);
    expect(view.lamp).toBe('danger');
    expect(view.description).toContain('Закрыт по таймеру');
  });

  it('supports the settings snapshot field names', () => {
    const view = trackAcceptanceState({
      max_tracks_per_user: 3,
      max_track_duration_ms: 180000,
      tracks_close_at_ts: null,
      tracks_closed: false,
      tracks_accepting_enabled: true,
      tracks_accepting: true,
      event_timezone: 'UTC',
    });
    expect(view.checked).toBe(true);
    expect(trackTimerNote({
      max_tracks_per_user: 3,
      max_track_duration_ms: 180000,
      tracks_close_at_ts: null,
      tracks_closed: false,
      tracks_accepting_enabled: true,
      tracks_accepting: true,
      event_timezone: 'UTC',
    })).toBe('Автозакрытие не задано.');
  });
});

describe('finance summary text', () => {
  it('returns an empty label when there are no collections', () => {
    expect(
      financeSummaryText({
        available: false,
        collections_count: 0,
        unpaid_count: 4,
      }),
    ).toBe('Сборы не созданы');
  });

  it('uses Russian plural forms for collections and unpaid guests', () => {
    expect(
      financeSummaryText({
        available: true,
        collections_count: 1,
        unpaid_count: 1,
      }),
    ).toBe('1 сбор · 1 не оплатил');
    expect(
      financeSummaryText({
        available: true,
        collections_count: 2,
        unpaid_count: 3,
      }),
    ).toBe('2 сбора · 3 не оплатили');
    expect(
      financeSummaryText({
        available: true,
        collections_count: 5,
        unpaid_count: 0,
      }),
    ).toBe('5 сборов · 0 не оплатили');
  });
});
