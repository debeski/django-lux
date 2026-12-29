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
