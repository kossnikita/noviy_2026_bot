import { ApiError, fetchMe, type MiniAppUser } from './api';
import { initTelegramApp, type TelegramEnv } from './telegram';

class SessionState {
  env = $state<TelegramEnv | null>(null);
  user = $state<MiniAppUser | null>(null);
  loading = $state(true);
  expired = $state(false);
  error = $state<string | null>(null);
  private started = false;

  async init(): Promise<void> {
    if (this.started) {
      return;
    }
    this.started = true;
    const env = initTelegramApp();
    this.env = env;
    if (!env.available) {
      this.loading = false;
      return;
    }
    try {
      this.user = await fetchMe();
    } catch (error) {
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        this.expired = true;
      } else {
        this.error =
          error instanceof ApiError
            ? error.message
            : 'Не удалось загрузить данные администратора.';
      }
    } finally {
      this.loading = false;
    }
  }

  markExpired(): void {
    this.expired = true;
    this.loading = false;
  }

  errorMessage(error: unknown): string {
    if (error instanceof ApiError) {
      if (error.status === 401 || error.status === 403) {
        this.expired = true;
      }
      return error.message;
    }
    return 'Произошла ошибка. Попробуйте ещё раз.';
  }

  reload(): void {
    window.location.reload();
  }
}

export const session = new SessionState();
