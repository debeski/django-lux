// The headers of a list: arrows that show the order, and up, down and back to the default order by
// keyboard, mouse and finger, in place and after a load, beside search, filters, pages and Back.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const LOGS = '/sys/logs/';
const SAID = {
  en: { up: 'Sort ascending', down: 'Sort descending', back: 'Back to the default sorting' },
  ar: { up: 'فرز تصاعدي', down: 'فرز تنازلي', back: 'العودة إلى الفرز الافتراضي' },
};
const SHOTS = process.env.E2E_SHOTS;
const shoot = (page, name) => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ manyLogs: 60, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 800 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function open(on = page, query = '') {
  await on.goto(`${BASE}${LOGS}${query}`, { waitUntil: 'networkidle' });
  await on.evaluate(() => { window.e2eKept = true; });
}

/** The address after a switch in place. */
async function shown(wanted, on = page) {
  await on.waitForURL(wanted);
  await on.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
  await on.waitForLoadState('networkidle');
  assert.equal(await on.evaluate(() => window.e2eKept === true), true, 'the page was loaded');
}

const link = (name, on = page) => on.locator(`[data-dlux-table-col="${name}"] .dlux-table-sort-link`);
const sort = (url) => url.searchParams.get('sort');
const rows = (on = page) => on.locator('.dlux-table-body').innerText();

/** `{column: [arrow, aria-sort]}` of the columns in the order, and what the header of `name` says. */
const headers = (name, on = page) => on.evaluate((asked) => {
  const order = {};
  document.querySelectorAll('.dlux-data-table th').forEach((cell) => {
    const icon = cell.querySelector('.dlux-table-sort-icon');
    const arrow = icon && [...icon.classList].find((one) => one.startsWith('bi-')).slice(9);
    if (arrow && arrow !== 'down-up') order[cell.dataset.dluxTableCol] = [arrow, cell.getAttribute('aria-sort')];
    else if (cell.hasAttribute('aria-sort')) order[cell.dataset.dluxTableCol] = 'aria-sort without an arrow';
  });
  const pressed = document.querySelector(`[data-dlux-table-col="${asked}"] .dlux-table-sort-link`);
  return { order, title: pressed.title, said: pressed.getAttribute('aria-description'),
    focused: document.activeElement === pressed };
}, name);

const states = (said, focused = true) => [
  [(url) => sort(url) === 'number', { number: ['up', 'ascending'], timestamp: ['down', null] }, said.down],
  [(url) => sort(url) === '-number', { number: ['down', 'descending'], timestamp: ['down', null] }, said.back],
  [(url) => !url.searchParams.has('sort'), { timestamp: ['down', 'descending'] }, said.up],
].map(([url, order, title]) => [url, { order, title, said: title, focused }]);

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  test(`up, down and back by keyboard, and Back in between (${language}, ${theme})`, async () => {
    assert.equal(await prefer(page, { language, theme }), 200);
    await open();
    const first = await rows();
    assert.deepEqual((await headers('number')).order, { timestamp: ['down', 'descending'] });
    await link('number').focus();
    const seen = [];
    for (const [url, state] of states(SAID[language])) {
      await page.keyboard.press('Enter');
      await shown(url);
      assert.deepEqual(await headers('number'), state);
      seen.push(await rows());
      await shoot(page, `headers-${language}-${theme}-${seen.length}`);
    }
    assert.equal(seen[2], first);
    assert.equal(new Set(seen).size, 3);
    await page.goBack();
    await shown((url) => sort(url) === '-number');
    assert.equal(await rows(), seen[1]);
    assert.deepEqual((await headers('number')).order, states(SAID[language])[1][1].order);
    await page.goForward();
    await shown((url) => !url.searchParams.has('sort'));
    assert.equal(await rows(), first);
    assert.deepEqual(errors, []);
  });
}

