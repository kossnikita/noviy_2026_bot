import type { SlotWin, SlotWinNotification } from './types';
import { getUserName } from './api';

export const SLOT_WIN_DISPLAY_MS = 5000;
export const SLOT_WIN_ANIMATION_MS = 400;

export function parseSlotWin(msg: unknown): SlotWin | null {
  if (!msg || typeof msg !== 'object') return null;
  const rec = msg as Record<string, unknown>;
  const prizeRaw = rec.prize;
  const prize =
    prizeRaw && typeof prizeRaw === 'object' ? (prizeRaw as Record<string, unknown>) : {};
  const win: SlotWin = {
    id: Number(rec.id || 0),
    user_id: Number(rec.user_id || 0),
    prize: {
      name: String(prize.name || ''),
      title: String(prize.title || 'Unknown Prize'),
    },
    won_at: String(rec.won_at || ''),
  };
  if (!win.id || !win.user_id) return null;
  return win;
}

export async function handleSlotWinMessage(
  msg: unknown,
  apiUrl: (p: string) => string,
  headers: () => HeadersInit,
): Promise<SlotWinNotification | null> {
  try {
    const win = parseSlotWin(msg);
    if (!win) {
      console.warn('overlay: invalid slot_win message', msg);
      return null;
    }

    console.log('overlay: received slot_win via WS', win);

    const winnerName = await getUserName(String(win.user_id), apiUrl, headers);

    return {
      id: win.id,
      winnerName: winnerName || `User ${win.user_id}`,
      prizeTitle: win.prize.title,
      wonAt: new Date(win.won_at),
    };
  } catch (err) {
    console.warn('overlay: failed to process slot_win message', err);
    return null;
  }
}

export type SlotWinQueueCallbacks = {
  onShow: (notification: SlotWinNotification) => void;
  onHide: () => void;
};

export type SlotWinQueue = {
  enqueue: (notification: SlotWinNotification) => void;
  stop: () => void;
};

export function createSlotWinQueue(callbacks: SlotWinQueueCallbacks): SlotWinQueue {
  const queue: SlotWinNotification[] = [];
  let isShowing = false;
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const schedule = (fn: () => void, ms: number) => {
    timer = setTimeout(() => {
      timer = null;
      fn();
    }, ms);
  };

  const processNext = () => {
    if (stopped || isShowing || queue.length === 0) return;
    isShowing = true;
    const notification = queue.shift()!;
    callbacks.onShow(notification);
    schedule(() => {
      callbacks.onHide();
      schedule(() => {
        isShowing = false;
        if (queue.length > 0) {
          processNext();
        }
      }, SLOT_WIN_ANIMATION_MS);
    }, SLOT_WIN_DISPLAY_MS);
  };

  return {
    enqueue(notification: SlotWinNotification) {
      if (stopped) return;
      queue.push(notification);
      processNext();
    },
    stop() {
      stopped = true;
      queue.length = 0;
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
    },
  };
}
