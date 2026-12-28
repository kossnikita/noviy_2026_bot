<script lang="ts">
  import '@fontsource-variable/unbounded';
  import '@fontsource-variable/golos-text';
  import '@fontsource-variable/jetbrains-mono';
  import '../app.css';

  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import { page } from '$app/state';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import SkeletonList from '#lib/components/SkeletonList.svelte';
  import SkeletonRegion from '#lib/components/SkeletonRegion.svelte';

  let { children } = $props();
  let backBound = false;

  const rootPath = $derived(
    page.url.pathname.replace(/\/+$/, '') || '/miniapp',
  );
  const isRoot = $derived(rootPath === '/miniapp' || rootPath === '');

  function goBack(): void {
    if (window.history.length > 1) {
      window.history.back();
    } else {
      void goto(resolve('/'));
    }
  }

  $effect(() => {
    const webApp = session.env?.webApp;
    const backButton = webApp?.BackButton;
    if (!session.env?.available || !backButton) {
      return;
    }
    if (isRoot) {
      backButton.hide?.();
    } else {
      backButton.show?.();
    }
  });

  onMount(() => {
    const onAuthError = () => {
      session.markExpired();
    };
    window.addEventListener('miniapp-auth-error', onAuthError);
    void session.init().then(() => {
      const backButton = session.env?.webApp?.BackButton;
      if (backButton?.onClick) {
        backButton.onClick(goBack);
        backBound = true;
      }
    });
    return () => {
      window.removeEventListener('miniapp-auth-error', onAuthError);
      const backButton = session.env?.webApp?.BackButton;
      if (backBound) {
        backButton?.offClick?.(goBack);
        backButton?.hide?.();
      }
    };
  });
</script>

<svelte:head>
  <title>Пульт</title>
</svelte:head>

<main class="app">
  {#if session.loading}
    <SkeletonRegion label="Загрузка…" class="stack">
      <div class="skeleton-layout-head">
        <Skeleton width="156px" height={28} tone="strong" />
        <Skeleton width="220px" height={11} />
      </div>
      <section class="panel">
        <SkeletonList rows={4} trailing="chevron" />
      </section>
    </SkeletonRegion>
  {:else if !session.env?.available}
    <section class="panel notice">
      <h2>Откройте Mini App из Telegram</h2>
      <p>
        Панель работает внутри Telegram. Нажмите «Открыть Mini App» в
        админ-панели бота.
      </p>
    </section>
  {:else if session.expired}
    <section class="panel notice">
      <h2>Сессия устарела</h2>
      <p>
        Откройте Mini App заново из Telegram. Если не помогло — убедитесь,
        что у вас есть права администратора.
      </p>
      <div class="actions">
        <button class="btn primary" type="button" onclick={() => session.reload()}>
          Обновить
        </button>
      </div>
    </section>
  {:else if session.error}
    <section class="panel notice">
      <h2>Не удалось открыть панель</h2>
      <p>{session.error}</p>
      <div class="actions">
        <button class="btn primary" type="button" onclick={() => session.reload()}>
          Повторить
        </button>
      </div>
    </section>
  {:else}
    {@render children()}
  {/if}
</main>

{#if toast.message}
  <div class="toast" role="status">
    {toast.message}
  </div>
{/if}
