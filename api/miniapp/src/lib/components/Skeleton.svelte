<script lang="ts">
  let {
    width = '100%',
    height = 12,
    tone = 'base',
    radius = 3,
  }: {
    width?: string;
    height?: number;
    tone?: 'base' | 'strong';
    radius?: number;
  } = $props();
</script>

<span
  class={tone === 'strong' ? 'skeleton-block strong' : 'skeleton-block'}
  style:width={width}
  style:height={`${height}px`}
  style:border-radius={`${radius}px`}
  aria-hidden="true"
></span>
