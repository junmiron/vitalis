export function announce(message: string): void {
  const region = document.getElementById('app-status');
  if (!region) return;
  region.textContent = '';
  requestAnimationFrame(() => {
    region.textContent = message;
  });
}
