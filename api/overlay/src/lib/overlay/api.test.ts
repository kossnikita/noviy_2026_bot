import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { headers, resetApiCaches, getUserName } from './api';
import type { OverlayConfig } from './types';

const baseCfg: OverlayConfig = {
  OVERLAY_API_TOKEN: '',
  WS_URL: '',
  PHOTO_POLL_INTERVAL_MS: 2000,
  PHOTO_DISPLAY_MS: 10000,
  QUEUE_POLL_INTERVAL_MS: 2000,
  WS_TOKEN_MODE: 'none',
};

describe('api helpers', () => {
  beforeEach(() => {
    resetApiCaches();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('builds auth headers for raw and Bearer tokens', () => {
    expect(headers(baseCfg)).toEqual({});
    expect(headers({ ...baseCfg, OVERLAY_API_TOKEN: 'abc' })).toEqual({
      Authorization: 'Bearer abc',
    });
    expect(headers({ ...baseCfg, OVERLAY_API_TOKEN: 'Bearer abc' })).toEqual({
      Authorization: 'Bearer abc',
    });
  });

  it('caches resolved and failed user names', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input) === '/api/users/1') {
        return {
          ok: true,
          status: 200,
          json: async () => ({ first_name: 'Ann', last_name: 'Lee' }),
        } as unknown as Response;
      }
      return { ok: false, status: 404, json: async () => ({}) } as unknown as Response;
    });
    vi.stubGlobal('fetch', fetchMock);

    const api = (p: string) => `/api/${p}`;
    const noHeaders = () => ({});

    expect(await getUserName('1', api, noHeaders)).toBe('Ann Lee');
    expect(await getUserName('1', api, noHeaders)).toBe('Ann Lee');
    expect(fetchMock).toHaveBeenCalledTimes(1);

    expect(await getUserName('2', api, noHeaders)).toBe('2');
    expect(await getUserName('2', api, noHeaders)).toBe('2');
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(await getUserName('', api, noHeaders)).toBe('');
  });
});
