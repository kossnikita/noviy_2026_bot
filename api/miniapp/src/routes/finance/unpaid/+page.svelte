<script lang="ts">
  import { onMount } from 'svelte';
  import { resolve } from '$app/paths';
  import {
    fetchFinanceSummary,
    fetchUnpaid,
    payUnpaidUser,
    type FinanceSummary,
    type UserRecord,
  } from '#lib/api/index.ts';
  import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
  import Pager from '#lib/components/Pager.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import {
    formatFullName,
    formatMoney,
    pluralize,
  } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  const PAGE_SIZE = 30;

  let items = $state<UserRecord[]>([]);
  let total = $state(0);
  let page = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let summary = $state<FinanceSummary | null>(null);
  let selectedUser = $state<UserRecord | null>(null);
  let paying = $state(false);
  let actionError = $state<string | null>(null);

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

  function confirmBody(user: UserRecord): string {
    const name = formatFullName(user) || '—';
    const tag = user.username ? `@${user.username}` : 'не указан';
    const amount = summary
      ? formatMoney(summary.fee_amount_minor, summary.currency)
      : '—';
    return `Имя и фамилия: ${name}\nТег: ${tag}\nСумма: ${amount}\n\nЗасчитать ручной перевод?`;
  }

  async function load(targetPage: number): Promise<void> {
    loading = true;
    error = null;
    try {
      const [data, finance] = await Promise.all([
        fetchUnpaid(PAGE_SIZE, targetPage * PAGE_SIZE),
        fetchFinanceSummary(),
      ]);
      items = data.items;
      total = data.total;
      page = targetPage;
      summary = finance;
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      loading = false;
    }
  }

  function openConfirm(user: UserRecord): void {
    if (!summary?.available || paying) {
      actionError =
        'Сначала настройте сумму взноса в настройках финансов.';
      return;
    }
    actionError = null;
    selectedUser = user;
  }

  async function confirmPayment(): Promise<void> {
    if (!selectedUser || paying) {
      return;
    }
    const target = selectedUser;
    paying = true;
    actionError = null;
    try {
      const result = await payUnpaidUser(target.id);
      selectedUser = null;
      toast.show(
        result.status === 'already_paid'
          ? 'Пользователь уже оплатил'
          : 'Оплата зачислена',
      );
      const currentPage = page;
      await load(currentPage);
      if (items.length === 0 && currentPage > 0) {
        await load(currentPage - 1);
      }
    } catch (err) {
      selectedUser = null;
      actionError = session.errorMessage(err);
    } finally {
      paying = false;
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
      {#if loading && items.length === 0}
        <p class="subtitle">
          <Skeleton width="196px" height={11} />
        </p>
      {:else}
        <p class="subtitle">
          {total} {pluralize(total, ['гость', 'гостя', 'гостей'])} · нажмите,
          чтобы засчитать оплату
        </p>
      {/if}
    </div>
  </header>

  {#if summary && !summary.available}
    <p class="alert warn">
      Взнос не настроен — зачисление недоступно.
      <a href={resolve('/finance/settings')}>Настроить взнос</a>
    </p>
  {/if}

  {#if actionError}
    <p class="alert error" role="alert">{actionError}</p>
  {/if}

  <section class="panel" aria-busy={loading && items.length > 0}>
    {#if loading && items.length === 0}
      <SkeletonRegion label="Загрузка списка…" class="">
        <SkeletonList rows={6} trailing="amount" pager />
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
            <button
              type="button"
              class="row-link row-button"
              disabled={paying || !summary?.available}
              onclick={() => openConfirm(user)}
            >
              <span>
                <span class="row-title">{titleFor(user)}</span>
                <span class="row-meta">{metaFor(user)}</span>
              </span>
              <span class="row-side">
                {#if summary?.available}
                  <span class="amount">
                    {formatMoney(summary.fee_amount_minor, summary.currency)}
                  </span>
                {/if}
              </span>
            </button>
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

  <ConfirmDialog
    open={selectedUser !== null}
    title="Засчитать перевод?"
    body={selectedUser ? confirmBody(selectedUser) : ''}
    confirmLabel="Засчитать"
    cancelLabel="Отмена"
    busy={paying}
    onConfirm={() => void confirmPayment()}
    onCancel={() => {
      if (!paying) {
        selectedUser = null;
      }
    }}
  />
</div>
