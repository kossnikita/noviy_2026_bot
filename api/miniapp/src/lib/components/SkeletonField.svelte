<script lang="ts">
  import Skeleton from './Skeleton.svelte';

  let {
    presets = 0,
    hint = true,
    extraHints = 0,
    inlineButton = false,
    labelWidth = '42%',
  }: {
    presets?: number;
    hint?: boolean;
    extraHints?: number;
    inlineButton?: boolean;
    labelWidth?: string;
  } = $props();

  const presetWidths = ['92px', '56px', '64px', '72px', '60px'];
  const extraHintWidths = ['82%', '48%', '68%'];
  const presetItems = $derived(Array.from({ length: presets }, (_, index) => index));
  const extraHintItems = $derived(
    Array.from({ length: extraHints }, (_, index) => index),
  );
</script>

<div class="field">
  <Skeleton width={labelWidth} height={12} tone="strong" />
  {#if presets > 0}
    <div class="skeleton-presets">
      {#each presetItems as index (index)}
        <Skeleton
          width={presetWidths[index % presetWidths.length]}
          height={36}
          radius={6}
        />
      {/each}
    </div>
  {/if}
  <div class={inlineButton ? 'skeleton-field-control inline' : 'skeleton-field-control'}>
    <span class="skeleton-control-main">
      <Skeleton height={48} radius={6} />
    </span>
    {#if inlineButton}
      <Skeleton width="88px" height={48} radius={6} />
    {/if}
  </div>
  {#if hint}
    <Skeleton width="64%" height={11} />
  {/if}
  {#each extraHintItems as index (index)}
    <Skeleton width={extraHintWidths[index % extraHintWidths.length]} height={11} />
  {/each}
</div>
