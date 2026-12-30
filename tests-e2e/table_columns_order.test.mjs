// The Tables and data step of System Settings: headers put in order with a real mouse, the keyboard,
// the arrow buttons and an emulated finger, in English and Arabic, light and dark, with a
// removed header among them; and the builder ends with its window.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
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
const STRIP = '#universalDynamicModal [data-table-model="auth.user"] .dlux-table-columns__headers';

async function openStep(on = page) {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.locator('[data-dlux-settings-step="tables"]').click();
  await on.waitForSelector('#universalDynamicModal.show [data-table-column-builder][data-table-columns-ready="1"]');
  await on.locator('#universalDynamicModal [data-table-columns-system-toggle]').check();
  await on.waitForSelector(`${STRIP} .dlux-sortable-whole`);
  await on.locator(STRIP).scrollIntoViewIfNeeded();
  await on.waitForTimeout(400);
}

const cells = (on = page) => on.$$eval(`${STRIP} [data-column-header]`, (all) => all.map((cell) => cell.dataset.columnHeader));
const field = (on = page) => on.locator('#universalDynamicModal [name="tables_config"]');
const stored = async (on = page) => JSON.parse(await field(on).inputValue()).columns?.['auth.user'] || {};
const header = (name, on = page) => on.locator(`${STRIP} [data-column-header="${name}"]`);
const handle = (name, on = page) => header(name, on).locator('[data-column-handle]');
const label = async (name) => (await handle(name).textContent()).trim();
const focused = () => page.evaluate(() => {
  const cell = document.activeElement.closest('[data-column-header]');
  return cell && `${cell.dataset.columnHeader}:${document.activeElement.dataset.columnMove || 'handle'}`;
});

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  const rtl = language === 'ar';
  const [back, on] = rtl ? ['ArrowRight', 'ArrowLeft'] : ['ArrowLeft', 'ArrowRight'];
  const [early, late] = rtl ? [0.8, 0.2] : [0.2, 0.8];

  test(`mouse, keys and arrow buttons, past a removed header (${language}, ${theme})`, async () => {
    assert.equal(await prefer(page, { language, theme }), 200);
    await openStep();
    const original = await field().inputValue();
    const [a, b, c, d, ...rest] = await cells();
    const total = rest.length + 4;

    await hold(page, handle(a), header(b), [late, 0.5]);
    await shoot(page, `table-columns-${language}-${theme}-drag`);
    await page.mouse.up();
    assert.deepEqual(await cells(), [b, a, c, d, ...rest]);
    assert.deepEqual((await stored()).order, [b, a, c, d, ...rest]);
    assert.deepEqual(await nothingLeft(page), CLEAN);
    await said(page, rtl ? `${await label(a)}: الموضع 2 من ${total}` : `${await label(a)}: position 2 of ${total}`);

    await handle(a).focus();
    await page.keyboard.press(back);
    assert.equal(await field().inputValue(), original, 'the way back leaves the form as it was');
    assert.equal(await focused(), `${a}:handle`);

    // Remove b: it stays where it is, and is passed over.
    await handle(b).click();
    const inspector = page.locator('#universalDynamicModal [data-table-column-inspector]');
    await inspector.locator('[data-inspector-action="remove-column"]').click();
    await inspector.locator('[data-inspector-action="clear-selection"]').click();
    assert.equal(await handle(b).getAttribute('aria-disabled'), 'false', 'it can still be selected');
    await handle(a).focus();
    await page.keyboard.press(on);
    assert.deepEqual(await cells(), [c, b, a, d, ...rest]);
    await said(page, rtl ? `${await label(a)}: الموضع 3 من ${total}` : `${await label(a)}: position 3 of ${total}`);
    await page.keyboard.press(back);
    assert.deepEqual(await cells(), [a, b, c, d, ...rest]);
    await page.keyboard.press('End');
    await page.keyboard.press('Home');
    assert.deepEqual(await cells(), [a, b, c, d, ...rest]);
    await handle(b).focus();
    await page.keyboard.press(on);
    await drag(page, handle(b), header(d), [late, 0.5]);
    await drag(page, handle(a), header(b), [late, 0.5]);
    assert.deepEqual(await cells(), [a, b, c, d, ...rest], 'nothing moves it, and nothing changes past it alone');

    await header(c).locator('[data-column-move="-1"]').focus();
    await page.keyboard.press('Enter');
    assert.deepEqual(await cells(), [c, b, a, d, ...rest]);
    assert.equal(await focused(), `${c}:handle`, 'an arrow at the end of its way hands the focus to its header');
    await header(c).locator('[data-column-move="1"]').click();
    assert.deepEqual(await cells(), [a, b, c, d, ...rest]);
    assert.equal(await focused(), `${c}:1`);

    // A click is still a click: it selects.
    await handle(c).click();
    assert.equal(await header(c).evaluate((cell) => cell.classList.contains('is-active')), true);
    await inspector.locator('[data-inspector-action="clear-selection"]').click();
    await hold(page, handle(a), header(c), [late, 0.5]);
    await page.keyboard.press('Escape');
    await page.mouse.up();
    await page.waitForTimeout(400);
    assert.equal(await page.locator('#universalDynamicModal.show').count(), 1);
    assert.deepEqual(await cells(), [a, b, c, d, ...rest]);
    await drag(page, handle(d), header(a), [early, 0.5]);
    assert.deepEqual((await stored()).order, [d, b, a, c, ...rest]);
    assert.deepEqual((await stored()).hidden, [b]);
    assert.deepEqual(errors, []);
  });

  test(`beside a removed first or last header the line, the voice and the result agree (${language}, ${theme})`, async () => {
    assert.equal(await prefer(page, { language, theme }), 200);
    await openStep();
    const names = await cells();
    const [first, a, b] = names;
    const [y, last] = names.slice(-2);
    const total = names.length;
    const position = async (name, at) => said(page, rtl ? `${await label(name)}: الموضع ${at} من ${total}` : `${await label(name)}: position ${at} of ${total}`);
    const inspector = page.locator('#universalDynamicModal [data-table-column-inspector]');
    for (const name of [first, last]) {
      await handle(name).click();
      await inspector.locator('[data-inspector-action="remove-column"]').click();
      await inspector.locator('[data-inspector-action="clear-selection"]').click();
    }

    await handle(b).focus();
    await page.keyboard.press('Home');
    assert.deepEqual((await cells()).slice(0, 3), [first, b, a]);
    await position(b, 2);
    await page.keyboard.press('End');
    assert.deepEqual((await cells()).slice(-3), [y, b, last]);
    await position(b, total - 1);

    await page.locator(STRIP).evaluate((strip) => { strip.scrollLeft = 0; });
    const before = await cells();
    await hold(page, handle(before[2]), header(first), [early, 0.5]);
    assert.equal(await page.locator('.dlux-sortable-line:visible').count(), 0, 'no line where it cannot go');
    await page.mouse.up();
    assert.deepEqual(await cells(), before);
    await said(page, rtl ? 'لم يُنقل' : 'Not moved');
    await hold(page, handle(before[2]), header(first), [late, 0.5]);
    const line = await page.locator('.dlux-sortable-line:visible').boundingBox();
    const edge = await header(first).boundingBox();
    assert.ok(Math.abs(line.x + line.width / 2 - (rtl ? edge.x : edge.x + edge.width)) < 20, 'the line stands after the removed header');
    await page.mouse.up();
    assert.deepEqual((await cells()).slice(0, 3), [first, before[2], a]);
    await position(before[2], 2);
    assert.deepEqual(errors, []);
  });

  test(`a finger holds a header to move it, and slides to scroll (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      const small = await phone.newPage();
      const failures = [];
      small.on('pageerror', (error) => failures.push(String(error)));
      await small.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
      assert.equal(await prefer(small, { language, theme }), 200);
      await openStep(small);
      const first = await cells(small);
      const touch = await finger(small);
      await touch.slide(await centre(handle(first[0], small)), await centre(header(first[1], small), 0.5, 0.8), { rest: 600, lift: false });
      await shoot(small, `table-columns-${language}-${theme}-phone`);
      await touch.lift();
      // Near the edge the strip scrolls meanwhile, so it may have passed more than one.
      const moved = await cells(small);
      assert.ok(moved.indexOf(first[0]) > 0, String(moved));
      assert.deepEqual(moved.filter((name) => name !== first[0]), first.slice(1));

      // Below 768px the headers stand one under the other, so a slide over them scrolls the window.
      const scrolled = () => small.evaluate((selector) => {
        let box = document.querySelector(selector);
        while (box && !(box.scrollHeight > box.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
        return box ? box.scrollTop : -1;
      }, STRIP);
      const lefts = await small.$$eval(`${STRIP} [data-column-header]`, (all) => new Set(all.map((cell) => Math.round(cell.getBoundingClientRect().left))).size);
      assert.equal(lefts, 1, 'one under the other');
      await handle(moved[2], small).scrollIntoViewIfNeeded();
      const under = await centre(handle(moved[2], small));
      const before = await scrolled();
      await touch.slide(under, { x: under.x, y: under.y - 140 });
      await small.waitForTimeout(500);
      const at = await scrolled();
      assert.ok(at - before > 40, `a quick slide scrolls: ${before} to ${at}`);
      assert.deepEqual(await cells(small), moved);

      const last = moved.at(-1);
      await header(last, small).scrollIntoViewIfNeeded();
      const kept = await scrolled();
      await header(last, small).locator('[data-column-move="-1"]').tap();
      await small.waitForTimeout(200);
      assert.ok(Math.abs(await scrolled() - kept) < 60, 'a change does not take the window back to its start');
      assert.equal((await cells(small)).indexOf(last), moved.indexOf(last) - 1);
      const width = await small.locator('#universalDynamicModal .modal-body').evaluate((body) => body.scrollWidth - body.clientWidth);
      assert.ok(width <= 2, `the window is ${width}px too wide`);
      assert.deepEqual(failures, []);
    } finally {
      await phone.close();
    }
  });
}

test('the builder ends with its window, and the next one starts once', async () => {
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await openStep();
  await page.evaluate((selector) => { window.e2eStrip = document.querySelector(selector); }, STRIP);
  assert.equal(await page.evaluate(() => Boolean(DluxSortable.get(window.e2eStrip))), true);
  await page.locator('#universalDynamicModal .modal-header .btn-close').click();
  await page.waitForSelector('#universalDynamicModal.show', { state: 'hidden' });
  await page.locator('[data-dlux-settings-step="tables"]').click();
  await page.waitForFunction(() => !window.e2eStrip.isConnected);
  await page.waitForSelector('#universalDynamicModal.show [data-table-column-builder][data-table-columns-ready="1"]');
  assert.equal(await page.evaluate(() => DluxSortable.get(window.e2eStrip)), null);
  await page.locator('#universalDynamicModal [data-table-columns-system-toggle]').check();
  await page.waitForSelector(`${STRIP} .dlux-sortable-whole`);
  const [a, b] = await cells();
  await header(a).locator('[data-column-move="1"]').click();
  assert.deepEqual((await cells()).slice(0, 2), [b, a], 'one press, one place');
  assert.deepEqual(errors, []);
});
