<script lang="ts">
  import type { PhotoDisplayState } from '../overlay/types';

  let { visible, url, caption, renderId }: PhotoDisplayState = $props();
</script>

<div
  class={['photo', 'layer', 'layer--photo', !visible && 'isHidden']}
  id="photoLayer"
>
  {#key renderId}
    <!-- svelte-ignore a11y_img_redundant_alt -->
    <img
      class="photo__img anim-kenburns"
      id="photoImg"
      alt="photo"
      decoding="async"
      loading="eager"
      src={url || undefined}
    />
  {/key}
  <div class="photo__caption" id="photoCaption">{caption}</div>
</div>
