// A window closed while it saves: the answer arrives when the person is elsewhere already, and what
// they do now always wins. And a save whose answer is lost: the page shows what became of it.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/late_saves.test.mjs'
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;
before(async () => {
  server = await startServer({ environment: { DLUX_E2E_MODAL_SAVES: '1', DLUX_E2E_INPLACE: '1' } });
  browser = await chromium.launch();
  // The record that the tests change.
  const { ctx, page } = await loggedInPage(browser);
  await page.goto(`${BASE}/modal-saves/`, { waitUntil: 'networkidle' });
  await openForm(page, '#add');
  await page.fill(`${MODAL} form [name="name"]`, 'First');
  await page.click(`${MODAL} [type="submit"]`);
  await row(page, 'First').waitFor();
  await ctx.close();
}, { timeout: 120000 });
after(async () => {
  await browser?.close();
  await server?.stop();
});

const MODAL = '#universalDynamicModal';
const LIST = '/modal-saves/?with=count';
const row = (page, name) => page.locator('#mainContent .dlux-data-table tbody tr', { hasText: name });
const notice = (page, words) => page.locator('.alert:visible', { hasText: words });
const pathOf = (page) => new URL(page.url()).pathname;
const closed = (page) => page.waitForFunction(() => !document.querySelector('.modal.show, .modal-backdrop') && !document.body.classList.contains('modal-open'));
const NO_ANSWER = 'The server did not answer, so this may already be saved.';

async function openForm(page, trigger) {
  await page.click(trigger);
  await page.waitForSelector(`${MODAL}.show form :is([name="name"], input[type="checkbox"])`);
  await page.waitForFunction((modal) => !window.bootstrap.Modal.getInstance(document.querySelector(modal))._isTransitioning, MODAL);
  await page.waitForTimeout(400);
}

/** Save the window that is open, close it before the answer, and return what lets the answer come. */
async function closeWhileSaving(page, reply = (route) => route.fallback()) {
  let send;
  const held = new Promise((resolve) => { send = resolve; });
  await page.route('**/*', async (route) => {
    if (route.request().method() !== 'POST' || /preferences/.test(route.request().url())) return route.fallback();
    await held;
    return reply(route);
  });
  await page.locator(`${MODAL} [type="submit"]:visible`).last().click();
  await page.waitForSelector(`${MODAL} form[inert]`, { state: 'attached' });
  await page.click(`${MODAL} .btn-close`);
  await closed(page);
  await page.evaluate(() => { window.__sameDocument = true; });
  return send;
}
const kept = (page) => page.evaluate(() => window.__sameDocument === true);

/** A page where nothing but the whole page would show the save. */
async function openWithoutTable(page, { inplace = true } = {}) {
  await page.goto(`${BASE}${LIST}`, { waitUntil: 'networkidle' });
  await page.evaluate((stays) => {
    if (!stays) delete window.DluxInplace;
    document.querySelectorAll('[data-dlux-table-model]').forEach((table) => table.removeAttribute('data-dlux-table-model'));
    const text = Object.assign(document.createElement('textarea'), { id: 'text' });
    document.querySelector('#mainContent').prepend(text);
  }, inplace);
}

const slowly = (page, path) => page.route((url) => url.pathname === path, async (route) => {
  await new Promise((resolve) => { setTimeout(resolve, 1500); });
  return route.fallback().catch(() => {});
});

for (const [name, inplace, path] of [
  ['a link in place', true, '/inplace/a/'], ['a link with a page load', true, '/accounts/profile/?x=1'], ['a link of a page without in-place pages', false, '/inplace/a/'],
]) {
  test(`${name}, clicked before the answer, is followed`, async () => {
    const { ctx, page } = await loggedInPage(browser);
    try {
      await openWithoutTable(page, { inplace });
      await page.evaluate(({ href, load }) => {
        const link = Object.assign(document.createElement('a'), { id: 'go', className: 'btn position-relative z-3', href, textContent: 'go' });
        if (load) link.addEventListener('click', (event) => { event.preventDefault(); window.location.assign(href); });
        document.querySelector('#mainContent').prepend(link);
      }, { href: path, load: path.includes('?') || !inplace });
      await openForm(page, '#edit');
      await page.fill(`${MODAL} form [name="name"]`, `Late ${name}`);
      const send = await closeWhileSaving(page);
      const there = path.split('?')[0];
      await slowly(page, there);
      await page.click('#go', { noWaitAfter: true });
      await page.waitForTimeout(300);
      send();
      await page.waitForURL((url) => url.pathname === there, { timeout: 8000 });
      await notice(page, 'Saved.').waitFor();
      await page.waitForTimeout(1500);
      assert.equal(pathOf(page), there);
      await page.goto(`${BASE}${LIST}`);
      assert.equal(await row(page, `Late ${name}`).count(), 1);
    } finally { await ctx.close(); }
  });
}

