<script lang="ts">
  import { onMount } from 'svelte';
  import { fetchTracks, type TrackItem } from '#lib/api/index.ts';
  import TrackList from '#lib/components/TrackList.svelte';
  import Skeleton from '#lib/components/Skeleton.svelte';
  import { pluralize } from '#lib/format.ts';
  import { session } from '#lib/session.svelte.ts';

  const PAGE_SIZE = 50;

  let items = $state<TrackItem[]>([]);
  let total = $state(0);
  let page = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);

  async function load(targetPage: number): Promise<void> {
    loading = true;
    error = null;
    try {
      const data = await fetchTracks(PAGE_SIZE, targetPage * PAGE_SIZE);
      items = data.items;
      total = data.total;
      page = targetPage;
    } catch (err) {
      error = session.errorMessage(err);
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void load(0);
  });
</script>

<svelte:head>
  <title>Список треков — Пульт</title>
</svelte:head>

<div class="screen">
  <header class="screen-head">
    <div>
      <h1 class="page-title">Список треков</h1>
      {#if loading && items.length === 0}
        <p class="subtitle">
          <Skeleton width="74px" height={11} />
        </p>
      {:else}
        <p class="subtitle">
          {total} {pluralize(total, ['трек', 'трека', 'треков'])}
        </p>
      {/if}
    </div>
  </header>

  <TrackList
    {items}
    {total}
    {page}
    pageSize={PAGE_SIZE}
    {loading}
    {error}
    onPrev={() => void load(page - 1)}
    onNext={() => void load(page + 1)}
  />
</div>
