import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { OverlayConfig } from './types';
import { resolveWsBaseUrl, tryExtractPhoto, withWsToken, wsConnect } from './ws';

const baseCfg: OverlayConfig = {
  OVERLAY_API_TOKEN: '',
  WS_URL: '',
  PHOTO_POLL_INTERVAL_MS: 2000,
  PHOTO_DISPLAY_MS: 10000,
  QUEUE_POLL_INTERVAL_MS: 2000,
  WS_TOKEN_MODE: 'none',
};

describe('overlay ws helpers', () => {
  it('resolves WS base URL from config or origin', () => {
    expect(resolveWsBaseUrl({ ...baseCfg, WS_URL: 'ws://custom/ws' }, 'http://example.com')).toBe(
      'ws://custom/ws',
    );
    expect(resolveWsBaseUrl(baseCfg, 'https://example.com')).toBe(
      'wss://example.com/api/ws/player',
    );
    expect(resolveWsBaseUrl(baseCfg, 'http://localhost:3000/')).toBe(
      'ws://localhost:3000/api/ws/player',
    );
    expect(resolveWsBaseUrl(baseCfg, '')).toBe('');
  });

  it('withWsToken handles all modes', () => {
    const url = 'ws://example.com/api/ws/player';
    const tokenCfg: OverlayConfig = { ...baseCfg, OVERLAY_API_TOKEN: 'abc' };

    expect(withWsToken(url, tokenCfg)).toEqual({ url, protocols: undefined });
    expect(withWsToken(url, { ...tokenCfg, WS_TOKEN_MODE: 'none' })).toEqual({
      url,
      protocols: undefined,
    });
    expect(withWsToken(url, { ...tokenCfg, WS_TOKEN_MODE: ' query:token ' })).toEqual({
      url: 'ws://example.com/api/ws/player?token=abc',
      protocols: undefined,
    });
    expect(withWsToken(url, { ...tokenCfg, WS_TOKEN_MODE: 'query:access_token' })).toEqual({
      url: 'ws://example.com/api/ws/player?access_token=abc',
      protocols: undefined,
    });
    expect(withWsToken(url, { ...tokenCfg, WS_TOKEN_MODE: 'query:' })).toEqual({
      url: 'ws://example.com/api/ws/player?token=abc',
      protocols: undefined,
    });
    expect(withWsToken(url, { ...tokenCfg, WS_TOKEN_MODE: 'subprotocol:bearer' })).toEqual({
      url,
      protocols: ['bearer', 'abc'],
    });
    expect(withWsToken(url, { ...tokenCfg, WS_TOKEN_MODE: 'unknown' })).toEqual({
      url,
      protocols: undefined,
    });
    expect(withWsToken(url, { ...baseCfg, WS_TOKEN_MODE: 'query:token' })).toEqual({
      url,
      protocols: undefined,
    });
  });

  it('tryExtractPhoto normalizes top-level and nested photos', () => {
    expect(
      tryExtractPhoto({
        id: 5,
        url: '/photos/5.jpg',
        name: 'Cat',
        added_by: 7,
        added_at: '2026-01-01',
      }),
    ).toEqual({
      id: 5,
      name: 'Cat',
      url: '/photos/5.jpg',
      added_by: 7,
      added_at: '2026-01-01',
    });

    expect(
      tryExtractPhoto({
        type: 'photo',
        data: {
          id: '9',
          photo_url: 'https://example.com/p.jpg',
          title: 'Title',
          user_id: '3',
          addedAt: '2026-02-02',
        },
      }),
    ).toEqual({
      id: 9,
      name: 'Title',
      url: 'https://example.com/p.jpg',
      added_by: 3,
      added_at: '2026-02-02',
    });

    expect(tryExtractPhoto({ url: '/p.jpg' })).toEqual({
      id: 0,
      name: 'Photo',
      url: '/p.jpg',
      added_by: 0,
      added_at: '',
    });

    expect(tryExtractPhoto({ type: 'state' })).toBeNull();
    expect(tryExtractPhoto(null)).toBeNull();
    expect(tryExtractPhoto('text')).toBeNull();
  });
});

class MockWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances: MockWebSocket[] = [];

  url: string;
  protocols: string[] | string | undefined;
  readyState = 0;
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  sent: string[] = [];
  closed = false;

  constructor(url: string, protocols?: string | string[]) {
    this.url = url;
    this.protocols = protocols;
    MockWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.closed = true;
    this.readyState = MockWebSocket.CLOSED;
  }

  emitOpen() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.({} as Event);
  }

  emitMessage(data: unknown) {
    this.onmessage?.({ data } as MessageEvent);
  }

  emitClose() {
    this.closed = true;
    this.readyState = MockWebSocket.CLOSED;
    this.onclose?.({} as CloseEvent);
  }
}

describe('wsConnect', () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('connects, dispatches photo/state messages and stops cleanly', () => {
    vi.useFakeTimers();
    const statuses: string[] = [];
    const onPhoto = vi.fn();
    const onState = vi.fn();
    const connection = wsConnect(
      { ...baseCfg, OVERLAY_API_TOKEN: 'abc', WS_TOKEN_MODE: 'query:token' },
      'http://example.com',
      {
        setStatus: (s) => statuses.push(s),
        onPhoto,
        onState,
      },
    );

    expect(MockWebSocket.instances).toHaveLength(1);
    const socket = MockWebSocket.instances[0];
    expect(socket.url).toBe('ws://example.com/api/ws/player?token=abc');
    expect(statuses).toEqual(['ws: connecting']);

    socket.emitOpen();
    expect(statuses).toEqual(['ws: connecting', 'ws: connected']);

    socket.emitMessage(
      JSON.stringify({ id: 4, name: 'P', url: '/p.jpg', added_by: 2, added_at: '' }),
    );
    expect(onPhoto).toHaveBeenCalledWith({
      id: 4,
      name: 'P',
      url: '/p.jpg',
      added_by: 2,
      added_at: '',
    });
    expect(onState).not.toHaveBeenCalled();

    socket.emitMessage(JSON.stringify({ type: 'state', playing: true, version: 1 }));
    expect(onState).toHaveBeenCalledWith({ type: 'state', playing: true, version: 1 });

    socket.emitClose();
    expect(statuses[statuses.length - 1]).toBe('ws: disconnected');
    expect(MockWebSocket.instances).toHaveLength(1);

    connection.stop();
    vi.advanceTimersByTime(10000);
    expect(socket.closed).toBe(true);
    expect(MockWebSocket.instances).toHaveLength(1);
  });

  it('reconnects with backoff after close', () => {
    vi.useFakeTimers();
    const statuses: string[] = [];
    const connection = wsConnect({ ...baseCfg, WS_URL: 'ws://example.com/ws' }, '', {
      setStatus: (s) => statuses.push(s),
      onPhoto: vi.fn(),
      onState: vi.fn(),
    });

    const first = MockWebSocket.instances[0];
    first.emitClose();
    expect(MockWebSocket.instances).toHaveLength(1);
    vi.advanceTimersByTime(800);
    expect(MockWebSocket.instances).toHaveLength(2);
    const second = MockWebSocket.instances[1];
    second.emitClose();
    vi.advanceTimersByTime(1199);
    expect(MockWebSocket.instances).toHaveLength(2);
    vi.advanceTimersByTime(1);
    expect(MockWebSocket.instances).toHaveLength(3);

    connection.stop();
    expect(MockWebSocket.instances[2].closed).toBe(true);
  });
});
