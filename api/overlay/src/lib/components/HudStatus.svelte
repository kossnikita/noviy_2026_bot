<script lang="ts">
  interface Props {
    status: string;
  }

  let { status }: Props = $props();
</script>

<div class="hud" id="hud">
  <div
    class="hud__line"
    id="status"
    style:display={status === 'ws: connected' ? 'none' : null}>{status}</div
  >
</div>
