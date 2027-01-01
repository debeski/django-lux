// The always-visible titlebar search becomes the standard icon interaction on
// mobile. Its field opens below the titlebar, where it cannot crowd the brand or
// action buttons.
//
// Run: node --test --test-concurrency=1 tests-e2e/global_search_responsive.test.mjs

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;

before(async () => {
  server = await startServer({ configured: true, searchMode: 'always' });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

/** A phone keeps the search icon in the titlebar rail, which is closed at first. */
async function openRail(page) {
  assert.equal(await page.locator('[data-global-search-toggle]').isVisible(), false, 'the closed rail hides its actions');
  await page.locator('[data-dlux-titlebar-rail-toggle]').click();
  await page.locator('[data-global-search-toggle]').waitFor({ state: 'visible' });
}

describe('responsive always-visible global search', { concurrency: 1 }, () => {
  test('desktop keeps the configured field in the titlebar', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width: 1024, height: 900 });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      const layout = await page.evaluate(() => {
        const root = document.querySelector('[data-global-search]');
        const titlebar = document.querySelector('.titlebar').getBoundingClientRect();
        const box = root.querySelector('.dlux-global-search__box').getBoundingClientRect();
        const toggle = root.querySelector('[data-global-search-toggle]');
        return {
          mode: root.dataset.globalSearchMode,
          toggleVisible: toggle.offsetParent !== null,
          boxVisible: box.width > 0 && box.height > 0,
          boxInsideTitlebar: box.top >= titlebar.top && box.bottom <= titlebar.bottom,
        };
      });
      assert.equal(layout.mode, 'always');
      assert.equal(layout.toggleVisible, false);
      assert.equal(layout.boxVisible, true);
      assert.equal(layout.boxInsideTitlebar, true);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('mobile starts as an icon and opens the field below the titlebar', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      const toggle = page.locator('[data-global-search-toggle]');
      const box = page.locator('.dlux-global-search__box');
      await openRail(page);
      assert.equal(await box.isVisible(), false);

      await toggle.click();
      const layout = await page.evaluate(() => {
        const titlebar = document.querySelector('.titlebar').getBoundingClientRect();
        const boxRect = document.querySelector('.dlux-global-search__box').getBoundingClientRect();
        return {
          visible: boxRect.width > 0 && boxRect.height > 0,
          belowTitlebar: boxRect.top >= titlebar.bottom,
          withinViewport: boxRect.left >= 0 && boxRect.right <= window.innerWidth,
        };
      });
      assert.equal(layout.visible, true);
      assert.equal(layout.belowTitlebar, true);
      assert.equal(layout.withinViewport, true);

      const input = page.locator('[data-global-search-input]');
      const results = page.locator('[data-global-search-results]');
      await input.fill('options');
      await results.waitFor({ state: 'visible' });
      const resultLayout = await page.evaluate(() => {
        const field = document.querySelector('.dlux-global-search__box').getBoundingClientRect();
        const resultsBox = document.querySelector('[data-global-search-results]').getBoundingClientRect();
        return {
          belowField: resultsBox.top >= field.bottom,
          withinViewport: resultsBox.left >= 0 && resultsBox.right <= window.innerWidth,
        };
      });
      assert.equal(resultLayout.belowField, true);
      assert.equal(resultLayout.withinViewport, true);

      await input.fill('');
      await page.mouse.click(10, 300);
      assert.equal(await box.isVisible(), false, 'outside click did not restore the mobile icon');
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('a long list of results ends on the screen, with the button in its last line', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      const items = Array.from({ length: 15 }, (_, number) => ({ label: `Result ${number}`, url: '/sys/logs/', mode: 'link' }));
      await page.route('**/search/**', (route) => (route.request().resourceType() === 'fetch'
        ? route.fulfill({ json: { groups: [{ type: 'pages', items }], note: '' } }) : route.continue()));
      for (const [width, height] of [[390, 780], [390, 400], [320, 568]]) {
        await page.setViewportSize({ width, height });
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
        await openRail(page);
        await page.locator('[data-global-search-toggle]').click();
        await page.locator('[data-global-search-input]').fill('result');
        await page.locator('.dlux-global-search__item').nth(14).waitFor({ state: 'attached' });
        const ends = (selector) => page.locator(selector).last().evaluate((one) => one.getBoundingClientRect().bottom);
        assert.ok(await ends('.dlux-global-search__foot') <= height, `${width}x${height}: ends at ${await ends('.dlux-global-search__foot')}`);
        await page.locator('.dlux-global-search__item').last().scrollIntoViewIfNeeded();
        const [last, foot] = await page.evaluate(() => ['.dlux-global-search__item:last-child', '.dlux-global-search__foot']
          .map((selector) => Array.from(document.querySelectorAll(selector)).at(-1).getBoundingClientRect()));
        assert.ok(last.bottom <= foot.top + 1, `${width}x${height}: the last result`);
        await page.locator('.dlux-global-search__foot .dlux-search-match').click();
      }
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('one search at a time, and the newest text next', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width: 1024, height: 900 });
      const asked = [];
      let busy = 0, most = 0;
      await page.route('**/search/?**', async (route) => {
        const text = new URL(route.request().url()).searchParams.get('q');
        const match = new URL(route.request().url()).searchParams.get('match');
        asked.push(`${text} ${match}`);
        busy += 1;
        most = Math.max(most, busy);
        await new Promise((done) => { setTimeout(done, 900); });
        busy -= 1;
        await route.fulfill({ json: { groups: [{ type: 'data', items: [{ label: `Found ${text}`, url: '/sys/logs/', mode: 'link' }] }], note: '' } }).catch(() => {});
      });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await page.evaluate(() => {
        window.e2eShown = [];
        const list = document.querySelector('[data-global-search-list]');
        new MutationObserver(() => {
          const label = list.querySelector('.dlux-global-search__item-label, .dlux-global-search__empty');
          if (label && window.e2eShown.at(-1) !== label.textContent) window.e2eShown.push(label.textContent);
        }).observe(list, { childList: true, subtree: true });
      });
      const input = page.locator('[data-global-search-input]');
      const found = (text) => page.waitForFunction((label) => document.querySelector('.dlux-global-search__item-label')?.textContent === label, `Found ${text}`, { timeout: 10000 });
      await input.pressSequentially('north press volume two', { delay: 230 });
      await found('north press volume two');
      assert.equal(most, 1);
      assert.ok(asked.length <= 8, String(asked));
      // The choice is remembered, and another test may have left either.
      const kind = asked.at(-1).split(' ').at(-1);
      const other = { words: 'exact', exact: 'words' }[kind];
      assert.equal(asked.at(-1), `north press volume two ${kind}`);
      assert.deepEqual(await page.evaluate(() => window.e2eShown), ['Found north press volume two']);

      // Back to the text under way: it is asked once.
      asked.length = 0;
      await input.fill('tide');
      await page.waitForTimeout(300);
      await input.fill('tides');
      await page.waitForTimeout(300);
      await input.fill('tide');
      await found('tide');
      await page.waitForTimeout(1200);
      assert.deepEqual(asked, [`tide ${kind}`]);

      // The other kind of search for the same text is another search.
      asked.length = 0;
      await input.fill('wind');
      await page.waitForTimeout(300);
      await page.click('[data-global-search-match]');
      await found('wind');
      assert.deepEqual(asked, [`wind ${kind}`, `wind ${other}`]);

      // Closed meanwhile: nothing comes back, and nothing more is asked.
      asked.length = 0;
      await input.fill('harbour');
      await page.waitForTimeout(300);
      await input.fill('harbours');
      await page.waitForTimeout(300);
      await page.mouse.click(600, 700);
      await page.waitForTimeout(1500);
      assert.deepEqual(asked, [`harbour ${other}`]);
      assert.equal(await page.locator('[data-global-search-results]').isVisible(), false);

      // Enter opens what the arrows chose.
      await input.fill('winds');
      await found('winds');
      await input.press('ArrowDown');
      await Promise.all([page.waitForURL('**/sys/logs/'), input.press('Enter')]);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('a search that fails or never gets an answer does not stop the next one', async () => {
    const { ctx, page } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width: 1024, height: 900 });
      const asked = [];
      await page.route('**/search/?**', (route) => {
        asked.push({ text: new URL(route.request().url()).searchParams.get('q'), at: Date.now() });
        if (asked.length === 1) return null;
        if (asked.length === 3) return route.abort();
        return route.fulfill({ json: { groups: [], note: '' } });
      });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      const input = page.locator('[data-global-search-input]');
      const nothing = page.locator('.dlux-global-search__empty');
      // The first one is lost: the newest text is asked for about five seconds after it.
      for (const text of ['no', 'nor', 'nort']) {
        await input.fill(text);
        await page.waitForTimeout(600);
      }
      assert.deepEqual(asked.map(({ text }) => text), ['no']);
      await nothing.waitFor({ timeout: 8000 });
      assert.deepEqual(asked.map(({ text }) => text), ['no', 'nort']);
      const waited = asked[1].at - asked[0].at;
      assert.ok(waited > 4000 && waited < 7000, `${waited} ms`);
      // And one that fails.
      await input.fill('north');
      await nothing.waitFor({ state: 'hidden' });
      await input.fill('northe');
      await nothing.waitFor();
      assert.equal(asked.length, 4);
      await page.unrouteAll({ behavior: 'ignoreErrors' });
    } finally { await ctx.close(); }
  });

  test('a slow search is waited for while no other text waits', async () => {
    const { ctx, page } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width: 1024, height: 900 });
      const asked = [];
      await page.route('**/search/?**', async (route) => {
        asked.push(new URL(route.request().url()).searchParams.get('q'));
        await new Promise((done) => { setTimeout(done, 7000); });
        await route.fulfill({ json: { groups: [], note: '' } }).catch(() => {});
      });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      const input = page.locator('[data-global-search-input]');
      for (const text of ['harbour', 'harbours', 'harbour']) {
        await input.fill(text);
        await page.waitForTimeout(300);
      }
      await page.locator('.dlux-global-search__empty').waitFor({ timeout: 10000 });
      assert.deepEqual(asked, ['harbour']);
    } finally { await ctx.close(); }
  });

  test('resizing an open desktop field to mobile restores the icon', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width: 1024, height: 900 });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await page.locator('[data-global-search-input]').focus();
      assert.equal(
        await page.locator('[data-global-search]').evaluate((root) => root.classList.contains('dlux-global-search--open')),
        true,
      );

      await page.setViewportSize({ width: 390, height: 844 });
      await page.waitForTimeout(250);
      await openRail(page);
      assert.equal(await page.locator('.dlux-global-search__box').isVisible(), false);

      await page.setViewportSize({ width: 1024, height: 900 });
      assert.equal(await page.locator('[data-global-search-toggle]').isVisible(), false);
      assert.equal(await page.locator('.dlux-global-search__box').isVisible(), true);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
});
