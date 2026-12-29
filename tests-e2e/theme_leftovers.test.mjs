// What a theme leaves behind: its colours stop when the reader switches away, the line beside the
// sidebar is the theme's own on the side of the page, and a table keeps its corners on a phone.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { THEMES } from './routes.mjs';

let server;
let browser;
let session;
before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  session = await loggedInPage(browser);
  await session.page.setViewportSize({ width: 1366, height: 900 });
});
after(async () => { await browser?.close(); await server?.stop(); });

const speak = (page, language) => page.evaluate(async (value) => {
  await fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name=csrf-token]').content },
    body: JSON.stringify({ language: value }),
  });
}, language);
const wear = (page, theme) => page.evaluate(async (name) => {
  await window.dluxLoadThemeStylesheet(name);
  const root = document.documentElement;
  for (const cls of [...root.classList]) if (cls.startsWith('theme-')) root.classList.remove(cls);
  root.classList.add(`theme-${name}`);
}, theme);

test('an accent badge looks the same in Light before and after another theme was tried', async () => {
  const { page } = session;
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  const badge = () => page.evaluate(() => {
    const sample = document.createElement('span');
    sample.className = 'badge bg-primary';
    document.body.append(sample);
    const { backgroundColor, color } = getComputedStyle(sample);
    sample.remove();
    return `${color} on ${backgroundColor}`;
  });
  await wear(page, 'light');
  const first = await badge();
  for (const theme of THEMES.filter((name) => name !== 'light')) {
    await wear(page, theme);
    await wear(page, 'light');
    assert.equal(await badge(), first, `after ${theme}`);
  }
});

for (const lang of ['ar', 'en']) {
  test(`the sidebar has one line, towards the page, in the colour of the theme (${lang})`, async () => {
    const { page } = session;
    await speak(page, lang);
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    assert.equal(await page.evaluate(() => document.documentElement.dir), lang === 'ar' ? 'rtl' : 'ltr');
    const seen = new Set();
    for (const theme of THEMES) {
      await wear(page, theme);
      const edge = await page.evaluate(() => {
        const style = getComputedStyle(document.querySelector('#sidebar'));
        return { outer: style.borderInlineStartWidth, inner: style.borderInlineEndWidth, colour: style.borderInlineEndColor };
      });
      assert.deepEqual([edge.outer, edge.inner], ['0px', '1px'], theme);
      seen.add(edge.colour);
    }
    assert.ok(seen.size >= 10, `the themes share the colours ${[...seen]}`);
  });
}

test('a table keeps the corners chosen in Table edges on narrow screens', async () => {
  const { page } = session;
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  const corners = () => page.evaluate(() => ['curved', 'half_rounded', 'normal'].map((edges) => {
    document.body.dataset.dluxTableEdges = edges;
    return getComputedStyle(document.querySelector('.dlux-table-shell')).borderRadius;
  }));
  const wide = await corners();
  assert.equal(new Set(wide).size, 3);
  // A phone draws them in its own scale (base/css/main.css).
  const inScale = (values, scale) => values.map((value) => value.split(' ').map((side) => `${Math.round(parseFloat(side) * scale * 100) / 100}px`).join(' '));
  for (const [width, scale] of [[991, 1], [390, 0.9]]) {
    await page.setViewportSize({ width, height: 800 });
    assert.deepEqual(await corners(), inScale(wide, scale), `${width}px`);
  }
});
