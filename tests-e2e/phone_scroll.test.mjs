// On a phone the page itself scrolls (base/css/main.css, `data-dlux-page-scroll`); on a
// wide screen #mainContent does. Nothing may be wider than the screen, the titlebar stays,
// and what sticks to the top sticks under it.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, locale: 'en-US' };
const TABLET = { ...PHONE, viewport: { width: 820, height: 1180 } };
const WIDE = { viewport: { width: 1280, height: 800 }, locale: 'en-US' };
const LOGS = '/sys/logs/';
const PAGES = [LOGS, '/sys/options/', '/sys/users/', '/sys/reports/', '/sys/backup/', '/sys/sections/', '/accounts/overview/', '/accounts/profile/', '/accounts/profile/?section=devices'];

let browser;

before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

/** What scrolls, and what shows. */
const measure = (page) => page.evaluate(() => {
  const main = document.getElementById('mainContent');
  const root = document.scrollingElement;
  const bar = document.querySelector('.titlebar').getBoundingClientRect();
  return {
    page: root.scrollHeight - root.clientHeight,
    box: main.scrollHeight - main.clientHeight,
    boxScrolls: /auto|scroll/.test(getComputedStyle(main).overflowY),
    sideways: root.scrollWidth - root.clientWidth,
    bar: [Math.round(bar.left), Math.round(bar.top), Math.round(bar.width)],
    at: Math.round(root.scrollTop),
  };
});

const place = (page) => page.evaluate(() => Math.round(window.DluxDom.scroller().scrollTop));
const goTo = (page, top) => page.evaluate((y) => { window.DluxDom.scroller().scrollTop = y; }, top);
const settled = (page) => page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));

function signedIn() {
  let state;
  return async (screen, run, prefs = {}) => {
    if (!state) {
      const first = await loggedInPage(browser);
      state = await first.ctx.storageState();
      await first.ctx.close();
    }
    const ctx = await browser.newContext({ ...screen, storageState: state });
    const page = await ctx.newPage();
    page.setDefaultTimeout(10000);
    const errors = [];
    page.on('pageerror', (error) => errors.push(String(error)));
    try {
      await page.goto(BASE + LOGS, { waitUntil: 'networkidle' });
      await page.evaluate((body) => window.updatePreferences(body), { language: 'en', ...prefs });
      await page.goto(BASE + LOGS, { waitUntil: 'networkidle' });
      await run(page);
      assert.deepEqual(errors, []);
    } finally {
      await ctx.close();
    }
  };
}

