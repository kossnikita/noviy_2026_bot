import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { OverlayConfig } from './types';
import { resetApiCaches } from './api';
import {
  SPOTIFY_AUTH_POLL_INTERVAL_MS,
  SPOTIFY_POLL_INTERVAL_MS,
  SPOTIFY_POLL_START_DELAY_MS,
  SPOTIFY_TOKEN_THROTTLE_MS,
  createSpotifyController,
  spotifyLoginUrl,
} from './spotify';

const baseCfg: OverlayConfig = {
  OVERLAY_API_TOKEN: 'api-token',
  WS_URL: '',
  PHOTO_POLL_INTERVAL_MS: 2000,
  PHOTO_DISPLAY_MS: 10000,
  QUEUE_POLL_INTERVAL_MS: 2000,
  WS_TOKEN_MODE: 'none',
};

function jsonResponse(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
    text: async () => JSON.stringify(data),
  } as unknown as Response;
}

function makeController(overrides: Partial<OverlayConfig> = {}, requesterId: number | undefined = undefined) {
  const setStatus = vi.fn();
  const onTrack = vi.fn();
  const onAuthPanel = vi.fn();
  const controller = createSpotifyController({
    cfg: { ...baseCfg, ...overrides },
    apiUrl: (p) => `/api/${p}`,
    headers: () => ({ Authorization: 'Bearer api-token' }),
    setStatus,
    onTrack,
    onAuthPanel,
    getTrackRequester: () => requesterId,
  });
  return { controller, setStatus, onTrack, onAuthPanel };
}

