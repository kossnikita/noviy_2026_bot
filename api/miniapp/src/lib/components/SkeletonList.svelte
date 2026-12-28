<script lang="ts">
  import Skeleton from './Skeleton.svelte';

  let {
    rows = 5,
    trailing = 'chevron',
    pager = false,
  }: {
    rows?: number;
    trailing?: 'chevron' | 'amount' | 'amount-chevron' | 'action' | 'index' | 'none';
    pager?: boolean;
  } = $props();

  const titleWidths = ['54%', '66%', '48%', '60%', '52%', '64%'];
  const metaWidths = ['34%', '44%', '30%', '40%', '36%', '46%'];
  const listRows = $derived(Array.from({ length: rows }, (_, index) => index));
</script>

<ul class="panel-list">
  {#each listRows as index (index)}
    <li class="row-static">
      <span class="skeleton-row-main">
        <Skeleton width={titleWidths[index % titleWidths.length]} height={15} tone="strong" />
        <Skeleton width={metaWidths[index % metaWidths.length]} height={11} />
      </span>
      {#if trailing !== 'none'}
        <span class="skeleton-row-side">
          {#if trailing === 'chevron'}
            <Skeleton width="16px" height={16} />
          {:else if trailing === 'amount'}
            <Skeleton width="68px" height={12} />
          {:else if trailing === 'amount-chevron'}
            <Skeleton width="68px" height={12} />
            <Skeleton width="16px" height={16} />
          {:else if trailing === 'action'}
            <Skeleton width="72px" height={36} radius={6} />
          {:else if trailing === 'index'}
            <Skeleton width="18px" height={11} />
          {/if}
        </span>
      {/if}
    </li>
  {/each}
</ul>

{#if pager}
  <div class="pager">
    <Skeleton width="84px" height={36} radius={6} />
    <Skeleton width="52px" height={11} />
    <Skeleton width="84px" height={36} radius={6} />
  </div>
{/if}
