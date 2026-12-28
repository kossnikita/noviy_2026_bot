<script lang="ts">
  import { onMount } from 'svelte';
  import {
    fetchTrackSettings,
    patchTrackSettings,
    type TrackSettings,
    type TrackSettingsPatch,
  } from '#lib/api/index.ts';
  import TrackSettingsPanel from '#lib/components/TrackSettings.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let settings = $state<TrackSettings | null>(null);
  let loading = $state(true);
  let saving = $state(false);
  let loadError = $state<string | null>(null);
  let saveError = $state<string | null>(null);

  async function load(): Promise<void> {
    loading = true;
    loadError = null;
    try {
      settings = await fetchTrackSettings();
    } catch (error) {
      loadError = session.errorMessage(error);
    } finally {
      loading = false;
    }
  }

  async function save(patch: TrackSettingsPatch): Promise<void> {
    if (saving) {
      return;
    }
    saving = true;
    saveError = null;
    try {
      settings = await patchTrackSettings(patch);
      toast.show('Настройки сохранены');
    } catch (error) {
      saveError = session.errorMessage(error);
    } finally {
      saving = false;
    }
  }

  onMount(() => {
    void load();
  });
</script>

<svelte:head>
  <title>Настройки треков — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Настройки приёма</h1>
      {#if loading && !settings}
        <p class="subtitle">
          <Skeleton width="196px" height={11} />
        </p>
      {:else if settings}
        <p class="subtitle">Часовой пояс события: {settings.event_timezone}</p>
      {/if}
    </div>
  </header>

  {#if loadError && !settings}
    <section class="panel notice">
      <p class="alert error" role="alert">{loadError}</p>
      <div class="actions">
        <button type="button" class="btn primary" onclick={() => void load()}>
          Повторить
        </button>
      </div>
    </section>
  {:else}
    <TrackSettingsPanel
      {settings}
      {loading}
      {saving}
      error={saveError}
      onSave={save}
    />
  {/if}
</div>
