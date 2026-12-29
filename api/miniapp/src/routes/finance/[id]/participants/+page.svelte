<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import {
    addCollectionParticipant,
    copyCollectionParticipants,
    fetchCollection,
    fetchCollectionParticipants,
    fetchCollections,
    removeCollectionParticipant,
    type Collection,
    type CollectionParticipant,
  } from '#lib/api/index.ts';
  import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
  import Pager from '#lib/components/Pager.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';
  import { formatFullName, pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  const PAGE_SIZE = 30;
  const collectionId = $derived(Number(page.params.id));

  let query = $state('');
  let items = $state<CollectionParticipant[]>([]);
  let total = $state(0);
  let pageNumber = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let debounceTimer: ReturnType<typeof setTimeout> | null = null;
  let requestSeq = 0;

  let collectionTitle = $state('');
  let allCollections = $state<Collection[]>([]);
  let metaError = $state<string | null>(null);

  let addId = $state('');
  let adding = $state(false);
  let addError = $state<string | null>(null);

  let copySourceId = $state('');
  let copying = $state(false);
  let copyError = $state<string | null>(null);

  let removalTarget = $state<CollectionParticipant | null>(null);
  let removing = $state(false);
  let actionError = $state<string | null>(null);

  const copySources = $derived(
    allCollections.filter((item) => item.id !== collectionId),
  );

  function titleFor(user: CollectionParticipant): string {
    return (
      formatFullName(user) ||
      (user.username ? `@${user.username}` : `ID ${user.id}`)
    );
  }

  function metaFor(user: CollectionParticipant): string {
    const parts: string[] = [];
    if (formatFullName(user) && user.username) {
      parts.push(`@${user.username}`);
    }
    parts.push(`ID ${user.id}`);
    return parts.join(' · ');
  }

  async function load(targetPage: number): Promise<void> {
    if (!Number.isInteger(collectionId) || collectionId <= 0) {
      error = 'Сбор не найден.';
      loading = false;
      return;
    }
    const seq = ++requestSeq;
    loading = true;
    error = null;
    try {
      const data = await fetchCollectionParticipants(collectionId, {
        q: query.trim(),
        limit: PAGE_SIZE,
        offset: targetPage * PAGE_SIZE,
      });
      if (seq !== requestSeq) {
        return;
      }
      items = data.items;
      total = data.total;
      pageNumber = targetPage;
    } catch (err) {
      if (seq !== requestSeq) {
        return;
      }
      error = session.errorMessage(err);
    } finally {
      if (seq === requestSeq) {
        loading = false;
      }
    }
  }

  async function loadMeta(): Promise<void> {
    if (!Number.isInteger(collectionId) || collectionId <= 0) {
      return;
    }
    metaError = null;
    try {
      const [collection, collections] = await Promise.all([
        fetchCollection(collectionId),
        fetchCollections(),
      ]);
      collectionTitle = collection.title;
      allCollections = collections;
    } catch (err) {
      metaError = session.errorMessage(err);
    }
  }

  function handleSearchInput(): void {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
    }
    debounceTimer = setTimeout(() => {
      debounceTimer = null;
      void load(0);
    }, 280);
  }

  function clearSearch(): void {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    query = '';
    void load(0);
  }

  async function addParticipant(): Promise<void> {
    const value = Number(addId.trim());
    if (!Number.isInteger(value) || value <= 0) {
      addError = 'Укажите числовой ID пользователя.';
      return;
    }
    adding = true;
    addError = null;
    try {
      await addCollectionParticipant(collectionId, value);
      addId = '';
      toast.show('Участник добавлен');
      await load(pageNumber);
    } catch (err) {
      addError = session.errorMessage(err);
    } finally {
      adding = false;
    }
  }

  async function copyParticipants(): Promise<void> {
    if (!copySourceId || copying) {
      return;
    }
    copying = true;
    copyError = null;
    try {
      const result = await copyCollectionParticipants(
        collectionId,
        Number(copySourceId),
      );
      toast.show(
        result.added > 0
          ? `Добавлено участников: ${result.added}`
          : 'Новых участников нет',
      );
      copySourceId = '';
      await load(0);
    } catch (err) {
      copyError = session.errorMessage(err);
    } finally {
      copying = false;
    }
  }

  async function confirmRemoval(): Promise<void> {
    if (!removalTarget || removing) {
      return;
    }
    const target = removalTarget;
    removing = true;
    actionError = null;
    try {
      await removeCollectionParticipant(collectionId, target.id);
      removalTarget = null;
      toast.show('Участник удалён из сбора');
      const currentPage = pageNumber;
      await load(currentPage);
      if (items.length === 0 && currentPage > 0) {
        await load(currentPage - 1);
      }
    } catch (err) {
      removalTarget = null;
      actionError = session.errorMessage(err);
    } finally {
      removing = false;
    }
  }

  onMount(() => {
    void load(0);
    void loadMeta();
    return () => {
      if (debounceTimer) {
        clearTimeout(debounceTimer);
      }
    };
  });
</script>

