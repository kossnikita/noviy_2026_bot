import type { OverlayConfig, TrackMeta } from './types';
import { authHeader, getUserName } from './api';

export const SPOTIFY_TOKEN_THROTTLE_MS = 60_000;
export const SPOTIFY_POLL_INTERVAL_MS = 2000;
export const SPOTIFY_POLL_START_DELAY_MS = 1000;
export const SPOTIFY_AUTH_POLL_INTERVAL_MS = 3000;

export type SpotifyControllerDeps = {
  cfg: OverlayConfig;
  apiUrl: (p: string) => string;
  headers: () => HeadersInit;
  setStatus: (text: string) => void;
  onTrack: (meta: TrackMeta, requestedBy: string) => void;
  onAuthPanel: (visible: boolean, message?: string) => void;
  getTrackRequester: (spotifyId: string) => number | undefined;
};

export type SpotifyController = {
  fetchAccessTokenFromBackend(opts?: { force?: boolean }): Promise<string | null>;
  getAccessToken(): Promise<string | null>;
  pollCurrentTrack(): Promise<void>;
  beginAuth(): void;
  start(): void;
  stop(): void;
};

type SpotifyTokenResponse = {
  access_token?: unknown;
  expires_at?: unknown;
};

type SpotifyTrackItem = {
  type?: unknown;
  id?: unknown;
  name?: unknown;
  artists?: unknown;
  album?: { images?: unknown } | null;
};

type CurrentlyPlayingResponse = {
  item?: SpotifyTrackItem | null;
  is_playing?: unknown;
};

export function spotifyLoginUrl(cfg: OverlayConfig, apiUrl: (p: string) => string): string | null {
  const t = (cfg.OVERLAY_API_TOKEN || '').trim();
  if (!t) return null;
  const u = new URL(apiUrl('spotify/login'), window.location.origin);
  u.searchParams.set('token', t);
  return u.toString();
}

