<script lang="ts">
  let {
    open,
    title,
    body,
    confirmLabel,
    cancelLabel = 'Оставить',
    danger = false,
    busy = false,
    onConfirm,
    onCancel,
  }: {
    open: boolean;
    title: string;
    body: string;
    confirmLabel: string;
    cancelLabel?: string;
    danger?: boolean;
    busy?: boolean;
    onConfirm: () => void;
    onCancel: () => void;
  } = $props();

  let dialog: HTMLDialogElement | undefined = $state();

  $effect(() => {
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });
</script>

<dialog
  bind:this={dialog}
  class="sheet"
  aria-label={title}
  oncancel={(event) => {
    event.preventDefault();
    if (!busy) {
      onCancel();
    }
  }}
  onclose={() => {
    if (open && !busy) {
      onCancel();
    }
  }}
  onclick={(event) => {
    if (event.target === dialog && !busy) {
      onCancel();
    }
  }}
>
  <div class="dialog-body">
    <h2 class="dialog-title">{title}</h2>
    <p class="dialog-text">{body}</p>
  </div>
  <div class="dialog-actions">
    <button
      type="button"
      class="btn"
      disabled={busy}
      onclick={onCancel}
    >
      {cancelLabel}
    </button>
    <button
      type="button"
      class={`btn ${danger ? 'danger' : 'primary'}`}
      disabled={busy}
      onclick={onConfirm}
    >
      {confirmLabel}
    </button>
  </div>
</dialog>
