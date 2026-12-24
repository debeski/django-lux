// The menu builders offer pages. What DjangoLux is not sure about waits behind a
// switch of its own, like system items and form pages; a request or data never shows.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const MODAL = '#universalDynamicModal';
let server, browser;

before(async () => {
  process.env.DLUX_E2E_MENU_ENTRIES = '1';
  server = await startServer({ configured: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => {
  delete process.env.DLUX_E2E_MENU_ENTRIES;
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function open(page, step, list) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`);
  await page.waitForSelector(`${MODAL} ${list}`, { state: 'attached' });
  await page.waitForTimeout(500);
}

test('a menu saved by 1.18 draws its pages, and the builder marks the rest', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    const drawn = await page.locator('a[href^="/samples/"]').evaluateAll(
      (links) => [...new Set(links.map((link) => link.getAttribute('href')))].sort());
    assert.deepEqual(drawn, ['/samples/page/', '/samples/unsure/']);
    await open(page, 'sidebar', '[data-builder-selected-tree]');
    const tree = page.locator(`${MODAL} [data-builder-selected-tree]`);
    const marked = await tree.locator('.is-item:has([data-builder-not-shown])').evaluateAll(
      (rows) => rows.map((row) => row.dataset.entryId));
    assert.deepEqual(marked, ['sample_data', 'sample_move', 'sample_gone']);
    await tree.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SHOTS}menu-entries-not-shown.png` });
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

for (const [step, list, toggle] of [
  ['sidebar', '[data-builder-available-list]', '[data-builder-unsure-toggle]'],
  ['navbar', '[data-navbar-route-list]', '[data-navbar-unsure-toggle]'],
]) {
  test(`${step}: an uncertain entry waits behind its switch`, async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await open(page, step, list);
      if (step === 'sidebar') await page.click(`${MODAL} [data-action-id="remove-all"], ${MODAL} button:has-text("Remove All")`);
      const offered = () => page.locator(`${MODAL} ${list}`).evaluate((node) => node.textContent.toLowerCase());
      let text = await offered();
      assert.match(text, /sample page/);
      assert.doesNotMatch(text, /sample unsure|sample data|sample move/);
      const box = page.locator(`${MODAL} ${toggle}`);
      await box.evaluate((node) => { node.checked = true; node.dispatchEvent(new Event('change', { bubbles: true })); });
      text = await offered();
      assert.match(text, /sample unsure/);
      assert.doesNotMatch(text, /sample data|sample move/);
      await box.scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${SHOTS}menu-entries-${step}.png` });
      await box.evaluate((node) => { node.checked = false; node.dispatchEvent(new Event('change', { bubbles: true })); });
      assert.doesNotMatch(await offered(), /sample unsure/);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}
