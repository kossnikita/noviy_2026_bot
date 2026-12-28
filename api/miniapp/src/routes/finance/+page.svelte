<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import { fetchFinanceSummary, type FinanceSummary } from '#lib/api/index.ts';
  import { formatMoney, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';

  let summary = $state<FinanceSummary | null>(null);
  let loading = $state(true);
  let error = $state<string | null>(null);

  const totals = $derived(
    summary ? Object.entries(summary.totals_minor) : [],
  );

  async function load(): Promise<void> {
    loading = true;
    error = null;
    try {
      summary = await fetchFinanceSummary();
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
  <title>Финансы — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Финансы</h1>
      {#if summary?.available}
        <p class="subtitle">Оплаты гостей и взнос за вечеринку</p>
      {/if}
    </div>
  </header>

  {#if loading && !summary}
    <section class="panel panel-padded">
      <div class="loading-line" aria-hidden="true"></div>
      <p class="subtitle">Загрузка финансов…</p>
    </section>
  {:else if error && !summary}
    <section class="panel notice">
      <p class="alert error" role="alert">{error}</p>
      <div class="actions">
        <button type="button" class="btn primary" onclick={() => void load()}>
          Повторить
        </button>
      </div>
    </section>
  {:else if summary}
    {#if !summary.available}
      <section class="panel notice">
        <h2>Финансы не настроены</h2>
        <p>
          На сервере не задан взнос гостя. Проверьте параметры
          <span class="mono">GUEST_FEE_AMOUNT</span>,
          <span class="mono">GUEST_FEE_CURRENCY</span> и
          <span class="mono">GUEST_FEE_TOLERANCE_PERCENT</span>.
        </p>
      </section>
    {:else}
      <section class="panel">
        <div class="details-list">
          <div class="detail-row">
            <span class="detail-label">Взнос</span>
            <span class="detail-value mono">
              {formatMoney(summary.fee_amount_minor, summary.currency)} (±{summary.tolerance_percent}%)
            </span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Оплатили</span>
            <span class="detail-value mono">{summary.unique_payers}</span>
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
              {#if totals.length === 0}
                —
              {:else}
                {#each totals as [currency, amount] (currency)}
                  <span class="block-line">{formatMoney(amount, currency)}</span>
                {/each}
              {/if}
            </span>
          </div>
          {#if summary.anonymous_halves > 0}
            <div class="detail-row">
              <span class="detail-label">Анонимные половины</span>
              <span class="detail-value mono">{summary.anonymous_halves}</span>
            </div>
          {/if}
        </div>
      </section>

      <div class="actions">
        <a class="btn primary" href={resolve('/finance/manual')}>
          Добавить оплату
        </a>
        <a class="btn" href={resolve('/finance/statement')}>
          Загрузить выписку
        </a>
      </div>

      <section aria-labelledby="finance-sections-label">
        <h2 class="group-label" id="finance-sections-label">Списки</h2>
        <div class="panel">
          <div class="panel-list">
            <a class="row-link" href={resolve('/finance/payments')}>
              <span>
                <span class="row-title">Оплатившие</span>
                <span class="row-meta">
                  {summary.payments_count}
                  {pluralize(summary.payments_count, ['оплата', 'оплаты', 'оплат'])}
                </span>
              </span>
              <span class="row-side">
                <span class="chevron" aria-hidden="true">›</span>
              </span>
            </a>
            <a class="row-link" href={resolve('/finance/unpaid')}>
              <span>
                <span class="row-title">Не оплатили</span>
                <span class="row-meta">Список гостей без активной оплаты</span>
              </span>
              <span class="row-side">
                {summary.unpaid_count}
                <span class="chevron" aria-hidden="true">›</span>
              </span>
            </a>
          </div>
        </div>
      </section>
    {/if}
  {/if}
</div>
