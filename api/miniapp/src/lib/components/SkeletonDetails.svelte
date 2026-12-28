<script lang="ts">
  import Skeleton from './Skeleton.svelte';

  let {
    rows = 4,
  }: {
    rows?: number;
  } = $props();

  const labelWidths = ['28%', '36%', '24%', '32%', '40%'];
  const valueWidths = ['18%', '24%', '16%', '22%', '28%'];
  const detailRows = $derived(Array.from({ length: rows }, (_, index) => index));
</script>

<div class="details-list">
  {#each detailRows as index (index)}
    <div class="detail-row">
      <Skeleton width={labelWidths[index % labelWidths.length]} height={11} />
      <Skeleton
        width={valueWidths[index % valueWidths.length]}
        height={12}
        tone="strong"
      />
    </div>
  {/each}
</div>
