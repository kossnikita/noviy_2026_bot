<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import {
    deleteApiToken,
    fetchApiTokens,
    type ApiTokenItem,
  } from '#lib/api/index.ts';
  import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { formatDateTime, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let items = $state<ApiTokenItem[]>([]);
  let total = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let actionError = $state<string | null>(null);
  let selected = $state<ApiTokenItem | null>(null);
  let deleting = $state(false);

  async function load(): Promise<void> {
    loading = true;
    error = null;
    try {
      const page = await fetchApiTokens();
      items = page.items;
      total = page.total;
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      loading = false;
    }
  }

  function openDelete(token: ApiTokenItem): void {
    if (token.is_protected || deleting) {
      return;
    }
    actionError = null;
    selected = token;
  }

  async function confirmDelete(): Promise<void> {
    if (!selected || deleting) {
      return;
    }
    const target = selected;
    deleting = true;
    actionError = null;
    try {
      await deleteApiToken(target.id);
      selected = null;
      toast.show('Токен удалён');
      await load();
    } catch (err) {
      selected = null;
      actionError = session.errorMessage(err);
      await load();
    } finally {
      deleting = false;
    }
  }

  onMount(() => {
    void load();
  });
</script>

<svelte:head>
  <title>API токены — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">API токены</h1>
      {#if loading && items.length === 0}
        <p class="subtitle">
          <Skeleton width="168px" height={11} />
        </p>
      {:else}
        <p class="subtitle">
          {total}
          {pluralize(total, ['токен', 'токена', 'токенов'])} · доступ к
          внешнему API
        </p>
      {/if}
    </div>
  </header>

  <div class="actions">
    <a class="btn primary" href={resolve('/api-tokens/new')}>
      Создать токен
    </a>
  </div>

  {#if actionError}
    <p class="alert error" role="alert">{actionError}</p>
  {/if}

  <section class="panel" aria-busy={loading && items.length > 0}>
    {#if loading && items.length === 0}
      <SkeletonRegion label="Загрузка токенов…" class="">
        <SkeletonList rows={4} trailing="action" />
      </SkeletonRegion>
    {:else if error && items.length === 0}
      <div class="panel-padded stack-tight">
        <p class="alert error" role="alert">{error}</p>
        <button type="button" class="btn" onclick={() => void load()}>
          Повторить
        </button>
      </div>
    {:else if items.length === 0}
      <div class="panel-padded">
        <p class="subtitle">
          Токенов пока нет. Создайте первый токен для доступа к внешнему API.
        </p>
      </div>
    {:else}
      {#if error}
        <div class="panel-padded">
          <p class="alert error" role="alert">{error}</p>
        </div>
      {/if}
      <ul class="panel-list">
        {#each items as token (token.id)}
          <li>
            <div class="row-static">
              <span>
                <span class="row-title">{token.name}</span>
                <span class="row-meta">
                  Создан {formatDateTime(token.created_at)}{#if token.is_protected}
                    · Задан через BOT_API_TOKEN{/if}
                </span>
              </span>
              {#if token.is_protected}
                <span class="stamp accent">env</span>
              {:else}
                <button
                  type="button"
                  class="btn ghost-danger small"
                  disabled={deleting}
                  onclick={() => openDelete(token)}
                >
                  Удалить
                </button>
              {/if}
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </section>

  <ConfirmDialog
    open={selected !== null}
    title="Удалить токен?"
    body={selected
      ? `Токен «${selected.name}» перестанет работать сразу после удаления. Это действие нельзя отменить.`
      : ''}
    confirmLabel="Удалить"
    cancelLabel="Отмена"
    danger
    busy={deleting}
    onConfirm={() => void confirmDelete()}
    onCancel={() => {
      if (!deleting) {
        selected = null;
      }
    }}
  />
</div>
