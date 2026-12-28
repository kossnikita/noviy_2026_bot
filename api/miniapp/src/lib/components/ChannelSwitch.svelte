<script lang="ts">
  let {
    checked,
    disabled = false,
    busy = false,
    label,
    description,
    lamp = checked ? 'on' : 'off',
    onChange,
  }: {
    checked: boolean;
    disabled?: boolean;
    busy?: boolean;
    label: string;
    description: string;
    lamp?: 'on' | 'off' | 'warn' | 'danger';
    onChange: (next: boolean) => void;
  } = $props();
</script>

<button
  type="button"
  class="channel-row"
  role="switch"
  aria-checked={checked}
  aria-busy={busy}
  disabled={disabled || busy}
  onclick={() => onChange(!checked)}
>
  <span class={`lamp ${lamp}`} aria-hidden="true"></span>
  <span>
    <span class="channel-title">{label}</span>
    <span class="channel-desc">{description}</span>
  </span>
  <span class={`switch ${checked ? 'on' : ''}`} aria-hidden="true"></span>
</button>
