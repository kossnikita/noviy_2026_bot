<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import { fetchCollections, type Collection } from '#lib/api/index.ts';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { formatMoney, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';

  let collections = $state<Collection[]>([]);
  let loading = $state(true);
  let error = $state<string | null>(null);

  async function load(): Promise<void> {
    loading = true;
    error = null;
    try {
      collections = await fetchCollections();
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void load();
  });
</script>

<svelte:head>
  <title>Сборы — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Сборы</h1>
      {#if loading && collections.length === 0}
        <p class="subtitle">
          <Skeleton width="180px" height={11} />
        </p>
      {:else}
        <p class="subtitle">
          {collections.length} {pluralize(collections.length, [
            'сбор',
            'сбора',
            'сборов',
          ])}
        </p>
      {/if}
    </div>
    <a class="btn primary small" href={resolve('/finance/new')}>
      Новый сбор
    </a>
  </header>

  {#if loading && collections.length === 0}
    <SkeletonRegion label="Загрузка сборов…" class="stack">
      <section class="panel">
        <SkeletonList rows={4} trailing="chevron" />
      </section>
    </SkeletonRegion>
  {:else if error && collections.length === 0}
    <section class="panel notice">
      <p class="alert error" role="alert">{error}</p>
      <div class="actions">
        <button type="button" class="btn primary" onclick={() => void load()}>
          Повторить
        </button>
      </div>
    </section>
  {:else if collections.length === 0}
    <section class="panel notice">
      <h2>Сборы не созданы</h2>
      <p>
        Создайте сбор, укажите взнос и добавьте участников — после этого
        станут доступны оплаты, выписки и напоминания.
      </p>
      <div class="actions">
        <a class="btn primary" href={resolve('/finance/new')}>
          Создать сбор
        </a>
      </div>
    </section>
  {:else}
    {#if error}
      <p class="alert error" role="alert">{error}</p>
    {/if}
    <section class="panel" aria-label="Сборы">
      <ul class="panel-list">
        {#each collections as collection (collection.id)}
          <li>
            <a
              class="row-link"
              href={resolve('/finance/[id]', {
                id: String(collection.id),
              })}
            >
              <span>
                <span class="row-title">{collection.title}</span>
                <span class="row-meta">
                  {formatMoney(collection.fee_amount_minor, collection.currency)}
                  (±{collection.tolerance_percent}%) ·
                  оплатили {collection.paid_count}/{collection.participants_count}
                  · не оплатили {collection.unpaid_count}
                </span>
                <span class="row-meta">
                  {#if collection.reminders_enabled}
                    Напоминания включены
                  {:else}
                    Напоминания выключены
                  {/if}
                </span>
              </span>
              <span class="row-side">
                <span class="amount">
                  {formatMoney(collection.total_minor, collection.currency)}
                </span>
                <span class="chevron" aria-hidden="true">›</span>
              </span>
            </a>
          </li>
        {/each}
      </ul>
    </section>
  {/if}
</div>