describe('the page scrolls on a phone', { concurrency: 1 }, () => {
  let server;
  const on = signedIn();
  before(async () => { server = await startServer({ manyLogs: 60, sidebarFolder: true }); }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  for (const [name, screen, language] of [['phone, en', PHONE, 'en'], ['phone, ar', PHONE, 'ar'], ['tablet, ar', TABLET, 'ar']]) {
    test(`every page, no wider than the screen, with its titlebar (${name})`, () => on(screen, async (page) => {
      for (const address of PAGES) {
        await page.goto(BASE + address, { waitUntil: 'networkidle' });
        await goTo(page, 99999);
        await page.waitForTimeout(100);
        const seen = await measure(page);
        assert.equal(seen.boxScrolls, false, address);
        assert.equal(seen.box, 0, address);
        assert.equal(seen.sideways, 0, `${address} is ${seen.sideways}px too wide`);
        assert.equal(seen.at, seen.page, address);
        assert.deepEqual(seen.bar, [0, 0, screen.viewport.width], address);
      }
    }, { language }));
  }

  test('a wide screen keeps the box, and the page stays still', () => on(WIDE, async (page) => {
    const seen = await measure(page);
    assert.equal(seen.boxScrolls, true);
    assert.ok(seen.box > 200);
    assert.equal(seen.page, 0);
  }));

  test('large text reaches the end of the page', () => on(PHONE, async (page) => {
    await page.evaluate(() => document.documentElement.classList.add('accessibility-large-text'));
    await goTo(page, 99999);
    const seen = await measure(page);
    assert.equal(seen.boxScrolls, false);
    assert.ok(seen.at > 200);
    const end = await page.evaluate(() => {
      const last = document.querySelector('#mainContent .dlux-table-shell').getBoundingClientRect();
      return last.bottom <= window.innerHeight;
    });
    assert.equal(end, true);
  }));

  test('sorting keeps the place, and Back and Forward find theirs', () => on(PHONE, async (page) => {
    await page.evaluate(() => { window.e2eKept = true; });
    await goTo(page, 300);
    await page.evaluate(() => document.querySelector('[data-dlux-table-col="number"] .dlux-table-sort-link').click());
    await page.waitForURL((url) => url.searchParams.has('sort'));
    await settled(page);
    assert.equal(await place(page), 300);
    await page.evaluate(() => Array.from(document.querySelectorAll('[data-dlux-inplace-links] a'))
      .find((link) => link.getAttribute('href') === '/sys/options/').click());
    await page.waitForURL('**/sys/options/');
    await settled(page);
    assert.equal(await place(page), 0);
    await goTo(page, 120);
    await page.waitForTimeout(100);
    await page.goBack();
    await page.waitForURL((url) => url.searchParams.has('sort'));
    await settled(page);
    await page.waitForTimeout(200);
    assert.equal(await place(page), 300);
    await page.goForward();
    await page.waitForURL('**/sys/options/');
    await settled(page);
    await page.waitForTimeout(200);
    assert.ok(Math.abs(await place(page) - 120) <= 1);
    assert.equal(await page.evaluate(() => window.e2eKept === true), true, 'the page was loaded');
  }));

  test('the next page of a long table starts under the tools of the ribbon', () => on(PHONE, async (page) => {
    await page.locator('.dlux-page-next a').scrollIntoViewIfNeeded();
    await page.locator('.dlux-page-next a').click();
    await page.waitForURL((url) => url.searchParams.has('page'));
    await settled(page);
    await page.waitForTimeout(200);
    const [bar, table] = await page.evaluate(() => [
      document.querySelector('.dlux-ribbon-header.is-stuck').getBoundingClientRect().bottom,
      document.querySelector('.dlux-table-shell').getBoundingClientRect().top,
    ]);
    assert.ok(table >= bar - 1 && table < bar + 60, `${table} under ${bar}`);
  }));

  test('a row menu closes when the page scrolls, and opens again', () => on(PHONE, async (page) => {
    await page.setViewportSize({ width: 390, height: 240 });
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    const row = page.locator('[data-dlux-context]').first();
    await row.dispatchEvent('contextmenu', { clientX: 100, clientY: 200, bubbles: true });
    const menu = page.locator('#dluxContextMenu');
    await menu.waitFor({ state: 'visible' });
    await goTo(page, 30);
    await menu.waitFor({ state: 'hidden' });
    await row.dispatchEvent('contextmenu', { clientX: 100, clientY: 300, bubbles: true });
    await menu.waitFor({ state: 'visible' });
  }));

  test('a window keeps the page where it was', () => on(PHONE, async (page) => {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await goTo(page, 200);
    const at = await place(page);
    assert.ok(at > 100);
    await page.evaluate(() => document.querySelector('.dlux-system-settings-tile[data-dlux-settings-step="branding"]').click());
    await page.locator('#universalDynamicModal.show').waitFor();
    await page.waitForTimeout(500);
    assert.equal(await place(page), at);
    await page.keyboard.press('Escape');
    await page.locator('#universalDynamicModal').waitFor({ state: 'hidden' });
    assert.equal(await place(page), at);
  }));

  test('on a tablet the user menu opens where one is, and stays in sight', () => on(TABLET, async (page) => {
    await page.setViewportSize({ width: 820, height: 600 });
    await goTo(page, 400);
    await page.locator('.titlebar .dlux-user-trigger, .titlebar [data-user-hub-toggle]').first().click();
    const card = page.locator('.dlux-user-dropdown-card.show');
    await card.waitFor();
    await page.waitForTimeout(600);
    const box = await card.boundingBox();
    assert.ok(box.y >= 0 && box.y + box.height <= 600, JSON.stringify(box));
  }));

  test('with large text the page stays still behind a dialog', () => on(PHONE, async (page) => {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await page.evaluate(() => {
      document.documentElement.classList.add('accessibility-large-text');
      document.querySelector('.dlux-system-settings-tile[data-dlux-settings-step="branding"]').click();
    });
    await page.locator('#universalDynamicModal.show').waitFor();
    assert.equal(await page.evaluate(() => getComputedStyle(document.body).overflowY), 'hidden');
  }));

  test('a tablet turned on its side stays about where it was', () => on(TABLET, async (page) => {
    await page.setViewportSize({ width: 820, height: 600 });
    await goTo(page, 400);
    await page.waitForTimeout(100);
    await page.setViewportSize({ width: 1180, height: 600 });
    await page.waitForTimeout(400);
    const turned = await measure(page);
    assert.equal(turned.boxScrolls, true);
    assert.ok(await place(page) > 150);
    await page.setViewportSize({ width: 820, height: 600 });
    await page.waitForTimeout(400);
    const back = await place(page);
    assert.ok(back > 300 && back < 500, `back at ${back}`);
  }));

  test('bars keep clear of the notch and the home bar', () => on({ ...PHONE, viewport: { width: 844, height: 390 } }, async (page) => {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets: { left: 47, right: 47, bottom: 21 } });
    for (const language of ['en', 'ar']) {
      await page.evaluate((body) => window.updatePreferences(body), { language });
      await page.goto(BASE + LOGS, { waitUntil: 'networkidle' });
      const seen = await page.evaluate(() => {
        const box = (element) => { const at = element.getBoundingClientRect(); return [at.left, window.innerWidth - at.right]; };
        document.querySelector('.sidebar').classList.remove('collapsed');
        return {
          titlebar: box(document.querySelector('.titlebar')),
          controls: Math.min(...Array.from(document.querySelectorAll('.titlebar button, .titlebar a'))
            .filter((element) => element.getClientRects().length).flatMap(box)),
          main: box(document.getElementById('mainContent')),
          item: Math.min(...box(document.querySelector('.sidebar .list-group-item, .sidebar .accordion-button'))),
          tools: Math.min(...Array.from(document.querySelectorAll('.sidebar-toolbar > *'))
            .filter((element) => element.getClientRects().length).flatMap((element) => [
              ...box(element), window.innerHeight - element.getBoundingClientRect().bottom + 26])),
          sideways: document.scrollingElement.scrollWidth - window.innerWidth,
        };
      });
      assert.deepEqual(seen.titlebar, [0, 0]);
      assert.deepEqual(seen.main, [47, 47]);
      assert.ok(seen.controls >= 47, `a control at ${seen.controls}`);
      assert.ok(seen.item >= 47, `a menu entry at ${seen.item}`);
      assert.ok(seen.tools >= 47, `a menu button at ${seen.tools}`);
      assert.equal(seen.sideways, 0);
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await page.evaluate(() => document.querySelector('.dlux-system-settings-tile[data-dlux-settings-step="branding"]').click());
      await page.locator('#universalDynamicModal.show .dlux-btn-submit').waitFor();
      await page.waitForTimeout(500);
      const dialog = await page.evaluate(() => {
        const at = document.querySelector('#universalDynamicModal .modal-content').getBoundingClientRect();
        return [at.left, window.innerWidth - at.right, window.innerHeight - at.bottom].map(Math.round);
      });
      assert.deepEqual(dialog, [47, 47, 21]);
    }
  }));
});

test('DLUX_PHONE_PAGE_SCROLL = False keeps the box on a phone', async () => {
  const server = await startServer({ manyLogs: 60, environment: { DLUX_E2E_PHONE_BOX: '1' } });
  try {
    await signedIn()(PHONE, async (page) => {
      const seen = await measure(page);
      assert.equal(seen.boxScrolls, true);
      assert.equal(seen.page, 0);
      await goTo(page, 300);
      assert.equal(await place(page), 300);
    });
  } finally {
    await server.stop();
  }
}, { timeout: 120000 });
