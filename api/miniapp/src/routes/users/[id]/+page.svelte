<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import { fetchUser, updateUser, type UserPatch, type UserRecord } from '#lib/api/index.ts';
  import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonDetails from '#lib/components/SkeletonDetails.svelte';
  import SkeletonField from '#lib/components/SkeletonField.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import Toggle from '#lib/components/Toggle.svelte';
  import { formatDateTime, userDisplayName } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  const userId = $derived(Number(page.params.id));

  let user = $state<UserRecord | null>(null);
  let loading = $state(true);
  let loadError = $state<string | null>(null);
  let saveError = $state<string | null>(null);
  let saving = $state(false);
  let username = $state('');
  let firstName = $state('');
  let lastName = $state('');
  let isAdmin = $state(false);
  let isBlacklisted = $state(false);
  let confirmBanOpen = $state(false);

  const isSelf = $derived(session.user?.id === userId);

  const dirty = $derived.by(() => {
    if (!user) {
      return false;
    }
    return (
      (username.trim() || null) !== (user.username ?? null) ||
      (firstName.trim() || null) !== (user.first_name ?? null) ||
      (lastName.trim() || null) !== (user.last_name ?? null) ||
      isAdmin !== user.is_admin ||
      isBlacklisted !== user.is_blacklisted
    );
  });

  function applyUser(next: UserRecord): void {
    user = next;
    username = next.username ?? '';
    firstName = next.first_name ?? '';
    lastName = next.last_name ?? '';
    isAdmin = next.is_admin;
    isBlacklisted = next.is_blacklisted;
  }

  async function load(): Promise<void> {
    if (!Number.isInteger(userId) || userId <= 0) {
      loadError = 'Пользователь не найден.';
      loading = false;
      return;
    }
    loading = true;
    loadError = null;
    try {
      applyUser(await fetchUser(userId));
    } catch (error) {
      loadError = session.errorMessage(error);
    } finally {
      loading = false;
    }
  }

  async function save(): Promise<void> {
    if (!user || saving || !dirty) {
      return;
    }
    if (
      [username, firstName, lastName].some(
        (value) => value.trim().length > 64,
      )
    ) {
      saveError = 'Имя и username не должны быть длиннее 64 символов.';
      return;
    }
    const patch: UserPatch = {};
    const nextUsername = username.trim() || null;
    const nextFirst = firstName.trim() || null;
    const nextLast = lastName.trim() || null;
    if (nextUsername !== (user.username ?? null)) {
      patch.username = nextUsername;
    }
    if (nextFirst !== (user.first_name ?? null)) {
      patch.first_name = nextFirst;
    }
    if (nextLast !== (user.last_name ?? null)) {
      patch.last_name = nextLast;
    }
    if (isAdmin !== user.is_admin) {
      patch.is_admin = isAdmin;
    }
    if (isBlacklisted !== user.is_blacklisted) {
      patch.is_blacklisted = isBlacklisted;
    }
    if (Object.keys(patch).length === 0) {
      return;
    }
    saving = true;
    saveError = null;
    try {
      const updated = await updateUser(userId, patch);
      applyUser(updated);
      toast.show('Изменения сохранены');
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
  <title>Пользователь — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Пользователь</h1>
      <p class="subtitle">ID {Number.isInteger(userId) ? userId : '—'}</p>
    </div>
  </header>

  {#if loading && !user}
    <SkeletonRegion label="Загрузка пользователя…" class="stack">
      <section class="panel">
        <div class="identity">
          <Skeleton width="46%" height={18} tone="strong" />
          <Skeleton width="56%" height={11} />
          <span class="identity-stamps">
            <Skeleton width="54px" height={20} radius={2} />
            <Skeleton width="96px" height={20} radius={2} />
          </span>
        </div>
        <div class="divider"></div>
        <SkeletonDetails rows={2} />
      </section>

      <section class="panel">
        <div class="form">
          <SkeletonField labelWidth="24%" />
          <SkeletonField labelWidth="14%" />
          <SkeletonField labelWidth="20%" />
          <div>
            <div class="flag-row">
              <span class="flag-text skeleton-home-text">
                <Skeleton width="44%" height={15} tone="strong" />
                <Skeleton width="86%" height={11} />
              </span>
              <Skeleton width="44px" height={24} radius={4} />
            </div>
            <div class="divider"></div>
            <div class="flag-row">
              <span class="flag-text skeleton-home-text">
                <Skeleton width="36%" height={15} tone="strong" />
                <Skeleton width="92%" height={11} />
              </span>
              <Skeleton width="44px" height={24} radius={4} />
            </div>
          </div>
          <div class="actions">
            <span class="skeleton-action">
              <Skeleton height={44} radius={6} />
            </span>
          </div>
        </div>
      </section>
    </SkeletonRegion>
  {:else if loadError && !user}
    <section class="panel notice">
      <p class="alert error" role="alert">{loadError}</p>
      <div class="actions">
        <a class="btn" href={resolve('/users')}>К списку</a>
      </div>
    </section>
  {:else if user}
    <section class="panel">
      <div class="identity">
        <span class="identity-name">{userDisplayName(user)}</span>
        <span class="identity-meta">
          {user.username ? `@${user.username} · ` : ''}ID {user.id}
        </span>
        <span class="identity-stamps">
          {#if user.is_admin}
            <span class="stamp accent">Админ</span>
          {/if}
          {#if user.is_blacklisted}
            <span class="stamp danger">Заблокирован</span>
          {/if}
        </span>
      </div>
      <div class="divider"></div>
      <div class="details-list">
        <div class="detail-row">
          <span class="detail-label">В Telegram с</span>
          <span class="detail-value mono">{formatDateTime(user.registered_at)}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Последняя активность</span>
          <span class="detail-value mono">{formatDateTime(user.last_active)}</span>
        </div>
      </div>
    </section>

    <section class="panel">
      <form
        class="form"
        onsubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <div class="field">
          <label for="user-username">Username</label>
          <input
            id="user-username"
            type="text"
            autocomplete="off"
            bind:value={username}
            placeholder="@username"
            disabled={saving}
          />
        </div>
        <div class="field">
          <label for="user-first-name">Имя</label>
          <input
            id="user-first-name"
            type="text"
            autocomplete="off"
            bind:value={firstName}
            disabled={saving}
          />
        </div>
        <div class="field">
          <label for="user-last-name">Фамилия</label>
          <input
            id="user-last-name"
            type="text"
            autocomplete="off"
            bind:value={lastName}
            disabled={saving}
          />
        </div>

        <div>
          <div class="flag-row">
            <span class="flag-text">
              <span class="flag-title">Администратор</span>
              <span class="flag-desc">
                {isSelf
                  ? 'Нельзя снять права администратора с себя.'
                  : 'Полный доступ к админ-панели и Mini App.'}
              </span>
            </span>
            <Toggle
              checked={isAdmin}
              disabled={saving || isSelf}
              label="Администратор"
              onChange={(next) => {
                isAdmin = next;
              }}
            />
          </div>
          <div class="divider"></div>
          <div class="flag-row">
            <span class="flag-text">
              <span class="flag-title">Заблокирован</span>
              <span class="flag-desc">
                {isSelf
                  ? 'Нельзя заблокировать себя.'
                  : 'Пользователь не сможет пользоваться ботом и админ-панелью.'}
              </span>
            </span>
            <Toggle
              checked={isBlacklisted}
              disabled={saving || isSelf}
              label="Заблокирован"
              onChange={(next) => {
                if (next) {
                  confirmBanOpen = true;
                } else {
                  isBlacklisted = false;
                }
              }}
            />
          </div>
        </div>

        {#if saveError}
          <p class="alert error" role="alert">{saveError}</p>
        {/if}

        <div class="actions">
          <button
            type="submit"
            class="btn primary"
            disabled={saving || !dirty}
          >
            Сохранить
          </button>
        </div>
      </form>
    </section>

    <ConfirmDialog
      open={confirmBanOpen}
      title="Заблокировать пользователя?"
      body={`${userDisplayName(user)} потеряет доступ к боту и админ-панели. Изменение применится после сохранения.`}
      confirmLabel="Заблокировать"
      cancelLabel="Оставить"
      danger
      onConfirm={() => {
        isBlacklisted = true;
        confirmBanOpen = false;
      }}
      onCancel={() => {
        confirmBanOpen = false;
      }}
    />
  {/if}
</div>
