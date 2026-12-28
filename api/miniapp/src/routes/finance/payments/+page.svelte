<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import { fetchPayments, type Payment } from '#lib/api/index.ts';
  import Pager from '#lib/components/Pager.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { formatDateTime, formatMoney, pluralize, userDisplayName } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';

  const PAGE_SIZE = 20;

  let items = $state<Payment[]>([]);
  let total = $state(0);
  let page = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);

  function sourceLabel(source: string): string {
    return source === 'manual' ? 'Вручную' : 'Выписка';
  }

  async function load(targetPage: number): Promise<void> {
    loading = true;
    error = null;
    try {
      const data = await fetchPayments(PAGE_SIZE, targetPage * PAGE_SIZE);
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
  <title>Оплатившие — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Оплатившие</h1>
      {#if loading && items.length === 0}
        <p class="subtitle">
          <Skeleton width="94px" height={11} />
        </p>
      {:else}
        <p class="subtitle">
          {total} {pluralize(total, ['оплата', 'оплаты', 'оплат'])}
        </p>
      {/if}
    </div>
  </header>

  <section class="panel" aria-busy={loading && items.length > 0}>
    {#if loading && items.length === 0}
      <SkeletonRegion label="Загрузка оплат…" class="">
        <SkeletonList rows={6} trailing="amount-chevron" pager />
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
          Оплат пока нет. Добавьте первую оплату вручную или загрузите
          выписку.
        </p>
      </div>
    {:else}
      {#if error}
        <div class="panel-padded">
          <p class="alert error" role="alert">{error}</p>
        </div>
      {/if}
      <ul class="panel-list">
        {#each items as payment (payment.id)}
          <li>
            <a
              class="row-link"
              href={resolve('/finance/payments/[id]', {
                id: String(payment.id),
              })}
            >
              <span>
                <span class="row-title">
                  {userDisplayName(payment.first_user ?? { id: payment.user_id })}
                  {#if payment.guests_covered === 2 && payment.second_user}
                    + {userDisplayName(payment.second_user)}
                  {/if}
                </span>
                <span class="row-meta">
                  {sourceLabel(payment.source)} · {formatDateTime(payment.created_at)}
                  {#if payment.guests_covered === 2 && !payment.second_user}
                    · второй не указан
                  {/if}
                </span>
              </span>
              <span class="row-side">
                <span class="amount">
                  {formatMoney(payment.amount_minor, payment.currency)}
                </span>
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
