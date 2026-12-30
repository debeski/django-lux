// What the tests of pages reached in place share: what still runs, and the page part as text.

/** Counts the listeners on the document and window, and the intervals, that are still on. */
export function countWhatRuns() {
  const live = new Set();
  const intervals = new Set();
  [document, window].forEach((target) => {
    const add = target.addEventListener;
    const remove = target.removeEventListener;
    target.addEventListener = function (type, listener, options) {
      const capture = typeof options === 'object' && options ? !!options.capture : !!options;
      const known = Array.from(live).some((e) => e.target === target && e.type === type && e.listener === listener && e.capture === capture);
      if (listener && !known) {
        const item = { target, type, listener, capture };
        live.add(item);
        options?.signal?.addEventListener('abort', () => live.delete(item));
        if (options?.once) add.call(target, type, () => live.delete(item), { capture, once: true });
      }
      return add.call(target, type, listener, options);
    };
    target.removeEventListener = function (type, listener, options) {
      const capture = typeof options === 'object' && options ? !!options.capture : !!options;
      live.forEach((e) => {
        if (e.target === target && e.type === type && e.listener === listener && e.capture === capture) live.delete(e);
      });
      return remove.call(target, type, listener, options);
    };
  });
  const { setInterval, clearInterval, clearTimeout } = window;
  window.setInterval = (...args) => { const id = setInterval(...args); intervals.add(id); return id; };
  window.clearInterval = (id) => { intervals.delete(id); clearInterval(id); };
  window.clearTimeout = (id) => { intervals.delete(id); clearTimeout(id); };
  window.e2eRunning = () => ({
    listeners: Array.from(live, (e) => `${e.target === window ? 'window' : 'document'} ${e.type}`).sort(),
    intervals: intervals.size,
  });
}

/** The page part as it stands, without what differs between any two loads. */
export const content = (page) => page.evaluate(() => {
  const copy = document.getElementById('mainContent').cloneNode(true);
  copy.querySelectorAll('script').forEach((e) => e.remove());
  copy.querySelectorAll('[name="csrfmiddlewaretoken"]').forEach((e) => e.setAttribute('value', ''));
  copy.querySelectorAll('[data-csrf]').forEach((e) => e.setAttribute('data-csrf', ''));
  copy.querySelectorAll('.dlux-flash-container').forEach((e) => e.remove());
  // The history trail names the pages visited, so it differs by design.
  copy.querySelectorAll('[data-navbar-trail]').forEach((e) => { e.textContent = String(e.children.length > 0); });
  copy.removeAttribute('tabindex');
  const walk = (element, depth, lines) => {
    const attrs = Array.from(element.attributes)
      .filter((a) => a.name !== 'nonce')
      // A signed token holds the time it was made, and a session's end moves with every request.
      .map((a) => `${a.name}="${a.value.replace(/token=[\w.:%-]+/, 'token').replace(/\s+/g, ' ').trim()}"`).sort().join(' ');
    lines.push(`${' '.repeat(depth)}<${element.localName} ${attrs}>`);
    element.childNodes.forEach((node) => {
      if (node.nodeType === 1) walk(node, depth + 1, lines);
      else if (node.nodeType === 3 && node.nodeValue.trim()) lines.push(`${' '.repeat(depth + 1)}${node.nodeValue.trim().replace(/\s+/g, ' ').replace(/\d\d:\d\d(:\d\d)?/g, 'time').replace(/^(Just now|الآن)$|\d+ (minutes?|دقيقة|دقائق)/g, 'minutes')}`);
    });
    return lines;
  };
  return walk(copy, 0, []);
});

export function difference(own, other) {
  const lines = [];
  for (let i = 0; i < Math.max(own.length, other.length) && lines.length < 12; i += 1) {
    if (own[i] !== other[i]) lines.push(`load:     ${own[i]}`, `in place: ${other[i]}`);
  }
  return lines;
}
