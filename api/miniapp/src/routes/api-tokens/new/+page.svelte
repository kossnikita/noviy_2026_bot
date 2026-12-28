<script lang="ts">
  import { resolve } from '$app/paths';
  import { createApiToken } from '#lib/api/index.ts';
  import { session } from '#lib/session.svelte.ts';
  import { generateApiToken, sha256Hex } from '#lib/token-crypto.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let name = $state('');
  let saving = $state(false);
  let error = $state<string | null>(null);
  let token = $state<string | null>(null);
  let createdName = $state('');
  let copyState = $state<'idle' | 'copied' | 'error'>('idle');

  async function submit(): Promise<void> {
    if (saving || token !== null) {
      return;
    }
    error = null;
    const cleanName = name.trim();
    if (!cleanName) {
      error = 'Укажите имя токена.';
      return;
    }
    if (cleanName.length > 100) {
      error = 'Имя токена не должно быть длиннее 100 символов.';
      return;
    }
    if (cleanName.startsWith('env:')) {
      error = 'Имя с префиксом env: зарезервировано для служебных токенов.';
      return;
    }
    saving = true;
    copyState = 'idle';
    try {
      const generated = generateApiToken();
      const tokenHash = await sha256Hex(generated);
      const created = await createApiToken({
        name: cleanName,
        token_hash: tokenHash,
      });
      token = generated;
      createdName = created.name;
      toast.show('Токен создан');
    } catch (err) {
      token = null;
      error = session.errorMessage(err);
    } finally {
      saving = false;
    }
  }

  async function copyToken(): Promise<void> {
    const value = token;
    if (!value) {
      return;
    }
    try {
      if (
        !navigator.clipboard ||
        typeof navigator.clipboard.writeText !== 'function'
      ) {
        throw new Error('Clipboard API unavailable');
      }
      await navigator.clipboard.writeText(value);
      copyState = 'copied';
      toast.show('Токен скопирован');
    } catch {
      copyState = 'error';
    }
  }
</script>

<svelte:head>
  <title>Новый API токен — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Новый API токен</h1>
      <p class="subtitle">
        {#if token === null}
          Токен генерируется в браузере и показывается только один раз.
        {:else}
          Скопируйте токен сейчас — после ухода со страницы он больше не
          отобразится.
        {/if}
      </p>
    </div>
  </header>

  {#if token === null}
    <section class="panel">
      <form
        class="form"
        onsubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div class="field">
          <label for="api-token-name">Имя токена</label>
          <input
            id="api-token-name"
            type="text"
            autocomplete="off"
            spellcheck="false"
            maxlength="100"
            bind:value={name}
            placeholder="Например, OBS overlay"
            disabled={saving}
          />
          <p class="field-hint">
            Обязательное поле, до 100 символов. Имя должно быть уникальным;
            префикс env: зарезервирован.
          </p>
        </div>

        {#if error}
          <p class="alert error" role="alert">{error}</p>
        {/if}

        <div class="actions">
          <button type="submit" class="btn primary" disabled={saving}>
            {saving ? 'Создание…' : 'Создать токен'}
          </button>
          <a class="btn" href={resolve('/api-tokens')}>Отмена</a>
        </div>
      </form>
    </section>
  {:else}
    <section class="panel">
      <div class="panel-padded stack">
        <div>
          <h2 class="dialog-title">Токен «{createdName}» создан</h2>
          <p class="subtitle">
            Это единственный раз, когда токен показывается целиком.
          </p>
        </div>

        <code class="token-value">{token}</code>

        <p class="alert warn">
          Токен показывается один раз. Скопируйте его сейчас — после ухода со
          страницы восстановить его нельзя.
        </p>

        {#if copyState === 'error'}
          <p class="alert error" role="alert">
            Не удалось скопировать токен. Выделите его вручную и скопируйте.
          </p>
        {/if}

        <div class="actions">
          <button
            type="button"
            class="btn primary"
            onclick={() => void copyToken()}
          >
            {copyState === 'copied' ? 'Скопировано' : 'Скопировать'}
          </button>
          <a
            class="btn"
            href={resolve('/api-tokens')}
            onclick={() => {
              token = null;
            }}
          >
            К списку
          </a>
        </div>
      </div>
    </section>
  {/if}
</div>
