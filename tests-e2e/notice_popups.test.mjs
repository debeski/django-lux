// window.showToast(): a notice without a page load, drawn like the server's own.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server, browser;
before(async () => {
  server = await startServer({ configured: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const NOTICE = '[data-dlux-flash-timeout] .alert';
const SHOTS = process.env.E2E_SHOTS;
const PREFERENCES = '**/api/preferences/update/';

/** Flip a switch that saves at once, whichever tab it is on. */
const flip = (page) => page.evaluate(() => {
  const toggle = document.querySelector('[data-assist-pref="sticky_forms"]');
  toggle.checked = !toggle.checked;
  toggle.dispatchEvent(new Event('change', { bubbles: true }));
  return toggle.checked ? toggle.dataset.enabledMessage : toggle.dataset.disabledMessage;
});

test('a kept choice says so, a refused one says that it is not saved', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await page.route(PREFERENCES, (route) => route.fulfill({ status: 500, body: '{}' }));
    let answered = page.waitForResponse(PREFERENCES);
    await flip(page);
    await answered;
    const refused = page.locator(`${NOTICE}.alert-danger`);
    await refused.waitFor();
    assert.equal(await refused.locator('.dlux-alert__message').textContent(), 'The change was not saved. Try again.');
    assert.equal(await page.locator(NOTICE).count(), 1);
    await refused.waitFor({ state: 'detached' });

    await page.unroute(PREFERENCES);
    answered = page.waitForResponse(PREFERENCES);
    const said = await flip(page);
    assert.equal((await answered).ok(), true);
    await page.locator(NOTICE).waitFor();
    assert.equal(await page.locator(`${NOTICE} .dlux-alert__message`).textContent(), said);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/notice-saved.png` });
    await page.locator(NOTICE).waitFor({ state: 'detached', timeout: 6000 });
  } finally { await ctx.close(); }
});

test('its look, its number, its text as text, and its place above a window', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    const looks = await page.evaluate(() => ['success', 'info', 'warning', 'error', undefined].map((kind) => {
      const notice = window.showToast('<b>Text</b>', kind);
      return [notice.className.match(/alert-(\w+)/)[1], notice.getAttribute('role'), notice.querySelector('b') === null,
        notice.querySelector('.dlux-alert__message').textContent];
    }));
    assert.deepEqual(looks.map(([look, role]) => [look, role]), [['success', 'status'], ['info', 'status'], ['warning', 'status'], ['danger', 'alert'], ['info', 'status']]);
    assert.ok(looks.every(([, , plain, text]) => plain && text === '<b>Text</b>'));
    assert.equal(await page.locator(NOTICE).count(), 3, 'the oldest make room');
    assert.equal(await page.evaluate(() => window.showToast('  ')), null);
    await page.locator(NOTICE).first().waitFor({ state: 'detached' });
    await page.waitForFunction((notice) => !document.querySelector(notice), NOTICE);

    await page.click('.dlux-system-settings-tile[data-dlux-settings-step="logging"]');
    await page.waitForSelector('#universalDynamicModal.show form');
    await page.waitForTimeout(500);
    await page.evaluate(() => window.showToast('Above', 'error'));
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/notice-over-window.png` });
    await page.locator(`${NOTICE} .btn-close`).click();
    await page.locator(NOTICE).waitFor({ state: 'detached', timeout: 1500 });
    assert.equal(await page.locator('#universalDynamicModal.show').count(), 1);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test("a project's own function stays", async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await page.addInitScript(() => { window.showToast = () => 'own'; });
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    assert.equal(await page.evaluate(() => window.showToast('x')), 'own');
  } finally { await ctx.close(); }
});
