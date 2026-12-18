// Runs in the page: buttons and badges that stay white in a dark theme, painted with a plain colour or a
// gradient. `page.evaluate(whiteBoxes)`, or with a selector to stay inside it. The accent of a theme may be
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
  const colours = (value) => [...value.matchAll(/(rgba?|color)\((?:srgb )?([^()]+)\)/g)].map(([, kind, parts]) => {
    const [red, green, blue, alpha = 1] = parts.split(/[ ,/]+/).filter(Boolean).map(Number);
    return [red, green, blue].map((part) => (kind === 'color' ? part * 255 : part)).concat(alpha);
  });
  const white = ([red, green, blue, alpha]) => alpha > 0.5 && Math.min(red, green, blue) > 200;
  return [...document.querySelectorAll(`${within} :is(.btn, .badge)`)].filter((box) => {
    if (!box.checkVisibility() || box.matches(`${status},.btn-primary`)) return false;
    const { backgroundColor, backgroundImage } = getComputedStyle(box);
    const stops = colours(backgroundImage);
    // A solid gradient hides the plain colour; through a see-through one the plain colour shows.
    if (stops.length && stops.every(([, , , alpha]) => alpha > 0.5)) return stops.every(white);
    return backgroundColor !== accent && colours(backgroundColor).some(white);
  }).map((box) => `white box: ${(box.textContent.trim() || box.getAttribute('aria-label') || '').slice(0, 30)} (${box.className})`);
}
