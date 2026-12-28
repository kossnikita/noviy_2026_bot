<script lang="ts">
  import type {
    TrackSettings,
    TrackSettingsPatch,
  } from '../api';
  import {
    formatDurationMs,
    toLocalDateTimeInput,
    toUnixSeconds,
  } from '../format';

  let {
    settings,
    loading,
    saving,
    error,
    onSave,
  }: {
    settings: TrackSettings | null;
    loading: boolean;
    saving: boolean;
    error: string | null;
    onSave: (patch: TrackSettingsPatch) => Promise<void> | void;
  } = $props();

  let maxTracks = $state('');
  let durationSeconds = $state('');
  let closeLocal = $state('');
  let validationError = $state<string | null>(null);
  let lastSignature = '';

  $effect(() => {
    if (!settings) {
      return;
    }
    const nextMax = String(settings.max_tracks_per_user);
    const nextDuration = String(
      Math.round(settings.max_track_duration_ms / 1000),
    );
    const nextClose = toLocalDateTimeInput(
      settings.tracks_close_at_ts,
    );
    const signature = JSON.stringify([
      nextMax,
      nextDuration,
      nextClose,
    ]);
    if (signature !== lastSignature) {
      maxTracks = nextMax;
      durationSeconds = nextDuration;
      closeLocal = nextClose;
      lastSignature = signature;
      validationError = null;
    }
  });

  const limitPresets = [0, 1, 3, 5, 10];
  const durationPresets = [180, 240, 270, 300];

  function valueOf(event: Event): string {
    return (event.currentTarget as HTMLInputElement).value;
  }

  async function submit(): Promise<void> {
    if (!settings || saving) {
      return;
    }
    validationError = null;
    const patch: TrackSettingsPatch = {};

    const parsedMax = Number(maxTracks.trim());
    if (
      !maxTracks.trim() ||
      !Number.isInteger(parsedMax) ||
      parsedMax < 0
    ) {
      validationError = 'Лимит треков должен быть целым числом ≥ 0.';
      return;
    }
    if (parsedMax !== settings.max_tracks_per_user) {
      patch.max_tracks_per_user = parsedMax;
    }

    const parsedDuration = Number(durationSeconds.trim());
    if (
      !durationSeconds.trim() ||
      !Number.isInteger(parsedDuration) ||
      parsedDuration <= 0
    ) {
      validationError =
        'Максимальная длительность должна быть целым числом секунд > 0.';
      return;
    }
    const durationMs = parsedDuration * 1000;
    if (durationMs !== settings.max_track_duration_ms) {
      patch.max_track_duration_ms = durationMs;
    }

    const currentClose = toLocalDateTimeInput(
      settings.tracks_close_at_ts,
    );
    if (closeLocal.trim() !== currentClose) {
      if (!closeLocal.trim()) {
        patch.tracks_close_at_ts = null;
      } else {
        const closeTs = toUnixSeconds(closeLocal);
        if (closeTs === null || closeTs <= 0) {
          validationError =
            'Укажите корректные дату и время закрытия.';
          return;
        }
        patch.tracks_close_at_ts = closeTs;
      }
    }

    if (Object.keys(patch).length === 0) {
      validationError = 'Нет изменений для сохранения.';
      return;
    }
    await onSave(patch);
  }
</script>

<section class="card">
  <div class="section-head">
    <div>
      <h2>Настройки треков</h2>
      <p class="hint">
        {#if settings}
          {settings.tracks_closed
            ? 'Сейчас приём треков закрыт'
            : 'Сейчас приём треков открыт'}
          · часовой пояс {settings.event_timezone}
        {:else}
          Параметры приёма треков
        {/if}
      </p>
    </div>
  </div>

  {#if loading && !settings}
    <p class="state">Загрузка настроек…</p>
  {:else if !settings}
    {#if error}
      <p class="error">{error}</p>
    {/if}
  {:else}
    <form
      class="settings"
      onsubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <div class="field-group">
        <label for="max-tracks">Лимит треков на пользователя</label>
        <div class="presets">
          {#each limitPresets as preset (preset)}
            <button
              type="button"
              class={`chip ${Number(maxTracks) === preset ? 'selected' : ''}`}
              onclick={() => {
                maxTracks = String(preset);
              }}
              disabled={saving}
            >
              {preset === 0 ? 'Без лимита' : String(preset)}
            </button>
          {/each}
        </div>
        <input
          id="max-tracks"
          type="number"
          min="0"
          step="1"
          inputmode="numeric"
          value={maxTracks}
          oninput={(event) => {
            maxTracks = valueOf(event);
          }}
          disabled={saving}
        />
        <p class="hint">0 — без ограничений.</p>
      </div>

      <div class="field-group">
        <label for="max-duration">
          Максимальная длительность, сек
        </label>
        <div class="presets">
          {#each durationPresets as preset (preset)}
            <button
              type="button"
              class={`chip ${Number(durationSeconds) === preset ? 'selected' : ''}`}
              onclick={() => {
                durationSeconds = String(preset);
              }}
              disabled={saving}
            >
              {formatDurationMs(preset * 1000)}
            </button>
          {/each}
        </div>
        <input
          id="max-duration"
          type="number"
          min="1"
          step="1"
          inputmode="numeric"
          value={durationSeconds}
          oninput={(event) => {
            durationSeconds = valueOf(event);
          }}
          disabled={saving}
        />
        <p class="hint">
          Сейчас: {formatDurationMs(settings.max_track_duration_ms)}
        </p>
      </div>

      <div class="field-group">
        <label for="close-at">Закрыть приём треков</label>
        <div class="inline-field">
          <input
            id="close-at"
            type="datetime-local"
            value={closeLocal}
            oninput={(event) => {
              closeLocal = valueOf(event);
            }}
            disabled={saving}
          />
          <button
            type="button"
            class="btn"
            onclick={() => {
              closeLocal = '';
            }}
            disabled={saving || !closeLocal}
          >
            Сбросить
          </button>
        </div>
        <p class="hint">
          Время указывается в вашем локальном часовом поясе.
          {#if settings.tracks_close_at_ts}
            Сейчас: {toLocalDateTimeInput(
              settings.tracks_close_at_ts,
            ).replace('T', ' ')}
          {/if}
        </p>
      </div>

      {#if validationError}
        <p class="error">{validationError}</p>
      {/if}
      {#if error}
        <p class="error">{error}</p>
      {/if}

      <div class="actions">
        <button
          type="submit"
          class="btn primary"
          disabled={saving}
        >
          {saving ? 'Сохранение…' : 'Сохранить настройки'}
        </button>
      </div>
    </form>
  {/if}
</section>
