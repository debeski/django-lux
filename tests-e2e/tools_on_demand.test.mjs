// Date fields, uploads, lookups and row menus: a page that shows none loads none of their files
// (dlux/lazy_assets.py), and they work the moment such markup arrives: in the dynamic modal, in a
// table drawn again, or put on the page by a project script.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const TOOLS = /vanillajs-datepicker\/datepicker|dlux\/(lookup\/js|helpers\/(filefield\/js|asset_picker\/js|context_menu))\//;
const PLAIN = '/sys/registrations/';
const IDENTITY_STEP = 0;

let server;
let browser;
before(async () => { server = await startServer(); browser = await chromium.launch(); });
after(async () => { await browser?.close(); await server?.stop(); });

async function onPlainPage(run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  const fetched = [];
  page.on('request', (request) => { if (TOOLS.test(request.url())) fetched.push(new URL(request.url()).pathname); });
  try {
    await page.goto(BASE + PLAIN, { waitUntil: 'networkidle' });
    assert.deepEqual(fetched, [], 'the page loads a tool it does not show');
    await run(page, fetched);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
}

const add = (page, html) => page.evaluate((markup) => {
  document.querySelector('#mainContent').insertAdjacentHTML('beforeend', markup);
}, html);

test('a row that arrives has its menu, by right click and by its button', () => onPlainPage(async (page, fetched) => {
  const actions = JSON.stringify([{ label: 'Open', type: 'event', event: 'e2e:open', dblclick: true }]).replaceAll('"', '&quot;');
  await add(page, `<table><tbody><tr id="row" data-dlux-context="true" data-dlux-actions="${actions}"><td>row
    <button type="button" class="dlux-row-actions-trigger">...</button></td></tr></tbody></table>`);
  await page.waitForFunction(() => window.__dluxContextMenuInitialized);
  await page.locator('#row td').click({ button: 'right', position: { x: 3, y: 5 } });
  assert.equal(await page.locator('#dluxContextMenu.show .context-menu-item').textContent(), 'Open');
  await page.keyboard.press('Escape');
  await page.mouse.click(5, 400);
  assert.equal(await page.locator('#dluxContextMenu').isVisible(), false);
  await page.evaluate(() => document.addEventListener('e2e:open', () => { window.opened = (window.opened || 0) + 1; }));
  await page.click('.dlux-row-actions-trigger');
  await page.click('#dluxContextMenu .context-menu-item');
  await page.locator('#row td').dblclick({ position: { x: 3, y: 5 } });
  assert.equal(await page.evaluate(() => window.opened), 2);
  assert.equal(fetched.filter((path) => path.endsWith('.js')).length, 1);
}));

test('a date field that a project script adds opens its calendar', () => onPlainPage(async (page) => {
  await add(page, '<input id="day" class="form-control dlux-datepicker" autocomplete="off">');
  await page.evaluate(() => window.initDluxDatepickers(document.querySelector('#mainContent')));
  await page.waitForFunction(() => document.querySelector('#day').datepicker);
  await page.click('#day');
  await page.waitForSelector('.datepicker.active');
}));

test('a file field that a project script adds is ready, whether or not the script asks', () => onPlainPage(async (page) => {
  const field = await (await page.request.get(`${BASE}/sys/backup/`)).text();
  const markup = await page.evaluate((html) => new DOMParser().parseFromString(html, 'text/html')
    .querySelector('[data-dlux-file-widget]').outerHTML, field);
  await add(page, markup);
  await page.evaluate(() => window.initFileFieldWidgets(document));
  await page.waitForFunction(() => document.querySelector('[data-dlux-file-widget]').dataset.dluxFileReady === 'true');
  const chosen = page.locator('#mainContent [data-dlux-file-widget] input[type="file"]').first();
  await chosen.setInputFiles({ name: 'week.dlb', mimeType: 'application/octet-stream', buffer: Buffer.from('x') });
  await page.waitForFunction(() => document.querySelector('[data-dlux-file-widget]').textContent.includes('week.dlb'));
}));

test('a form in the modal has its tools before it is shown', () => onPlainPage(async (page, fetched) => {
  await page.route('**/e2e-form/', (route) => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ html: `<form><input id="when" class="form-control dlux-datepicker">
      <div data-dlux-lookup><input id="party" data-lookup-text><input type="hidden" data-lookup-value>
      <datalist data-lookup-options><option value="North Supplies" data-id="4"></option></datalist><div data-lookup-list hidden></div></div></form>` }),
  }));
  const ready = await page.evaluate(() => new Promise((resolve) => {
    document.addEventListener('dlux:modal-content-loaded', () => queueMicrotask(() => resolve({
      library: typeof window.Datepicker, picker: !!document.querySelector('#when').datepicker,
    })), { once: true });
    document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url: '/e2e-form/', title: 'Form' } } }));
  }));
  assert.equal(ready.library, 'function');
  await page.waitForFunction(() => document.querySelector('#when').datepicker);
  await page.waitForFunction(() => document.querySelector('[data-dlux-lookup]').dataset.lookupBound === '1');
  assert.ok(!fetched.some((path) => path.includes('filefield')), 'the form has no file field');
}));

test('the picture picker works in a settings step opened from a page without one', () => onPlainPage(async (page) => {
  await page.evaluate((step) => document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
    detail: { data: { url: `/sys/modals/manager/dlux/SystemSettings/1/?step=${step}`, title: 'Identity' } },
  })), IDENTITY_STEP);
  const picker = page.locator('#universalDynamicModal.show [data-asset-picker]:visible').first();
  await picker.locator('[data-dlux-file-library]').click();
  assert.equal(await picker.locator('[data-asset-picker-library]').isVisible(), true);
}));

test('a page that shows a tool links its files, as before', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/reports/`, { waitUntil: 'domcontentloaded' });
    assert.equal(await page.evaluate(() => typeof window.Datepicker), 'function');
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'domcontentloaded' });
    assert.equal(await page.evaluate(() => window.__dluxContextMenuInitialized), true);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
