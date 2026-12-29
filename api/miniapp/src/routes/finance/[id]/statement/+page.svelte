<script lang="ts">
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import {
    analyzeStatement,
    confirmStatementPayment,
    type StatementAnalysis,
    type StatementRow,
    type StatementRowState,
  } from '#lib/api/index.ts';
  import SecondUserPicker from '#lib/components/SecondUserPicker.svelte';
  import StatementPendingRow from '#lib/components/StatementPendingRow.svelte';
  import {
    formatFullName,
    formatFileSize,
    formatMoney,
  } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import {
    isRemainingRowState,
    outcomeReason,
    stateFromPaymentAction,
  } from '#lib/statement.ts';
  import { toast } from '#lib/toast.svelte.ts';

  const MAX_PDF_BYTES = 20 * 1024 * 1024;
  const collectionId = $derived(Number(page.params.id));

  let fileInput: HTMLInputElement | undefined = $state();
  let selectedFile = $state<File | null>(null);
  let fileError = $state<string | null>(null);
  let uploading = $state(false);
  let uploadError = $state<string | null>(null);
  let analysis = $state<StatementAnalysis | null>(null);
  let rowStates = $state<Record<number, StatementRowState>>({});

  let pickerOpen = $state(false);
  let pickerPaymentId = $state(0);
  let pickerRowIndex = $state<number | null>(null);

  const pendingRows = $derived(
    analysis?.rows.filter((row) => row.status === 'pending') ?? [],
  );
  const skippedRows = $derived(
    analysis?.rows.filter((row) => row.status !== 'pending') ?? [],
  );
  const createdCount = $derived(
    pendingRows.filter((row) => rowStates[row.row_index]?.status === 'created')
      .length,
  );
  const skippedByAdminCount = $derived(
    pendingRows.filter((row) => rowStates[row.row_index]?.status === 'skipped')
      .length,
  );
  const remainingCount = $derived(
    pendingRows.filter((row) =>
      isRemainingRowState(rowStates[row.row_index]),
    ).length,
  );
  const allDone = $derived(
    pendingRows.length > 0 && remainingCount === 0,
  );

  function handleFileChange(event: Event): void {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    fileError = null;
    uploadError = null;
    if (!file) {
      selectedFile = null;
      return;
    }
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      selectedFile = null;
      fileError = 'Выберите PDF-файл выписки.';
      input.value = '';
      return;
    }
    if (file.size > MAX_PDF_BYTES) {
      selectedFile = null;
      fileError = 'Файл слишком большой. Максимум — 20 МиБ.';
      input.value = '';
      return;
    }
    if (file.size === 0) {
      selectedFile = null;
      fileError = 'Файл пустой.';
      input.value = '';
      return;
    }
    selectedFile = file;
  }

  async function upload(): Promise<void> {
    if (!selectedFile || uploading) {
      return;
    }
    if (!Number.isInteger(collectionId) || collectionId <= 0) {
      uploadError = 'Сбор не найден.';
      return;
    }
    uploading = true;
    uploadError = null;
    try {
      const result = await analyzeStatement(collectionId, selectedFile);
      analysis = result;
      const initial: Record<number, StatementRowState> = {};
      for (const row of result.rows) {
        if (row.status === 'pending') {
          initial[row.row_index] = { status: 'pending' };
        }
      }
      rowStates = initial;
    } catch (error) {
      uploadError = session.errorMessage(error);
    } finally {
      uploading = false;
    }
  }

  function resetStatement(): void {
    analysis = null;
    selectedFile = null;
    rowStates = {};
    fileError = null;
    uploadError = null;
    pickerOpen = false;
    pickerRowIndex = null;
    if (fileInput) {
      fileInput.value = '';
    }
  }

  function candidateTitle(row: StatementRow): string {
    const candidate = row.candidate;
    if (!candidate) {
      return row.details || 'Неизвестный плательщик';
    }
    return (
      formatFullName(candidate) ||
      (candidate.username ? `@${candidate.username}` : `ID ${candidate.user_id}`)
    );
  }

  async function confirmRow(row: StatementRow): Promise<void> {
    if (
      !row.candidate ||
      row.amount_minor == null ||
      !row.currency ||
      rowStates[row.row_index]?.status === 'confirming'
    ) {
      return;
    }
    rowStates[row.row_index] = { status: 'confirming' };
    try {
      const result = await confirmStatementPayment(collectionId, {
        user_id: row.candidate.user_id,
        amount_minor: row.amount_minor,
        currency: row.currency,
        guests_covered: row.guests_covered,
        details: row.details,
      });
      const outcome = stateFromPaymentAction(row, result);
      rowStates[row.row_index] = outcome.state;
      if (outcome.openSecondUser && outcome.state.paymentId) {
        pickerRowIndex = row.row_index;
        pickerPaymentId = outcome.state.paymentId;
        pickerOpen = true;
      } else {
        toast.show(
          result.status === 'already_paid'
            ? 'Пользователь уже оплатил'
            : 'Оплата подтверждена',
        );
      }
    } catch (error) {
      rowStates[row.row_index] = {
        status: 'error',
        error: session.errorMessage(error),
      };
    }
  }

  function skipRow(rowIndex: number): void {
    rowStates[rowIndex] = { status: 'skipped' };
  }

  function openSecondPicker(rowIndex: number): void {
    const state = rowStates[rowIndex];
    if (!state?.paymentId) {
      return;
    }
    pickerRowIndex = rowIndex;
    pickerPaymentId = state.paymentId;
    pickerOpen = true;
  }
