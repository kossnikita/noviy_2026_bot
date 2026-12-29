<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import {
    cancelPayment,
    fetchPayment,
    type Payment,
  } from '#lib/api/index.ts';
  import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonDetails from '#lib/components/SkeletonDetails.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import SecondUserPicker from '#lib/components/SecondUserPicker.svelte';
  import { formatDateTime, formatMoney, userDisplayName } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  const collectionId = $derived(Number(page.params.id));
  const paymentId = $derived(Number(page.params.paymentId));

  let payment = $state<Payment | null>(null);
  let loading = $state(true);
  let loadError = $state<string | null>(null);
  let confirmOpen = $state(false);
  let canceling = $state(false);
  let actionError = $state<string | null>(null);
  let pickerOpen = $state(false);

  function sourceLabel(source: string): string {
    return source === 'manual' ? 'Вручную' : 'Выписка';
  }

  async function load(): Promise<void> {
    if (!Number.isInteger(paymentId) || paymentId <= 0) {
      loadError = 'Оплата не найдена.';
      loading = false;
      return;
    }
    loading = true;
    loadError = null;
    try {
      payment = await fetchPayment(paymentId);
    } catch (error) {
      loadError = session.errorMessage(error);
    } finally {
      loading = false;
    }
  }

  async function confirmCancel(): Promise<void> {
    if (!payment || canceling) {
      return;
    }
    canceling = true;
    actionError = null;
    try {
      await cancelPayment(payment.id);
      confirmOpen = false;
      toast.show('Оплата отменена');
      await goto(
        resolve('/finance/[id]/payments', {
          id: String(collectionId),
        }),
      );
    } catch (error) {
      actionError = session.errorMessage(error);
      confirmOpen = false;
    } finally {
      canceling = false;
    }
  }

  onMount(() => {
    void load();
  });
</script>

<svelte:head>
  <title>Оплата — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Оплата</h1>
      {#if loading && !payment}
        <p class="subtitle">
          <Skeleton width="48px" height={11} />
        </p>
      {:else if payment}
        <p class="subtitle">№ {payment.id}</p>
      {/if}
    </div>
    <a
      class="btn small"
      href={resolve('/finance/[id]/payments', { id: String(collectionId) })}
    >
      К списку
    </a>
  </header>

  {#if loading && !payment}
    <SkeletonRegion label="Загрузка оплаты…" class="stack">
      <section class="panel">
        <div class="identity">
          <Skeleton width="44%" height={18} tone="strong" />
          <Skeleton width="58%" height={11} />
        </div>
      </section>
      <section class="panel">
        <SkeletonDetails rows={5} />
      </section>
      <div class="actions">
        <span class="skeleton-action">
          <Skeleton height={44} radius={6} />
        </span>
        <span class="skeleton-action">
          <Skeleton height={44} radius={6} />
        </span>
      </div>
    </SkeletonRegion>
  {:else if loadError && !payment}
    <section class="panel notice">
      <p class="alert error" role="alert">{loadError}</p>
      <div class="actions">
        <a
          class="btn"
          href={resolve('/finance/[id]/payments', {
            id: String(collectionId),
          })}
        >
          К списку
        </a>
      </div>
    </section>
  {:else if payment}
    {#if actionError}
      <p class="alert error" role="alert">{actionError}</p>
    {/if}

    <section class="panel">
      <div class="identity">
        <span class="identity-name">
          {userDisplayName(payment.first_user ?? { id: payment.user_id })}
        </span>
        <span class="identity-meta">
          {payment.first_user?.username ? `@${payment.first_user.username} · ` : ''}ID {payment.user_id}
        </span>
      </div>
      {#if payment.guests_covered === 2}
        <div class="divider"></div>
        <div class="identity">
          {#if payment.second_user}
            <span class="identity-name">
              {userDisplayName(payment.second_user)}
            </span>
            <span class="identity-meta">
              {payment.second_user.username ? `@${payment.second_user.username} · ` : ''}ID {payment.second_user.id}
            </span>
          {:else}
            <span class="identity-name">Второй участник не указан</span>
            <span class="identity-meta">Оплата 2× · доля второго участника анонимна</span>
          {/if}
        </div>
      {/if}
    </section>

    <section class="panel">
      <div class="details-list">
        <div class="detail-row">
          <span class="detail-label">Сумма</span>
          <span class="detail-value amount">
            {formatMoney(payment.amount_minor, payment.currency)}
          </span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Тип</span>
          <span class="detail-value mono">{payment.guests_covered}×</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Источник</span>
          <span class="detail-value">{sourceLabel(payment.source)}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Дата</span>
          <span class="detail-value mono">{formatDateTime(payment.created_at)}</span>
        </div>
        {#if payment.payer_details}
          <div class="detail-row">
            <span class="detail-label">Основание</span>
            <span class="detail-value">{payment.payer_details}</span>
          </div>
        {/if}
      </div>
    </section>

    <div class="actions">
      {#if payment.guests_covered === 2 && !payment.second_user}
        <button
          type="button"
          class="btn primary"
          onclick={() => {
            pickerOpen = true;
          }}
        >
          Указать второго участника
        </button>
      {/if}
      <button
        type="button"
        class="btn ghost-danger"
        onclick={() => {
          confirmOpen = true;
        }}
      >
        Отменить оплату
      </button>
    </div>

    <SecondUserPicker
      open={pickerOpen}
      paymentId={payment.id}
      onClose={() => {
        pickerOpen = false;
      }}
      onAttached={(updated) => {
        payment = updated;
        pickerOpen = false;
        toast.show('Второй участник указан');
      }}
    />

    <ConfirmDialog
      open={confirmOpen}
      title="Отменить оплату?"
      body={`${userDisplayName(payment.first_user ?? { id: payment.user_id })} · ${formatMoney(payment.amount_minor, payment.currency)}. Пользователь вернётся в список неоплативших.`}
      confirmLabel="Отменить оплату"
      cancelLabel="Не отменять"
      danger
      busy={canceling}
      onConfirm={() => void confirmCancel()}
      onCancel={() => {
        if (!canceling) {
          confirmOpen = false;
        }
      }}
    />
  {/if}
</div>
