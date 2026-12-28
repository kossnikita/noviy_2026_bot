import type { OverlayConfig, RawOverlayConfig } from './types';

const DEFAULT_PHOTO_POLL_INTERVAL_MS = 2000;
const DEFAULT_PHOTO_DISPLAY_MS = 10000;
const DEFAULT_QUEUE_POLL_INTERVAL_MS = 2000;
const DEFAULT_WS_TOKEN_MODE = 'none';

function numberOrDefault(value: unknown, fallback: number): number {
  const n = Number(value ?? fallback);
  return Number.isFinite(n) ? n : fallback;
}

function loadSpotifyToken(raw: RawOverlayConfig, win: Window): string | undefined {
  let t = String(raw.SPOTIFY_OAUTH_TOKEN || '');
  if (!t) {
    t = String(win.__NOVIY_ENV__?.SPOTIFY_OAUTH_TOKEN || win.SPOTIFY_OAUTH_TOKEN || '');
  }
  if (!t) {
    try {
      const meta = win.document?.querySelector('meta[name="SPOTIFY_OAUTH_TOKEN"]') as HTMLMetaElement | null;
      if (meta && meta.content) t = meta.content;
    } catch {
      /* ignore DOM errors */
    }
  }
  t = t.trim();
  if (!t) {
    console.warn(
      'overlay: SPOTIFY_OAUTH_TOKEN not provided in page config; ' +
        'will try to fetch it from backend (/api/spotify/token) when needed.',
    );
    return undefined;
  }
  return t;
}

export function loadOverlayConfig(win: Window = window): OverlayConfig {
  const raw = win.__NOVIY_OVERLAY__ || {};
  const tokenMode = String(raw.WS_TOKEN_MODE || DEFAULT_WS_TOKEN_MODE).trim();
  return {
    OVERLAY_API_TOKEN: String(raw.OVERLAY_API_TOKEN || '').trim(),
    WS_URL: String(raw.WS_URL || '').trim(),
    PHOTO_POLL_INTERVAL_MS: numberOrDefault(raw.PHOTO_POLL_INTERVAL_MS, DEFAULT_PHOTO_POLL_INTERVAL_MS),
    PHOTO_DISPLAY_MS: numberOrDefault(raw.PHOTO_DISPLAY_MS, DEFAULT_PHOTO_DISPLAY_MS),
    QUEUE_POLL_INTERVAL_MS: numberOrDefault(raw.QUEUE_POLL_INTERVAL_MS, DEFAULT_QUEUE_POLL_INTERVAL_MS),
    SPOTIFY_OAUTH_TOKEN: loadSpotifyToken(raw, win),
    WS_TOKEN_MODE: tokenMode || DEFAULT_WS_TOKEN_MODE,
  };
}
