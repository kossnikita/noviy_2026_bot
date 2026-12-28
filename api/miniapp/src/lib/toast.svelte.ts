class ToastState {
  message = $state<string | null>(null);
  private timer: ReturnType<typeof setTimeout> | null = null;

  show(message: string): void {
    this.message = message;
    if (this.timer) {
      clearTimeout(this.timer);
    }
    this.timer = setTimeout(() => {
      this.message = null;
      this.timer = null;
    }, 2500);
  }
}

export const toast = new ToastState();
