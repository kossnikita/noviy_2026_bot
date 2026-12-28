import type { OverlayConfig, TrackMeta, User } from './types';

const userNameCache = new Map<string, string>();
const trackCache = new Map<string, TrackMeta>();
const coverPrefetchCache = new Set<string>();

export function apiUrl(path: string): string {
  return `/api/${path.replace(/^\//, '')}`;
}

export function authHeader(cfg: OverlayConfig): string | null {
  if (!cfg.OVERLAY_API_TOKEN) return null;
  return cfg.OVERLAY_API_TOKEN.includes(' ')
    ? cfg.OVERLAY_API_TOKEN
    : `Bearer ${cfg.OVERLAY_API_TOKEN}`;
}

export function headers(cfg: OverlayConfig): HeadersInit {
  const h: Record<string, string> = {};
  const auth = authHeader(cfg);
  if (auth) {
    h['Authorization'] = auth;
  }
  return h;
}

export async function fetchJson<T = unknown>(
  url: string,
  headersFn: () => HeadersInit,
): Promise<T> {
  const r = await fetch(url, { headers: headersFn(), cache: 'no-store' });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return (await r.json()) as T;
}

export async function getUserName(
  userId: string,
  apiUrlFn: (p: string) => string,
  headersFn: () => HeadersInit,
): Promise<string> {
  const key = userId.trim();
  if (!key) return '';
  const cached = userNameCache.get(key);
  if (cached) return cached;
  try {
    const data = await fetchJson<Partial<User>>(apiUrlFn(`users/${encodeURIComponent(key)}`), headersFn);
    const username = (data.display_name || data.username || data.name || '').trim();
    const first = (data.first_name || '').trim();
    const last = (data.last_name || '').trim();
    const full = `${first} ${last}`.trim();
    const resolved = username || full || key;
    userNameCache.set(key, resolved);
    return resolved;
  } catch {
    userNameCache.set(key, key);
    return key;
  }
}

function preloadCoverImage(url: string) {
  if (!url) return;
  if (coverPrefetchCache.has(url)) return;
  coverPrefetchCache.add(url);
  if (typeof Image === 'undefined') return;
  const img = new Image();
  img.src = url;
}

export async function getSpotifyOEmbed(trackId: string): Promise<TrackMeta> {
  const id = trackId.trim();
  const cached = trackCache.get(id);
  if (cached) return cached;
  const url = `https://open.spotify.com/oembed?url=spotify:track:${encodeURIComponent(id)}`;
  const r = await fetch(url, { cache: 'force-cache' });
  if (!r.ok) {
    const fallback = { title: id, artists: '', coverUrl: '' };
    trackCache.set(id, fallback);
    return fallback;
  }
  const data = (await r.json()) as { title?: unknown; thumbnail_url?: unknown };
  const rawTitle = String(data?.title || id);
  const thumb = String(data?.thumbnail_url || '');
  let t = rawTitle;
  let a = '';
  const idx = rawTitle.lastIndexOf(' - ');
  if (idx > 0) {
    t = rawTitle.slice(0, idx).trim();
    a = rawTitle.slice(idx + 3).trim();
  }
  const meta = { title: t || id, artists: a, coverUrl: thumb };
  trackCache.set(id, meta);
  preloadCoverImage(thumb);
  return meta;
}

export function resetApiCaches(): void {
  userNameCache.clear();
  trackCache.clear();
  coverPrefetchCache.clear();
}