for (const inplace of [true, false]) {
  test(`what was typed after closing stays, ${inplace ? 'with' : 'without'} in-place pages`, async () => {
    const { ctx, page } = await loggedInPage(browser);
    try {
      await openWithoutTable(page, { inplace });
      await openForm(page, '#edit');
      const send = await closeWhileSaving(page);
      await page.fill('#text', 'A long text of mine');
      await page.focus('#edit');
      send();
      await notice(page, 'Saved.').waitFor();
      await page.waitForTimeout(1500);
      assert.equal(await page.inputValue('#text'), 'A long text of mine');
      assert.equal(await kept(page), true);
    } finally { await ctx.close(); }
  });

  test(`where nothing else happened the page shows the save and says so, ${inplace ? 'with' : 'without'} in-place pages`, async () => {
    const { ctx, page } = await loggedInPage(browser);
    try {
      await openWithoutTable(page, { inplace });
      await openForm(page, '#edit');
      await page.fill(`${MODAL} form [name="name"]`, `Shown ${inplace}`);
      const send = await closeWhileSaving(page);
      // Longer than a notice stays.
      if (!inplace) await page.route(/with=count/, async (route) => { await new Promise((done) => { setTimeout(done, 5000); }); return route.fallback(); });
      send();
      await row(page, `Shown ${inplace}`).waitFor();
      await notice(page, 'Saved.').waitFor();
      assert.equal(await kept(page), inplace);
      assert.equal(await notice(page, 'Saved.').count(), 1);
      await page.waitForFunction(() => document.activeElement.id === 'edit');
    } finally { await ctx.close(); }
  });
}

test('a table of the saved model is redrawn beside what was typed', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/modal-saves/`, { waitUntil: 'networkidle' });
    await openForm(page, '#edit');
    await page.fill(`${MODAL} form [name="name"]`, 'Redrawn');
    const send = await closeWhileSaving(page);
    await page.evaluate(() => document.body.append(Object.assign(document.createElement('textarea'), { id: 'text' })));
    await page.fill('#text', 'Mine');
    send();
    await row(page, 'Redrawn').waitFor();
    await notice(page, 'Saved.').waitFor();
    assert.equal(await page.inputValue('#text'), 'Mine');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'text');
  } finally { await ctx.close(); }
});

for (const [language, words, width] of [['en', 'Saved.', 1280], ['ar', 'تم الحفظ.', 390]]) {
  test(`a settings window closed while it saves says that it is saved, also after the page load (${language})`, async () => {
    const { ctx, page } = await loggedInPage(browser);
    const speak = (code) => page.evaluate((chosen) => fetch('/sys/api/preferences/update/', {
      method: 'POST', body: JSON.stringify({ language: chosen }),
      headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content, 'Content-Type': 'application/json' },
    }).then((response) => response.ok), code);
    try {
      await page.setViewportSize({ width, height: 844 });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      assert.equal(await speak(language), true);
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await openForm(page, '[data-dlux-settings-step="search"]');
      await page.locator(`${MODAL} form input[type="checkbox"]:visible`).first().click();
      (await closeWhileSaving(page))();
      await page.waitForFunction(() => !window.__sameDocument && document.readyState === 'complete');
      await notice(page, words).waitFor();
      assert.equal(await notice(page, words).count(), 1);
      await page.reload({ waitUntil: 'networkidle' });
      await page.waitForTimeout(4000);
      await page.reload({ waitUntil: 'networkidle' });
      assert.equal(await notice(page, words).count(), 0, 'it is told once');
    } finally {
      await speak('en');
      await ctx.close();
    }
  });
}

/** The server stores it, and the browser never hears of it. */
const lost = async (route) => {
  await route.fetch();
  return route.abort();
};
const lostBehindProxy = async (route) => {
  await route.fetch();
  return route.fulfill({ status: 504, body: '<h1>Gateway Timeout</h1>' });
};

for (const [name, answer, table] of [
  ['a table', lost, true], ['the whole page', lost, false], ['a table, after a proxy gave up,', lostBehindProxy, true],
]) {
  test(`after a lost answer ${name} behind the window shows the record`, async () => {
    const { ctx, page } = await loggedInPage(browser);
    try {
      await (table ? page.goto(`${BASE}/modal-saves/`, { waitUntil: 'networkidle' }) : openWithoutTable(page));
      for (const way of ['open', 'closed']) {
        const record = `Lost ${name} ${way}`;
        await openForm(page, '#add');
        await page.fill(`${MODAL} form [name="name"]`, record);
        if (way === 'open') {
          await page.route('**/modal-saves/scope/', (route) => (route.request().method() === 'POST' ? answer(route) : route.fallback()));
          await page.click(`${MODAL} [type="submit"]`);
          await page.locator(`${MODAL} [data-dlux-not-saved]`, { hasText: NO_ANSWER }).waitFor();
          await page.click(`${MODAL} .btn-close`);
          await closed(page);
          await page.unroute('**/modal-saves/scope/');
        } else {
          (await closeWhileSaving(page, answer))();
          await notice(page, NO_ANSWER).waitFor();
          assert.equal(await notice(page, 'was not saved').count(), 0);
        }
        await row(page, record).waitFor();
        await page.waitForFunction(() => document.activeElement.id === 'add');
      }
      await page.waitForTimeout(500);
      assert.equal(await notice(page, NO_ANSWER).count(), 1);
    } finally { await ctx.close(); }
  });
}

test('with the server out of reach a lost answer leaves the page where it is', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await openWithoutTable(page, { inplace: false });
    await openForm(page, '#add');
    await page.evaluate(() => { window.__sameDocument = true; });
    await ctx.setOffline(true);
    await page.fill(`${MODAL} form [name="name"]`, 'Nowhere');
    await page.click(`${MODAL} [type="submit"]`);
    await page.locator(`${MODAL} [data-dlux-not-saved]`, { hasText: NO_ANSWER }).waitFor();
    await page.click(`${MODAL} .btn-close`);
    await closed(page);
    await page.waitForTimeout(1500);
    assert.equal(await kept(page), true);
    assert.equal(pathOf(page), '/modal-saves/');
  } finally { await ctx.close(); }
});
