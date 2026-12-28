<script lang="ts">
  import type { TrackItem } from '../api';
  import { formatDateTime } from '../format';
  import Pager from './Pager.svelte';
  import SkeletonList from './SkeletonList.svelte';
  import SkeletonRegion from './SkeletonRegion.svelte';

  let {
    items,
    total,
    page,
    pageSize,
    loading,
    error,
    onPrev,
    onNext,
  }: {
    items: TrackItem[];
    total: number;
    page: number;
    pageSize: number;
    loading: boolean;
    error: string | null;
    onPrev: () => void;
    onNext: () => void;
  } = $props();
</script>

<section class="panel" aria-busy={loading && items.length > 0}>
  {#if loading && items.length === 0}
    <SkeletonRegion label="Загрузка треков…" class="">
      <SkeletonList rows={5} trailing="index" pager />
    </SkeletonRegion>
  {:else if error}
    <div class="panel-padded">
      <p class="alert error" role="alert">{error}</p>
    </div>
  {:else if items.length === 0}
    <div class="panel-padded">
      <p class="subtitle">Треков пока нет. Их добавляют через бота.</p>
    </div>
  {:else}
    <ol class="panel-list">
      {#each items as track, index (track.id)}
        <li class="row-static">
          <div>
            <div class="row-title">
              {#if track.url}
                <a
                  href={track.url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {track.artist} — {track.name}
                </a>
              {:else}
                {track.artist} — {track.name}
              {/if}
            </div>
            <div class="row-meta">
              {track.author_label} · {formatDateTime(track.added_at)}
            </div>
          </div>
          <span class="row-side" aria-hidden="true">
            {page * pageSize + index + 1}
          </span>
        </li>
      {/each}
    </ol>
    <Pager {total} {page} {pageSize} {loading} onPage={(next) => (next < page ? onPrev() : onNext())} />
  {/if}
</section>
