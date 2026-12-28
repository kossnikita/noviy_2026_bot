import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  getTelegramInitData,
  initTelegramApp,
  isTelegramEnvironment,
} from './telegram';

afterEach(() => {
  delete window.Telegram;
  document.documentElement.removeAttribute('data-theme');
  document.documentElement.style.removeProperty('--tg-theme-bg-color');
});

describe('telegram web app wrapper', () => {
  it('returns unavailable environment when Telegram is missing', () => {
    expect(getTelegramInitData()).toBe('');
    expect(isTelegramEnvironment()).toBe(false);
    const env = initTelegramApp();
    expect(env.available).toBe(false);
    expect(env.webApp).toBeNull();
  });

  it('initializes web app and applies theme', () => {
    const ready = vi.fn();
    const expand = vi.fn();
    window.Telegram = {
      WebApp: {
        initData: 'signed-data',
        colorScheme: 'dark',
        themeParams: { bg_color: '#101010' },
        ready,
        expand,
      },
    };

    expect(isTelegramEnvironment()).toBe(true);
    const env = initTelegramApp();
    expect(env.available).toBe(true);
    expect(env.initData).toBe('signed-data');
    expect(env.colorScheme).toBe('dark');
    expect(ready).toHaveBeenCalledOnce();
    expect(expand).toHaveBeenCalledOnce();
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(
      document.documentElement.style.getPropertyValue(
        '--tg-theme-bg-color',
      ),
    ).toBe('#101010');
  });

  it('treats empty initData as outside Telegram', () => {
    window.Telegram = { WebApp: { initData: '' } };
    const env = initTelegramApp();
    expect(env.available).toBe(false);
    expect(env.initData).toBe('');
  });
});
