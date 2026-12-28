<script lang="ts">
  let {
    total,
    page,
    pageSize,
    loading = false,
    onPage,
  }: {
    total: number;
    page: number;
    pageSize: number;
    loading?: boolean;
    onPage: (page: number) => void;
  } = $props();

  const totalPages = $derived(Math.max(1, Math.ceil(total / pageSize)));
  const from = $derived(total === 0 ? 0 : page * pageSize + 1);
  const to = $derived(Math.min(total, (page + 1) * pageSize));
</script>

{#if total > pageSize}
  <div class="pager">
    <button
      type="button"
      class="btn"
      disabled={loading || page <= 0}
      onclick={() => onPage(page - 1)}
    >
      Назад
    </button>
    <span class="pager-label">
      {from}–{to} из {total}
    </span>
    <button
      type="button"
      class="btn"
      disabled={loading || page + 1 >= totalPages}
      onclick={() => onPage(page + 1)}
    >
      Вперёд
    </button>
  </div>
{/if}
