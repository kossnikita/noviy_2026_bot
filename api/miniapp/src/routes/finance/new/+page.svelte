<script lang="ts">
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import {
    createCollection,
    type CollectionCreateInput,
  } from '#lib/api/index.ts';
  import Toggle from '#lib/components/Toggle.svelte';
  import SkeletonField from '#lib/components/SkeletonField.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let title = $state('');
  let feeAmount = $state('');
  let currency = $state('KZT');
  let tolerancePercent = $state('10');
  let remindersEnabled = $state(false);
  let saving = $state(false);
  let error = $state<string | null>(null);
  let validationError = $state<string | null>(null);

  async function submit(): Promise<void> {
    if (saving) {
      return;
    }
    validationError = null;
    error = null;
    const cleanTitle = title.trim();
    const amount = feeAmount.trim();
    const code = currency.trim().toUpperCase();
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
    if (!/^[A-Za-z]{3}$/.test(code)) {
      validationError = 'Укажите трёхбуквенный код валюты, например KZT.';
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
      const payload: CollectionCreateInput = {
        title: cleanTitle,
        fee_amount: amount,
        currency: code,
        tolerance_percent: tolerance,
        reminders_enabled: remindersEnabled,
      };
      const created = await createCollection(payload);
      toast.show('Сбор создан');
      await goto(
        resolve('/finance/[id]', { id: String(created.id) }),
      );
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      saving = false;
    }
  }
</script>

<svelte:head>
  <title>Новый сбор — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Новый сбор</h1>
      <p class="subtitle">Название, взнос и правила зачисления</p>
    </div>
  </header>

  <section class="panel">
    {#if saving}
      <SkeletonRegion label="Создаём сбор…" class="">
        <div class="form">
          <SkeletonField labelWidth="30%" />
          <SkeletonField labelWidth="26%" />
          <SkeletonField labelWidth="32%" />
        </div>
      </SkeletonRegion>
    {/if}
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
          placeholder="Например, Дом"
          disabled={saving}
        />
      </div>

      <div class="field">
        <label for="collection-fee">Сумма взноса</label>
        <input
          id="collection-fee"
          type="text"
          inputmode="decimal"
          autocomplete="off"
          bind:value={feeAmount}
          placeholder="Например, 5000"
          disabled={saving}
        />
        <p class="field-hint">
          Сумма, которую платит один участник. Допустимое отклонение
          задаётся ниже.
        </p>
      </div>

      <div class="field">
        <label for="collection-currency">Валюта</label>
        <input
          id="collection-currency"
          type="text"
          autocomplete="off"
          maxlength="3"
          bind:value={currency}
          placeholder="KZT"
          disabled={saving}
        />
        <p class="field-hint">
          Трёхбуквенный код, например KZT, USD или EUR. Валюту нельзя
          изменить после создания сбора.
        </p>
      </div>

      <div class="field">
        <label for="collection-tolerance">Допустимое отклонение, %</label>
        <input
          id="collection-tolerance"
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

      {#if validationError}
        <p class="alert error" role="alert">{validationError}</p>
      {/if}
      {#if error}
        <p class="alert error" role="alert">{error}</p>
      {/if}

      <div class="actions">
        <button type="submit" class="btn primary" disabled={saving}>
          Создать сбор
        </button>
      </div>
    </form>
  </section>
</div>
