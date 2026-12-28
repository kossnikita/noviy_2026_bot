<script lang="ts">
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import { createUser } from '#lib/api/index.ts';
  import Toggle from '#lib/components/Toggle.svelte';
  import { session } from '#lib/session.svelte.ts';
  import { toast } from '#lib/toast.svelte.ts';

  let telegramId = $state('');
  let username = $state('');
  let firstName = $state('');
  let lastName = $state('');
  let isAdmin = $state(false);
  let isBlacklisted = $state(false);
  let saving = $state(false);
  let error = $state<string | null>(null);

  async function submit(): Promise<void> {
    if (saving) {
      return;
    }
    error = null;
    const rawId = telegramId.trim();
    if (!/^\d+$/.test(rawId)) {
      error = 'Укажите Telegram ID — только цифры.';
      return;
    }
    const id = Number(rawId);
    if (!Number.isSafeInteger(id) || id <= 0) {
      error = 'Telegram ID должен быть положительным числом.';
      return;
    }
    if ([username, firstName, lastName].some((value) => value.trim().length > 64)) {
      error = 'Имя и username не должны быть длиннее 64 символов.';
      return;
    }
    saving = true;
    try {
      const user = await createUser({
        id,
        username: username.trim() || null,
        first_name: firstName.trim() || null,
        last_name: lastName.trim() || null,
        is_admin: isAdmin,
        is_blacklisted: isBlacklisted,
      });
      toast.show('Пользователь добавлен');
      await goto(resolve('/users/[id]', { id: String(user.id) }));
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      saving = false;
    }
  }
</script>

<svelte:head>
  <title>Новый пользователь — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Новый пользователь</h1>
      <p class="subtitle">
        Telegram ID обязателен. Остальные поля можно заполнить позже.
      </p>
    </div>
  </header>

  <section class="panel">
    <form
      class="form"
      onsubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <div class="field">
        <label for="user-id">Telegram ID</label>
        <input
          id="user-id"
          type="text"
          inputmode="numeric"
          autocomplete="off"
          bind:value={telegramId}
          placeholder="Например, 123456789"
          disabled={saving}
        />
        <p class="field-hint">
          ID можно узнать в Telegram или в карточке пользователя.
        </p>
      </div>

      <div class="field">
        <label for="user-username">Username</label>
        <input
          id="user-username"
          type="text"
          autocomplete="off"
          bind:value={username}
          placeholder="@username"
          disabled={saving}
        />
        <p class="field-hint">Можно без @. Пустое поле допустимо.</p>
      </div>

      <div class="field">
        <label for="user-first-name">Имя</label>
        <input
          id="user-first-name"
          type="text"
          autocomplete="off"
          bind:value={firstName}
          disabled={saving}
        />
      </div>

      <div class="field">
        <label for="user-last-name">Фамилия</label>
        <input
          id="user-last-name"
          type="text"
          autocomplete="off"
          bind:value={lastName}
          disabled={saving}
        />
      </div>

      <div>
        <div class="flag-row">
          <span class="flag-text">
            <span class="flag-title">Администратор</span>
            <span class="flag-desc">Полный доступ к админ-панели и Mini App.</span>
          </span>
          <Toggle
            checked={isAdmin}
            disabled={saving}
            label="Администратор"
            onChange={(next) => {
              isAdmin = next;
            }}
          />
        </div>
        <div class="divider"></div>
        <div class="flag-row">
          <span class="flag-text">
            <span class="flag-title">Заблокирован</span>
            <span class="flag-desc">Пользователь не сможет пользоваться ботом.</span>
          </span>
          <Toggle
            checked={isBlacklisted}
            disabled={saving}
            label="Заблокирован"
            onChange={(next) => {
              isBlacklisted = next;
            }}
          />
        </div>
      </div>

      {#if error}
        <p class="alert error" role="alert">{error}</p>
      {/if}

      <div class="actions">
        <button type="submit" class="btn primary" disabled={saving}>
          Добавить пользователя
        </button>
        <a class="btn" href={resolve('/users')}>Отмена</a>
      </div>
    </form>
  </section>
</div>