describe('spotify controller', () => {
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

  it('builds login URL and handles missing token', () => {
    expect(spotifyLoginUrl(baseCfg, (p) => `/api/${p}`)).toBe(
      `${window.location.origin}/api/spotify/login?token=api-token`,
    );
    expect(spotifyLoginUrl({ ...baseCfg, OVERLAY_API_TOKEN: ' ' }, (p) => `/api/${p}`)).toBeNull();
  });

  it('fetches token from backend, throttles 60s and supports force', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-01T00:00:00Z'));
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      expect(String(input)).toBe('/api/spotify/token');
      expect((init?.headers as Record<string, string>)?.Authorization).toBe('Bearer api-token');
      return jsonResponse({ access_token: ' sp-token ', expires_at: 2000000000 });
    });
    vi.stubGlobal('fetch', fetchMock);
    const { controller, onAuthPanel } = makeController();

    expect(await controller.fetchAccessTokenFromBackend()).toBe('sp-token');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(onAuthPanel).toHaveBeenCalledWith(false);

    vi.advanceTimersByTime(SPOTIFY_TOKEN_THROTTLE_MS - 1);
    expect(await controller.fetchAccessTokenFromBackend()).toBe('sp-token');
    expect(fetchMock).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(1);
    expect(await controller.fetchAccessTokenFromBackend()).toBe('sp-token');
    expect(fetchMock).toHaveBeenCalledTimes(2);

    expect(await controller.fetchAccessTokenFromBackend({ force: true })).toBe('sp-token');
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('handles 409 and 401/403 token errors via auth panel', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Custom login required' }, 409)),
    );
    let ctx = makeController();
    expect(await ctx.controller.fetchAccessTokenFromBackend()).toBeNull();
    expect(ctx.onAuthPanel).toHaveBeenCalledWith(true, 'Custom login required');

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({}, 401)));
    ctx = makeController();
    expect(await ctx.controller.fetchAccessTokenFromBackend()).toBeNull();
    expect(ctx.onAuthPanel).toHaveBeenCalledWith(
      true,
      'Spotify auth requires a valid OVERLAY_API_TOKEN.',
    );

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({}, 403)));
    ctx = makeController();
    expect(await ctx.controller.fetchAccessTokenFromBackend()).toBeNull();
    expect(ctx.onAuthPanel).toHaveBeenCalledWith(
      true,
      'Spotify auth requires a valid OVERLAY_API_TOKEN.',
    );
  });

  it('prefers SPOTIFY_OAUTH_TOKEN over backend fetch', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { controller } = makeController({ SPOTIFY_OAUTH_TOKEN: 'static-token' });
    expect(await controller.getAccessToken()).toBe('static-token');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('caches access token until 30s before expiry', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-01T00:00:00Z'));
    const expiresAtSec = Math.floor(Date.now() / 1000) + 100;
    const fetchMock = vi.fn(async () =>
      jsonResponse({ access_token: 'short-token', expires_at: expiresAtSec }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const { controller } = makeController();

    expect(await controller.getAccessToken()).toBe('short-token');
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // 60s later: backend throttle would skip, but cached token is still before expires-30s.
    vi.advanceTimersByTime(60_000);
    expect(await controller.getAccessToken()).toBe('short-token');
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // 10s before expiry: within 30s safety margin, fetch is attempted (throttle expired).
    vi.advanceTimersByTime(10_000);
    expect(await controller.getAccessToken()).toBe('short-token');
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('polls currently-playing, renders track changes and dedupes ids', async () => {
    let currentItem: Record<string, unknown> = {
      type: 'track',
      id: 't1',
      name: 'Song One',
      artists: [{ name: 'Artist A' }, { name: '' }, { name: 'Artist B' }],
      album: { images: [{ url: 'https://img/1.jpg' }] },
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/users/42')) {
        return jsonResponse({ display_name: 'Alice' });
      }
      if (url.includes('currently-playing')) {
        return jsonResponse({ is_playing: true, item: currentItem });
      }
      throw new Error(`unexpected ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);
    const { controller, onTrack } = makeController({ SPOTIFY_OAUTH_TOKEN: 'tok' }, 42);

    await controller.pollCurrentTrack();
    expect(onTrack).toHaveBeenCalledTimes(1);
    expect(onTrack).toHaveBeenCalledWith(
      { title: 'Song One', artists: 'Artist A, Artist B', coverUrl: 'https://img/1.jpg' },
      'Alice',
    );

    await controller.pollCurrentTrack();
    expect(onTrack).toHaveBeenCalledTimes(1);

    currentItem = { ...currentItem, id: 't2', name: 'Song Two', album: { images: [] } };
    await controller.pollCurrentTrack();
    expect(onTrack).toHaveBeenCalledTimes(2);
    expect(onTrack).toHaveBeenLastCalledWith(
      { title: 'Song Two', artists: 'Artist A, Artist B', coverUrl: '' },
      'Alice',
    );
  });

  it('ignores 204/202 responses and non-track items', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(null, 204));
    vi.stubGlobal('fetch', fetchMock);
    let ctx = makeController({ SPOTIFY_OAUTH_TOKEN: 'tok' });
    await ctx.controller.pollCurrentTrack();
    expect(ctx.onTrack).not.toHaveBeenCalled();

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(null, 202)));
    await ctx.controller.pollCurrentTrack();
    expect(ctx.onTrack).not.toHaveBeenCalled();

    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({ item: { type: 'episode', id: 'e1', name: 'Episode' } }),
      ),
    );
    ctx = makeController({ SPOTIFY_OAUTH_TOKEN: 'tok' });
    await ctx.controller.pollCurrentTrack();
    expect(ctx.onTrack).not.toHaveBeenCalled();
  });

  it('starts polling after 1s, polls every 2s and stops cleanly', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(async () => jsonResponse(null, 204));
    vi.stubGlobal('fetch', fetchMock);
    const { controller } = makeController({ SPOTIFY_OAUTH_TOKEN: 'tok' });

    controller.start();
    await vi.advanceTimersByTimeAsync(SPOTIFY_POLL_START_DELAY_MS - 1);
    expect(fetchMock).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(SPOTIFY_POLL_INTERVAL_MS);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    controller.stop();
    await vi.advanceTimersByTimeAsync(SPOTIFY_POLL_INTERVAL_MS * 5);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('begins OAuth flow, polls token every 3s and reports connected', async () => {
    vi.useFakeTimers();
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);
    const fetchMock = vi.fn(async () =>
      jsonResponse({ access_token: 'fresh-token', expires_at: 2000000000 }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const { controller, onAuthPanel, setStatus } = makeController();

    controller.beginAuth();
    expect(openSpy).toHaveBeenCalledWith(
      `${window.location.origin}/api/spotify/login?token=api-token`,
      '_blank',
      'noopener,noreferrer',
    );
    expect(onAuthPanel).toHaveBeenCalledWith(
      true,
      'Complete Spotify login in the opened tab, then return here.',
    );

    await vi.advanceTimersByTimeAsync(SPOTIFY_AUTH_POLL_INTERVAL_MS - 1);
    expect(fetchMock).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(setStatus).toHaveBeenCalledWith('spotify: connected');
    expect(onAuthPanel).toHaveBeenCalledWith(false);

    await vi.advanceTimersByTimeAsync(SPOTIFY_AUTH_POLL_INTERVAL_MS * 3);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('shows missing token message when authorize cannot build login URL', () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);
    const { controller, onAuthPanel } = makeController({ OVERLAY_API_TOKEN: '' });
    controller.beginAuth();
    expect(openSpy).not.toHaveBeenCalled();
    expect(onAuthPanel).toHaveBeenCalledWith(
      true,
      'Missing OVERLAY_API_TOKEN. Set it in overlay config.',
    );
  });
});
