// "Arrange columns" of a real table: a viewer puts the columns in order with a real mouse,
// the keyboard, the arrow buttons and an emulated finger, in English and Arabic, light and
// dark, saves, and the table follows.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { centre, CLEAN, drag, finger, hold, nothingLeft, phoneOf, prefer, said } from './drag.mjs';
import { faintText } from './faint_text.mjs';

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ configured: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const SHOTS = process.env.E2E_SHOTS;
const shoot = (on, name) => (SHOTS ? on.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

async function openDialog(on = page) {
  await on.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  const more = on.locator('[data-dlux-ribbon-more]');
  if (await more.isVisible()) { // A phone names it behind the three dots.
    await more.tap();
    await on.locator('.dlux-ribbon-menu button', { has: on.locator('.bi-layout-three-columns') }).tap();
  } else await on.locator('[data-personal-columns-launch]').first().click();
  await on.waitForSelector('#universalDynamicModal.show [data-personal-columns-list] .dlux-sortable-whole');
  await on.waitForTimeout(400);
}

const order = (on = page) => on.$$eval('[data-personal-columns-list] [data-column-header]', (all) => all.map((cell) => cell.dataset.columnHeader));
const saved = (on = page) => on.$eval('[data-personal-columns-value]', (field) => JSON.parse(field.value).order);
const header = (name, on = page) => on.locator(`[data-personal-columns-list] [data-column-header="${name}"]`);
const handle = (name, on = page) => header(name, on).locator('[data-column-handle]');
const label = (name) => handle(name).textContent();
const focused = () => page.evaluate(() => {
  const cell = document.activeElement.closest('[data-column-header]');
  return cell && `${cell.dataset.columnHeader}:${document.activeElement.dataset.columnMove || 'handle'}`;
});

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  const rtl = language === 'ar';
  test(`mouse, keys and arrow buttons put the columns in order (${language}, ${theme})`, async () => {
    assert.equal(await prefer(page, { language, theme, table_columns: {} }), 200);
    await openDialog();
    assert.equal(await page.getAttribute('html', 'dir'), rtl ? 'rtl' : 'ltr');
    const [a, b, c, ...rest] = await order();

    // The half of a header that is read last.
    await hold(page, handle(a), header(b), [rtl ? 0.2 : 0.8, 0.5]);
    await shoot(page, `personal-columns-${language}-${theme}-drag`);
    await page.mouse.up();
    assert.deepEqual(await order(), [b, a, c, ...rest]);
    assert.deepEqual(await saved(), [b, a, c, ...rest]);
    assert.deepEqual(await nothingLeft(page), CLEAN);

    await handle(a).focus();
    await page.keyboard.press(rtl ? 'ArrowRight' : 'ArrowLeft');
    assert.deepEqual(await order(), [a, b, c, ...rest]);
    await said(page, rtl ? `${await label(a)}: الموضع 1 من ${rest.length + 3}` : `${await label(a)}: position 1 of ${rest.length + 3}`);
    assert.equal(await focused(), `${a}:handle`);
    await page.keyboard.press('End');
    assert.deepEqual(await saved(), [b, c, ...rest, a]);
    await page.keyboard.press('Home');
    assert.deepEqual(await saved(), [a, b, c, ...rest]);

    await header(a).locator('[data-column-move="1"]').focus();
    await page.keyboard.press('Enter');
    assert.deepEqual(await order(), [b, a, c, ...rest]);
    assert.equal(await focused(), `${a}:1`, 'the arrow can be pressed again');
    await page.keyboard.press('Shift+Tab');
    await page.keyboard.press('Enter');
    assert.deepEqual(await order(), [a, b, c, ...rest]);
    assert.equal(await focused(), `${a}:handle`, 'an arrow at the end of its way hands the focus to its header');
    assert.equal(await header(a).locator('[data-column-move="-1"]').isDisabled(), true);

    await hold(page, handle(a), header(b), [rtl ? 0.2 : 0.8, 0.5]);
    await page.keyboard.press('Escape');
    await page.mouse.up();
    await page.waitForTimeout(400);
    assert.equal(await page.locator('#universalDynamicModal.show').count(), 1, 'Escape ends the drag, not the dialog');
    assert.deepEqual(await saved(), [a, b, c, ...rest]);
    assert.deepEqual(await page.evaluate(faintText, '#universalDynamicModal .modal-body'), {});

    await drag(page, handle(b), header(a), [rtl ? 0.8 : 0.2, 0.5]);
    await Promise.all([
      page.waitForNavigation({ waitUntil: 'networkidle' }),
      page.locator('#universalDynamicModalFooter button[type="submit"]').click(),
    ]);
    const shown = await page.$$eval('.dlux-data-table thead th', (all) => all.map((cell) => cell.dataset.dluxTableCol));
    assert.deepEqual(shown.filter((name) => [a, b, c].includes(name)), [b, a, c], 'the table follows');
    assert.deepEqual(errors, []);
  });

  test(`a finger holds a header to move it, and slides to scroll (${language}, ${theme})`, async () => {
    assert.equal(await prefer(page, { language, theme, table_columns: {} }), 200);
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      const failures = [];
      on.on('pageerror', (error) => failures.push(String(error)));
      await openDialog(on);
      const first = await order(on);
      const touch = await finger(on);
      // Below 768px the headers stand one under the other, and the window scrolls.
      const scrolled = () => on.evaluate(() => {
        let box = document.querySelector('[data-personal-columns-list]');
        while (box && !(box.scrollHeight > box.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
        return box ? box.scrollTop : -1;
      });
      const lefts = await on.$$eval('[data-personal-columns-list] > *', (all) => new Set(all.map((cell) => Math.round(cell.getBoundingClientRect().left))).size);
      assert.equal(lefts, 1, 'one under the other');
      for (const width of [390, 320]) {
        await on.setViewportSize({ width, height: 700 });
        const bar = await on.evaluate(() => {
          const box = document.getElementById('universalDynamicModalFooter').getBoundingClientRect();
          const lines = new Map();
          for (const button of document.querySelectorAll('#universalDynamicModalFooter button')) {
            const at = button.getBoundingClientRect();
            const line = lines.get(Math.round(at.top)) || [];
            lines.set(Math.round(at.top), [...line, at]);
          }
          const all = [...lines.values()];
          return {
            ends: all.map((line) => Math.round(document.dir === 'rtl' ? Math.min(...line.map((at) => at.left)) - box.left : box.right - Math.max(...line.map((at) => at.right)))),
            between: all.slice(1).map((line, at) => line[0].top - all[at][0].bottom),
          };
        });
        assert.ok(bar.ends.every((end) => end <= 24) && bar.between.every((room) => room >= 6), `the buttons at ${width}: ${JSON.stringify(bar)}`);
      }
      await on.setViewportSize({ width: 390, height: 420 });
      const start = await centre(handle(first[0], on));
      const body = await on.locator('.modal.show .modal-body').boundingBox();
      // Hold the first header, and rest at the lower end: the window scrolls until the last one shows.
      await touch.slide(start, { x: start.x, y: Math.min(body.y + body.height, 420) - 12 }, { rest: 600, stay: 300, lift: false });
      await shoot(on, `personal-columns-${language}-${theme}-phone`);
      await on.waitForFunction(() => {
        const end = document.querySelector('[data-personal-columns-list]').lastElementChild.getBoundingClientRect().top;
        return end < document.querySelector('.modal.show .modal-body').getBoundingClientRect().bottom - 20;
      }, null, { timeout: 20000 });
      await on.waitForTimeout(300);
      await touch.lift();
      const last = await order(on);
      assert.equal(last.indexOf(first[0]) > 2, true, `${first[0]} went to the far end: ${last}`);
      assert.deepEqual(await saved(on), last);

      const before = await scrolled();
      const under = await centre(handle(last.at(-3), on));
      await touch.slide(under, { x: under.x, y: under.y + 120 });
      await on.waitForTimeout(400);
      assert.ok(before - await scrolled() > 40, 'a quick slide scrolls');
      assert.deepEqual(await order(on), last);
      assert.deepEqual(await nothingLeft(on), CLEAN);
      const width = await on.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(width <= 1, `the page is ${width}px too wide`);
      assert.deepEqual(failures, []);
    } finally {
      await phone.close();
    }
  });
}
