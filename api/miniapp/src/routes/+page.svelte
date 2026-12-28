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
  import Toggle from '#lib/components/Toggle.svelte';
  import {
    financeSummaryText,
    trackAcceptanceState,
    usersSummaryText,
  } from '#lib/domain.ts';
  import {
    formatMoney,
    formatTimestamp,
    pluralize,
  } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';

  let overview = $state<Overview | null>(null);
  let loading = $state(true);
  let loadError = $state<string | null>(null);
  let actionError = $state<string | null>(null);
  let pending = $state<'new-users' | 'guest-features' | 'tracks' | null>(null);

  const trackState = $derived(
    overview ? trackAcceptanceState(overview.tracks) : null,
  );

  const tracksMeta = $derived.by(() => {
    if (!overview) {
      return '';
    }
    const count = `${overview.tracks.total} ${pluralize(
      overview.tracks.total,
      ['трек', 'трека', 'треков'],
    )}`;
    if (overview.tracks.closed) {
      return `${count} · закрыт по таймеру`;
    }
    if (!overview.tracks.accepting_enabled) {
      return `${count} · приём приостановлен`;
    }
    if (overview.tracks.close_at_ts) {
      return `${count} · приём открыт до ${formatTimestamp(
        overview.tracks.close_at_ts,
      )}`;
    }
    return `${count} · приём открыт`;
  });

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
  {#if loading && !overview}
    <SkeletonRegion label="Загрузка состояния…" class="stack">
      <section class="panel skeleton-home">
        <ul class="panel-list">
          <li>
            <div class="category-row">
              <div class="category-link">
                <span class="skeleton-home-text">
                  <Skeleton width="42%" height={15} tone="strong" />
                  <Skeleton width="76%" height={11} />
                </span>
                <Skeleton width="16px" height={16} />
              </div>
              <span class="skeleton-toggle">
                <Skeleton width="44px" height={24} radius={4} />
              </span>
            </div>
          </li>
          <li>
            <div class="category-row">
              <div class="category-link">
                <span class="skeleton-home-text">
                  <Skeleton width="26%" height={15} tone="strong" />
                  <Skeleton width="68%" height={11} />
                </span>
                <Skeleton width="16px" height={16} />
              </div>
              <span class="skeleton-toggle">
                <Skeleton width="44px" height={24} radius={4} />
              </span>
            </div>
          </li>
          <li>
            <div class="row-static">
              <span class="skeleton-home-text">
                <Skeleton width="32%" height={15} tone="strong" />
                <Skeleton width="58%" height={11} />
              </span>
              <span class="skeleton-row-side">
                <Skeleton width="68px" height={12} />
                <Skeleton width="16px" height={16} />
              </span>
            </div>
          </li>
          <li>
            <div class="row-static">
              <span class="skeleton-home-text">
                <Skeleton width="36%" height={15} tone="strong" />
                <Skeleton width="70%" height={11} />
              </span>
              <span class="skeleton-row-side">
                <Skeleton width="16px" height={16} />
              </span>
            </div>
          </li>
          <li>
            <div class="flag-row">
              <span class="skeleton-home-text">
                <Skeleton width="64%" height={15} tone="strong" />
                <Skeleton width="30%" height={11} />
              </span>
              <Skeleton width="44px" height={24} radius={4} />
            </div>
          </li>
        </ul>
      </section>
    </SkeletonRegion>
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

    <section class="panel" aria-label="Разделы">
      <ul class="panel-list">
        <li>
          <div class="category-row">
            <a class="category-link" href={resolve('/users')}>
              <span>
                <span class="row-title">Пользователи</span>
                <span class="row-meta">
                  {usersSummaryText(overview.users)} · приём новых {overview.access.allow_new_users ? 'открыт' : 'закрыт'}
                </span>
              </span>
              <span class="chevron" aria-hidden="true">›</span>
            </a>
            <Toggle
              checked={overview.access.allow_new_users}
              busy={pending === 'new-users'}
              disabled={pending !== null && pending !== 'new-users'}
              label="Приём новых пользователей"
              onChange={(next) => void toggleAccess('new-users', next)}
            />
          </div>
        </li>
        <li>
          <div class="category-row">
            <a class="category-link" href={resolve('/tracks')}>
              <span>
                <span class="row-title">Треки</span>
                <span class="row-meta">{tracksMeta}</span>
              </span>
              <span class="chevron" aria-hidden="true">›</span>
            </a>
            <Toggle
              checked={trackState.checked}
              busy={pending === 'tracks'}
              disabled={trackState.disabled || (pending !== null && pending !== 'tracks')}
              label="Приём новых треков"
              onChange={(next) => void toggleTracks(next)}
            />
          </div>
        </li>
        <li>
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
        </li>
        <li>
          <a class="row-link" href={resolve('/api-tokens')}>
            <span>
              <span class="row-title">API токены</span>
              <span class="row-meta">
                Управление доступом к внешнему API
              </span>
            </span>
            <span class="row-side">
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
        </li>
        <li>
          <div class="flag-row">
            <span class="flag-text">
              <span class="flag-title">Гостевые команды и медиа</span>
              <span class="flag-desc">
                {overview.access.guest_features_enabled
                  ? 'Включены'
                  : 'Выключены'}
              </span>
            </span>
            <Toggle
              checked={overview.access.guest_features_enabled}
              busy={pending === 'guest-features'}
              disabled={pending !== null && pending !== 'guest-features'}
              label="Гостевые команды и медиа"
              onChange={(next) => void toggleAccess('guest-features', next)}
            />
          </div>
        </li>
      </ul>
    </section>
  {/if}
</div>
