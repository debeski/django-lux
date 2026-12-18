// Runs in the page: buttons and badges that stay white in a dark theme.
// `page.evaluate(whiteBoxes)`, or with a selector to stay inside it. The accent of a theme may be
// light, and the pale green, yellow and red of a status badge are meant.
export function whiteBoxes(within = 'body') {
  const root = document.documentElement;
  if (getComputedStyle(root).colorScheme !== 'dark') return [];
  const probe = document.createElement('i');
  probe.style.setProperty('color', 'var(--primal)');
  root.append(probe);
  const accent = getComputedStyle(probe).color;
  probe.remove();
  const status = ['success', 'warning', 'danger', 'info', 'primary'].map((name) => `.bg-${name}-subtle`).join(',');
  return [...document.querySelectorAll(`${within} :is(.btn, .badge)`)].filter((box) => {
    const fill = getComputedStyle(box).backgroundColor;
    const [red, green, blue, alpha = 1] = (fill.match(/^rgba?\((.+)\)$/)?.[1] || '0 0 0').split(/[ ,/]+/).map(Number);
    return box.checkVisibility() && alpha > 0.5 && Math.min(red, green, blue) > 200 && fill !== accent && !box.matches(status);
  }).map((box) => `white box: ${(box.textContent.trim() || box.getAttribute('aria-label') || '').slice(0, 30)} (${box.className})`);
}
