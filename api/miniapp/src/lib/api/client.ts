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

export function queryString(
  params: Record<string, string | number | null | undefined>,
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === '') {
      continue;
    }
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const initData = (
    options.initData ??
    (typeof window !== 'undefined'
      ? (window.Telegram?.WebApp?.initData ?? '')
      : '')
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
    if (options.body instanceof FormData) {
      init.body = options.body;
    } else {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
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
      'Не удалось связаться с сервером. Проверьте подключение и повторите.',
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
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('miniapp-auth-error'));
      }
      throw new ApiError(
        response.status,
        'Сессия устарела — откройте Mini App заново из Telegram.',
      );
    }
    throw new ApiError(
      response.status,
      errorDetail(payload) ?? `Ошибка запроса (${response.status})`,
    );
  }
  return payload as T;
}
