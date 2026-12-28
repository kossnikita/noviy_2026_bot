export type OverlayConfig = {
  OVERLAY_API_TOKEN: string;
  WS_URL: string;
  PHOTO_POLL_INTERVAL_MS: number;
  PHOTO_DISPLAY_MS: number;
  QUEUE_POLL_INTERVAL_MS: number;
  SPOTIFY_OAUTH_TOKEN?: string;
  WS_TOKEN_MODE: string;
};

export type RawOverlayConfig = Partial<{
  OVERLAY_API_TOKEN: string;
  WS_URL: string;
  PHOTO_POLL_INTERVAL_MS: number | string;
  PHOTO_DISPLAY_MS: number | string;
  QUEUE_POLL_INTERVAL_MS: number | string;
  SPOTIFY_OAUTH_TOKEN: string;
  WS_TOKEN_MODE: string;
}>;

declare global {
  interface Window {
    __NOVIY_OVERLAY__?: RawOverlayConfig;
    __NOVIY_ENV__?: { SPOTIFY_OAUTH_TOKEN?: string };
    SPOTIFY_OAUTH_TOKEN?: string;
  }
}

export type QueueItem = import('../utils').QueueItem;

export type Photo = {
  id: number;
  name: string;
  url: string;
  added_by: number;
  added_at: string;
};

export type User = {
  id?: string | number;
  username?: string;
  first_name?: string;
  last_name?: string;
  display_name?: string;
  name?: string;
};

export type TrackMeta = {
  title: string;
  artists: string;
  coverUrl: string;
};

export type TrackDisplayState = {
  visible: boolean;
  title: string;
  artists: string;
  album: string;
  requestedBy: string;
  coverUrl: string;
  renderId: number;
};

export type DisplayedPhoto = {
  url: string;
  caption: string;
  renderId: number;
};

export type PhotoDisplayState = DisplayedPhoto & {
  visible: boolean;
};

export type SlotWin = {
  id: number;
  user_id: number;
  prize: {
    name: string;
    title: string;
  };
  won_at: string;
};

export type SlotWinNotification = {
  id: number;
  winnerName: string;
  prizeTitle: string;
  wonAt: Date;
};

export type SlotWinToastState = {
  visible: boolean;
  notification: SlotWinNotification | null;
};
