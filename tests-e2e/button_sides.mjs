// Where a page's buttons sit: at the start, the end, the middle or across the row.

/** Runs in the page. Every box that holds only buttons, with its side on its line. */
export const measureButtons = () => {
  // The choices of a setting on Options are no actions: they start under their label.
  const BUTTON = ':is(button, a.btn, input[type=submit], .btn):not(.dlux-density-option, .dlux-theme-choice, .dlux-pin-toggle, .dlux-pin__grip)';
  const shown = (el) => {
    const box = el.getBoundingClientRect();
    return box.width > 1 && box.height > 1 && el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  };
  const buttonsOf = (el) => (el.matches(BUTTON) ? [el] : [...el.querySelectorAll(BUTTON)].filter(shown));
  const onlyButtons = (el) => {
    if (el.matches(BUTTON)) return true;
    if (!buttonsOf(el).length || el.querySelector('input:not([type=hidden]):not([type=submit]), select, textarea')) return false;
    const texts = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let text = texts.nextNode(); text; text = texts.nextNode()) {
      const parent = text.parentElement;
      if (text.textContent.trim() && !parent.closest(`${BUTTON}, script, style`) && shown(parent)) return false;
    }
    return true;
  };
  const name = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}${[...el.classList].slice(0, 4).map((c) => `.${c}`).join('')}`;
  const found = [];
  for (const row of document.querySelectorAll('body *')) {
    if (!row.children.length || !shown(row) || row.closest('.btn-group, .nav, .pagination, .dropdown-menu, .sidebar, table')) continue;
    const style = getComputedStyle(row);
    const box = row.getBoundingClientRect();
    const left = box.left + parseFloat(style.paddingLeft) + parseFloat(style.borderLeftWidth);
    const right = box.right - parseFloat(style.paddingRight) - parseFloat(style.borderRightWidth);
    const items = [...row.children].filter((el) => shown(el) && !['absolute', 'fixed'].includes(getComputedStyle(el).position));
    // A row of nothing but buttons is judged as one group, in the row around it.
    if (items.length > 1 && items.every(onlyButtons)) continue;
    for (const item of items.filter((el) => onlyButtons(el) && !el.matches('.nav'))) {
      const boxes = buttonsOf(item).map((el) => el.getBoundingClientRect());
      const top = Math.min(...boxes.map((b) => b.top));
      const bottom = Math.max(...boxes.map((b) => b.bottom));
      const beside = items.some((el) => {
        const other = el.getBoundingClientRect();
        return el !== item && other.top < bottom - 2 && other.bottom > top + 2;
      });
      // A group that wraps is judged by its last line.
      const lastTop = Math.max(...boxes.map((b) => b.top));
      const line = boxes.filter((b) => Math.abs(b.top - lastTop) < 6);
      const before = Math.min(...line.map((b) => b.left)) - left;
      const after = right - Math.max(...line.map((b) => b.right));
      const [start, end] = style.direction === 'rtl' ? [after, before] : [before, after];
      item.dataset.buttonSide ||= String(window.buttonSideCount = (window.buttonSideCount || 0) + 1);
      found.push({
        id: item.dataset.buttonSide,
        where: `${name(row)} > ${name(item)}`,
        text: buttonsOf(item).map((el) => (el.innerText || el.title || el.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ')).join(' | ').slice(0, 80),
        tile: style.display === 'grid' && item.matches(BUTTON),
        beside,
        side: start <= 6 && end <= 6 ? 'full' : Math.abs(start - end) <= 8 ? 'centre' : end < start ? 'end' : 'start',
      });
    }
  }
  return found;
};

/** Buttons at the end on a desktop that drop to the start on a phone, on a line of their own. */
export async function movedButtons(page, { wide = 1280, phone = 390 } = {}) {
  const at = async (width, height) => {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(350);
    return page.evaluate(measureButtons);
  };
  const before = new Map((await at(wide, 900)).map((row) => [row.id, row]));
  const after = await at(phone, 844);
  // A tile in a grid takes the next free cell; it has no side to keep.
  return {
    measured: after.length,
    moved: after.filter((row) => row.side === 'start' && !row.beside && !row.tile && before.get(row.id)?.side === 'end')
      .map((row) => `${row.where} "${row.text}"`),
  };
}
