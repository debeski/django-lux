// A project's own pages in place: marked with dlux.inplace.inplace_page, one of them with
// a number in its address. `window.e2eKept` is lost with a page load.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;

before(async () => {
  server = await startServer({ environment: { DLUX_E2E_PROJECT_PAGES: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function shop(run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/shop/`, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.e2eKept = true; });
    await run(page);
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
}

const shown = (page, name) => page.locator(`[data-e2e-shop="${name}"]`).waitFor();
const kept = (page) => page.evaluate(() => window.e2eKept === true);
const counts = async (page) => {
  const read = () => page.evaluate(() => Number(document.querySelector('[data-e2e-counter]').textContent));
  const first = await read();
  await page.waitForTimeout(300);
  return await read() > first;
};
const go = (page, address) => page.locator(`#mainContent a[href="${address}"]`).first().click();

test('list, item, list and Options, with the page script alive on each', () => shop(async (page) => {
  assert.equal(await counts(page), true);
  await go(page, '/shop/7/');
  await shown(page, '7');
  assert.equal(new URL(page.url()).pathname, '/shop/7/');
  assert.match(await page.title(), /Shop 7/);
  assert.equal(await counts(page), true);
  assert.equal(await page.evaluate(() => window.e2eRunning), 1);
  await go(page, '/shop/8/');
  await shown(page, '8');
  await go(page, '/sys/options/');
  await page.locator('#dluxOptionsGrid').waitFor();
  assert.equal(await page.evaluate(() => window.e2eRunning), 0);
  await page.goBack();
  await shown(page, '8');
  assert.equal(await counts(page), true);
  await page.goBack();
  await shown(page, '7');
  assert.equal(await page.evaluate(() => window.e2eRunning), 1);
  assert.equal(await kept(page), true);
}));

test('a page that is not marked loads', () => shop(async (page) => {
  const asked = [];
  page.on('request', (request) => { if (new URL(request.url()).pathname === '/shop/plain/') asked.push(request.resourceType()); });
  await go(page, '/shop/plain/');
  await page.waitForURL('**/shop/plain/');
  await page.waitForLoadState('networkidle');
  assert.equal(await kept(page), false);
  assert.deepEqual(asked, ['document']);
}));

test('an unsaved note asks for a load', () => shop(async (page) => {
  await page.fill('[data-e2e-note]', 'not saved');
  await go(page, '/shop/7/');
  await shown(page, '7');
  await page.waitForLoadState('networkidle');
  assert.equal(await kept(page), false);
}));

test('an address with Arabic letters', () => shop(async (page) => {
  await page.locator('#mainContent a', { hasText: 'Arabic' }).click();
  await shown(page, '3');
  assert.equal(await kept(page), true);
}));

test('every place is found again: after an anchor, after a reload, on a phone and on a wide screen', async () => {
  for (const width of [390, 1280]) {
    await shop(async (page) => {
      await page.setViewportSize({ width, height: 700 });
      const place = () => page.evaluate(() => Math.round(window.DluxDom.scroller().scrollTop));
      const goTo = async (top) => {
        await page.evaluate((y) => { window.DluxDom.scroller().scrollTop = y; }, top);
        await page.waitForTimeout(100);
      };
      const near = async (top, what) => {
        await page.waitForTimeout(400);
        const at = await place();
        assert.ok(Math.abs(at - top) <= 2, `${what} at ${width}px: ${at}, not ${top}`);
      };
      await goTo(500);
      await page.evaluate(() => document.querySelector('#mainContent a[href="/shop/7/"]').click());
      await shown(page, '7');
      await goTo(300);
      await page.evaluate(() => document.querySelector('#mainContent a[href="#end"]').click());
      await page.waitForTimeout(100);
      const end = await place();
      assert.ok(end > 600);
      await page.goBack();
      await near(300, 'back from the anchor');
      await page.goForward();
      await near(end, 'forward to the anchor');
      await page.goBack();
      await near(300, 'back again');
      await page.reload({ waitUntil: 'networkidle' });
      await page.goBack();
      await shown(page, 'list');
      await near(500, 'back after a reload');
    });
  }
});