test('the first column of the default order turns round and back', async () => {
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await open(page, '?page=2');
  await link('timestamp').click();
  await shown((url) => sort(url) === 'timestamp' && !url.searchParams.has('page'));
  let now = await headers('timestamp');
  assert.deepEqual([now.order, now.title], [{ timestamp: ['up', 'ascending'] }, SAID.en.back]);
  await link('timestamp').click();
  await shown((url) => !url.searchParams.has('sort'));
  now = await headers('timestamp');
  assert.deepEqual([now.order, now.title], [{ timestamp: ['down', 'descending'] }, SAID.en.up]);
  // From another column it is the way back at once.
  await link('number').click();
  await shown((url) => sort(url) === 'number');
  assert.equal((await headers('timestamp')).title, SAID.en.back);
  await link('timestamp').click();
  await shown((url) => !url.searchParams.has('sort'));
  assert.deepEqual(errors, []);
});

test('search, filters, pages, page size, Clear and Back keep the order', async () => {
  await open();
  await link('number').click();
  await shown((url) => sort(url) === 'number');
  const order = states(SAID.en)[0][1].order;
  const same = async () => assert.deepEqual((await headers('number')).order, order);
  await page.locator('.dlux-page-next a').click();
  await shown((url) => sort(url) === 'number' && url.searchParams.get('page') === '2');
  await same();
  await page.locator('.dlux-table-page-size__option:not(.is-active)').first().click();
  await shown((url) => sort(url) === 'number' && url.searchParams.has('per_page') && !url.searchParams.has('page'));
  await same();
  const field = page.locator('.dlux-ribbon input[type="text"], .dlux-ribbon input[type="search"]').first();
  const name = await field.getAttribute('name');
  await field.fill('R1');
  await page.keyboard.press('Enter');
  await shown((url) => url.searchParams.get(name) === 'R1' && sort(url) === 'number' && url.searchParams.getAll('sort').length === 1);
  await same();
  const list = page.locator('form.dlux-ribbon select:not([multiple])').first();
  const filter = await list.getAttribute('name');
  await list.evaluate((element) => {
    element.value = Array.from(element.options).find((option) => option.value).value;
    element.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await shown((url) => url.searchParams.get(filter) && url.searchParams.get(name) === 'R1' && sort(url) === 'number');
  await same();
  await page.goBack();
  await shown((url) => !url.searchParams.get(filter) && sort(url) === 'number');
  await same();
  await page.locator('.dlux-filter-clear:visible').first().click();
  await shown((url) => !url.searchParams.has(name) && sort(url) === 'number');
  await same();
  // A header keeps the filter in turn.
  await page.locator('.dlux-ribbon input[type="text"], .dlux-ribbon input[type="search"]').first().fill('R1');
  await page.keyboard.press('Enter');
  await shown((url) => url.searchParams.get(name) === 'R1');
  await link('number').click();
  await shown((url) => sort(url) === '-number' && url.searchParams.get(name) === 'R1');
  await link('number').click();
  await shown((url) => !url.searchParams.has('sort') && url.searchParams.get(name) === 'R1');
  assert.deepEqual(errors, []);
});

for (const language of ['en', 'ar']) {
  test(`by finger on a phone (${language})`, async () => {
    assert.equal(await prefer(page, { language, theme: 'light' }), 200);
    const phone = await browser.newContext({
      viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
    const screen = await phone.newPage();
    const thrown = [];
    screen.on('pageerror', (error) => thrown.push(String(error)));
    try {
      await open(screen);
      const first = await rows(screen);
      let press = 0;
      for (const [url, state] of states(SAID[language])) {
        press += 1;
        const cell = screen.locator('.dlux-data-table th[data-dlux-table-col="number"]');
        // Once: what was scrolled to stays under the finger.
        if (press === 1) await cell.scrollIntoViewIfNeeded();
        const box = await cell.boundingBox();
        // Beside the text: the whole cell is the link.
        await screen.touchscreen.tap(box.x + 8, box.y + box.height - 6);
        await shown(url, screen);
        assert.deepEqual(await headers('number', screen), state);
        const now = await cell.boundingBox();
        assert.ok(Math.abs(now.x - box.x) <= 2 && Math.abs(now.y - box.y) <= 2, `${JSON.stringify(box)} went to ${JSON.stringify(now)}`);
        await shoot(screen, `headers-phone-${language}-${press}`);
      }
      assert.equal(await rows(screen), first);
      assert.deepEqual(thrown, []);
    } finally { await phone.close(); }
  });
}

test('with columns that a person arranged and hid', async () => {
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await open();
  const status = await page.evaluate(async () => {
    const address = new URL(document.querySelector('[data-personal-columns-launch]').dataset.dynamicModal, location.href);
    const names = [...document.querySelectorAll('.dlux-data-table th')].map((cell) => cell.dataset.dluxTableCol);
    const order = ['number', ...names.filter((name) => name !== 'number')];
    return (await fetch(address.pathname, {
      method: 'POST',
      headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
      body: new URLSearchParams({ token: address.searchParams.get('token'), preferences: JSON.stringify({ order, hidden: ['timestamp'] }) }),
    })).status;
  });
  assert.equal(status, 200);
  await open();
  const cells = await page.locator('.dlux-data-table th').evaluateAll((all) => all.map((cell) => cell.dataset.dluxTableCol));
  assert.equal(cells[0], 'number');
  assert.ok(!cells.includes('timestamp'));
  // The rows still go by the hidden column, so no other header claims to be the first.
  assert.deepEqual((await headers('number')).order, {});
  const first = await rows();
  for (const [url, { order: wanted, title }] of states(SAID.en)) {
    await link('number').click();
    await shown(url);
    const { timestamp: _hidden, ...rest } = wanted;
    const now = await headers('number');
    assert.deepEqual([now.order, now.title], [rest, title]);
  }
  assert.equal(await rows(), first);
  assert.equal(await prefer(page, { table_columns: {} }), 200);
  assert.deepEqual(errors, []);
});

test('the arrows can be seen and told apart in every theme', async () => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  for (const language of ['en', 'ar']) {
    assert.equal(await prefer(page, { language, theme: 'light' }), 200);
    await open(page, '?sort=number');
    // Text can be measured, a drawn icon cannot.
    await page.evaluate(() => document.querySelectorAll('.dlux-table-sort-icon').forEach((icon) => { icon.append('↕'); }));
    for (const theme of THEMES) {
      await page.evaluate(async (name) => {
        await window.dluxLoadThemeStylesheet(name);
        const root = document.documentElement;
        [...root.classList].filter((one) => one.startsWith('theme-')).forEach((one) => root.classList.remove(one));
        root.classList.add(`theme-${name}`);
      }, theme);
      await page.waitForTimeout(500);
      const faint = Object.entries(await page.evaluate(faintText, '.dlux-table-head'))
        .filter(([element, { ratio }]) => element.startsWith('i.') && ratio < 3);
      assert.deepEqual(faint, [], theme);
      const [first, behind, none] = await page.evaluate(() => ['.is-first', '.is-ordered:not(.is-first)', ':not(.is-ordered)'].map((which) => {
        const style = getComputedStyle(document.querySelector(`.dlux-table-sort-link${which} .dlux-table-sort-icon`));
        return `${style.color} ${style.opacity} ${style.webkitTextStrokeWidth}`;
      }));
      assert.equal(new Set([first, behind, none]).size, 3, `${theme}: ${first} | ${behind} | ${none}`);
      if (SHOTS) {
        await page.evaluate(() => document.querySelectorAll('.dlux-table-sort-icon').forEach((icon) => { icon.dataset.kept = icon.textContent; icon.textContent = ''; }));
        await page.locator('.dlux-data-table').screenshot({ path: `${SHOTS}/headers-theme-${theme}-${language}.png` });
        await page.evaluate(() => document.querySelectorAll('.dlux-table-sort-icon').forEach((icon) => { icon.textContent = icon.dataset.kept; }));
      }
    }
  }
  assert.deepEqual(errors, []);
});
