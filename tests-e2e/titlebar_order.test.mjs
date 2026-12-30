// The order of the titlebar buttons in System Settings: a real mouse, an emulated finger, the
// keyboard and the up and down buttons, in English and Arabic, light and dark, at desktop and
// phone width, with the hidden field, the preview, the reset and the save.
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
const MODAL = '#universalDynamicModal';
const LIST = `${MODAL} [data-titlebar-actions-order-list]`;
const DROPDOWN = ['search', 'theme', 'language', 'notifications', 'weather', 'home'];

async function openStep(on = page, style = 'titlebar_actions') {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.locator('[data-dlux-settings-step="titlebar"]').click();
  await on.waitForSelector(`${MODAL}.show ${LIST.slice(MODAL.length + 1)} .dlux-sortable-handle`);
  await on.locator(`${MODAL} [name="titlebar_user_hub_style"][value="${style}"]`).check({ force: true });
  await on.locator(LIST).evaluate((list) => list.scrollIntoView({ block: 'center' }));
  await on.waitForTimeout(400);
}

const field = (on = page) => on.locator(`${MODAL} [name="titlebar_actions_order"]`);
const stored = async (on = page) => JSON.parse(await field(on).inputValue());
const shown = (on = page) => on.$$eval(`${LIST} > :not(.d-none)`, (all) => all.map((item) => item.dataset.actionKey));
const item = (key, on = page) => on.locator(`${LIST} [data-action-key="${key}"]`);
const handle = (key, on = page) => item(key, on).locator('button').first();
const arrow = (key, way, on = page) => item(key, on).locator(`[data-dlux-sortable-move="${way}"]`);
const label = async (key, on = page) => (await item(key, on).locator('.dlux-titlebar-action-order-label').textContent()).trim();
const reset = (on = page) => on.locator(`${MODAL} [data-titlebar-actions-order-reset]`);
const focused = () => page.evaluate(() => {
  const at = document.activeElement.closest('[data-action-key]');
  return at && `${at.dataset.actionKey}:${document.activeElement.dataset.dluxSortableMove || 'handle'}`;
});
const swap = (all, a, b) => all.map((key) => (key === a ? b : key === b ? a : key));

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  const rtl = language === 'ar';

  test(`mouse, keys, up and down buttons and reset (${language}, ${theme})`, async () => {
    await page.setViewportSize({ width: 1300, height: 900 });
    assert.equal(await prefer(page, { language, theme }), 200);
    await openStep();
    await reset().click();
    const original = await stored();
    assert.deepEqual(await shown(), original);
    const [a, b, c] = original;
    const total = original.length;

    await hold(page, handle(a), item(b), [0.5, 0.8]);
    await shoot(page, `titlebar-order-${language}-${theme}-drag`);
    assert.deepEqual(await stored(), original, 'nothing is written before the drop');
    await page.mouse.up();
    assert.deepEqual(await stored(), swap(original, a, b));
    assert.deepEqual(await shown(), await stored());
    assert.deepEqual(await nothingLeft(page), CLEAN);
    await said(page, rtl ? `${await label(a)}: الموضع 2 من ${total}` : `${await label(a)}: position 2 of ${total}`);
    // Escape ends the drag and leaves the window open.
    await hold(page, handle(a), item(c), [0.5, 0.8]);
    await page.keyboard.press('Escape');
    await page.mouse.up();
    assert.deepEqual(await stored(), swap(original, a, b));
    assert.equal(await page.locator(`${MODAL}.show`).count(), 1);

    assert.match(await handle(a).getAttribute('aria-label'), new RegExp(`: ${await label(a)}$`));
    await handle(a).focus();
    await page.keyboard.press('ArrowUp');
    assert.deepEqual(await stored(), original);
    await page.keyboard.press('End');
    assert.deepEqual(await stored(), [...original.slice(1), a]);
    assert.equal(await focused(), `${a}:handle`);
    assert.equal(await arrow(a, 'next').isDisabled(), true);
    assert.equal(await arrow(b, 'previous').isDisabled(), true);

    await arrow(a, 'previous').click();
    assert.equal((await stored()).indexOf(a), total - 2);
    assert.equal(await focused(), `${a}:previous`);
    await arrow(a, 'next').click();
    assert.equal((await stored()).indexOf(a), total - 1);
    assert.equal(await focused(), `${a}:handle`, 'the button it was on has nowhere to go');

    await reset().click();
    assert.deepEqual(await stored(), original);
    assert.deepEqual(await shown(), original);
    assert.equal(await arrow(a, 'previous').isDisabled(), true);
    assert.deepEqual(errors, []);
  });

  test(`a finger on a phone: the handle drags, the window scrolls beside it (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      const failures = [];
      on.on('pageerror', (error) => failures.push(String(error)));
      await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      assert.equal(await prefer(on, { language, theme }), 200);
      await openStep(on);
      const before = await stored(on);
      const [a, b, c] = before;
      const size = await handle(a, on).boundingBox();
      assert.ok(size.width >= 34 && size.height >= 40, `room for a finger: ${size.width} x ${size.height}`);
      const inside = await on.$$eval(`${LIST} > :not(.d-none)`, (all) => all.every((one) => one.scrollWidth <= one.clientWidth + 1));
      assert.equal(inside, true, 'an entry fits the phone');

      await item(a, on).evaluate((one) => one.scrollIntoView({ block: 'center' }));
      const touch = await finger(on);
      await touch.slide(await centre(handle(a, on)), await centre(item(c, on), 0.8), { lift: false });
      await shoot(on, `titlebar-order-${language}-${theme}-phone`);
      await touch.lift();
      const moved = [b, c, a, ...before.slice(3)];
      assert.deepEqual(await stored(on), moved);

      const top = () => on.locator(LIST).evaluate((list) => list.getBoundingClientRect().top);
      const was = await top();
      const from = await centre(item(c, on).locator('.dlux-titlebar-action-order-label'));
      await touch.slide(from, { x: from.x, y: from.y - 160 });
      await on.waitForTimeout(400);
      assert.ok(was - await top() > 40, 'a finger beside the handle scrolls');
      assert.deepEqual(await stored(on), moved);
      assert.deepEqual(failures, []);
    } finally {
      await phone.close();
    }
  });
}

test('the preview follows, entries a layout does not offer are passed over, and the order is saved', async () => {
  await page.setViewportSize({ width: 1300, height: 900 });
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await openStep(page, 'dropdown');
  await reset().click();
  const original = await stored();
  assert.deepEqual(await shown(), original.filter((key) => DROPDOWN.includes(key)));
  const last = (await shown()).at(-1);
  assert.equal(await arrow(last, 'next').isDisabled(), true, 'the last one shown');

  await page.evaluate(() => {
    window.e2eChanges = 0;
    document.querySelector('#universalDynamicModal [name="titlebar_actions_order"]').addEventListener('change', () => { window.e2eChanges += 1; });
  });
  await handle('language').focus();
  await page.keyboard.press('Home');
  assert.equal(await page.evaluate(() => window.e2eChanges), 1);
  assert.deepEqual(await shown(), ['language', ...original.filter((key) => DROPDOWN.includes(key) && key !== 'language')]);
  assert.deepEqual([...await stored()].sort(), [...original].sort(), 'no entry is lost');
  // The draft page behind the window is drawn with the new order.
  await page.waitForFunction(() => Array.from(document.querySelectorAll('.dlux-preview-backdrop iframe')).some((frame) => (
    frame.contentDocument?.querySelector('.titlebar [data-titlebar-action-key]')?.dataset.titlebarActionKey === 'language'
  )), null, { timeout: 20000 });

  await page.locator(`${MODAL} [name="titlebar_user_hub_style"][value="titlebar_actions"]`).check({ force: true });
  assert.equal(await arrow(last, 'next').isDisabled(), last === original.at(-1), 'more are shown now');
  const wanted = await stored();
  await page.locator(`${MODAL} button[type="submit"]:visible`).first().click();
  await page.waitForFunction(() => !document.querySelector('#universalDynamicModal.show'), null, { timeout: 15000 });
  await openStep(page);
  assert.deepEqual(await stored(), wanted);
  assert.deepEqual(errors, []);
});

test('without the sortable script the up and down buttons still work', async () => {
  await page.setViewportSize({ width: 1300, height: 900 });
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await page.route('**/helpers/sortable/**', (route) => route.abort());
  try {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await page.locator('[data-dlux-settings-step="titlebar"]').click();
    await page.waitForSelector(`${LIST} [data-titlebar-action-order-handle]:disabled`);
    await page.locator(`${MODAL} [name="titlebar_user_hub_style"][value="dropdown"]`).check({ force: true });
    await reset().click();
    const original = await stored();
    const [a, b, ...rest] = await shown();
    await arrow(a, 'next').click();
    assert.deepEqual(await shown(), [b, a, ...rest]);
    assert.deepEqual((await stored()).filter((key) => DROPDOWN.includes(key)), [b, a, ...rest]);
    assert.equal(await focused(), `${a}:next`);
    await arrow(a, 'previous').click();
    assert.deepEqual(await shown(), [a, b, ...rest]);
    assert.equal(await focused(), `${a}:next`, 'the button it was on has nowhere to go');
    // Past the entries this style hides.
    const last = (await shown()).at(-1);
    await arrow(last, 'previous').click();
    await arrow(last, 'next').click();
    assert.deepEqual(await shown(), [a, b, ...rest]);
    assert.deepEqual([...await stored()].sort(), [...original].sort(), 'no entry is lost');
  } finally {
    await page.unroute('**/helpers/sortable/**');
  }
  errors.length = 0;
});

test('the component ends with the window', async () => {
  await openStep();
  await page.evaluate(() => { window.e2eList = document.querySelector('#universalDynamicModal [data-titlebar-actions-order-list]'); });
  assert.equal(await page.evaluate(() => Boolean(window.DluxSortable.get(window.e2eList))), true);
  await page.goto('about:blank');
  await openStep();
  await page.evaluate(() => {
    window.e2eList = document.querySelector('#universalDynamicModal [data-titlebar-actions-order-list]');
    window.e2eList.closest('form').remove();
  });
  await page.waitForFunction(() => !window.DluxSortable.get(window.e2eList), null, { timeout: 3000 });
  assert.deepEqual(errors, []);
});
