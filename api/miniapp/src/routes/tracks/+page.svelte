<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import {
    fetchTrackSettings,
    fetchTracks,
    setTrackAcceptance,
    type TrackSettings,
  } from '#lib/api/index.ts';
  import ChannelSwitch from '#lib/components/ChannelSwitch.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { trackAcceptanceState, trackTimerNote } from '#lib/domain.ts';
  import { formatDurationMs, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let settings = $state<TrackSettings | null>(null);
  let total = $state(0);
  let loading = $state(true);
  let loadError = $state<string | null>(null);
  let actionError = $state<string | null>(null);
  let pending = $state(false);

  const acceptance = $derived(
    settings ? trackAcceptanceState(settings) : null,
  );

  async function load(): Promise<void> {
    loading = true;
    loadError = null;
    try {
      const [trackSettings, page] = await Promise.all([
        fetchTrackSettings(),
        fetchTracks(1, 0),
      ]);
      settings = trackSettings;
      total = page.total;
    } catch (error) {
      loadError = session.errorMessage(error);
    } finally {
      loading = false;
    }
  }

  async function toggle(enabled: boolean): Promise<void> {
    if (!settings || pending || acceptance?.disabled) {
      return;
    }
    pending = true;
    actionError = null;
    try {
      settings = await setTrackAcceptance(enabled);
      toast.show(
        settings.tracks_accepting_enabled
          ? 'Приём новых треков открыт'
          : 'Приём новых треков приостановлен',
      );
    } catch (error) {
      actionError = session.errorMessage(error);
    } finally {
      pending = false;
    }
  }

  onMount(() => {
    void load();
  });
</script>

<svelte:head>
  <title>Треки — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Треки</h1>
      {#if loading && !settings}
        <p class="subtitle">
          <Skeleton width="164px" height={11} />
        </p>
      {:else if settings}
        <p class="subtitle">{trackTimerNote(settings)}</p>
      {/if}
    </div>
  </header>

  {#if loading && !settings}
    <SkeletonRegion label="Загрузка состояния…" class="stack">
      <section>
        <div class="panel">
          <div class="channel-row">
            <Skeleton width="8px" height={8} radius={2} />
            <span class="skeleton-home-text">
              <Skeleton width="42%" height={15} tone="strong" />
              <Skeleton width="72%" height={11} />
            </span>
            <Skeleton width="44px" height={24} radius={4} />
          </div>
        </div>
        <div class="section-note">
          <Skeleton width="88%" height={11} />
        </div>
      </section>

      <section>
        <div class="group-label">
          <Skeleton width="64px" height={10} />
        </div>
        <div class="panel">
          <SkeletonList rows={2} trailing="chevron" />
        </div>
      </section>
    </SkeletonRegion>
  {:else if loadError && !settings}
    <section class="panel notice">
      <p class="alert error" role="alert">{loadError}</p>
      <div class="actions">
        <button type="button" class="btn primary" onclick={() => void load()}>
          Повторить
        </button>
      </div>
    </section>
  {:else if settings && acceptance}
    {#if actionError}
      <p class="alert error" role="alert">{actionError}</p>
    {/if}

    <section aria-label="Приём новых треков">
      <div class="panel">
        <ChannelSwitch
          checked={acceptance.checked}
          busy={pending}
          disabled={acceptance.disabled}
          label="Приём новых треков"
          description={acceptance.description}
          lamp={acceptance.lamp}
          onChange={(next) => void toggle(next)}
        />
      </div>
      <p class="section-note">
        Переключатель останавливает только приём новых треков и не меняет
        таймер автозакрытия.
      </p>
    </section>

    <section aria-labelledby="tracks-sections-label">
      <h2 class="group-label" id="tracks-sections-label">Разделы</h2>
      <div class="panel">
        <div class="panel-list">
          <a class="row-link" href={resolve('/tracks/list')}>
            <span>
              <span class="row-title">Список треков</span>
              <span class="row-meta">
                {total} {pluralize(total, ['трек', 'трека', 'треков'])}
              </span>
            </span>
            <span class="row-side">
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
          <a class="row-link" href={resolve('/tracks/settings')}>
            <span>
              <span class="row-title">Настройки приёма</span>
              <span class="row-meta">
                Лимит {settings.max_tracks_per_user === 0 ? 'без ограничений' : settings.max_tracks_per_user} · до {formatDurationMs(settings.max_track_duration_ms)}
              </span>
            </span>
            <span class="row-side">
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
        </div>
      </div>
    </section>
  {/if}
</div>
