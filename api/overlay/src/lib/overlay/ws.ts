import type { OverlayConfig, Photo } from './types';
import { wsFromHttp } from '../utils';

export function resolveWsBaseUrl(cfg: OverlayConfig, originHttp: string): string {
  return cfg.WS_URL || (originHttp ? wsFromHttp(originHttp) + '/api/ws/player' : '');
}

export function withWsToken(url: string, cfg: OverlayConfig): { url: string; protocols: string[] | undefined } {
  const mode = (cfg.WS_TOKEN_MODE || 'none').trim();
  if (!cfg.OVERLAY_API_TOKEN || mode === 'none') return { url, protocols: undefined };
  if (mode.startsWith('query:')) {
    const key = mode.slice('query:'.length) || 'token';
    const u = new URL(url);
    u.searchParams.set(key, cfg.OVERLAY_API_TOKEN);
    return { url: u.toString(), protocols: undefined };
  }
  if (mode === 'subprotocol:bearer') {
    return { url, protocols: ['bearer', cfg.OVERLAY_API_TOKEN] };
  }
  return { url, protocols: undefined };
}

export function tryExtractPhoto(msg: unknown): Photo | null {
  if (!msg || typeof msg !== 'object') return null;
  const candidates: unknown[] = [msg];
  const record = msg as Record<string, unknown>;
  for (const k of ['data', 'payload', 'photo']) {
    const nested = record[k];
    if (nested && typeof nested === 'object') candidates.push(nested);
  }
  for (const obj of candidates) {
    if (!obj || typeof obj !== 'object') continue;
    const rec = obj as Record<string, unknown>;
    const url = rec.url || rec.photo_url || rec.image_url;
    if (!url || typeof url !== 'string') continue;
    const id = Number(rec.id || 0);
    const name = String(rec.name || rec.title || 'Photo');
    const added_by = Number(rec.added_by || rec.user_id || rec.addedBy || 0);
    const added_at = String(rec.added_at || rec.addedAt || '');
    return { id, name, url, added_by, added_at };
  }
  return null;
}

export type WsCallbacks = {
  setStatus: (msg: string) => void;
  onPhoto: (photo: Photo) => void;
  onState: (msg: unknown) => void;
};

export type WsConnection = {
  send: (msg: unknown) => void;
  stop: () => void;
};

export function wsConnect(
  cfg: OverlayConfig,
  originHttp: string,
  callbacks: WsCallbacks,
): WsConnection {
  const baseWs = resolveWsBaseUrl(cfg, originHttp);
  let currentWs: WebSocket | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let stopped = false;
  let backoff = 800;

  const send = (msg: unknown) => {
    if (currentWs && currentWs.readyState === WebSocket.OPEN) {
      try {
        currentWs.send(JSON.stringify(msg));
      } catch (err) {
        console.warn('overlay: failed to send ws message', err);
      }
    }
  };

  if (!baseWs) return { send, stop: () => {} };

  const { url, protocols } = withWsToken(baseWs, cfg);

  const scheduleReconnect = () => {
    if (stopped || reconnectTimer) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      if (!stopped) connect();
    }, backoff);
    backoff = Math.min(backoff * 1.5, 8000);
  };

  const connect = () => {
    if (stopped) return;
    callbacks.setStatus('ws: connecting');
    let ws: WebSocket;
    try {
      ws = protocols ? new WebSocket(url, protocols) : new WebSocket(url);
    } catch {
      callbacks.setStatus('ws: failed');
      scheduleReconnect();
      return;
    }
    currentWs = ws;
    ws.onopen = () => {
      if (stopped) return;
      backoff = 800;
      console.log('ws: connected to', url);
      callbacks.setStatus('ws: connected');
    };
    ws.onmessage = (ev: MessageEvent) => {
      if (stopped) return;
      console.log('ws: onmessage fired, data type:', typeof ev.data);
      try {
        const raw = String(ev.data || '{}');
        console.log('ws: raw message length:', raw.length, 'first 100 chars:', raw.substring(0, 100));
        const msg: unknown = JSON.parse(raw);
        const type =
          msg && typeof msg === 'object' ? (msg as Record<string, unknown>).type : undefined;
        console.log('ws: parsed message type:', type);
        const p = tryExtractPhoto(msg);
        console.log('ws: tryExtractPhoto result:', p ? 'photo found' : 'no photo');
        if (p && p.id) {
          console.log('ws: calling onPhoto');
          callbacks.onPhoto(p);
        } else {
          console.log('ws: calling onState with type:', type);
          callbacks.onState(msg);
        }
      } catch (err) {
        console.error('ws: message handler error', err);
      }
    };
    ws.onclose = () => {
      if (currentWs === ws) currentWs = null;
      if (stopped) return;
      callbacks.setStatus('ws: disconnected');
      scheduleReconnect();
    };
    ws.onerror = () => {
      try {
        ws.close();
      } catch {
        /* ignore */
      }
    };
  };

  connect();

  return {
    send,
    stop: () => {
      stopped = true;
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      const ws = currentWs;
      currentWs = null;
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        try {
          ws.close();
        } catch {
          /* ignore */
        }
      }
    },
  };
}
