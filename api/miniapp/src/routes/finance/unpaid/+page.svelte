<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import { fetchUnpaid, type UserRecord } from '#lib/api/index.ts';
  import Pager from '#lib/components/Pager.svelte';
  import { formatFullName, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';

  const PAGE_SIZE = 30;

  let items = $state<UserRecord[]>([]);
  let total = $state(0);
  let page = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);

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

  async function load(targetPage: number): Promise<void> {
    loading = true;
    error = null;
    try {
      const data = await fetchUnpaid(PAGE_SIZE, targetPage * PAGE_SIZE);
      items = data.items;
      total = data.total;
      page = targetPage;
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void load(0);
  });
</script>

<svelte:head>
  <title>Не оплатили — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Не оплатили</h1>
      <p class="subtitle">
        {total} {pluralize(total, ['гость', 'гостя', 'гостей'])}
      </p>
    </div>
  </header>

  <section class="panel">
    {#if loading && items.length === 0}
      <div class="panel-padded">
        <div class="loading-line" aria-hidden="true"></div>
        <p class="subtitle">Загрузка списка…</p>
      </div>
    {:else if error && items.length === 0}
      <div class="panel-padded stack-tight">
        <p class="alert error" role="alert">{error}</p>
        <button type="button" class="btn" onclick={() => void load(page)}>
          Повторить
        </button>
      </div>
    {:else if items.length === 0}
      <div class="panel-padded">
        <p class="subtitle">Все оплатили — список пуст.</p>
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
