<script lang="ts">
  import type { TrackDisplayState } from '../overlay/types';

  let {
    visible,
    title,
    artists,
    album,
    requestedBy,
    coverUrl,
    renderId,
  }: TrackDisplayState = $props();
</script>

<div
  class={['track', 'layer', 'layer--track', !visible && 'isHidden']}
  id="trackLayer"
>
  <div class="cover" id="cover">
    {#key renderId}
      <img
        class="cover__img anim-kenburns"
        id="coverImg"
        alt="cover"
        decoding="async"
        loading="eager"
        src={coverUrl || undefined}
      />
    {/key}
  </div>
  <div class="meta">
    <div class="meta__title" id="title">{title}</div>
    <div class="meta__artists" id="artists">{artists}</div>
    <div class="meta__album" id="album">{album}</div>
    <div class="meta__by" id="requestedBy">{requestedBy}</div>
  </div>
</div>
