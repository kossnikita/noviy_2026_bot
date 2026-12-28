<script lang="ts">
  import type { StatementRow, StatementRowState } from '../api';
  import {
    formatFullName,
    formatMoney,
    userDisplayName,
  } from '../format';

  let {
    row,
    state,
    onConfirm,
    onSkip,
    onOpenSecond,
  }: {
    row: StatementRow;
    state: StatementRowState;
    onConfirm: () => void;
    onSkip: () => void;
    onOpenSecond: () => void;
  } = $props();

  const title = $derived(
    row.candidate
      ? formatFullName(row.candidate) ||
          (row.candidate.username
            ? `@${row.candidate.username}`
            : `ID ${row.candidate.user_id}`)
      : row.details || 'Неизвестный плательщик',
  );

  const meta = $derived.by(() => {
    if (!row.candidate) {
      return 'Кандидат не определён';
    }
    const parts: string[] = [];
    if (row.candidate.username) {
      parts.push(`@${row.candidate.username}`);
    }
    parts.push(`ID ${row.candidate.user_id}`);
    return parts.join(' · ');
  });
</script>

<div class="statement-row">
  <div class="statement-head">
    <div>
      <div class="row-title">{title}</div>
      <div class="row-meta">
        {meta}{#if row.date} · {row.date}{/if}
      </div>
    </div>
    <span class="amount">
      {formatMoney(row.amount_minor, row.currency)}
    </span>
  </div>
  <p class="statement-details">
    {row.guests_covered}× · {row.details || 'Без описания'}
  </p>
  {#if row.candidate?.is_blacklisted}
    <span><span class="stamp danger">Заблокирован</span></span>
  {/if}

  {#if state.status === 'created'}
    <p class="alert success">
      Оплата создана
      {#if row.guests_covered === 2}
        {#if state.secondUser}
          · второй участник: {userDisplayName(state.secondUser)}
        {:else}
          · второй участник не указан
        {/if}
      {/if}
    </p>
    {#if row.guests_covered === 2 && !state.secondUser}
      <div class="row-actions">
        <button type="button" class="btn small" onclick={onOpenSecond}>
          Указать второго участника
        </button>
      </div>
    {/if}
  {:else if state.status === 'skipped'}
    <p class="alert warn">Строка пропущена</p>
  {:else if state.status === 'already_paid'}
    <p class="alert warn">Пользователь уже оплатил</p>
  {:else}
    {#if state.status === 'error' && state.error}
      <p class="alert error" role="alert">{state.error}</p>
    {/if}
    <div class="row-actions">
      <button
        type="button"
        class="btn primary"
        disabled={state.status === 'confirming' || !row.candidate}
        onclick={onConfirm}
      >
        {state.status === 'confirming' ? 'Подтверждаем…' : 'Подтвердить'}
      </button>
      <button
        type="button"
        class="btn"
        disabled={state.status === 'confirming'}
        onclick={onSkip}
      >
        Пропустить
      </button>
    </div>
  {/if}
</div>
