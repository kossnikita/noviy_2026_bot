<script lang="ts">
  let {
    checked,
    disabled = false,
    busy = false,
    label,
    onChange,
  }: {
    checked: boolean;
    disabled?: boolean;
    busy?: boolean;
    label: string;
    onChange: (next: boolean) => void;
  } = $props();
</script>

<button
  type="button"
  class="switch"
  role="switch"
  aria-checked={checked}
  aria-label={label}
  aria-busy={busy}
  disabled={disabled || busy}
  onclick={() => onChange(!checked)}
></button>
