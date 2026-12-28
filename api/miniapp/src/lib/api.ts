import { getTelegramInitData } from './telegram';

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  initData?: string;
  fetchImpl?: typeof fetch;
  signal?: AbortSignal;
}

export interface MiniAppUser {
  id: number;
  username?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  is_admin: boolean;
}

export interface TrackItem {
  id: number;
  spotify_id: string;
  name: string;
  artist: string;
  url?: string | null;
  added_by: number;
  added_at?: string | null;
  author_username?: string | null;
  author_first_name?: string | null;
  author_last_name?: string | null;
  author_label: string;
}

export interface TrackPage {
  items: TrackItem[];
  total: number;
}

export interface TrackSettings {
  max_tracks_per_user: number;
  max_track_duration_ms: number;
  tracks_close_at_ts?: number | null;
  tracks_closed: boolean;
  event_timezone: string;
}

export interface TrackSettingsPatch {
  max_tracks_per_user?: number;
  max_track_duration_ms?: number;
  tracks_close_at_ts?: number | null;
}

const API_BASE = '/api/miniapp';

function errorDetail(payload: unknown): string | null {
  if (!payload || typeof payload !== 'object' || !('detail' in payload)) {
    return null;
  }
  const detail = (payload as { detail: unknown }).detail;
  if (typeof detail === 'string' && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: unknown };
    if (first && typeof first.msg === 'string' && first.msg.trim()) {
      return first.msg;
    }
  }
  return null;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const initData = (
    options.initData ?? getTelegramInitData()
  ).trim();
  if (!initData) {
    throw new ApiError(
      401,
      'Сессия устарела — откройте Mini App заново из Telegram.',
    );
  }
  const fetchImpl = options.fetchImpl ?? fetch;
  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-Telegram-Init-Data': initData,
  };
  const init: RequestInit = {
    method: options.method ?? 'GET',
    headers,
    signal: options.signal,
  };
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.body);
  }
  let response: Response;
  try {
    response = await fetchImpl(`${API_BASE}${path}`, init);
  } catch (error) {
    if ((error as Error).name === 'AbortError') {
      throw error;
    }
    throw new ApiError(
      0,
      'Не удалось связаться с сервером. Проверьте подключение.',
    );
  }
  let payload: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) {
    if (response.status === 401 || response.status === 403) {
      throw new ApiError(
        response.status,
        'Сессия устарела — откройте Mini App заново из Telegram.',
      );
    }
    throw new ApiError(
      response.status,
      errorDetail(payload) ??
        `Ошибка запроса (${response.status})`,
    );
  }
  return payload as T;
}

export function fetchMe(
  options: RequestOptions = {},
): Promise<MiniAppUser> {
  return apiRequest<MiniAppUser>('/me', options);
}

export function fetchTracks(
  limit = 50,
  offset = 0,
  options: RequestOptions = {},
): Promise<TrackPage> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiRequest<TrackPage>(`/tracks?${params.toString()}`, options);
}

export function fetchTrackSettings(
  options: RequestOptions = {},
): Promise<TrackSettings> {
  return apiRequest<TrackSettings>('/tracks/settings', options);
}

export function patchTrackSettings(
  patch: TrackSettingsPatch,
  options: RequestOptions = {},
): Promise<TrackSettings> {
  return apiRequest<TrackSettings>('/tracks/settings', {
    ...options,
    method: 'PATCH',
    body: patch,
  });
}
