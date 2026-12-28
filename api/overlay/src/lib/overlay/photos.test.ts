import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { OverlayConfig } from './types';
import { resetApiCaches } from './api';
import {
  PHOTO_AUTO_HIDE_MS,
  createPhotoDisplay,
  startPhotoPolling,
} from './photos';

const baseCfg: OverlayConfig = {
  OVERLAY_API_TOKEN: '',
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

describe('photo display auto-hide', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('shows a photo for 10 seconds and resets the timer on a new photo', () => {
    const onShow = vi.fn();
    const onHide = vi.fn();
    const display = createPhotoDisplay({ onShow, onHide });

    display.show('/p1.jpg', 'First');
    expect(onShow).toHaveBeenCalledWith({ url: '/p1.jpg', caption: 'First', renderId: 1 });
    expect(onHide).not.toHaveBeenCalled();

    vi.advanceTimersByTime(PHOTO_AUTO_HIDE_MS - 1);
    expect(onHide).not.toHaveBeenCalled();

    display.show('/p2.jpg', 'Second');
    expect(onShow).toHaveBeenLastCalledWith({ url: '/p2.jpg', caption: 'Second', renderId: 2 });

    vi.advanceTimersByTime(PHOTO_AUTO_HIDE_MS - 1);
    expect(onHide).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onHide).toHaveBeenCalledTimes(1);

    display.show('/p3.jpg', 'Third');
    display.stop();
    vi.advanceTimersByTime(PHOTO_AUTO_HIDE_MS * 2);
    expect(onHide).toHaveBeenCalledTimes(1);
  });
});

describe('photo polling loop', () => {
  beforeEach(() => {
    resetApiCaches();
    vi.useFakeTimers();
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('seeds lastPhotoId, polls after_id, sorts ascending and waits display+150ms', async () => {
    const requests: string[] = [];
    let pollCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requests.push(url);
      if (url.includes('/api/users/7')) {
        return jsonResponse({ display_name: 'Bob' });
      }
      if (url.includes('offset=0') && !url.includes('after_id')) {
        return jsonResponse([{ id: 1, name: 'One', url: '/photos/1.jpg', added_by: 0, added_at: '' }]);
      }
      pollCalls += 1;
      if (pollCalls === 1) {
        return jsonResponse([
          { id: 3, name: 'Three', url: '/photos/3.jpg', added_by: 0, added_at: '' },
          { id: 2, name: 'Two', url: '/photos/2.jpg', added_by: 7, added_at: '' },
        ]);
      }
      return jsonResponse([]);
    });
    vi.stubGlobal('fetch', fetchMock);

    const onPhoto = vi.fn();
    const polling = startPhotoPolling({
      cfg: { ...baseCfg, PHOTO_POLL_INTERVAL_MS: 400, PHOTO_DISPLAY_MS: 0 },
      apiUrl: (p) => `/api/${p}`,
      headers: () => ({}),
      originHttp: 'https://example.com',
      onPhoto,
    });

    await vi.advanceTimersByTimeAsync(0);
    expect(requests[0]).toBe('/api/photos?limit=100&offset=0');
    expect(requests[1]).toBe('/api/photos?limit=100&offset=0&after_id=1');
    expect(onPhoto).toHaveBeenCalledTimes(1);
    expect(onPhoto).toHaveBeenLastCalledWith(
      'https://example.com/photos/2.jpg',
      'Two | by Bob',
    );

    await vi.advanceTimersByTimeAsync(149);
    expect(onPhoto).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    await vi.advanceTimersByTimeAsync(0);
    expect(onPhoto).toHaveBeenCalledTimes(2);
    expect(onPhoto).toHaveBeenLastCalledWith('https://example.com/photos/3.jpg', 'Three');

    // After the last photo: displayMs + 150 = 150ms, then poll interval clamped to 500ms.
    await vi.advanceTimersByTimeAsync(150);
    await vi.advanceTimersByTimeAsync(499);
    expect(requests).toHaveLength(3);
    await vi.advanceTimersByTimeAsync(1);
    await vi.advanceTimersByTimeAsync(0);
    expect(requests).toHaveLength(4);
    expect(requests[3]).toBe('/api/photos?limit=100&offset=0&after_id=3');

    polling.stop();
  });

  it('stops polling and pending delays when stopped', async () => {
    const fetchMock = vi.fn(async () => jsonResponse([]));
    vi.stubGlobal('fetch', fetchMock);
    const onPhoto = vi.fn();

    const polling = startPhotoPolling({
      cfg: { ...baseCfg, PHOTO_POLL_INTERVAL_MS: 500, PHOTO_DISPLAY_MS: 0 },
      apiUrl: (p) => `/api/${p}`,
      headers: () => ({}),
      originHttp: 'http://localhost',
      onPhoto,
    });

    await vi.advanceTimersByTimeAsync(0);
    const callsBeforeStop = fetchMock.mock.calls.length;
    expect(callsBeforeStop).toBeGreaterThanOrEqual(2);
    polling.stop();
    await vi.advanceTimersByTimeAsync(10000);
    expect(fetchMock.mock.calls.length).toBe(callsBeforeStop);
    expect(onPhoto).not.toHaveBeenCalled();
  });
});
