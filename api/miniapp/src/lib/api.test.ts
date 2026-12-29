import { afterEach, describe, expect, it } from 'vitest';

import {
  ApiError,
  analyzeStatement,
  createApiToken,
  deleteApiToken,
  fetchApiTokens,
  fetchTracks,
  patchTrackSettings,
  apiRequest,
} from './api';

function fakeResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () =>
      body === undefined ? '' : JSON.stringify(body),
  } as Response;
}

afterEach(() => {
  delete window.Telegram;
});

describe('miniapp api client', () => {
  it('sends initData header and builds tracks query', async () => {
    let seenUrl = '';
    let seenInit: RequestInit | undefined;
    const fetchImpl = (async (url: RequestInfo | URL, init?: RequestInit) => {
      seenUrl = String(url);
      seenInit = init;
      return fakeResponse(200, { items: [], total: 0 });
    }) as typeof fetch;

    const page = await fetchTracks(50, 100, {
      initData: 'raw-init-data',
      fetchImpl,
    });

    expect(page).toEqual({ items: [], total: 0 });
    expect(seenUrl).toBe('/api/miniapp/tracks?limit=50&offset=100');
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers['X-Telegram-Init-Data']).toBe('raw-init-data');
    expect(seenInit?.method).toBe('GET');
  });

  it('patches settings with JSON body', async () => {
    let seenInit: RequestInit | undefined;
    const fetchImpl = (async (_url: RequestInfo | URL, init?: RequestInit) => {
      seenInit = init;
      return fakeResponse(200, {
        max_tracks_per_user: 3,
        max_track_duration_ms: 270000,
        tracks_close_at_ts: null,
        tracks_closed: false,
        event_timezone: 'UTC',
      });
    }) as typeof fetch;

    const result = await patchTrackSettings(
      { max_tracks_per_user: 3, tracks_close_at_ts: null },
      { initData: 'signed', fetchImpl },
    );

    expect(result.max_tracks_per_user).toBe(3);
    expect(seenInit?.method).toBe('PATCH');
    expect(JSON.parse(String(seenInit?.body))).toEqual({
      max_tracks_per_user: 3,
      tracks_close_at_ts: null,
    });
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers['Content-Type']).toBe('application/json');
  });

  it('maps 401 and 403 to session expired message', async () => {
    for (const status of [401, 403]) {
      const fetchImpl = (async () =>
        fakeResponse(status, { detail: 'nope' })) as typeof fetch;
      await expect(
        apiRequest('/me', { initData: 'x', fetchImpl }),
      ).rejects.toMatchObject({
        name: 'ApiError',
        status,
        message:
          'Сессия устарела — откройте Mini App заново из Telegram.',
      });
    }
  });

  it('sends multipart FormData without a JSON content type', async () => {
    let seenInit: RequestInit | undefined;
    const fetchImpl = (async (_url: RequestInfo | URL, init?: RequestInit) => {
      seenInit = init;
      return fakeResponse(200, { rows: [], errors: [] });
    }) as typeof fetch;
    const file = new File(['%PDF-1.4'], 'statement.pdf', {
      type: 'application/pdf',
    });
    await analyzeStatement(1, file, { initData: 'signed', fetchImpl });
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers['Content-Type']).toBeUndefined();
    expect(seenInit?.body).toBeInstanceOf(FormData);
    expect(seenInit?.method).toBe('POST');
  });

  it('dispatches an auth event on 401', async () => {
    const fetchImpl = (async () =>
      fakeResponse(401, { detail: 'no' })) as typeof fetch;
    let events = 0;
    const listener = () => {
      events += 1;
    };
    window.addEventListener('miniapp-auth-error', listener);
    try {
      await expect(
        apiRequest('/me', { initData: 'x', fetchImpl }),
      ).rejects.toBeInstanceOf(ApiError);
    } finally {
      window.removeEventListener('miniapp-auth-error', listener);
    }
    expect(events).toBe(1);
  });

  it('extracts FastAPI validation detail', async () => {
    const fetchImpl = (async () =>
      fakeResponse(422, {
        detail: [{ msg: 'value must be >= 0' }],
      })) as typeof fetch;
    try {
      await apiRequest('/tracks/settings', {
        initData: 'x',
        fetchImpl,
        method: 'PATCH',
        body: {},
      });
      throw new Error('expected failure');
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).status).toBe(422);
      expect((error as ApiError).message).toBe('value must be >= 0');
    }
  });

  it('fetches API tokens', async () => {
    let seenUrl = '';
    let seenInit: RequestInit | undefined;
    const fetchImpl = (async (url: RequestInfo | URL, init?: RequestInit) => {
      seenUrl = String(url);
      seenInit = init;
      return fakeResponse(200, {
        items: [
          {
            id: 1,
            name: 'OBS',
            created_at: '2026-01-01T10:00:00Z',
            is_protected: false,
          },
        ],
        total: 1,
      });
    }) as typeof fetch;

    const page = await fetchApiTokens({
      initData: 'signed',
      fetchImpl,
    });

    expect(seenUrl).toBe('/api/miniapp/api-tokens');
    expect(seenInit?.method).toBe('GET');
    expect(page.total).toBe(1);
    expect(page.items[0].name).toBe('OBS');
  });

  it('creates API token with name and hash only', async () => {
    let seenUrl = '';
    let seenInit: RequestInit | undefined;
    const fetchImpl = (async (url: RequestInfo | URL, init?: RequestInit) => {
      seenUrl = String(url);
      seenInit = init;
      return fakeResponse(201, {
        id: 2,
        name: 'OBS',
        created_at: '2026-01-01T10:00:00Z',
        is_protected: false,
      });
    }) as typeof fetch;

    const created = await createApiToken(
      { name: 'OBS', token_hash: 'a'.repeat(64) },
      { initData: 'signed', fetchImpl },
    );

    expect(seenUrl).toBe('/api/miniapp/api-tokens');
    expect(seenInit?.method).toBe('POST');
    expect(JSON.parse(String(seenInit?.body))).toEqual({
      name: 'OBS',
      token_hash: 'a'.repeat(64),
    });
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers['Content-Type']).toBe('application/json');
    expect(created.id).toBe(2);
  });

  it('deletes API token without a request body', async () => {
    let seenUrl = '';
    let seenInit: RequestInit | undefined;
    const fetchImpl = (async (url: RequestInfo | URL, init?: RequestInit) => {
      seenUrl = String(url);
      seenInit = init;
      return fakeResponse(204, undefined);
    }) as typeof fetch;

    await deleteApiToken(42, { initData: 'signed', fetchImpl });

    expect(seenUrl).toBe('/api/miniapp/api-tokens/42');
    expect(seenInit?.method).toBe('DELETE');
    expect(seenInit?.body).toBeUndefined();
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers['Content-Type']).toBeUndefined();
  });

  it('requires initData and does not call fetch without it', async () => {
    window.Telegram = { WebApp: { initData: '' } };
    let called = false;
    const fetchImpl = (async () => {
      called = true;
      return fakeResponse(200, {});
    }) as typeof fetch;
    await expect(
      apiRequest('/me', { fetchImpl }),
    ).rejects.toMatchObject({ status: 401 });
    expect(called).toBe(false);
  });

  it('uses Telegram initData by default', async () => {
    window.Telegram = { WebApp: { initData: ' telegram-init ' } };
    let seenInit: RequestInit | undefined;
    const fetchImpl = (async (_url: RequestInfo | URL, init?: RequestInit) => {
      seenInit = init;
      return fakeResponse(200, {
        id: 1,
        is_admin: true,
      });
    }) as typeof fetch;
    const me = await apiRequest<{ id: number }>('/me', { fetchImpl });
    expect(me.id).toBe(1);
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers['X-Telegram-Init-Data']).toBe('telegram-init');
  });
});
