// Lists and tabs on a phone: the message of an empty table shows whole, a header
// cell is one large sort link, and the Options tabs keep their names.

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, locale: 'en-US' };

let browser;
let server;
let ctx;
let page;

before(async () => {
  browser = await chromium.launch();
  server = await startServer({ everyOption: true, optionsStyle: 'tabs' });
  const desktop = await loggedInPage(browser);
  const storageState = await desktop.ctx.storageState();
  await desktop.ctx.close();
  ctx = await browser.newContext({ ...PHONE, storageState });
  page = await ctx.newPage();
  page.setDefaultTimeout(10000);
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (server) await server.stop();
  if (browser) await browser.close();
});

async function open(url) {
  await page.goto(`${BASE}${url}`, { waitUntil: 'load' });
  await page.waitForTimeout(400);
}

async function useLanguage(language) {
  await open('/sys/options/');
  const status = await page.evaluate(async (value) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language: value }),
  })).status, language);
  assert.equal(status, 200);
}

for (const language of ['en', 'ar']) {
  describe(`On a phone, ${language}`, { concurrency: 1 }, () => {
    before(() => useLanguage(language));

    test('an empty table shows its whole message', async () => {
      for (const url of ['/sys/users/?keyword=zzzzqq', '/sys/logs/?keyword=zzzzqq']) {
        await open(url);
        const seen = () => page.evaluate(() => {
          const scroll = document.querySelector('.dlux-table-scroll');
          const view = scroll.getBoundingClientRect();
          const text = document.querySelector('.dlux-table-empty-state__copy').getBoundingClientRect();
          return { wide: scroll.scrollWidth > scroll.clientWidth, inside: text.left >= view.left && text.right <= view.right, text: [text.left, text.right], view: [view.left, view.right] };
        });
        const atRest = await seen();
        assert.ok(atRest.wide, `${url}: the table should be wider than the phone`);
        assert.ok(atRest.inside, `${url}: ${JSON.stringify(atRest)}`);
        await page.locator('.dlux-table-scroll').evaluate((el) => { el.scrollLeft = getComputedStyle(el).direction === 'rtl' ? -200 : 200; });
        const scrolled = await seen();
        assert.ok(scrolled.inside, `${url}, scrolled: ${JSON.stringify(scrolled)}`);
      }
    });

    test('a whole header cell is its sort link', async () => {
      await open('/sys/users/');
      const cell = page.locator('.dlux-data-table th:has(.dlux-table-sort-link)').first();
      const box = await cell.boundingBox();
      assert.ok(box.height >= 40, `${box.height} px`);
      // Asked of the page: Chromium moves a near miss onto the link by itself.
      const corners = await cell.evaluate((el) => {
        const { left, right, top, bottom } = el.getBoundingClientRect();
        return [[left + 12, top + 4], [right - 12, top + 4], [left + 12, bottom - 4], [right - 12, bottom - 4]]
          .map(([x, y]) => Boolean(document.elementFromPoint(x, y)?.closest('.dlux-table-sort-link')));
      });
      assert.deepEqual(corners, [true, true, true, true]);
      await page.touchscreen.tap(box.x + box.width / 2, box.y + 4);
      await page.waitForURL(/sort=/);
    });

    test('the Options tabs keep their names and the open one is in view', async () => {
      await page.evaluate(() => sessionStorage.removeItem('dlux.options.active-tab'));
      await open('/sys/options/');
      const tabs = await page.$$eval('.dlux-options-tab', (all) => all.map((el) => el.innerText.trim()));
      assert.ok(tabs.length > 5);
      assert.deepEqual(tabs.filter((name) => !name), []);
      const strip = await page.locator('.dlux-options-tabs').boundingBox();
      assert.ok(strip.height < 80, `one row, not ${strip.height} px`);
      const inView = () => page.evaluate(() => {
        const view = document.querySelector('.dlux-options-tabs').getBoundingClientRect();
        const tab = document.querySelector('.dlux-options-tab.is-active').getBoundingClientRect();
        return tab.left >= view.left - 1 && tab.right <= view.right + 1;
      });
      assert.equal(await inView(), true);
      // The arrow that points along the strip walks all tabs, and the focus goes with it.
      await page.locator('.dlux-options-tab.is-active').focus();
      for (let step = 1; step < tabs.length; step += 1) {
        await page.keyboard.press(language === 'ar' ? 'ArrowLeft' : 'ArrowRight');
        const active = page.locator('.dlux-options-tab.is-active');
        assert.equal((await active.innerText()).trim(), tabs[step]);
        assert.equal(await active.evaluate((el) => el === document.activeElement), true);
        assert.equal(await inView(), true, tabs[step]);
      }
      await open('/sys/options/');
      assert.equal((await page.locator('.dlux-options-tab.is-active').innerText()).trim(), tabs.at(-1));
      assert.equal(await inView(), true, 'after a reload');
    });
  });
}
