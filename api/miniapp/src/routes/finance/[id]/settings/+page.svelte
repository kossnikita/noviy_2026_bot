<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import {
    fetchCollection,
    updateCollection,
    type Collection,
    type CollectionPatch,
  } from '#lib/api/index.ts';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonField from '#lib/components/SkeletonField.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import Toggle from '#lib/components/Toggle.svelte';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  const collectionId = $derived(Number(page.params.id));

  let collection = $state<Collection | null>(null);
  let loading = $state(true);
  let saving = $state(false);
  let loadError = $state<string | null>(null);
  let saveError = $state<string | null>(null);
  let validationError = $state<string | null>(null);
  let title = $state('');
  let feeAmount = $state('');
  let tolerancePercent = $state('');
  let remindersEnabled = $state(false);
  let lastKey = '';

  $effect(() => {
    if (!collection) {
      return;
    }
    const key = JSON.stringify([
      collection.title,
      collection.fee_amount,
      collection.tolerance_percent,
      collection.reminders_enabled,
    ]);
    if (key !== lastKey) {
      title = collection.title;
      feeAmount = collection.fee_amount;
      tolerancePercent = collection.tolerance_percent;
      remindersEnabled = collection.reminders_enabled;
      lastKey = key;
      validationError = null;
    }
  });

  const dirty = $derived.by(() => {
    if (!collection) {
      return false;
    }
    return (
      title.trim() !== collection.title ||
      feeAmount.trim() !== collection.fee_amount ||
      tolerancePercent.trim() !== collection.tolerance_percent ||
      remindersEnabled !== collection.reminders_enabled
    );
  });

  async function load(): Promise<void> {
    if (!Number.isInteger(collectionId) || collectionId <= 0) {
      loadError = 'Сбор не найден.';
      loading = false;
      return;
    }
    loading = true;
    loadError = null;
    try {
      collection = await fetchCollection(collectionId);
    } catch (error) {
      loadError = session.errorMessage(error);
    } finally {
      loading = false;
    }
  }

  async function submit(): Promise<void> {
    if (!collection || saving || !dirty) {
      return;
    }
    validationError = null;
    saveError = null;
    const cleanTitle = title.trim();
    const amount = feeAmount.trim();
    const tolerance = tolerancePercent.trim();
    if (!cleanTitle) {
      validationError = 'Укажите название сбора.';
      return;
    }
    if (!amount) {
      validationError = 'Укажите сумму взноса.';
      return;
    }
    if (!/^[\d\s.,]+$/.test(amount)) {
      validationError =
        'Сумма взноса должна быть числом, например 5000.';
      return;
    }
    if (!tolerance) {
      validationError = 'Укажите отклонение в процентах.';
      return;
    }
    if (!/^[\d\s.,]+%?$/.test(tolerance)) {
      validationError =
        'Отклонение должно быть числом от 0 до 49,99, например 10.';
      return;
    }
    const patch: CollectionPatch = {};
    if (cleanTitle !== collection.title) {
      patch.title = cleanTitle;
    }
    if (amount !== collection.fee_amount) {
      patch.fee_amount = amount;
    }
    if (tolerance !== collection.tolerance_percent) {
      patch.tolerance_percent = tolerance;
    }
    if (remindersEnabled !== collection.reminders_enabled) {
      patch.reminders_enabled = remindersEnabled;
    }
    if (Object.keys(patch).length === 0) {
      return;
    }
    saving = true;
    try {
      collection = await updateCollection(collectionId, patch);
      toast.show('Настройки сбора сохранены');
    } catch (error) {
      saveError = session.errorMessage(error);
    } finally {
      saving = false;
    }
  }

  onMount(() => {
    void load();
  });
</script>

<svelte:head>
  <title>Настройки сбора — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Настройки сбора</h1>
      {#if loading && !collection}
        <p class="subtitle">
          <Skeleton width="196px" height={11} />
        </p>
      {:else if collection}
        <p class="subtitle">
          Валюта {collection.currency} · отклонение ±{collection.tolerance_percent}%
        </p>
      {/if}
    </div>
    <a
      class="btn small"
      href={resolve('/finance/[id]', { id: String(collectionId) })}
    >
      К сбору
    </a>
  </header>

  {#if loading && !collection}
    <SkeletonRegion label="Загрузка настроек…" class="stack">
      <section class="panel">
        <div class="form">
          <SkeletonField labelWidth="30%" />
          <SkeletonField labelWidth="42%" />
          <SkeletonField labelWidth="38%" />
          <div class="actions">
            <span class="skeleton-action">
              <Skeleton height={44} radius={6} />
            </span>
          </div>
        </div>
      </section>
    </SkeletonRegion>
  {:else if loadError && !collection}
    <section class="panel notice">
      <p class="alert error" role="alert">{loadError}</p>
      <div class="actions">
        <button type="button" class="btn primary" onclick={() => void load()}>
          Повторить
        </button>
        <a class="btn" href={resolve('/finance')}>Все сборы</a>
      </div>
    </section>
  {:else if collection}
    <section class="panel">
      <form
        class="form"
        onsubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div class="field">
          <label for="collection-title">Название сбора</label>
          <input
            id="collection-title"
            type="text"
            autocomplete="off"
            maxlength="128"
            bind:value={title}
            disabled={saving}
          />
        </div>

        <div class="field">
          <label for="fee-amount">Сумма взноса</label>
          <input
            id="fee-amount"
            type="text"
            inputmode="decimal"
            autocomplete="off"
            bind:value={feeAmount}
            placeholder="Например, 5000"
            disabled={saving}
          />
          <p class="field-hint">
            Валюта: {collection.currency}. Сумма, которую платит один
            участник.
          </p>
        </div>

        <div class="field">
          <label for="fee-tolerance">Допустимое отклонение, %</label>
          <input
            id="fee-tolerance"
            type="text"
            inputmode="decimal"
            autocomplete="off"
            bind:value={tolerancePercent}
            placeholder="Например, 10"
            disabled={saving}
          />
          <p class="field-hint">
            От 0 до 49,99%. Применяется при проверке PDF-выписки и ручных
            оплат.
          </p>
        </div>

        <div class="flag-row">
          <span class="flag-text">
            <span class="flag-title">Напоминания об оплате</span>
            <span class="flag-desc">
              Планировщик будет напоминать неоплатившим участникам сбора.
            </span>
          </span>
          <Toggle
            checked={remindersEnabled}
            disabled={saving}
            label="Напоминания об оплате"
            onChange={(next) => {
              remindersEnabled = next;
            }}
          />
        </div>

        <p class="field-hint">
          Изменения действуют для новых оплат и разбора выписок. Уже
          созданные оплаты не пересчитываются. Валюту изменить нельзя.
        </p>

        {#if validationError}
          <p class="alert error" role="alert">{validationError}</p>
        {/if}
        {#if saveError}
          <p class="alert error" role="alert">{saveError}</p>
        {/if}

        <div class="actions">
          <button
            type="submit"
            class="btn primary"
            disabled={saving || !dirty}
          >
            Сохранить настройки
          </button>
        </div>
      </form>
    </section>
  {/if}
</div>
