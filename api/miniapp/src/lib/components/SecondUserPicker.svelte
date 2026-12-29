<script lang="ts">
  import {
    ApiError,
    attachSecondUser,
    lookupSecondUser,
    type Candidate,
    type Payment,
  } from '../api';
  import { formatFullName } from '../format';

  let {
    open,
    paymentId,
    onClose,
    onAttached,
  }: {
    open: boolean;
    paymentId: number;
    onClose: () => void;
    onAttached: (payment: Payment) => void;
  } = $props();

  let dialog: HTMLDialogElement | undefined = $state();
  let query = $state('');
  let status = $state<
    | 'idle'
    | 'ok'
    | 'not_found'
    | 'not_participant'
    | 'already_paid'
    | 'same_as_first'
    | 'error'
  >('idle');
  let candidate = $state<Candidate | null>(null);
  let error = $state<string | null>(null);
  let looking = $state(false);
  let attaching = $state(false);
  let lastKey = '';

  function reset(): void {
    query = '';
    status = 'idle';
    candidate = null;
    error = null;
    looking = false;
    attaching = false;
  }

  $effect(() => {
    const key = open ? String(paymentId) : '';
    if (key !== lastKey) {
      lastKey = key;
      if (open) {
        reset();
      }
    }
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });

  async function lookup(): Promise<void> {
    const text = query.trim();
    if (!text || looking || attaching) {
      return;
    }
    looking = true;
    error = null;
    candidate = null;
    try {
      const result = await lookupSecondUser(paymentId, text);
      candidate = result.candidate ?? null;
      if (result.status === 'ok') {
        status = 'ok';
      } else if (result.status === 'already_paid') {
        status = 'already_paid';
      } else if (result.status === 'same_as_first') {
        status = 'same_as_first';
      } else if (result.status === 'not_participant') {
        status = 'not_participant';
      } else {
        status = 'not_found';
      }
    } catch (err) {
      status = 'error';
      error =
        err instanceof ApiError
          ? err.message
          : 'Не удалось выполнить поиск. Повторите попытку.';
    } finally {
      looking = false;
    }
  }

  async function attach(): Promise<void> {
    if (!candidate || status !== 'ok' || attaching) {
      return;
    }
    attaching = true;
    error = null;
    try {
      const payment = await attachSecondUser(paymentId, candidate.user_id);
      onAttached(payment);
    } catch (err) {
      error =
        err instanceof ApiError
          ? err.message
          : 'Не удалось указать участника. Повторите попытку.';
    } finally {
      attaching = false;
    }
  }

  function close(): void {
    if (!looking && !attaching) {
      onClose();
    }
  }
</script>

<dialog
  bind:this={dialog}
  class="sheet"
  aria-label="Второй участник оплаты"
  oncancel={(event) => {
    event.preventDefault();
    close();
  }}
  onclose={() => {
    if (open) {
      close();
    }
  }}
>
  <div class="dialog-body">
    <h2 class="dialog-title">Второй участник</h2>
    <p class="dialog-text">
      Найдите второго участника оплаты или оставьте его долю анонимной.
    </p>

    <form
      class="inline-form"
      onsubmit={(event) => {
        event.preventDefault();
        void lookup();
      }}
    >
      <div class="field">
        <label for={`second-user-query-${paymentId}`}>Имя, username или ID</label>
        <input
          id={`second-user-query-${paymentId}`}
          type="text"
          bind:value={query}
          placeholder="Например, @anna или 123456"
          autocomplete="off"
          disabled={looking || attaching}
        />
      </div>
      <button
        class="btn"
        type="submit"
        disabled={looking || attaching || !query.trim()}
      >
        {looking ? 'Ищем…' : 'Найти'}
      </button>
    </form>

    {#if error}
      <p class="alert error" role="alert">{error}</p>
    {/if}

    {#if status === 'not_found'}
      <p class="alert warn">
        Пользователь не найден. Проверьте имя или username.
      </p>
    {:else if status === 'not_participant'}
      <p class="alert warn">Пользователь не участвует в сборе.</p>
    {:else if status === 'already_paid'}
      <p class="alert warn">Этот пользователь уже оплатил.</p>
    {:else if status === 'same_as_first'}
      <p class="alert warn">Это первый участник оплаты.</p>
    {/if}

    {#if candidate}
      <div class="panel">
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
        {#if status === 'ok'}
          <div class="row-actions">
            <button
              type="button"
              class="btn primary"
              disabled={attaching}
              onclick={() => void attach()}
            >
              {attaching ? 'Сохраняем…' : 'Указать участника'}
            </button>
          </div>
        {/if}
      </div>
    {/if}
  </div>
  <div class="dialog-actions">
    <button
      type="button"
      class="btn"
      disabled={looking || attaching}
      onclick={close}
    >
      Оставить анонимной
    </button>
  </div>
</dialog>
