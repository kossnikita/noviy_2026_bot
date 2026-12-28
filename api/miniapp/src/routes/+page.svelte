<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import {
    fetchOverview,
    setGuestFeaturesAccess,
    setNewUsersAccess,
    setTrackAcceptance,
    type Overview,
  } from '#lib/api/index.ts';
  import ChannelSwitch from '#lib/components/ChannelSwitch.svelte';
  import {
    financeSummaryText,
    trackAcceptanceState,
    trackTimerNote,
    usersSummaryText,
  } from '#lib/domain.ts';
  import { formatDurationMs, formatMoney, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let overview = $state<Overview | null>(null);
  let loading = $state(true);
  let loadError = $state<string | null>(null);
  let actionError = $state<string | null>(null);
  let pending = $state<'new-users' | 'guest-features' | 'tracks' | null>(null);

  const trackState = $derived(
    overview ? trackAcceptanceState(overview.tracks) : null,
  );

  async function load(): Promise<void> {
    loading = true;
    loadError = null;
    try {
      overview = await fetchOverview();
    } catch (error) {
      loadError = session.errorMessage(error);
    } finally {
      loading = false;
    }
  }

  async function toggleAccess(
    kind: 'new-users' | 'guest-features',
    enabled: boolean,
  ): Promise<void> {
    if (!overview || pending) {
      return;
    }
    pending = kind;
    actionError = null;
    try {
      const access =
        kind === 'new-users'
          ? await setNewUsersAccess(enabled)
          : await setGuestFeaturesAccess(enabled);
      overview = { ...overview, access };
      toast.show(
        kind === 'new-users'
          ? enabled
            ? 'Приём новых пользователей открыт'
            : 'Приём новых пользователей закрыт'
          : enabled
            ? 'Гостевые команды и медиа включены'
            : 'Гостевые команды и медиа выключены',
      );
    } catch (error) {
      actionError = session.errorMessage(error);
    } finally {
      pending = null;
    }
  }

  async function toggleTracks(enabled: boolean): Promise<void> {
    if (!overview || pending) {
      return;
    }
    pending = 'tracks';
    actionError = null;
    try {
      const settings = await setTrackAcceptance(enabled);
      overview = {
        ...overview,
        tracks: {
          ...overview.tracks,
          accepting_enabled: settings.tracks_accepting_enabled,
          accepting: settings.tracks_accepting,
          closed: settings.tracks_closed,
          close_at_ts: settings.tracks_close_at_ts,
          max_tracks_per_user: settings.max_tracks_per_user,
          max_track_duration_ms: settings.max_track_duration_ms,
        },
      };
      toast.show(
        settings.tracks_accepting_enabled
          ? 'Приём новых треков открыт'
          : 'Приём новых треков приостановлен',
      );
    } catch (error) {
      actionError = session.errorMessage(error);
    } finally {
      pending = null;
    }
  }

  onMount(() => {
    void load();
  });
</script>

<svelte:head>
  <title>Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="home-title">Пульт</h1>
      {#if session.user}
        <p class="subtitle">
          {session.user.first_name || session.user.username || 'Администратор'}
          {#if session.user.username}
            · @{session.user.username}
          {/if}
        </p>
      {/if}
    </div>
  </header>

  {#if loading && !overview}
    <section class="panel panel-padded">
      <div class="loading-line" aria-hidden="true"></div>
      <p class="subtitle">Загрузка состояния…</p>
    </section>
  {:else if loadError && !overview}
    <section class="panel notice">
      <p class="alert error" role="alert">{loadError}</p>
      <div class="actions">
        <button class="btn primary" type="button" onclick={() => void load()}>
          Повторить
        </button>
      </div>
    </section>
  {:else if overview && trackState}
    {#if actionError}
      <p class="alert error" role="alert">{actionError}</p>
    {/if}

    <section aria-labelledby="management-label">
      <h2 class="group-label" id="management-label">Управление</h2>
      <div class="panel">
        <ul class="panel-list">
          <li>
            <ChannelSwitch
              checked={overview.access.allow_new_users}
              busy={pending === 'new-users'}
              disabled={pending !== null && pending !== 'new-users'}
              label="Приём новых пользователей"
              description={overview.access.allow_new_users
                ? 'Новые пользователи могут запускать бота'
                : 'Новые пользователи не принимаются'}
              lamp={overview.access.allow_new_users ? 'on' : 'off'}
              onChange={(next) => void toggleAccess('new-users', next)}
            />
          </li>
          <li>
            <ChannelSwitch
              checked={overview.access.guest_features_enabled}
              busy={pending === 'guest-features'}
              disabled={pending !== null && pending !== 'guest-features'}
              label="Гостевые команды и медиа"
              description={overview.access.guest_features_enabled
                ? 'Команды и медиа для гостей включены'
                : 'Команды и медиа для гостей выключены'}
              lamp={overview.access.guest_features_enabled ? 'on' : 'off'}
              onChange={(next) => void toggleAccess('guest-features', next)}
            />
          </li>
          <li>
            <ChannelSwitch
              checked={trackState.checked}
              busy={pending === 'tracks'}
              disabled={trackState.disabled || (pending !== null && pending !== 'tracks')}
              label="Приём новых треков"
              description={trackState.description}
              lamp={trackState.lamp}
              onChange={(next) => void toggleTracks(next)}
            />
          </li>
        </ul>
      </div>
    </section>

    <section aria-labelledby="sections-label">
      <h2 class="group-label" id="sections-label">Разделы</h2>
      <div class="panel">
        <div class="panel-list">
          <a class="row-link" href={resolve('/users')}>
            <span>
              <span class="row-title">Пользователи</span>
              <span class="row-meta">
                {usersSummaryText(overview.users)} · админов {overview.users.admins} · заблокировано {overview.users.banned}
              </span>
            </span>
            <span class="row-side">
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
          <a class="row-link" href={resolve('/tracks')}>
            <span>
              <span class="row-title">Треки</span>
              <span class="row-meta">
                {overview.tracks.total}
                {pluralize(overview.tracks.total, ['трек', 'трека', 'треков'])} · лимит {overview.tracks.max_tracks_per_user === 0 ? 'без ограничений' : overview.tracks.max_tracks_per_user} · до {formatDurationMs(overview.tracks.max_track_duration_ms)}
              </span>
            </span>
            <span class="row-side">
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
          <a class="row-link" href={resolve('/finance')}>
            <span>
              <span class="row-title">Финансы</span>
              <span class="row-meta">
                {#if overview.finance.available}
                  Взнос {formatMoney(overview.finance.fee_amount_minor, overview.finance.currency)}
                  (±{overview.finance.tolerance_percent}%)
                {:else}
                  Взнос не настроен
                {/if}
              </span>
            </span>
            <span class="row-side">
              {financeSummaryText(overview.finance)}
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
        </div>
      </div>
      <p class="section-note">
        {trackTimerNote(overview.tracks)}
      </p>
    </section>
  {/if}
</div>
