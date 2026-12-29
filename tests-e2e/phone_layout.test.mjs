// The bars, the table footer and the unsaved question on a phone: the page's name in a low
// titlebar, two lines under a table, three short answers on one line.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;
let state;

before(async () => {
  server = await startServer({ manyLogs: 130 });
  browser = await chromium.launch();
  const { ctx } = await loggedInPage(browser);
  state = await ctx.storageState();
  await ctx.close();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function on(width, language, path, run) {
  const ctx = await browser.newContext({ viewport: { width, height: 780 }, storageState: state, hasTouch: width < 768, isMobile: width < 768 });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  try {
    await page.goto(BASE + path, { waitUntil: 'networkidle' });
    if (await page.getAttribute('html', 'lang') !== language) {
      await page.evaluate((value) => window.updatePreferences({ language: value }), language);
      await page.reload({ waitUntil: 'networkidle' });
    }
    await run(page);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
}

const pages = (page) => page.$$eval('.dlux-table-footer .page-item', (items) => items.filter((item) => item.checkVisibility()).map((item) => item.innerText.trim() || '|').join(' '));

for (const language of ['en', 'ar']) {
  test(`the footer of a table is two lines that fit (${language})`, async () => {
    for (const width of [320, 390]) {
      for (const at of [1, 7, 13]) {
        await on(width, language, `/sys/logs/?per_page=10&page=${at}`, async (page) => {
          const seen = await page.evaluate(() => {
            const footer = document.querySelector('.dlux-table-footer');
            footer.scrollIntoView({ block: 'end' });
            window.scrollTo(0, document.scrollingElement.scrollHeight);
            const edge = footer.getBoundingClientRect();
            const middle = (selector) => { const box = footer.querySelector(selector).getBoundingClientRect(); return Math.round(box.top + box.height / 2); };
            return {
              first: [middle('.pagination'), middle('.dlux-table-summary')], second: [middle('.dlux-table-page-size'), middle('.dlux-table-density-inline')],
              outside: Array.from(footer.querySelectorAll('a, button, strong')).filter((node) => { const box = node.getBoundingClientRect(); return box.width && (box.left < edge.left || box.right > edge.right); }).length,
              free: document.querySelector('.dlux-footer').getBoundingClientRect().top - edge.bottom,
            };
          });
          assert.ok(Math.abs(seen.first[0] - seen.first[1]) <= 2, JSON.stringify([width, at, seen]));
          assert.ok(Math.abs(seen.second[0] - seen.second[1]) <= 2 && seen.second[0] > seen.first[0] + 20, JSON.stringify([width, at, seen]));
          assert.equal(seen.outside, 0);
          assert.ok(seen.free >= 0, `under the site's footer: ${seen.free}`);
          assert.equal(await pages(page), { 1: '| 1 2 3 … 13 |', 7: '| 1 … 7 … 13 |', 13: '| 1 … 11 12 13 |' }[at]);
        });
      }
    }
  });
}

test('a wide screen keeps every page number and the longer words', () => on(1280, 'en', '/sys/logs/?per_page=10&page=7', async (page) => {
  assert.equal(await pages(page), 'Previous 1 … 5 6 7 8 9 … 13 Next');
  assert.match(await page.locator('.dlux-table-footer').innerText(), /Table Density[\s\S]*Total records\s+13\d\s+Page\s+7\s+of\s+13/);
  assert.equal(await page.locator('.titlebar__page').isVisible(), false);
  assert.equal(await page.locator('.titlebar__title').isVisible(), true);
}));

test("the bar of a phone is low and says the page's name, on two lines when long", () => on(390, 'en', '/sys/users/', async (page) => {
  const bar = () => page.evaluate(() => {
    const name = document.querySelector('.titlebar__page > span');
    return { height: document.querySelector('.titlebar').getBoundingClientRect().height, text: name.innerText,
      lines: Math.round(name.getBoundingClientRect().height / parseFloat(getComputedStyle(name).lineHeight)), site: document.querySelector('.titlebar__title').checkVisibility() };
  });
  assert.deepEqual(await bar(), { height: 50, text: 'User Management', lines: 1, site: false });
  await page.evaluate(() => { const name = document.querySelector('.titlebar__page > span'); name.className = 'is-long'; name.textContent = 'Decisions of the district and of the zones, with their amendments and their files'; });
  const long = await bar();
  assert.deepEqual([long.height, long.lines], [50, 2]);
}));

test('the name follows a page that is reached in place', () => on(390, 'en', '/sys/users/', async (page) => {
  await page.evaluate(() => { window.e2eKept = true; Array.from(document.querySelectorAll('[data-dlux-inplace-links] a')).find((link) => link.getAttribute('href') === '/sys/logs/').click(); });
  await page.waitForURL('**/sys/logs/');
  await page.waitForFunction(() => document.querySelector('.titlebar__page').innerText === 'Activity Log');
  assert.equal(await page.evaluate(() => window.e2eKept), true);
}));

for (const [language, words] of [['en', ['Back', 'Discard', 'Save']], ['ar', ['رجوع', 'تجاهل', 'حفظ']]]) {
  test(`the unsaved question has three short answers on one line (${language})`, () => on(320, language, '/sys/options/', async (page) => {
    await page.evaluate(() => new window.bootstrap.Modal(document.getElementById('dluxUnsavedModal')).show());
    await page.waitForSelector('#dluxUnsavedModal.show');
    await page.waitForTimeout(400);
    const answers = await page.$$eval('#dluxUnsavedModal .modal-footer .btn', (nodes) => nodes.map((node) => ({ text: node.innerText.trim(), top: Math.round(node.getBoundingClientRect().top) })));
    assert.deepEqual(answers.map((answer) => answer.text), words);
    assert.equal(new Set(answers.map((answer) => answer.top)).size, 1);
  }));
}

/** A finger that goes through `points`, resting `rest` ms on the first one. */
async function finger(page, points, rest = 0) {
  const cdp = await page.context().newCDPSession(page);
  const send = (type, at) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: at ? [{ x: at[0], y: at[1] }] : [] });
  await send('touchStart', points[0]);
  if (rest) await page.waitForTimeout(rest);
  for (const at of points.slice(1)) { await send('touchMove', at); await page.waitForTimeout(16); }
  return () => send('touchEnd');
}

for (const language of ['en', 'ar']) {
  test(`columns are arranged in a list that fits a phone (${language})`, () => on(390, language, '/sys/users/', async (page) => {
    await page.click('[data-dlux-ribbon-more]');
    await page.locator('.dlux-ribbon-menu button').last().click();
    await page.waitForSelector('.modal.show [data-personal-columns] [data-column-header]');
    await page.waitForTimeout(500);
    const names = () => page.$$eval('[data-personal-columns-list] > *', (cells) => cells.map((cell) => cell.dataset.columnName));
    const box = await page.$eval('[data-personal-columns-list]', (list) => ({
      over: list.scrollWidth - list.clientWidth, lines: new Set(Array.from(list.children, (cell) => Math.round(cell.getBoundingClientRect().top))).size, all: list.children.length,
      small: Array.from(list.querySelectorAll('button')).filter((button) => button.getBoundingClientRect().height < 39.5).length }));
    assert.deepEqual([box.over, box.lines, box.small], [0, box.all, 0]);
    const before = await names();
    // The arrow that moves a column later stands for "down".
    await page.locator('[data-personal-columns-list] > *').nth(1).locator('[data-column-move="1"]').click();
    const moved = await names();
    assert.deepEqual(moved.slice(1, 3), [before[2], before[1]]);
    // And a finger takes the third one to the top.
    const grips = await page.$$eval('[data-column-handle]', (handles) => handles.map((handle) => { const at = handle.getBoundingClientRect(); return [at.left + at.width / 2, at.top + at.height / 2]; }));
    const steps = Array.from({ length: 12 }, (_, step) => [grips[2][0], grips[2][1] + (grips[0][1] - 12 - grips[2][1]) * ((step + 1) / 12)]);
    const lift = await finger(page, [grips[2], ...steps], 700);
    await page.waitForTimeout(150);
    await lift();
    await page.waitForFunction((name) => document.querySelector('[data-personal-columns-list] > *').dataset.columnName === name, moved[2]);
    assert.deepEqual(JSON.parse(await page.inputValue('[data-personal-columns-value]')).order, await names());
  }));
}

test('a long press opens the menu of a row though the finger is not still, and it stays open', () => on(390, 'en', '/sys/users/', async (page) => {
  const at = await page.$eval('[data-dlux-context]', (row) => { const box = row.getBoundingClientRect(); return [box.left + 60, box.top + box.height / 2]; });
  const menu = page.locator('#dluxContextMenu.show');
  // What a resting finger does: a few pixels here and there.
  let lift = await finger(page, [at, [at[0] + 4, at[1] - 3], [at[0] - 3, at[1] + 5], [at[0] + 6, at[1] + 2]]);
  await menu.waitFor({ timeout: 2000 });
  await lift();
  await page.waitForTimeout(400);
  assert.equal(await menu.count(), 1);
  await page.mouse.click(300, 700);
  await page.locator('#dluxContextMenu:not(.show)').waitFor({ state: 'attached' });
  // A scroll is no press.
  lift = await finger(page, [at, ...Array.from({ length: 10 }, (_, step) => [at[0], at[1] - 8 * (step + 1)])]);
  await page.waitForTimeout(700);
  await lift();
  assert.equal(await menu.count(), 0);
}));

for (const language of ['en', 'ar']) {
  test(`the text of an empty table stands in the middle without a layer of its own (${language})`, () => on(390, language, '/sys/logs/?keyword=no-such-entry', async (page) => {
    const seen = await page.evaluate(() => {
      const text = document.querySelector('.dlux-table-empty-state');
      const box = text.getBoundingClientRect();
      const card = text.closest('.dlux-table-shell');
      const edge = card.getBoundingClientRect();
      return { position: getComputedStyle(text).position, blur: getComputedStyle(card).backdropFilter, scrolls: getComputedStyle(text.closest('.dlux-table-scroll')).overflowX,
        off: Math.abs((box.left + box.right) / 2 - (edge.left + edge.right) / 2), inside: box.left >= edge.left && box.right <= edge.right };
    });
    assert.deepEqual([seen.position, seen.blur, seen.scrolls, seen.inside], ['static', 'none', 'clip', true]);
    assert.ok(seen.off <= 2, JSON.stringify(seen));
  }));
}

test('the filters stay open after a choice in them, with the focus where it was', () => on(390, 'en', '/sys/logs/', async (page) => {
  const others = page.locator('.dlux-ribbon .form-group:not(.dlux-ribbon-search)').first();
  const search = () => page.$eval('.dlux-ribbon-search input', (field) => Math.round(field.getBoundingClientRect().width));
  const room = await search();
  await page.click('[data-dlux-ribbon-filters]');
  assert.equal(await search(), room);
  for (const inPlace of [true, false]) {
    const year = page.locator('.dlux-ribbon select[name="year"]');
    if (!inPlace) await page.evaluate(() => { delete window.DluxInplace; });
    await year.evaluate((select) => {
      window.e2eOld = true;
      select.focus();
      select.value = select.value ? '' : Array.from(select.options).find((option) => option.value).value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await page.waitForURL(inPlace ? /year=\d/ : /year=(&|$)/);
    await page.waitForLoadState('networkidle');
    await page.waitForFunction(() => document.querySelector('.dlux-ribbon-header')?.classList.contains('is-filtering'));
    assert.equal(await page.evaluate(() => window.e2eOld === true), inPlace);
    assert.equal(await others.isVisible(), true);
    assert.equal(await page.getAttribute('[data-dlux-ribbon-filters]', 'aria-expanded'), 'true');
    if (inPlace) assert.equal(await page.evaluate(() => document.activeElement.name), 'year');
  }
  // Another page starts closed, and so does this one after a visit elsewhere.
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  await page.goto(`${BASE}/sys/logs/`, { waitUntil: 'networkidle' });
  assert.equal(await others.isVisible(), false);
}));

test('a menu left open goes when the phone is turned, and an older ribbon template keeps its filters', () => on(390, 'en', '/sys/users/', async (page) => {
  await page.click('[data-dlux-ribbon-more]');
  assert.equal(await page.locator('.dlux-ribbon-menu').isVisible(), true);
  await page.setViewportSize({ width: 844, height: 390 });
  assert.equal(await page.locator('.dlux-ribbon-menu').isVisible(), false);
  await page.setViewportSize({ width: 390, height: 780 });
  await page.goto(`${BASE}/sys/logs/`, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.querySelector('.dlux-ribbon-filters').remove());
  assert.equal(await page.locator('.dlux-ribbon .form-group:not(.dlux-ribbon-search)').first().isVisible(), true);
}));
