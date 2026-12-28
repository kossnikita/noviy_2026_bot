<script lang="ts">
  import type { SlotWinToastState } from '../overlay/types';

  let { visible, notification }: SlotWinToastState = $props();

  const toastClass = $derived(
    notification === null
      ? 'slot-win-toast'
      : visible
        ? 'slot-win-toast slot-win-toast--visible'
        : 'slot-win-toast slot-win-toast--hidden',
  );
  const winnerText = $derived(notification ? `🏆 ${notification.winnerName}` : '');
  const prizeText = $derived(notification ? `Приз: ${notification.prizeTitle}` : '');
</script>

<div id="slotWinToast" class={toastClass}>
  <div class="slot-win-toast__icon">🎰</div>
  <div class="slot-win-toast__content">
    <div class="slot-win-toast__title">Победа в слотах!</div>
    <div class="slot-win-toast__winner" id="slotWinWinner">{winnerText}</div>
    <div class="slot-win-toast__prize" id="slotWinPrize">{prizeText}</div>
  </div>
</div>
