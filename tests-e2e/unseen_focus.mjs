// Elements that take the keyboard focus while nobody can see them: a closed menu
// hidden with opacity, or a collapsed panel that only clips its content.

/** Press Tab through the whole page; list each stop that is not drawn. */
export async function unseenFocus(page, limit = 400) {
  await page.evaluate(() => { document.activeElement?.blur?.(); window.scrollTo(0, 0); });
  const unseen = new Set();
  let stops = 0;
  let first = null;
  for (let press = 0; press < limit; press += 1) {
    await page.keyboard.press('Tab');
    await page.waitForTimeout(15);
    const stop = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      el.dataset.focusStop ||= String(Math.random());
      const name = `${el.localName}${el.id ? `#${el.id}` : ''}.${[...el.classList].slice(0, 3).join('.')} "${(el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 30)}"`;
      let box = el.getBoundingClientRect();
      let { left, top, right, bottom } = box;
      let faint = false;
      for (let node = el; node && node !== document.documentElement; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (parseFloat(style.opacity) < 0.05) faint = true;
        if (node !== el && style.overflow !== 'visible') {
          const clip = node.getBoundingClientRect();
          left = Math.max(left, clip.left); right = Math.min(right, clip.right);
          top = Math.max(top, clip.top); bottom = Math.min(bottom, clip.bottom);
        }
        if (style.position === 'fixed') break;
      }
      const owner = el.closest('[id][class], nav, header, aside')?.id || '';
      return { key: el.dataset.focusStop, name: `${owner ? `#${owner} > ` : ''}${name}`, unseen: faint || right - left < 1 || bottom - top < 1 };
    });
    if (!stop) continue;
    if (first === null) first = stop.key;
    else if (stop.key === first) break;
    stops += 1;
    if (stop.unseen) unseen.add(stop.name);
  }
  return { stops, unseen: [...unseen] };
}
