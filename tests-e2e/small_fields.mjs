// Safari on iPhone zooms the page into a field under 16 px when it gets the focus,
// and stays zoomed. Lists every such field on the page, hidden ones included.

const TYPED = ['input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=range])'
  + ':not([type=color]):not([type=file]):not([type=button]):not([type=submit]):not([type=reset]):not([type=image])',
'select', 'textarea', '[contenteditable=""]', '[contenteditable=true]'].join(',');

export async function smallFields(page) {
  return page.evaluate((selector) => {
    const fields = [...document.querySelectorAll(selector)];
    const name = (el) => {
      const own = `${el.localName}${el.id ? `#${el.id}` : ''}.${[...el.classList].join('.')}`;
      const box = el.parentElement.closest('[class]');
      return `${box ? `.${box.classList[0]} > ` : ''}${own} (${el.name || el.type || ''})`;
    };
    const small = fields
      .map((el) => [name(el), parseFloat(getComputedStyle(el).fontSize)])
      .filter(([, size]) => size < 16)
      .map(([label, size]) => `${Math.round(size * 100) / 100}px ${label}`);
    return { measured: fields.length, small: [...new Set(small)] };
  }, TYPED);
}
