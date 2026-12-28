<script lang="ts">
  interface Props {
    visible: boolean;
    message: string;
    onAuthorize: () => void;
  }

  let { visible, message, onAuthorize }: Props = $props();
</script>

<div
  id="noviy-spotify-auth"
  class="overlay-spotify-auth"
  style:display={visible ? 'block' : 'none'}
>
  <div id="noviy-spotify-auth-msg" class="overlay-spotify-auth__message">{message}</div>
  <button
    id="noviy-spotify-auth-button"
    class="overlay-spotify-auth__button"
    type="button"
    onclick={onAuthorize}>Authorize Spotify</button
  >
</div>