</script>

<svelte:head>
  <title>Выписка — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Выписка</h1>
      {#if !analysis}
        <p class="subtitle">Загрузка и разбор PDF-выписки об оплатах</p>
      {:else}
        <p class="subtitle">
          Обработано {createdCount + skippedByAdminCount} из {pendingRows.length}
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

  {#if !analysis}
    <section class="panel">
      <form
        class="form"
        onsubmit={(event) => {
          event.preventDefault();
          void upload();
        }}
      >
        <div class="field">
          <label for="statement-file">PDF-выписка</label>
          <input
            bind:this={fileInput}
            id="statement-file"
            class="file-input"
            type="file"
            accept="application/pdf,.pdf"
            onchange={handleFileChange}
            disabled={uploading}
          />
          <p class="field-hint">
            Максимум 20 МиБ. Файл разбирается без сохранения на сервере.
          </p>
          {#if selectedFile}
            <p class="field-hint mono">
              {selectedFile.name} · {formatFileSize(selectedFile.size)}
            </p>
          {/if}
          {#if fileError}
            <p class="field-error" role="alert">{fileError}</p>
          {/if}
        </div>

        {#if uploadError}
          <p class="alert error" role="alert">{uploadError}</p>
        {/if}

        <div class="actions">
          <button
            type="submit"
            class="btn primary"
            disabled={uploading || !selectedFile}
          >
            {uploading ? 'Загружаем и разбираем…' : 'Загрузить и разобрать'}
          </button>
        </div>
      </form>
    </section>
  {:else}
    <section class="panel">
      <div class="details-list">
        <div class="detail-row">
          <span class="detail-label">К подтверждению</span>
          <span class="detail-value mono">{remainingCount}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Подтверждено</span>
          <span class="detail-value mono">{createdCount}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Пропущено</span>
          <span class="detail-value mono">
            {skippedByAdminCount + skippedRows.length}
          </span>
        </div>
      </div>
    </section>

    {#if analysis.errors.length > 0}
      <section class="panel notice">
        <h2>Замечания при разборе</h2>
        {#each analysis.errors as message, index (index)}
          <p>{message}</p>
        {/each}
      </section>
    {/if}

    {#if allDone}
      <section class="panel notice">
        <h2>Выписка обработана</h2>
        <p>
          Подтверждено оплат: {createdCount}. Пропущено строк: {skippedByAdminCount + skippedRows.length}.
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
          <button type="button" class="btn" onclick={resetStatement}>
            Загрузить ещё
          </button>
        </div>
      </section>
    {/if}

    {#if pendingRows.length > 0}
      <section aria-labelledby="statement-pending-label">
        <h2 class="group-label" id="statement-pending-label">
          Строки выписки
        </h2>
        <div class="panel">
          <div class="panel-list">
            {#each pendingRows as row (row.row_index)}
              <StatementPendingRow
                {row}
                state={rowStates[row.row_index] ?? { status: 'pending' }}
                onConfirm={() => void confirmRow(row)}
                onSkip={() => skipRow(row.row_index)}
                onOpenSecond={() => openSecondPicker(row.row_index)}
              />
            {/each}
          </div>
        </div>
      </section>
    {/if}

    {#if skippedRows.length > 0}
      <section aria-labelledby="statement-skipped-label">
        <h2 class="group-label" id="statement-skipped-label">
          Не прошли проверку
        </h2>
        <div class="panel">
          <div class="panel-list">
            {#each skippedRows as row (row.row_index)}
              <div class="statement-row">
                <div class="statement-head">
                  <div>
                    <div class="row-title">{candidateTitle(row)}</div>
                    <div class="row-meta">
                      {outcomeReason(row)}{#if row.date} · {row.date}{/if}
                    </div>
                  </div>
                  <span class="amount">
                    {formatMoney(row.amount_minor, row.currency)}
                  </span>
                </div>
                <p class="statement-details">
                  {row.details || 'Без описания'}
                </p>
              </div>
            {/each}
          </div>
        </div>
      </section>
    {/if}

    {#if !allDone}
      <div class="actions">
        <button type="button" class="btn" onclick={resetStatement}>
          Загрузить другую выписку
        </button>
      </div>
    {/if}

    <SecondUserPicker
      open={pickerOpen}
      paymentId={pickerPaymentId}
      onClose={() => {
        pickerOpen = false;
        pickerRowIndex = null;
      }}
      onAttached={(updated) => {
        if (pickerRowIndex !== null) {
          rowStates[pickerRowIndex] = {
            ...rowStates[pickerRowIndex],
            status: 'created',
            paymentId: updated.id,
            secondUser: updated.second_user,
          };
        }
        pickerOpen = false;
        pickerRowIndex = null;
        toast.show('Второй участник указан');
      }}
    />
  {/if}
</div>
