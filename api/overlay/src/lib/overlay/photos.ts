import type { DisplayedPhoto, OverlayConfig, Photo } from './types';
import { fetchJson, getUserName } from './api';
import { clampNum, resolveUrl } from '../utils';

export const PHOTO_AUTO_HIDE_MS = 10000;

export type Stoppable = {
  stop(): void;
};

export type PhotoPollingOptions = {
  cfg: OverlayConfig;
  apiUrl: (p: string) => string;
  headers: () => HeadersInit;
  originHttp: string;
  onPhoto: (url: string, caption: string) => void;
};

export function startPhotoPolling(options: PhotoPollingOptions): Stoppable {
  const { cfg, apiUrl, headers, originHttp, onPhoto } = options;
  let stopped = false;
  let sleepTimer: ReturnType<typeof setTimeout> | null = null;
  let sleepResolve: (() => void) | null = null;

  const sleep = (ms: number) =>
    new Promise<void>((resolve) => {
      if (stopped) {
        resolve();
        return;
      }
      sleepResolve = resolve;
      sleepTimer = setTimeout(() => {
        sleepTimer = null;
        sleepResolve = null;
        resolve();
      }, ms);
    });

  const stop = () => {
    stopped = true;
    if (sleepTimer) {
      clearTimeout(sleepTimer);
      sleepTimer = null;
    }
    if (sleepResolve) {
      const resolve = sleepResolve;
      sleepResolve = null;
      resolve();
    }
  };

  const interval = () => clampNum(cfg.PHOTO_POLL_INTERVAL_MS, 500, 30000);
  const displayMs = () => clampNum(cfg.PHOTO_DISPLAY_MS, 0, 600000);

  void (async () => {
    let lastPhotoId = 0;
    try {
      const init = await fetchJson<unknown>(apiUrl('photos?limit=100&offset=0'), headers);
      if (Array.isArray(init)) {
        for (const p of init as Photo[]) {
          const id = Number(p?.id || 0);
          if (id > lastPhotoId) lastPhotoId = id;
        }
      }
    } catch {
      /* ignore */
    }

    while (!stopped) {
      try {
        const url = apiUrl(
          `photos?limit=100&offset=0&after_id=${encodeURIComponent(String(lastPhotoId))}`,
        );
        const data = await fetchJson<unknown>(url, headers);
        if (stopped) break;
        const arr = Array.isArray(data) ? (data as Photo[]) : [];
        if (arr.length) {
          arr.sort((a, b) => (a.id || 0) - (b.id || 0));
          for (const p of arr) {
            if (stopped) break;
            if ((p.id || 0) <= lastPhotoId) continue;
            lastPhotoId = p.id;
            const by = await getUserName(String(p.added_by || ''), apiUrl, headers);
            if (stopped) break;
            const caption = `${p.name || 'Photo'}${by ? ` | by ${by}` : ''}`;
            onPhoto(resolveUrl(originHttp, p.url), caption);
            await sleep(displayMs() + 150);
          }
        }
      } catch {
        /* ignore */
      }
      if (stopped) break;
      await sleep(interval());
    }
  })();

  return { stop };
}

export type PhotoDisplayCallbacks = {
  onShow: (photo: DisplayedPhoto) => void;
  onHide: () => void;
};

export type PhotoDisplay = {
  show(url: string, caption: string): void;
  stop(): void;
};

export function createPhotoDisplay(callbacks: PhotoDisplayCallbacks): PhotoDisplay {
  let hideTimer: ReturnType<typeof setTimeout> | null = null;
  let renderId = 0;
  let stopped = false;

  return {
    show(url: string, caption: string) {
      if (stopped) return;
      renderId += 1;
      callbacks.onShow({ url, caption, renderId });
      if (hideTimer) clearTimeout(hideTimer);
      hideTimer = setTimeout(() => {
        hideTimer = null;
        callbacks.onHide();
      }, PHOTO_AUTO_HIDE_MS);
    },
    stop() {
      stopped = true;
      if (hideTimer) {
        clearTimeout(hideTimer);
        hideTimer = null;
      }
    },
  };
}