export function createSpotifyController(deps: SpotifyControllerDeps): SpotifyController {
  const { cfg } = deps;

  let accessToken: string | null = null;
  let accessTokenExpiresAt = 0;
  let tokenLastAttemptAt = 0;
  let currentSpotifyTrackId: string | null = null;
  let startTimer: ReturnType<typeof setTimeout> | null = null;
  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let authPollTimer: ReturnType<typeof setInterval> | null = null;
  let stopped = false;

  function stopAuthPolling() {
    if (authPollTimer) {
      clearInterval(authPollTimer);
      authPollTimer = null;
    }
  }

  async function fetchAccessTokenFromBackend(opts?: { force?: boolean }): Promise<string | null> {
    const now = Date.now();
    if (!opts?.force && now - tokenLastAttemptAt < SPOTIFY_TOKEN_THROTTLE_MS) return accessToken;
    tokenLastAttemptAt = now;
    const auth = authHeader(cfg);
    if (!auth) return null;
    try {
      const r = await fetch(deps.apiUrl('spotify/token'), {
        method: 'GET',
        headers: { Authorization: auth },
        cache: 'no-store',
      });
      if (!r.ok) {
        const text = await r.text();
        if (r.status === 409) {
          let detail = 'Spotify is not connected. Open /spotify/login to authorize.';
          try {
            const j: unknown = JSON.parse(text);
            if (j && typeof j === 'object') {
              const parsed = j as Record<string, unknown>;
              if (typeof parsed.detail === 'string') detail = parsed.detail;
            }
          } catch {
            /* ignore */
          }
          deps.onAuthPanel(true, detail);
        } else if (r.status === 401 || r.status === 403) {
          deps.onAuthPanel(true, 'Spotify auth requires a valid OVERLAY_API_TOKEN.');
        }
        return null;
      }
      const data = (await r.json()) as SpotifyTokenResponse;
      const token = String(data?.access_token || '').trim();
      const exp = Number(data?.expires_at || 0);
      if (!token) return null;
      accessToken = token;
      accessTokenExpiresAt = exp ? exp * 1000 : 0;
      stopAuthPolling();
      deps.onAuthPanel(false);
      return token;
    } catch {
      return null;
    }
  }

  async function getAccessToken(): Promise<string | null> {
    if (cfg.SPOTIFY_OAUTH_TOKEN) return cfg.SPOTIFY_OAUTH_TOKEN;
    const now = Date.now();
    if (accessToken && accessTokenExpiresAt) {
      if (now < accessTokenExpiresAt - 30_000) return accessToken;
    }
    return await fetchAccessTokenFromBackend();
  }

  async function pollCurrentTrack(): Promise<void> {
    try {
      const token = await getAccessToken();
      if (!token) return;

      const res = await fetch('https://api.spotify.com/v1/me/player/currently-playing', {
        headers: { Authorization: `Bearer ${token}` },
        cache: 'no-store',
      });

      if (res.status === 204 || res.status === 202) {
        return;
      }

      if (!res.ok) {
        console.warn('overlay: spotify currently-playing failed', res.status);
        return;
      }

      const data = (await res.json()) as CurrentlyPlayingResponse;
      const item = data?.item;
      if (!item || item.type !== 'track') return;

      const trackId = typeof item.id === 'string' ? item.id : '';
      if (!trackId || trackId === currentSpotifyTrackId) return;

      console.log('overlay: spotify track changed', {
        previous: currentSpotifyTrackId,
        current: trackId,
        isPlaying: data?.is_playing,
      });

      currentSpotifyTrackId = trackId;

      const trackName = typeof item.name === 'string' ? item.name : '';
      const rawArtists = Array.isArray(item.artists) ? item.artists : [];
      const artists = rawArtists
        .map((a: unknown) => {
          if (!a || typeof a !== 'object') return '';
          const name = (a as Record<string, unknown>).name;
          return typeof name === 'string' ? name : '';
        })
        .filter(Boolean)
        .join(', ');
      const images = item.album && Array.isArray(item.album.images) ? item.album.images : [];
      const firstImage = images[0];
      const coverUrl =
        firstImage &&
        typeof firstImage === 'object' &&
        typeof (firstImage as Record<string, unknown>).url === 'string'
          ? ((firstImage as Record<string, unknown>).url as string)
          : '';

      const addedBy = deps.getTrackRequester(trackId);
      let requester = '';
      if (addedBy) {
        try {
          requester = await getUserName(String(addedBy), deps.apiUrl, deps.headers);
        } catch {
          /* ignore */
        }
      }

      console.log('overlay: rendering track', { trackId, trackName, artists, requester });
      deps.onTrack({ title: trackName, artists, coverUrl }, requester);
    } catch (err) {
      console.warn('overlay: spotify poll failed', err);
    }
  }

  function startAuthPolling() {
    if (stopped || authPollTimer) return;
    authPollTimer = setInterval(() => {
      void fetchAccessTokenFromBackend({ force: true })
        .then((t) => {
          if (t) {
            stopAuthPolling();
            deps.onAuthPanel(false);
            deps.setStatus('spotify: connected');
          }
        })
        .catch(() => {
          /* keep polling; errors are expected until user finishes OAuth */
        });
    }, SPOTIFY_AUTH_POLL_INTERVAL_MS);
  }

  function beginAuth() {
    const u = spotifyLoginUrl(cfg, deps.apiUrl);
    if (!u) {
      deps.onAuthPanel(true, 'Missing OVERLAY_API_TOKEN. Set it in overlay config.');
      return;
    }
    try {
      window.open(u, '_blank', 'noopener,noreferrer');
    } catch {
      window.location.href = u;
      return;
    }
    deps.onAuthPanel(true, 'Complete Spotify login in the opened tab, then return here.');
    startAuthPolling();
  }

  function startSpotifyPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(() => {
      void pollCurrentTrack();
    }, SPOTIFY_POLL_INTERVAL_MS);
    void pollCurrentTrack();
  }

  function start() {
    if (stopped || startTimer || pollTimer) return;
    startTimer = setTimeout(() => {
      startTimer = null;
      if (stopped) return;
      console.log('overlay: starting spotify polling');
      startSpotifyPolling();
    }, SPOTIFY_POLL_START_DELAY_MS);
  }

  function stop() {
    stopped = true;
    if (startTimer) {
      clearTimeout(startTimer);
      startTimer = null;
    }
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    stopAuthPolling();
  }

  return {
    fetchAccessTokenFromBackend,
    getAccessToken,
    pollCurrentTrack,
    beginAuth,
    start,
    stop,
  };
}
