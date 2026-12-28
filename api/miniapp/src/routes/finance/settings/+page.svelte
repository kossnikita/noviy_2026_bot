<script lang="ts">
  import { onMount } from 'svelte';
  import {
    fetchFinanceSettings,
    updateFinanceSettings,
    type FinanceSettings,
  } from '#lib/api/index.ts';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonField from '#lib/components/SkeletonField.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let settings = $state<FinanceSettings | null>(null);
  let loading = $state(true);
  let saving = $state(false);
  let loadError = $state<string | null>(null);
  let saveError = $state<string | null>(null);
  let validationError = $state<string | null>(null);
  let feeAmount = $state('');
  let tolerancePercent = $state('');
  let lastKey = '';

  $effect(() => {
    if (!settings) {
      return;
    }
    const key = JSON.stringify([
      settings.fee_amount,
      settings.tolerance_percent,
      settings.currency,
    ]);
    if (key !== lastKey) {
      feeAmount = settings.fee_amount;
      tolerancePercent = settings.tolerance_percent;
      lastKey = key;
      validationError = null;
    }
  });

  const dirty = $derived.by(() => {
    if (!settings) {
      return false;
    }
    return (
      feeAmount.trim() !== settings.fee_amount ||
      tolerancePercent.trim() !== settings.tolerance_percent
    );
  });

  async function load(): Promise<void> {
    loading = true;
    loadError = null;
    try {
      settings = await fetchFinanceSettings();
    } catch (error) {
      loadError = session.errorMessage(error);
    } finally {
      loading = false;
    }
  }

  async function submit(): Promise<void> {
    if (!settings || saving || !dirty) {
      return;
    }
    validationError = null;
    saveError = null;
    const amount = feeAmount.trim();
    const tolerance = tolerancePercent.trim();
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
    saving = true;
    try {
      settings = await updateFinanceSettings({
        fee_amount: amount,
        tolerance_percent: tolerance,
      });
      toast.show('Настройки финансов сохранены');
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
  <title>Настройки финансов — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Настройки финансов</h1>
      {#if loading && !settings}
        <p class="subtitle">
          <Skeleton width="196px" height={11} />
        </p>
      {:else if settings}
        <p class="subtitle">
          {#if settings.available}
            Валюта {settings.currency} · отклонение ±{tolerancePercent}%
          {:else}
            Взнос пока не настроен
          {/if}
        </p>
      {/if}
    </div>
  </header>

  {#if loading && !settings}
    <SkeletonRegion label="Загрузка настроек…" class="stack">
      <section class="panel">
        <div class="form">
          <SkeletonField labelWidth="30%" />
          <SkeletonField labelWidth="42%" />
          <Skeleton width="84%" height={11} />
          <div class="actions">
            <span class="skeleton-action">
              <Skeleton height={44} radius={6} />
            </span>
          </div>
        </div>
      </section>
    </SkeletonRegion>
  {:else if loadError && !settings}
    <section class="panel notice">
      <p class="alert error" role="alert">{loadError}</p>
      <div class="actions">
        <button type="button" class="btn primary" onclick={() => void load()}>
          Повторить
        </button>
      </div>
    </section>
  {:else if settings}
    <section class="panel">
      <form
        class="form"
        onsubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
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
            Валюта: {settings.currency}. Сумма, которую платит один гость.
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

        <p class="field-hint">
          Изменения действуют для новых оплат и разбора выписок. Уже
          созданные оплаты не пересчитываются.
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
