// The pages of the PDF editor (dlux/pdf/js/editor.js) put in order in the dynamic modal: a real
// mouse, an emulated finger and the keyboard, in English and Arabic, light and dark, at desktop
// and phone width. The order is read back from the save.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { THEMES } from './routes.mjs';
import { faintText } from './faint_text.mjs';
import { centre, CLEAN, drag, finger, hold, nothingLeft, phoneOf, prefer, said } from './drag.mjs';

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
const MODAL = '#universalDynamicModal';
const CARDS = `${MODAL} .dlux-pdf-page-card`;

async function open(on = page) {
  await on.goto(`${BASE}/e2e-pdf/`, { waitUntil: 'networkidle' });
  await on.locator('#edit').click();
  await on.waitForFunction((cards) => document.querySelectorAll(cards).length === 5, CARDS, { timeout: 15000 });
  await on.waitForSelector(`${CARDS} .dlux-sortable-whole`);
  await on.waitForTimeout(400);
}

/** The pages of the file in the order shown, and the numbers in front of them. */
const labels = (on = page) => on.$$eval(`${CARDS} .dlux-pdf-page-label`, (all) => all.map((label) => label.textContent));
const order = async (on = page) => (await labels(on)).map((label) => Number(label.match(/(\d+)$/)[1]));
const card = (number, on = page) => on.locator(CARDS, { has: on.locator('.dlux-pdf-page-label', { hasText: new RegExp(`[^\\d]${number}$`) }) });
const grip = (number, on = page) => card(number, on).locator('[data-page-grip]');
const dirty = (on = page) => on.$eval(`${MODAL} .dlux-pdf-editor-shell`, (shell) => shell.dataset.dirty === '1');
const name = async (number) => (await grip(number).getAttribute('aria-label')).split(': ')[1];
const focused = () => page.evaluate(() => {
  const at = document.activeElement.closest('.dlux-pdf-page-card');
  return at && Number(at.querySelector('.dlux-pdf-page-label').textContent.match(/(\d+)$/)[1]);
});

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  const rtl = language === 'ar';
  const [back, on_] = rtl ? ['ArrowRight', 'ArrowLeft'] : ['ArrowLeft', 'ArrowRight'];
  const [early, late] = rtl ? [0.8, 0.2] : [0.2, 0.8];

  test(`the mouse by the picture, the keys on the grip, and the save (${language}, ${theme})`, async () => {
    await page.setViewportSize({ width: 1300, height: 900 });
    assert.equal(await prefer(page, { language, theme }), 200);
    await open();
    assert.deepEqual(await order(), [1, 2, 3, 4, 5]);
    assert.equal(await dirty(), false);
    assert.deepEqual(await page.evaluate(faintText, `${MODAL} [data-page-grid]`), {});

    await hold(page, card(1).locator('.dlux-pdf-thumb'), card(3), [late, 0.5]);
    await shoot(page, `pdf-pages-${language}-${theme}-drag`);
    await page.keyboard.press('Escape');
    await page.mouse.up();
    assert.deepEqual(await order(), [1, 2, 3, 4, 5]);
    assert.equal(await dirty(), false, 'a cancelled drag changes nothing');
    assert.equal(await page.locator(`${MODAL}.show`).count(), 1);

    await drag(page, card(1).locator('.dlux-pdf-thumb'), card(3), [late, 0.5]);
    assert.deepEqual(await order(), [2, 3, 1, 4, 5]);
    assert.ok((await labels())[2].startsWith('3. '), 'the numbers follow');
    assert.equal(await dirty(), true);
    assert.deepEqual(await nothingLeft(page), CLEAN);
    await said(page, rtl ? `${await name(1)}: الموضع 3 من 5` : `${await name(1)}: position 3 of 5`);
    assert.equal(await page.locator(`${CARDS}.is-selected`).count(), 0, 'a drag selects nothing');
    await drag(page, card(5).locator('[data-page-grip]'), card(3), [early, 0.5]);
    assert.deepEqual(await order(), [2, 5, 3, 1, 4]);
    // Past the last page.
    const grid = await page.locator(`${MODAL} [data-page-grid]`).boundingBox();
    const from = await centre(card(2).locator('.dlux-pdf-thumb'));
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(rtl ? grid.x + 4 : grid.x + grid.width - 4, grid.y + grid.height - 4, { steps: 6 });
    await page.waitForTimeout(80);
    await page.mouse.up();
    assert.deepEqual(await order(), [5, 3, 1, 4, 2]);

    await card(4).locator('.dlux-pdf-thumb').click();
    assert.equal(await card(4).getAttribute('class').then((names) => names.includes('is-selected')), true, 'a click selects');

    await grip(4).focus();
    await page.keyboard.press(back);
    assert.deepEqual(await order(), [5, 3, 4, 1, 2]);
    assert.equal(await focused(), 4);
    await page.keyboard.press(on_);
    await page.keyboard.press('Home');
    assert.deepEqual(await order(), [4, 5, 3, 1, 2]);
    await page.keyboard.press('End');
    assert.deepEqual(await order(), [5, 3, 1, 2, 4]);
    assert.equal(await focused(), 4);
    await shoot(page, `pdf-pages-${language}-${theme}`);

    // The page loads again after a save.
    await Promise.all([page.waitForEvent('load'), page.locator(`${MODAL} [data-save-pdf]`).click()]);
    const saved = await (await ctx.request.get(`${BASE}/e2e-pdf/saved/`)).json();
    assert.deepEqual(saved.pages, [5, 3, 1, 2, 4]);
    assert.deepEqual(errors, []);
  });

  test(`a finger holds a page and drags it, a quick slide scrolls (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      const failures = [];
      on.on('pageerror', (error) => failures.push(String(error)));
      await on.goto(`${BASE}/e2e-pdf/`, { waitUntil: 'networkidle' });
      assert.equal(await prefer(on, { language, theme }), 200);
      await open(on);
      await card(3, on).evaluate((one) => one.scrollIntoView({ block: 'center' }));
      await on.waitForTimeout(200);
      const thumb = (number) => card(number, on).locator('.dlux-pdf-thumb');
      const touch = await finger(on);

      const top = () => card(3, on).evaluate((one) => one.getBoundingClientRect().top);
      const was = await top();
      const from = await centre(thumb(3));
      await touch.slide(from, { x: from.x, y: from.y - 120 });
      await on.waitForTimeout(400);
      assert.notEqual(await top(), was, 'it scrolls');
      assert.deepEqual(await order(on), [1, 2, 3, 4, 5]);

      await card(3, on).evaluate((one) => one.scrollIntoView({ block: 'center' }));
      await on.waitForTimeout(200);
      const [start, end] = [await centre(thumb(3)), await centre(card(4, on), 0.5, late)];
      await touch.slide(start, end, { rest: 500, lift: false });
      await shoot(on, `pdf-pages-${language}-${theme}-phone`);
      await touch.lift();
      assert.deepEqual(await order(on), [1, 2, 4, 3, 5]);
      const size = await grip(4, on).boundingBox();
      assert.ok(size.width >= 34 && size.height >= 38, `room for a finger: ${size.width} x ${size.height}`);
      assert.deepEqual(failures, []);
    } finally {
      await phone.close();
    }
  });
}

test('the names of the pages are readable in every theme', async () => {
  await page.setViewportSize({ width: 1300, height: 900 });
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await open();
  for (const theme of THEMES) {
    await page.evaluate((name) => window.setTheme(name), theme);
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(400);
    assert.deepEqual(await page.evaluate(faintText, `${MODAL} [data-page-grid]`), {}, theme);
    await shoot(page, `pdf-pages-theme-${theme}`);
  }
  assert.deepEqual(errors, []);
});
