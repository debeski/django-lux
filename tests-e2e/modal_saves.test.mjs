// A save in the dynamic modal redraws the page's table without a page load, and
// loads the page again when the table alone would not show the save.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;
before(async () => {
  server = await startServer({ environment: { DLUX_E2E_MODAL_SAVES: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => {
  await browser?.close();
  await server?.stop();
});

const MODAL = '#universalDynamicModal';
const rows = (page) => page.locator('#mainContent .dlux-data-table tbody tr td:first-child').allInnerTexts();

/** Open `path` and mark the document, so a page load is noticed. */
async function open(page, path) {
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
  await page.evaluate(() => { window.__sameDocument = true; });
}
const kept = (page) => page.evaluate(() => window.__sameDocument === true);

async function form(page, trigger) {
  await page.click(trigger);
  await page.waitForSelector(`${MODAL}.show form [name="name"]`);
}

async function save(page, name, { more = false } = {}) {
  if (more) {
    await page.evaluate((modal) => {
      const button = Object.assign(document.createElement('button'), { type: 'submit', name: 'save_add_more', value: '1', textContent: 'more' });
      document.querySelector(`${modal} form`).append(button);
    }, MODAL);
  }
  await page.fill(`${MODAL} form [name="name"]`, name);
  await page.click(more ? `${MODAL} [name="save_add_more"]` : `${MODAL} [type="submit"]`);
}
async function closed(page) {
  await page.waitForSelector(MODAL, { state: 'hidden' });
  await page.waitForFunction(() => !document.querySelector('.modal-backdrop') && !document.body.classList.contains('modal-open'));
}

test('a save closes the modal and redraws the table on the same page', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await page.evaluate(() => {
      window.__refreshed = [];
      document.addEventListener('dlux:table-refreshed', (event) => window.__refreshed.push(event.detail.model));
    });
    await form(page, '#add');
    await save(page, 'Alpha');
    await page.waitForFunction(() => window.__refreshed.length === 1);
    await closed(page);
    assert.ok((await rows(page)).includes('Alpha'));
    assert.equal(await kept(page), true);
    assert.deepEqual(await page.evaluate(() => window.__refreshed), ['dlux.scope']);
    await page.waitForFunction(() => document.activeElement.classList.contains('dlux-table-shell'));

    await form(page, '#edit');
    await save(page, 'Renamed');
    await page.waitForFunction(() => window.__refreshed.length === 2);
    await closed(page);
    assert.ok((await rows(page)).includes('Renamed'));
    assert.equal(await kept(page), true);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('the notice of the save appears once and leaves on its own', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    await save(page, 'Noticed');
    await page.waitForSelector('#mainContent .dlux-flash');
    assert.equal(await kept(page), true);
    assert.equal(await page.locator('#mainContent .dlux-flash').count(), 1);
    await page.waitForSelector('#mainContent .dlux-flash', { state: 'detached', timeout: 10000 });
    await page.reload({ waitUntil: 'networkidle' });
    assert.equal(await page.locator('#mainContent .dlux-flash').count(), 0);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('save and add more shows each record and a fresh form without a page load', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    for (const name of ['More one', 'More two']) {
      await save(page, name, { more: true });
      await page.waitForFunction((text) => document.querySelector('#mainContent .dlux-data-table').textContent.includes(text), name);
      await page.waitForFunction((modal) => document.querySelector(`${modal}.show form [name="name"]`)?.value === ''
        && !document.querySelector(`${modal} [name="save_add_more"]`), MODAL);
    }
    assert.equal(await kept(page), true);
    await page.click(`${MODAL} .btn-close`);
    await closed(page);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a refused save stays in the modal and touches nothing else', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    const before = await rows(page);
    await form(page, '#add');
    await page.evaluate((modal) => { document.querySelector(`${modal} form`).noValidate = true; }, MODAL);
    await save(page, '');
    await page.waitForSelector(`${MODAL}.show .is-invalid`);
    assert.equal(await kept(page), true);
    assert.deepEqual(await rows(page), before);
  } finally { await ctx.close(); }
});

for (const beside of ['count', 'canvas']) {
  test(`the page loads again when more than the table shows the record (${beside})`, async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await open(page, `/modal-saves/?with=${beside}`);
      await form(page, '#add');
      await save(page, `Beside ${beside}`);
      await page.waitForFunction(() => !window.__sameDocument);
      await page.waitForLoadState('networkidle');
      assert.ok((await rows(page)).includes(`Beside ${beside}`));
      // Its notice was already taken by the comparison, and is not lost.
      assert.equal(await page.locator('#mainContent .dlux-flash').count(), 1);
      if (beside === 'count') assert.equal(await page.innerText('#count'), `${(await rows(page)).length} scopes`);
      assert.equal(await page.locator(`${MODAL}.show`).count(), 0);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}

test('save and add more opens its form again after a page load', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/?with=count');
    await form(page, '#add');
    await save(page, 'More by loading', { more: true });
    await page.waitForFunction(() => !window.__sameDocument);
    await page.waitForSelector(`${MODAL}.show form [name="name"]`);
    assert.equal(await page.inputValue(`${MODAL} form [name="name"]`), '');
    assert.ok((await rows(page)).includes('More by loading'));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a control a script may listen to in the table means a page load', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await page.evaluate(() => document.querySelector('#mainContent .dlux-data-table tbody td').append(document.createElement('button')));
    await form(page, '#add');
    await save(page, 'Bound');
    await page.waitForFunction(() => !window.__sameDocument);
  } finally { await ctx.close(); }
});

test('a page that cannot be asked for again is loaded', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    let refused = false;
    await page.route('**/modal-saves/', (route) => {
      if (refused || route.request().resourceType() !== 'fetch') return route.continue();
      refused = true;
      return route.abort();
    });
    await save(page, 'Offline moment');
    await page.waitForFunction(() => !window.__sameDocument);
    await page.waitForLoadState('networkidle');
    assert.equal(refused, true);
    assert.ok((await rows(page)).includes('Offline moment'));
  } finally { await ctx.close(); }
});

for (const width of [1280, 390]) {
  test(`the Users page redraws after adding a user, ${width} px wide`, async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width, height: 844 });
      await open(page, '/sys/users/');
      const launchers = await page.locator('[data-personal-columns-launch]').count();
      await page.evaluate(() => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url: '/sys/modals/users/', title: 'Add' } } })));
      await page.waitForSelector(`${MODAL}.show form [name="username"]`);
      await page.fill(`${MODAL} [name="username"]`, `added${width}`);
      await page.fill(`${MODAL} [name="password1"]`, 'S0me-long-pass-phrase');
      await page.fill(`${MODAL} [name="password2"]`, 'S0me-long-pass-phrase');
      for (const field of ['first_name', 'last_name']) {
        if (await page.locator(`${MODAL} [name="${field}"]`).count()) await page.fill(`${MODAL} [name="${field}"]`, 'Added');
      }
      await page.evaluate((modal) => {
        const form = document.querySelector(`${modal} form`);
        form.requestSubmit();
      }, MODAL);
      await closed(page);
      assert.equal(await kept(page), true, 'the page was loaded again');
      assert.ok((await page.innerText('#mainContent .dlux-data-table')).includes(`added${width}`));
      assert.equal(await page.locator('[data-personal-columns-launch]').count(), launchers);
      // The new rows take part in the row menu.
      if (width === 1280) {
        await page.locator('#mainContent .dlux-data-table tbody tr').first().click({ button: 'right' });
        await page.waitForFunction(() => Array.from(document.querySelectorAll('[class*="context-menu"]')).some((menu) => menu.offsetParent !== null || getComputedStyle(menu).display !== 'none'));
      }
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}
