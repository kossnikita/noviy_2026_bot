<script lang="ts">
  import { formatDateTime } from '../format';
  import type { TrackItem } from '../api';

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

  let totalPages = $derived(Math.max(1, Math.ceil(total / pageSize)));
  let from = $derived(total === 0 ? 0 : page * pageSize + 1);
  let to = $derived(Math.min(total, (page + 1) * pageSize));
</script>

<section class="card">
  <div class="section-head">
    <div>
      <h2>Треки</h2>
      <p class="hint">
        {#if total > 0}
          Показано {from}–{to} из {total}
        {:else}
          Всего: 0
        {/if}
      </p>
    </div>
  </div>

  {#if loading}
    <p class="state">Загрузка треков…</p>
  {:else if error}
    <p class="error">{error}</p>
  {:else if items.length === 0}
    <p class="state">Треков пока нет.</p>
  {:else}
    <ol class="track-list">
      {#each items as track, index (track.id)}
        <li class="track">
          <span class="track-num" aria-hidden="true">
            {page * pageSize + index + 1}
          </span>
          <div class="track-main">
            <div class="track-title">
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
            <div class="track-meta">
              <span>{track.author_label}</span>
              <span aria-hidden="true">·</span>
              <span>{formatDateTime(track.added_at)}</span>
            </div>
          </div>
        </li>
      {/each}
    </ol>

    <div class="pager">
      <button
        type="button"
        class="btn"
        onclick={onPrev}
        disabled={loading || page <= 0}
      >
        Назад
      </button>
      <span class="hint">Страница {page + 1} из {totalPages}</span>
      <button
        type="button"
        class="btn"
        onclick={onNext}
        disabled={loading || page + 1 >= totalPages}
      >
        Вперёд
      </button>
    </div>
  {/if}
</section>
