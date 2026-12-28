export interface TelegramThemeParams {
  bg_color?: string;
  secondary_bg_color?: string;
  text_color?: string;
  hint_color?: string;
  link_color?: string;
  button_color?: string;
  button_text_color?: string;
  destructive_text_color?: string;
  header_bg_color?: string;
  section_bg_color?: string;
  section_header_text_color?: string;
  subtitle_text_color?: string;
  accent_text_color?: string;
  [key: string]: string | undefined;
}

export interface TelegramBackButton {
  show?: () => void;
  hide?: () => void;
  onClick?: (callback: () => void) => void;
  offClick?: (callback: () => void) => void;
}

export interface TelegramWebAppLike {
  initData?: string;
  colorScheme?: string;
  themeParams?: TelegramThemeParams;
  ready?: () => void;
  expand?: () => void;
  close?: () => void;
  onEvent?: (event: string, callback: () => void) => void;
  offEvent?: (event: string, callback: () => void) => void;
  BackButton?: TelegramBackButton;
}

declare global {
  interface Window {
    Telegram?: {
      WebApp?: TelegramWebAppLike;
    };
  }
}

export interface TelegramEnv {
  available: boolean;
  initData: string;
  webApp: TelegramWebAppLike | null;
  colorScheme: string;
}

export function getTelegramWebApp(): TelegramWebAppLike | null {
  if (typeof window === 'undefined') {
    return null;
  }
  return window.Telegram?.WebApp ?? null;
}

export function getTelegramInitData(): string {
  const webApp = getTelegramWebApp();
  const value = webApp?.initData;
  return typeof value === 'string' ? value.trim() : '';
}

export function isTelegramEnvironment(): boolean {
  return getTelegramInitData().length > 0;
}

export function applyTelegramTheme(webApp: TelegramWebAppLike): void {
  if (typeof document === 'undefined') {
    return;
  }
  const root = document.documentElement;
  const params = webApp.themeParams ?? {};
  for (const [key, value] of Object.entries(params)) {
    if (typeof value !== 'string' || !value.trim()) {
      continue;
    }
    root.style.setProperty(
      `--tg-theme-${key.replace(/_/g, '-')}`,
      value,
    );
  }
  if (webApp.colorScheme) {
    root.dataset.theme = webApp.colorScheme;
  }
}

export function initTelegramApp(): TelegramEnv {
  const webApp = getTelegramWebApp();
  if (!webApp) {
    return {
      available: false,
      initData: '',
      webApp: null,
      colorScheme: 'light',
    };
  }
  try {
    webApp.ready?.();
    webApp.expand?.();
  } catch {
    // Telegram API can be partially unavailable in older clients.
  }
  applyTelegramTheme(webApp);
  if (typeof document !== 'undefined') {
    webApp.onEvent?.('themeChanged', () => {
      applyTelegramTheme(webApp);
    });
  }
  const initData =
    typeof webApp.initData === 'string' ? webApp.initData.trim() : '';
  return {
    available: initData.length > 0,
    initData,
    webApp,
    colorScheme: webApp.colorScheme || 'light',
  };
}
