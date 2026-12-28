import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { loadOverlayConfig } from './config';

describe('loadOverlayConfig', () => {
  let warnSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    delete window.__NOVIY_OVERLAY__;
    delete window.__NOVIY_ENV__;
    delete window.SPOTIFY_OAUTH_TOKEN;
    document.head
      .querySelectorAll('meta[name="SPOTIFY_OAUTH_TOKEN"]')
      .forEach((m) => m.remove());
    warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('uses defaults when config is missing', () => {
    const cfg = loadOverlayConfig(window);
    expect(cfg.OVERLAY_API_TOKEN).toBe('');
    expect(cfg.WS_URL).toBe('');
    expect(cfg.PHOTO_POLL_INTERVAL_MS).toBe(2000);
    expect(cfg.PHOTO_DISPLAY_MS).toBe(10000);
    expect(cfg.QUEUE_POLL_INTERVAL_MS).toBe(2000);
    expect(cfg.WS_TOKEN_MODE).toBe('none');
    expect(cfg.SPOTIFY_OAUTH_TOKEN).toBeUndefined();
    expect(warnSpy).toHaveBeenCalledTimes(1);
  });

  it('trims strings and parses intervals', () => {
    window.__NOVIY_OVERLAY__ = {
      OVERLAY_API_TOKEN: '  api-token  ',
      WS_URL: '  ws://example.com/ws  ',
      PHOTO_POLL_INTERVAL_MS: '3000',
      PHOTO_DISPLAY_MS: 500,
      QUEUE_POLL_INTERVAL_MS: '1000',
      WS_TOKEN_MODE: '  query:access_token  ',
      SPOTIFY_OAUTH_TOKEN: '  spotify-token  ',
    };
    const cfg = loadOverlayConfig(window);
    expect(cfg).toEqual({
      OVERLAY_API_TOKEN: 'api-token',
      WS_URL: 'ws://example.com/ws',
      PHOTO_POLL_INTERVAL_MS: 3000,
      PHOTO_DISPLAY_MS: 500,
      QUEUE_POLL_INTERVAL_MS: 1000,
      SPOTIFY_OAUTH_TOKEN: 'spotify-token',
      WS_TOKEN_MODE: 'query:access_token',
    });
    expect(warnSpy).not.toHaveBeenCalled();
  });

  it('falls back to defaults for invalid numeric values and empty token mode', () => {
    window.__NOVIY_OVERLAY__ = {
      PHOTO_POLL_INTERVAL_MS: 'not-a-number',
      PHOTO_DISPLAY_MS: '',
      QUEUE_POLL_INTERVAL_MS: null as unknown as string,
      WS_TOKEN_MODE: '   ',
    };
    const cfg = loadOverlayConfig(window);
    expect(cfg.PHOTO_POLL_INTERVAL_MS).toBe(2000);
    expect(cfg.PHOTO_DISPLAY_MS).toBe(0);
    expect(cfg.QUEUE_POLL_INTERVAL_MS).toBe(2000);
    expect(cfg.WS_TOKEN_MODE).toBe('none');
  });

  it('reads Spotify token fallbacks in order', () => {
    window.__NOVIY_ENV__ = { SPOTIFY_OAUTH_TOKEN: '  env-token  ' };
    window.SPOTIFY_OAUTH_TOKEN = 'global-token';
    expect(loadOverlayConfig(window).SPOTIFY_OAUTH_TOKEN).toBe('env-token');

    delete window.__NOVIY_ENV__;
    expect(loadOverlayConfig(window).SPOTIFY_OAUTH_TOKEN).toBe('global-token');

    delete window.SPOTIFY_OAUTH_TOKEN;
    const meta = document.createElement('meta');
    meta.name = 'SPOTIFY_OAUTH_TOKEN';
    meta.content = '  meta-token  ';
    document.head.appendChild(meta);
    expect(loadOverlayConfig(window).SPOTIFY_OAUTH_TOKEN).toBe('meta-token');
    expect(warnSpy).not.toHaveBeenCalled();
  });
});
