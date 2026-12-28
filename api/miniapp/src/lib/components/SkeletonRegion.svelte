<script lang="ts">
  import type { Snippet } from 'svelte';

  let {
    label,
    class: className = 'stack',
    children,
  }: {
    label: string;
    class?: string;
    children: Snippet;
  } = $props();
</script>

<div>
  <span class="sr-only" role="status">{label}</span>
  <div class={className} aria-hidden="true" aria-busy="true">
    {@render children()}
  </div>
</div>
