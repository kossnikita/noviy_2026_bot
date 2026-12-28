import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { resetApiCaches } from './api';
import {
  SLOT_WIN_ANIMATION_MS,
  SLOT_WIN_DISPLAY_MS,
  createSlotWinQueue,
  handleSlotWinMessage,
  parseSlotWin,
} from './slot_wins';
import type { SlotWinNotification } from './types';

function makeNotification(id: number): SlotWinNotification {
  return {
    id,
    winnerName: `Winner ${id}`,
    prizeTitle: `Prize ${id}`,
    wonAt: new Date('2026-01-01T00:00:00Z'),
  };
}

describe('slot_wins parsing', () => {
  beforeEach(() => {
    resetApiCaches();
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('parses valid slot_win messages', () => {
    expect(
      parseSlotWin({
        id: '10',
        user_id: '20',
        prize: { name: 'mug', title: 'Кружка' },
        won_at: '2026-01-02T03:04:05Z',
      }),
    ).toEqual({
      id: 10,
      user_id: 20,
      prize: { name: 'mug', title: 'Кружка' },
      won_at: '2026-01-02T03:04:05Z',
    });
  });

  it('validates required fields and applies fallbacks', () => {
    expect(parseSlotWin({ user_id: 1 })).toBeNull();
    expect(parseSlotWin({ id: 1 })).toBeNull();
    expect(parseSlotWin({ id: 1, user_id: 0 })).toBeNull();
    expect(parseSlotWin(null)).toBeNull();
    expect(parseSlotWin({ id: 1, user_id: 2 })).toEqual({
      id: 1,
      user_id: 2,
      prize: { name: '', title: 'Unknown Prize' },
      won_at: '',
    });
    expect(parseSlotWin({ id: 1, user_id: 2, prize: { name: 'x', title: '' } })?.prize.title).toBe(
      'Unknown Prize',
    );
  });

  it('resolves winner name from API and builds notification', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        expect(url).toBe('/api/users/77');
        return {
          ok: true,
          status: 200,
          json: async () => ({ display_name: 'Alice' }),
        } as unknown as Response;
      }),
    );

    const notification = await handleSlotWinMessage(
      {
        id: 5,
        user_id: 77,
        prize: { name: 'cup', title: 'Cup' },
        won_at: '2026-01-02T03:04:05Z',
      },
      (p) => `/api/${p}`,
      () => ({ Authorization: 'Bearer test' }),
    );

    expect(notification).toEqual({
      id: 5,
      winnerName: 'Alice',
      prizeTitle: 'Cup',
      wonAt: new Date('2026-01-02T03:04:05Z'),
    });
  });

  it('returns null for invalid messages', async () => {
    const notification = await handleSlotWinMessage(
      { id: 1 },
      (p) => `/api/${p}`,
      () => ({}),
    );
    expect(notification).toBeNull();
  });
});

describe('slot win notification queue', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('shows notifications sequentially with display and hide timings', () => {
    const onShow = vi.fn();
    const onHide = vi.fn();
    const queue = createSlotWinQueue({ onShow, onHide });
    const first = makeNotification(1);
    const second = makeNotification(2);

    queue.enqueue(first);
    queue.enqueue(second);
    expect(onShow).toHaveBeenCalledTimes(1);
    expect(onShow).toHaveBeenLastCalledWith(first);

    vi.advanceTimersByTime(SLOT_WIN_DISPLAY_MS - 1);
    expect(onHide).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onHide).toHaveBeenCalledTimes(1);
    expect(onShow).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(SLOT_WIN_ANIMATION_MS - 1);
    expect(onShow).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1);
    expect(onShow).toHaveBeenCalledTimes(2);
    expect(onShow).toHaveBeenLastCalledWith(second);

    vi.advanceTimersByTime(SLOT_WIN_DISPLAY_MS);
    expect(onHide).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(SLOT_WIN_ANIMATION_MS);
    expect(onShow).toHaveBeenCalledTimes(2);
  });

  it('cancels pending notifications on stop', () => {
    const onShow = vi.fn();
    const onHide = vi.fn();
    const queue = createSlotWinQueue({ onShow, onHide });

    queue.enqueue(makeNotification(1));
    queue.stop();
    vi.advanceTimersByTime(SLOT_WIN_DISPLAY_MS + SLOT_WIN_ANIMATION_MS);
    expect(onShow).toHaveBeenCalledTimes(1);
    expect(onHide).not.toHaveBeenCalled();

    queue.enqueue(makeNotification(2));
    expect(onShow).toHaveBeenCalledTimes(1);
  });
});