<svelte:head>
  <title>Участники сбора — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Участники</h1>
      {#if loading && items.length === 0}
        <p class="subtitle">
          <Skeleton width="196px" height={11} />
        </p>
      {:else}
        <p class="subtitle">
          {collectionTitle ? `${collectionTitle} · ` : ''}{total}
          {pluralize(total, ['участник', 'участника', 'участников'])}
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

  {#if metaError}
    <p class="alert error" role="alert">{metaError}</p>
  {/if}
  {#if actionError}
    <p class="alert error" role="alert">{actionError}</p>
  {/if}

  <div class="panel">
    <div class="search-row">
      <label class="sr-only" for="participants-search">
        Поиск участников
      </label>
      <input
        id="participants-search"
        type="search"
        bind:value={query}
        oninput={handleSearchInput}
        placeholder="Имя, @username или ID"
        autocomplete="off"
      />
      {#if query}
        <button type="button" class="search-clear" onclick={clearSearch}>
          Сбросить
        </button>
      {/if}
    </div>
  </div>

  <section class="panel">
    <form
      class="form"
      onsubmit={(event) => {
        event.preventDefault();
        void addParticipant();
      }}
    >
      <div class="field">
        <label for="participant-add-id">Добавить по ID пользователя</label>
        <div class="inline-form">
          <input
            id="participant-add-id"
            type="text"
            inputmode="numeric"
            autocomplete="off"
            bind:value={addId}
            placeholder="Например, 123456"
            disabled={adding}
          />
          <button
            type="submit"
            class="btn"
            disabled={adding || !addId.trim()}
          >
            {adding ? 'Добавляем…' : 'Добавить'}
          </button>
        </div>
        {#if addError}
          <p class="field-error" role="alert">{addError}</p>
        {/if}
      </div>
    </form>
  </section>

  {#if copySources.length > 0}
    <section class="panel">
      <form
        class="form"
        onsubmit={(event) => {
          event.preventDefault();
          void copyParticipants();
        }}
      >
        <div class="field">
          <label for="participant-copy-source">
            Скопировать участников из другого сбора
          </label>
          <div class="inline-form">
            <select
              id="participant-copy-source"
              bind:value={copySourceId}
              disabled={copying}
            >
              <option value="">Выберите сбор</option>
              {#each copySources as source (source.id)}
                <option value={String(source.id)}>{source.title}</option>
              {/each}
            </select>
            <button
              type="submit"
              class="btn"
              disabled={copying || !copySourceId}
            >
              {copying ? 'Копируем…' : 'Скопировать'}
            </button>
          </div>
          {#if copyError}
            <p class="field-error" role="alert">{copyError}</p>
          {/if}
        </div>
      </form>
    </section>
  {/if}

  <section
    class="panel"
    aria-label="Участники сбора"
    aria-busy={loading && items.length > 0}
  >
    {#if loading && items.length === 0}
      <SkeletonRegion label="Загрузка участников…" class="">
        <SkeletonList rows={6} trailing="chevron" pager />
      </SkeletonRegion>
    {:else if error && items.length === 0}
      <div class="panel-padded stack-tight">
        <p class="alert error" role="alert">{error}</p>
        <button
          type="button"
          class="btn"
          onclick={() => void load(pageNumber)}
        >
          Повторить
        </button>
      </div>
    {:else if items.length === 0}
      <div class="panel-padded">
        <p class="subtitle">
          {query.trim()
            ? 'Участники по запросу не найдены.'
            : 'В сборе пока нет участников.'}
        </p>
      </div>
    {:else}
      {#if error}
        <div class="panel-padded">
          <p class="alert error" role="alert">{error}</p>
        </div>
      {/if}
      <ul class="panel-list">
        {#each items as participant (participant.id)}
          <li>
            <div class="row-static">
              <span>
                <span class="row-title">{titleFor(participant)}</span>
                <span class="row-meta">
                  {metaFor(participant)} ·
                  {#if participant.paid}
                    <span class="stamp accent">Оплатил</span>
                  {:else}
                    <span class="stamp">Не оплатил</span>
                  {/if}
                </span>
              </span>
              <button
                type="button"
                class="btn small"
                disabled={removing}
                onclick={() => {
                  removalTarget = participant;
                }}
              >
                Убрать
              </button>
            </div>
          </li>
        {/each}
      </ul>
      <Pager
        {total}
        page={pageNumber}
        pageSize={PAGE_SIZE}
        {loading}
        onPage={(next) => void load(next)}
      />
    {/if}
  </section>

  <ConfirmDialog
    open={removalTarget !== null}
    title="Убрать участника из сбора?"
    body={removalTarget
      ? `${titleFor(removalTarget)} больше не сможет оплачивать этот сбор. Участника с активной оплатой удалить нельзя.`
      : ''}
    confirmLabel="Убрать"
    cancelLabel="Оставить"
    danger
    busy={removing}
    onConfirm={() => void confirmRemoval()}
    onCancel={() => {
      if (!removing) {
        removalTarget = null;
      }
    }}
  />
</div>
