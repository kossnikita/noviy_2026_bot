<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import { fetchUsers, type UserRecord } from '#lib/api/index.ts';
  import Pager from '#lib/components/Pager.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { formatFullName, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';

  const PAGE_SIZE = 30;

  let query = $state('');
  let items = $state<UserRecord[]>([]);
  let total = $state(0);
  let page = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let debounceTimer: ReturnType<typeof setTimeout> | null = null;
  let requestSeq = 0;

  async function load(targetPage: number): Promise<void> {
    const seq = ++requestSeq;
    loading = true;
    error = null;
    try {
      const data = await fetchUsers({
        q: query.trim(),
        limit: PAGE_SIZE,
        offset: targetPage * PAGE_SIZE,
      });
      if (seq !== requestSeq) {
        return;
      }
      items = data.items;
      total = data.total;
      page = targetPage;
    } catch (err) {
      if (seq !== requestSeq) {
        return;
      }
      error = session.errorMessage(err);
    } finally {
      if (seq === requestSeq) {
        loading = false;
      }
    }
  }

  function handleSearchInput(): void {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
    }
    debounceTimer = setTimeout(() => {
      debounceTimer = null;
      void load(0);
    }, 280);
  }

  function clearSearch(): void {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    query = '';
    void load(0);
  }

  function titleFor(user: UserRecord): string {
    return (
      formatFullName(user) ||
      (user.username ? `@${user.username}` : `ID ${user.id}`)
    );
  }

  function metaFor(user: UserRecord): string {
    const parts: string[] = [];
    if (formatFullName(user) && user.username) {
      parts.push(`@${user.username}`);
    }
    parts.push(`ID ${user.id}`);
    return parts.join(' · ');
  }

  onMount(() => {
    void load(0);
    return () => {
      if (debounceTimer) {
        clearTimeout(debounceTimer);
      }
    };
  });
</script>

<svelte:head>
  <title>Пользователи — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Пользователи</h1>
      {#if loading && items.length === 0}
        <p class="subtitle">
          <Skeleton width="118px" height={11} />
        </p>
      {:else}
        <p class="subtitle">
          {total} {pluralize(total, ['пользователь', 'пользователя', 'пользователей'])}
        </p>
      {/if}
    </div>
    <a class="btn primary small" href={resolve('/users/new')}>
      Добавить
    </a>
  </header>

  <div class="panel">
    <div class="search-row">
      <label class="sr-only" for="users-search">Поиск пользователей</label>
      <input
        id="users-search"
        type="search"
        bind:value={query}
        oninput={handleSearchInput}
        placeholder="Имя, @username или ID"
        autocomplete="off"
      />
      {#if query}
        <button type="button" class="search-clear" onclick={clearSearch}>
          Сбросить
        </button>
      {/if}
    </div>
  </div>

  <section
    class="panel"
    aria-label="Список пользователей"
    aria-busy={loading && items.length > 0}
  >
    {#if loading && items.length === 0}
      <SkeletonRegion label="Загрузка пользователей…" class="">
        <SkeletonList rows={6} trailing="chevron" pager />
      </SkeletonRegion>
    {:else if error && items.length === 0}
      <div class="panel-padded stack-tight">
        <p class="alert error" role="alert">{error}</p>
        <button type="button" class="btn" onclick={() => void load(page)}>
          Повторить
        </button>
      </div>
    {:else if items.length === 0}
      <div class="panel-padded">
        <p class="subtitle">
          {query.trim()
            ? 'Пользователи не найдены. Измените запрос или добавьте пользователя.'
            : 'Пользователей пока нет. Добавьте первого.'}
        </p>
      </div>
    {:else}
      {#if error}
        <div class="panel-padded">
          <p class="alert error" role="alert">{error}</p>
        </div>
      {/if}
      <ul class="panel-list">
        {#each items as user (user.id)}
          <li>
            <a class="row-link" href={resolve('/users/[id]', { id: String(user.id) })}>
              <span>
                <span class="row-title">{titleFor(user)}</span>
                <span class="row-meta">{metaFor(user)}</span>
              </span>
              <span class="row-side">
                {#if user.is_admin}
                  <span class="stamp accent">Админ</span>
                {/if}
                {#if user.is_blacklisted}
                  <span class="stamp danger">Заблокирован</span>
                {/if}
                <span class="chevron" aria-hidden="true">›</span>
              </span>
            </a>
          </li>
        {/each}
      </ul>
      <Pager
        {total}
        {page}
        pageSize={PAGE_SIZE}
        {loading}
        onPage={(next) => void load(next)}
      />
    {/if}
  </section>
</div>
