<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import {
    confirmManualPayment,
    fetchCollectionSummary,
    lookupManualPayment,
    type CandidateLookup,
    type CollectionSummary,
    type PaymentAction,
  } from '#lib/api/index.ts';
  import {
    formatFullName,
    formatMoney,
    userDisplayName,
  } from '#lib/format.ts';
  import SkeletonField from '#lib/components/SkeletonField.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { session } from '#lib/session.svelte.ts';

  const collectionId = $derived(Number(page.params.id));

  let summary = $state<CollectionSummary | null>(null);
  let loadingSummary = $state(true);
  let summaryError = $state<string | null>(null);
  let query = $state('');
  let searchedQuery = $state('');
  let lookupResult = $state<CandidateLookup | null>(null);
  let action = $state<PaymentAction | null>(null);
  let looking = $state(false);
  let confirming = $state(false);
  let error = $state<string | null>(null);

  const candidate = $derived(lookupResult?.candidate ?? null);
  const createdPayment = $derived(
    action?.status === 'created' ? action.payment ?? null : null,
  );

  async function loadSummary(): Promise<void> {
    if (!Number.isInteger(collectionId) || collectionId <= 0) {
      summaryError = 'Сбор не найден.';
      loadingSummary = false;
      return;
    }
    loadingSummary = true;
    summaryError = null;
    try {
      summary = await fetchCollectionSummary(collectionId);
    } catch (err) {
      summaryError = session.errorMessage(err);
    } finally {
      loadingSummary = false;
    }
  }

  async function lookup(): Promise<void> {
    const text = query.trim();
    if (!text || looking || confirming) {
      return;
    }
    looking = true;
    error = null;
    action = null;
    lookupResult = null;
    try {
      searchedQuery = text;
      lookupResult = await lookupManualPayment(collectionId, text);
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      looking = false;
    }
  }

  async function confirm(): Promise<void> {
    if (!candidate || confirming || looking) {
      return;
    }
    confirming = true;
    error = null;
    try {
      action = await confirmManualPayment(
        collectionId,
        searchedQuery,
        candidate.user_id,
      );
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      confirming = false;
    }
  }

  function reset(): void {
    query = '';
    searchedQuery = '';
    lookupResult = null;
    action = null;
    error = null;
  }

  onMount(() => {
    void loadSummary();
  });
</script>

<svelte:head>
  <title>Добавить оплату — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Добавить оплату</h1>
      <p class="subtitle">
        {summary?.title ? `${summary.title} · ` : ''}Ручная отметка оплаты участника
      </p>
    </div>
    <a
      class="btn small"
      href={resolve('/finance/[id]', { id: String(collectionId) })}
    >
      К сбору
    </a>
  </header>

  {#if loadingSummary && !summary}
    <SkeletonRegion label="Проверяем настройки взноса…" class="stack">
      <section class="panel">
        <div class="form">
          <SkeletonField labelWidth="30%" inlineButton />
        </div>
      </section>
    </SkeletonRegion>
  {:else if summaryError && !summary}
    <section class="panel notice">
      <p class="alert error" role="alert">{summaryError}</p>
      <div class="actions">
        <button
          type="button"
          class="btn primary"
          onclick={() => void loadSummary()}
        >
          Повторить
        </button>
        <a class="btn" href={resolve('/finance')}>Все сборы</a>
      </div>
    </section>
  {:else if summary}
    {#if createdPayment}
      <section class="panel">
        <div class="notice">
          <h2>Оплата добавлена</h2>
          <p>
            {userDisplayName(createdPayment.first_user ?? { id: createdPayment.user_id })}
            · {formatMoney(createdPayment.amount_minor, createdPayment.currency)}
          </p>
          <div class="actions">
            <a
              class="btn primary"
              href={resolve('/finance/[id]', {
                id: String(collectionId),
              })}
            >
              К сбору
            </a>
            <button type="button" class="btn" onclick={reset}>
              Добавить ещё
            </button>
          </div>
        </div>
      </section>
    {:else if action?.status === 'already_paid'}
      <section class="panel notice">
        <h2>Пользователь уже оплатил</h2>
        <p>Повторная оплата не создана.</p>
        <div class="actions">
          <a
            class="btn primary"
            href={resolve('/finance/[id]', {
              id: String(collectionId),
            })}
          >
            К сбору
          </a>
          <button type="button" class="btn" onclick={reset}>
            Найти другого
          </button>
        </div>
      </section>
    {:else}
      <section class="panel">
        <form
          class="form"
          onsubmit={(event) => {
            event.preventDefault();
            void lookup();
          }}
        >
          <div class="field">
            <label for="manual-query">Кто оплатил</label>
            <div class="inline-form">
              <input
                id="manual-query"
                type="text"
                bind:value={query}
                placeholder="Имя, @username или ID"
                autocomplete="off"
                disabled={looking || confirming}
              />
              <button
                type="submit"
                class="btn"
                disabled={looking || confirming || !query.trim()}
              >
                {looking ? 'Ищем…' : 'Найти'}
              </button>
            </div>
            <p class="field-hint">
              Взнос: {formatMoney(summary.fee_amount_minor, summary.currency)}
              (±{summary.tolerance_percent}%). Искать можно только среди
              участников сбора.
            </p>
          </div>
          {#if error}
            <p class="alert error" role="alert">{error}</p>
          {/if}
        </form>
      </section>

      {#if lookupResult?.status === 'not_found'}
        <p class="alert warn">
          Пользователь не найден. Проверьте имя, username или ID и попробуйте
          снова.
        </p>
      {:else if lookupResult?.status === 'not_participant'}
        <p class="alert warn">
          Пользователь не участвует в сборе. Добавьте его в участники или
          измените запрос.
        </p>
      {:else if lookupResult?.status === 'already_paid'}
        <p class="alert warn">Этот пользователь уже оплатил.</p>
      {/if}

      {#if candidate}
        <section class="panel">
          <div class="identity">
            <span class="identity-name">
              {formatFullName(candidate) ||
                (candidate.username ? `@${candidate.username}` : `ID ${candidate.user_id}`)}
            </span>
            <span class="identity-meta">
              {candidate.username ? `@${candidate.username} · ` : ''}ID {candidate.user_id}
            </span>
            {#if candidate.is_blacklisted}
              <span><span class="stamp danger">Заблокирован</span></span>
            {/if}
          </div>
          {#if lookupResult?.status === 'ok'}
            <div class="row-actions">
              <button
                type="button"
                class="btn primary"
                disabled={confirming || looking}
                onclick={() => void confirm()}
              >
                {confirming ? 'Сохраняем…' : 'Подтвердить оплату'}
              </button>
              <button
                type="button"
                class="btn"
                disabled={confirming}
                onclick={reset}
              >
                Изменить запрос
              </button>
            </div>
          {/if}
        </section>
      {/if}
    {/if}
  {/if}
</div>
