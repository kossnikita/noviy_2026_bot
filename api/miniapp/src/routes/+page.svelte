<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    fetchMe,
    fetchTracks,
    fetchTrackSettings,
    patchTrackSettings,
  } from '../lib/api';
  import type {
    MiniAppUser,
    TrackItem,
    TrackSettings,
    TrackSettingsPatch,
  } from '../lib/api';
  import { initTelegramApp } from '../lib/telegram';
  import TrackList from '../lib/components/TrackList.svelte';
  import TrackSettingsPanel from '../lib/components/TrackSettings.svelte';

  const PAGE_SIZE = 50;

  let telegram = $state(initTelegramApp());
  let user = $state<MiniAppUser | null>(null);
  let tracks = $state<TrackItem[]>([]);
  let total = $state(0);
  let page = $state(0);
  let tracksLoading = $state(true);
  let tracksError = $state<string | null>(null);
  let settings = $state<TrackSettings | null>(null);
  let settingsLoading = $state(true);
  let settingsError = $state<string | null>(null);
  let saving = $state(false);
  let sessionExpired = $state(false);
  let toast = $state<string | null>(null);
  let toastTimer: ReturnType<typeof setTimeout> | null = null;

  function showToast(message: string): void {
    toast = message;
    if (toastTimer) {
      clearTimeout(toastTimer);
    }
    toastTimer = setTimeout(() => {
      toast = null;
      toastTimer = null;
    }, 2500);
  }

  function handleError(err: unknown): string {
    if (err instanceof ApiError) {
      if (err.status === 401 || err.status === 403) {
        sessionExpired = true;
      }
      return err.message;
    }
    return 'Произошла ошибка. Попробуйте ещё раз.';
  }

  async function loadTracks(targetPage: number): Promise<void> {
    tracksLoading = true;
    tracksError = null;
    try {
      const data = await fetchTracks(
        PAGE_SIZE,
        targetPage * PAGE_SIZE,
      );
      tracks = data.items;
      total = data.total;
      page = targetPage;
    } catch (err) {
      tracksError = handleError(err);
    } finally {
      tracksLoading = false;
    }
  }

  async function loadSettings(): Promise<void> {
    settingsLoading = true;
    settingsError = null;
    try {
      settings = await fetchTrackSettings();
    } catch (err) {
      settingsError = handleError(err);
    } finally {
      settingsLoading = false;
    }
  }

  async function bootstrap(): Promise<void> {
    if (!telegram.available) {
      return;
    }
    try {
      user = await fetchMe();
    } catch (err) {
      handleError(err);
      tracksLoading = false;
      settingsLoading = false;
      return;
    }
    await Promise.all([loadTracks(0), loadSettings()]);
  }

  async function saveSettings(
    patch: TrackSettingsPatch,
  ): Promise<void> {
    saving = true;
    settingsError = null;
    try {
      settings = await patchTrackSettings(patch);
      showToast('Настройки сохранены');
    } catch (err) {
      settingsError = handleError(err);
    } finally {
      saving = false;
    }
  }

  function changePage(next: number): void {
    if (next < 0 || tracksLoading) {
      return;
    }
    void loadTracks(next);
  }

  function reloadApp(): void {
    window.location.reload();
  }

  onMount(() => {
    void bootstrap();
  });
</script>

<svelte:head>
  <title>Админ-панель — треки</title>
</svelte:head>

<main class="app">
  <header class="top">
    <div>
      <h1>Админ-панель</h1>
      {#if user}
        <p class="hint">
          {user.first_name || user.username || 'Администратор'}
        </p>
      {/if}
    </div>
    {#if settings}
      <span class={`badge ${settings.tracks_closed ? 'closed' : ''}`}>
        {settings.tracks_closed
          ? 'Приём треков закрыт'
          : 'Приём треков открыт'}
      </span>
    {/if}
  </header>

  {#if !telegram.available}
    <section class="card notice">
      <h2>Откройте Mini App из Telegram</h2>
      <p class="hint">
        Эта панель работает только внутри Telegram. Нажмите «Открыть
        Mini App» в админ-панели бота.
      </p>
    </section>
  {:else if sessionExpired}
    <section class="card notice">
      <h2>Сессия устарела</h2>
      <p class="hint">
        Откройте Mini App заново из Telegram. Если не помогло —
        убедитесь, что у вас есть права администратора.
      </p>
      <button class="btn primary" onclick={reloadApp}>
        Обновить
      </button>
    </section>
  {:else}
    {#if settingsError && !settings}
      <p class="error">{settingsError}</p>
    {/if}
    <TrackSettingsPanel
      {settings}
      loading={settingsLoading}
      {saving}
      error={settingsError}
      onSave={saveSettings}
    />
    <TrackList
      items={tracks}
      {total}
      {page}
      pageSize={PAGE_SIZE}
      loading={tracksLoading}
      error={tracksError}
      onPrev={() => changePage(page - 1)}
      onNext={() => changePage(page + 1)}
    />
  {/if}

  {#if toast}
    <div class="toast" role="status">{toast}</div>
  {/if}
</main>
