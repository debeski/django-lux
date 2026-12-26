// Tabs, filters, sorting and paging on a page that may be left in place, and one
// element drawn again on its own (dlux/base/js/inplace.js). `window.e2eKept` is lost
// with a page load.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { content, difference } from './inplace_tools.mjs';

const LOGS = '/sys/logs/';
const USERS = '/sys/users/';

let server;
let browser;

before(async () => {
  server = await startServer({ manyLogs: 60, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function onPage(address, run, prefs) {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    if (prefs) {
      await page.goto(BASE + address, { waitUntil: 'networkidle' });
      await page.evaluate((body) => window.updatePreferences(body), prefs);
    }
    await page.goto(BASE + address, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.e2eKept = true; });
    await run(page, errors);
    assert.equal(await page.evaluate(() => window.e2eKept === true), true, 'the page was loaded');
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
}

async function shown(page, wanted) {
  await page.waitForURL(wanted);
  await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
  await page.waitForLoadState('networkidle');
}

const query = (page, name) => new URL(page.url()).searchParams.get(name);
const top = (page) => page.evaluate(() => Math.round(document.getElementById('mainContent').scrollTop));
const focused = (page) => page.evaluate(() => {
  const element = document.activeElement;
  return element.closest('[data-dlux-table-col]')?.dataset.dluxTableCol || element.closest('.dlux-page-next') && 'next'
    || element.name || element.id;
});

for (const [name, prefs] of [['English', { language: 'en', theme: 'light' }], ['Arabic', { language: 'ar', theme: 'dark' }]]) {
  test(`sorting keeps the place and the focus, and is what a load shows (${name})`, () => onPage(LOGS, async (page) => {
    const link = page.locator('[data-dlux-table-col="number"] .dlux-table-sort-link');
    const column = await link.evaluate((element) => element.closest('[data-dlux-table-col]').dataset.dluxTableCol);
    await link.focus();
    await page.keyboard.press('Enter');
    await shown(page, (url) => url.searchParams.has('sort'));
    assert.equal(await focused(page), column);
    await page.keyboard.press('Enter');
    await shown(page, (url) => (url.searchParams.get('sort') || '').startsWith('-'));
    assert.equal(await focused(page), column);
    await page.waitForTimeout(600);
    const inPlace = await content(page);
    const other = await page.context().newPage();
    await other.goto(page.url(), { waitUntil: 'networkidle' });
    await other.waitForTimeout(600);
    assert.deepEqual(difference(await content(other), inPlace), []);
    await other.close();
  }, prefs));
}

test('a search keeps the focus and the caret, and Back takes it away', () => onPage(LOGS, async (page) => {
  const field = page.locator('.dlux-ribbon input[type="text"], .dlux-ribbon input[type="search"], .dlux-filter input[name]').first();
  const name = await field.getAttribute('name');
  await field.fill('nobody-writes-this');
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('Enter');
  await shown(page, (url) => url.searchParams.get(name) === 'nobody-writes-this');
  assert.equal(await page.locator('.dlux-table-empty-row').count(), 1);
  assert.equal(await focused(page), name);
  assert.equal(await page.evaluate(() => document.activeElement.selectionStart), 'nobody-writes-this'.length - 1);
  await page.goBack();
  await shown(page, (url) => !url.searchParams.has(name));
  assert.equal(await page.locator('.dlux-table-empty-row').count(), 0);
}));

test('choosing in a filter list searches at once', () => onPage(LOGS, async (page) => {
  const list = page.locator('form.dlux-filter select:not([multiple]), form.dlux-ribbon select:not([multiple])').first();
  const name = await list.getAttribute('name');
  const value = await list.evaluate((element) => Array.from(element.options).find((option) => option.value).value);
  await list.evaluate((element, chosen) => {
    element.value = chosen;
    element.dispatchEvent(new Event('change', { bubbles: true }));
  }, value);
  await shown(page, (url) => url.searchParams.get(name) === value);
}));

test('paging from under the table shows the new rows from their start', () => onPage(LOGS, async (page) => {
  const text = () => page.locator('.dlux-table-body').innerText();
  const before = await text();
  await page.locator('.dlux-page-next a').scrollIntoViewIfNeeded();
  await page.locator('.dlux-page-next a').click();
  await shown(page, (url) => url.searchParams.has('page'));
  assert.notEqual(await text(), before);
  assert.equal(await focused(page), 'next');
  const [table, main] = await page.evaluate(() => ['.dlux-table-shell', '#mainContent']
    .map((selector) => Math.round(document.querySelector(selector).getBoundingClientRect().top)));
  assert.ok(table >= main - 2, `${table} above ${main}`);
}));

test('another number of rows needs no load', () => onPage(LOGS, async (page) => {
  const option = page.locator('.dlux-table-page-size__option:not(.is-active)').last();
  const wanted = (await option.innerText()).trim();
  await option.click();
  await shown(page, (url) => url.search.includes(`=${wanted}`));
  assert.equal((await page.locator('.dlux-table-page-size__option.is-active').innerText()).trim(), wanted);
  // The number is remembered, which changes the settings every page carries.
  await page.locator('.dlux-table-sort-link').first().click();
  await shown(page, (url) => url.searchParams.has('sort'));
}));

test('a link inside the page to another such page switches too', () => onPage('/sys/options/', async (page) => {
  await page.evaluate(() => {
    const link = document.createElement('a');
    link.href = '/sys/backup/';
    link.id = 'e2e-inside';
    document.getElementById('mainContent').append(link);
    link.click();
  });
  await shown(page, (url) => url.pathname === '/sys/backup/');
  await page.waitForSelector('.dlux-backup-page');
}));

test('a click another script has taken is left alone', () => onPage(USERS, async (page) => {
  await page.evaluate(() => {
    const link = document.createElement('a');
    link.href = '/sys/logs/';
    document.getElementById('mainContent').append(link);
    // Registered after everything else on the page.
    document.addEventListener('click', (event) => { if (event.target === link) event.preventDefault(); });
    link.click();
  });
  await page.waitForTimeout(500);
  assert.equal(new URL(page.url()).pathname, USERS);
}));

test('one element is drawn again on its own', () => onPage(USERS, async (page) => {
  const state = await page.evaluate(async () => {
    const card = document.querySelector('[data-dlux-users-page]');
    const beside = document.querySelector('#toggleScopes');
    const started = [];
    window.DluxDom.component('[data-dlux-users-page] .dlux-table-shell', () => { started.push('start'); return () => started.push('stop'); });
    card.dataset.e2eOld = '1';
    let parts = null;
    document.addEventListener('dlux:page-part-loaded', (event) => { parts = event.detail.parts.length; }, { once: true });
    const done = await window.DluxInplace.refresh('[data-dlux-users-page]');
    await new Promise((resolve) => setTimeout(resolve, 50));
    return {
      done, parts, started,
      old: document.querySelector('[data-dlux-users-page]').dataset.e2eOld || null,
      same: beside === document.querySelector('#toggleScopes'),
      none: await window.DluxInplace.refresh('.no-such-card'),
    };
  });
  assert.deepEqual(state, { done: true, parts: 1, started: ['start', 'stop', 'start'], old: null, same: true, none: false });
}));

test('an element is not drawn again when the answer is another page', () => onPage(USERS, async (page) => {
  await page.route((url) => url.pathname === USERS, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<h1>Sign in</h1>' }));
  assert.equal(await page.evaluate(() => {
    document.querySelector('[data-dlux-users-page]').dataset.e2eOld = '1';
    return window.DluxInplace.refresh('[data-dlux-users-page]');
  }), false);
  assert.equal(await page.getAttribute('[data-dlux-users-page]', 'data-e2e-old'), '1');
}));
