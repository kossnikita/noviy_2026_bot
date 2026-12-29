<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import {
    fetchCollectionSummary,
    type CollectionSummary,
  } from '#lib/api/index.ts';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonDetails from '#lib/components/SkeletonDetails.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { formatMoney, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';

  const collectionId = $derived(Number(page.params.id));

  let summary = $state<CollectionSummary | null>(null);
  let loading = $state(true);
  let error = $state<string | null>(null);

  async function load(): Promise<void> {
    if (!Number.isInteger(collectionId) || collectionId <= 0) {
      error = 'Сбор не найден.';
      loading = false;
      return;
    }
    loading = true;
    error = null;
    try {
      summary = await fetchCollectionSummary(collectionId);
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
  <title>Сбор — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">{summary?.title ?? 'Сбор'}</h1>
      {#if loading && !summary}
        <p class="subtitle">
          <Skeleton width="212px" height={11} />
        </p>
      {:else if summary}
        <p class="subtitle">
          {formatMoney(summary.fee_amount_minor, summary.currency)}
          (±{summary.tolerance_percent}%)
        </p>
      {/if}
    </div>
    <a class="btn small" href={resolve('/finance')}>Все сборы</a>
  </header>

  {#if loading && !summary}
    <SkeletonRegion label="Загрузка сбора…" class="stack">
      <section class="panel">
        <SkeletonDetails rows={6} />
      </section>
      <div class="actions">
        <span class="skeleton-action">
          <Skeleton height={44} radius={6} />
        </span>
        <span class="skeleton-action">
          <Skeleton height={44} radius={6} />
        </span>
      </div>
      <section>
        <div class="group-label">
          <Skeleton width="54px" height={10} />
        </div>
        <div class="panel">
          <SkeletonList rows={3} trailing="chevron" />
        </div>
      </section>
    </SkeletonRegion>
  {:else if error && !summary}
    <section class="panel notice">
      <p class="alert error" role="alert">{error}</p>
      <div class="actions">
        <button type="button" class="btn primary" onclick={() => void load()}>
          Повторить
        </button>
        <a class="btn" href={resolve('/finance')}>Все сборы</a>
      </div>
    </section>
  {:else if summary}
    {#if error}
      <p class="alert error" role="alert">{error}</p>
    {/if}

    <section class="panel">
      <div class="details-list">
        <div class="detail-row">
          <span class="detail-label">Взнос</span>
          <span class="detail-value mono">
            {formatMoney(summary.fee_amount_minor, summary.currency)}
            (±{summary.tolerance_percent}%)
          </span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Участники</span>
          <span class="detail-value mono">{summary.participants_count}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Оплатили</span>
          <span class="detail-value mono">{summary.paid_count}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Не оплатили</span>
          <span class="detail-value mono">{summary.unpaid_count}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Всего оплат</span>
          <span class="detail-value mono">{summary.payments_count}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Сумма</span>
          <span class="detail-value mono">
            {formatMoney(summary.total_minor, summary.currency)}
          </span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Напоминания</span>
          <span class="detail-value">
            {summary.reminders_enabled ? 'Включены' : 'Выключены'}
          </span>
        </div>
        {#if summary.anonymous_halves > 0}
          <div class="detail-row">
            <span class="detail-label">Анонимные половины</span>
            <span class="detail-value mono">
              {summary.anonymous_halves}
            </span>
          </div>
        {/if}
      </div>
    </section>

    <div class="actions">
      <a
        class="btn primary"
        href={resolve('/finance/[id]/manual', {
          id: String(collectionId),
        })}
      >
        Добавить оплату
      </a>
      <a
        class="btn"
        href={resolve('/finance/[id]/statement', {
          id: String(collectionId),
        })}
      >
        Загрузить выписку
      </a>
    </div>

    <section aria-labelledby="collection-sections-label">
      <h2 class="group-label" id="collection-sections-label">Списки</h2>
      <div class="panel">
        <div class="panel-list">
          <a
            class="row-link"
            href={resolve('/finance/[id]/payments', {
              id: String(collectionId),
            })}
          >
            <span>
              <span class="row-title">Оплатившие</span>
              <span class="row-meta">
                {summary.payments_count}
                {pluralize(summary.payments_count, [
                  'оплата',
                  'оплаты',
                  'оплат',
                ])}
              </span>
            </span>
            <span class="row-side">
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
          <a
            class="row-link"
            href={resolve('/finance/[id]/unpaid', {
              id: String(collectionId),
            })}
          >
            <span>
              <span class="row-title">Не оплатили</span>
              <span class="row-meta">
                Участники без активной оплаты
              </span>
            </span>
            <span class="row-side">
              {summary.unpaid_count}
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
          <a
            class="row-link"
            href={resolve('/finance/[id]/participants', {
              id: String(collectionId),
            })}
          >
            <span>
              <span class="row-title">Участники</span>
              <span class="row-meta">
                Состав сбора и статус оплаты
              </span>
            </span>
            <span class="row-side">
              {summary.participants_count}
              <span class="chevron" aria-hidden="true">›</span>
            </span>
          </a>
        </div>
      </div>
    </section>

    <section aria-labelledby="collection-settings-label">
      <h2 class="group-label" id="collection-settings-label">
        Настройки
      </h2>
      <div class="panel">
        <a
          class="row-link"
          href={resolve('/finance/[id]/settings', {
            id: String(collectionId),
          })}
        >
          <span>
            <span class="row-title">Взнос, название и напоминания</span>
            <span class="row-meta">
              {formatMoney(summary.fee_amount_minor, summary.currency)} ·
              ±{summary.tolerance_percent}%
            </span>
          </span>
          <span class="row-side">
            <span class="chevron" aria-hidden="true">›</span>
          </span>
        </a>
      </div>
    </section>
  {/if}
</div>
