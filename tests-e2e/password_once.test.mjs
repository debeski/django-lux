// The current password is asked for once in ten minutes. The sign-in counts, the
// "are you sure" window always opens, and some actions ask every time.

import { test, before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const WINDOW = '[data-dlux-confirm-modal].show';
const FIELD = `${WINDOW} [data-dlux-confirm-password]`;
const CONFIRM = `${WINDOW} [data-dlux-confirm-submit]`;
const ERROR = `${WINDOW} [data-dlux-confirm-error]`;

let server, browser, ctx, page, errors;
before(async () => {
  server = await startServer({ ocrEngine: true, ocrModels: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function signIn(options = {}) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, ...options });
  const tab = await context.newPage();
  tab.setDefaultTimeout(10000);
  await tab.goto(`${BASE}/accounts/login/`);
  await tab.fill('[name="username"]', CREDENTIALS.username);
  await tab.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([tab.waitForURL((url) => !url.pathname.includes('/login/')), tab.click('button[type="submit"]')]);
  return { context, tab };
}

beforeEach(async () => {
  ({ context: ctx, tab: page } = await signIn());
  errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
});
afterEach(async () => { await ctx.close(); });

const options = () => page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
const profile = (section = 'profile') => page.goto(`${BASE}/accounts/profile/?section=${section}`, { waitUntil: 'networkidle' });
const click = (selector) => page.evaluate((target) => document.querySelector(target).click(), selector);
/** Ten minutes passed for the server; the browser's note of it is still there. */
const earlier = async () => assert.equal(await page.evaluate(() => fetch('/e2e/password-earlier/').then((r) => r.status)), 200);
const closed = () => page.locator('[data-dlux-confirm-modal]').waitFor({ state: 'hidden' });

async function posted(address, act) {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes(address)), act()]);
  return { status: response.status(), sent: new URLSearchParams(response.request().postData() || '') };
}

async function speak(lang) {
  await profile();
  assert.equal(await page.evaluate(async (language) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language }),
  })).status, lang), 200);
}

test('after signing in the window asks "are you sure" and nothing else', async () => {
  await options();
  await click('[data-force-pass-change-open]');
  await page.waitForSelector(CONFIRM);
  await page.waitForTimeout(400);
  assert.equal(await page.isVisible(FIELD), false);
  await page.screenshot({ path: `${SHOTS}password-once-not-asked.png` });
  const answer = await posted('/force-password-change-all/', () => page.click(CONFIRM));
  assert.equal(answer.status, 200);
  await closed();
  assert.deepEqual(errors, []);
});

test('when the ten minutes ran out meanwhile, the field appears with the answer', async () => {
  await options();
  await earlier();
  await click('[data-force-pass-change-open]');
  await page.waitForSelector(CONFIRM);
  assert.equal(await page.isVisible(FIELD), false);
  assert.equal((await posted('/force-password-change-all/', () => page.click(CONFIRM))).status, 400);
  await page.waitForSelector(FIELD, { state: 'visible' });
  assert.match(await page.innerText(ERROR), /Please enter your current password/);
  await page.waitForFunction(() => document.activeElement?.matches('[data-dlux-confirm-password]'));
  await page.screenshot({ path: `${SHOTS}password-once-asked-after-all.png` });
  // Empty is not sent; wrong is said and can be typed again at once; Enter sends.
  await page.click(CONFIRM);
  assert.match(await page.innerText(ERROR), /Please enter your current password/);
  await page.fill(FIELD, 'not it');
  assert.equal((await posted('/force-password-change-all/', () => page.press(FIELD, 'Enter'))).status, 400);
  await page.waitForFunction(() => /incorrect/.test(document.querySelector('[data-dlux-confirm-error]').textContent));
  await page.waitForFunction(() => document.activeElement?.matches('[data-dlux-confirm-password]'));
  await page.fill(FIELD, CREDENTIALS.password);
  assert.equal((await posted('/force-password-change-all/', () => page.press(FIELD, 'Enter'))).status, 200);
  await closed();
  // Typed once, so the next question is left out again.
  await click('[data-force-pass-change-open]');
  await page.waitForSelector(CONFIRM);
  assert.equal(await page.isVisible(FIELD), false);
  assert.equal((await posted('/force-password-change-all/', () => page.click(CONFIRM))).status, 200);
  assert.deepEqual(errors, []);
});

test('a browser that forgot asks, and a wrong password is refused even within the ten minutes', async () => {
  await options();
  await ctx.clearCookies({ name: 'dlux_password_typed' });
  await click('[data-force-pass-change-open]');
  await page.fill(FIELD, 'not it');
  assert.equal((await posted('/force-password-change-all/', () => page.click(CONFIRM))).status, 400);
  assert.match(await page.innerText(ERROR), /incorrect/);
});

test('ending a session is not asked again, trusting this browser is', async () => {
  const other = await signIn();
  try {
    await profile('devices');
    await page.locator('.profile-session-revoke-form button[type="submit"]').first().click();
    await page.waitForSelector(CONFIRM);
    assert.equal(await page.isVisible(FIELD), false);
    const answer = await posted('/revoke/', () => page.click(CONFIRM));
    assert.deepEqual([answer.status, answer.sent.get('current_password')], [200, '']);
    await page.waitForLoadState('networkidle');

    const trust = page.locator('.profile-session-trust-form button');
    await trust.click();
    await page.waitForSelector(FIELD, { state: 'visible' });
    await page.click(CONFIRM);
    assert.match(await page.innerText(ERROR), /Please enter your current password/);
    assert.deepEqual(errors, []);
  } finally { await other.context.close(); }
});

test('data reset shows its list at once and always asks before the run', async () => {
  await options();
  await click('[data-data-reset-open]');
  const dialog = page.locator('[data-data-reset-modal].show');
  await dialog.waitFor();
  assert.equal(await page.locator(WINDOW).count(), 0);
  await dialog.locator('input[data-model="dlux.activitylog"]').check({ force: true });
  await page.waitForTimeout(400);
  await dialog.locator('[data-data-reset-execute]').click();
  await page.waitForSelector(FIELD, { state: 'visible' });
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${SHOTS}password-once-data-reset.png` });
  await page.fill(FIELD, 'not it');
  assert.equal((await posted('/data-reset/execute/', () => page.click(CONFIRM))).status, 400);
  await page.waitForFunction(() => /incorrect/.test(document.querySelector('[data-dlux-confirm-error]').textContent));
  await page.fill(FIELD, CREDENTIALS.password);
  const answer = await posted('/data-reset/execute/', () => page.click(CONFIRM));
  assert.deepEqual([answer.status, answer.sent.getAll('models'), answer.sent.get('mode')], [200, ['dlux.activitylog'], 'soft']);
  await closed();
  await page.waitForFunction(() => document.querySelector('[data-data-reset-result]').className.includes('alert-success'));
  assert.deepEqual(errors, []);
});

test('a list that cannot be loaded says so in the dialog', async () => {
  await options();
  await page.route('**/data-reset/preview/', (route) => route.fulfill({ status: 500, json: {} }));
  await click('[data-data-reset-open]');
  await page.waitForFunction(() => /Unable to load/.test(document.querySelector('[data-data-reset-result]').textContent));
  assert.equal(await page.isDisabled('[data-data-reset-open]'), false);
});

/** The next POST to `address` is answered after `ms`; a given answer replaces the server's. */
async function slow(address, ms, answer) {
  await page.route(address, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, ms));
    await (answer ? route.fulfill(answer) : route.continue());
  }, { times: 1 });
}

test('the window stays while its request runs, and works again after it', async () => {
  await options();
  await slow('**/force-password-change-all/', 2500);
  await click('[data-force-pass-change-open]');
  await page.waitForSelector(CONFIRM);
  await page.waitForTimeout(400);
  const answer = posted('/force-password-change-all/', () => page.click(CONFIRM));
  await page.waitForSelector(`${CONFIRM}:disabled .spinner-border`);
  for (const button of await page.locator(`${WINDOW} [data-bs-dismiss="modal"]`).all()) {
    assert.equal(await button.isDisabled(), true);
  }
  // A click on its text puts the keyboard into the window; the other lands beside it.
  await page.click(`${WINDOW} [data-dlux-confirm-description]`);
  await page.keyboard.press('Escape');
  await page.mouse.click(5, 450);
  await page.waitForTimeout(500);
  assert.equal(await page.locator(WINDOW).count(), 1);
  assert.equal((await answer).status, 200);
  await closed();
  await click('[data-force-pass-change-open]');
  await page.waitForSelector(`${CONFIRM}:enabled`);
  await page.waitForTimeout(400);
  await page.click(`${WINDOW} [data-dlux-confirm-cancel]`);
  await closed();
  assert.deepEqual(errors, []);
});

test('an answer that is a page, or none at all, is said in words', async () => {
  await options();
  for (const answer of [{ status: 502, contentType: 'text/html', body: '<h1>Bad gateway</h1>' }, null]) {
    if (answer) await slow('**/force-password-change-all/', 0, answer);
    else await page.route('**/force-password-change-all/', (route) => route.abort(), { times: 1 });
    await click('[data-force-pass-change-open]');
    await page.waitForSelector(CONFIRM);
    await page.waitForTimeout(400);
    await page.click(CONFIRM);
    await page.waitForFunction(() => /No answer came back/.test(document.querySelector('[data-dlux-confirm-error]').textContent));
    assert.equal(await page.isVisible(FIELD), false);
    // The keyboard is back in the window, too.
    await page.waitForFunction(() => document.activeElement?.closest('[data-dlux-confirm-modal]'));
    await page.keyboard.press('Escape');
    await closed();
  }
  const other = await signIn();
  try {
    await profile('devices');
    await slow('**/revoke/', 0, { status: 502, contentType: 'text/html', body: '<h1>Bad gateway</h1>' });
    await page.locator('.profile-session-revoke-form button[type="submit"]').first().click();
    await page.waitForSelector(CONFIRM);
    await page.waitForTimeout(400);
    await page.click(CONFIRM);
    await page.waitForFunction(() => /No answer came back/.test(document.querySelector('[data-dlux-confirm-error]').textContent));
    assert.equal(await page.isVisible(FIELD), false);
  } finally { await other.context.close(); }
});

test('a reset that fails half way says so, and Cancel gives the list its keyboard back', async () => {
  await options();
  await slow('**/data-reset/preview/', 800);
  await page.click('[data-admin-command-toggle]');
  await page.click('[data-data-reset-open]');
  const dialog = page.locator('[data-data-reset-modal].show');
  await dialog.locator('[data-data-reset-list] .spinner-border').waitFor();
  assert.match(await dialog.locator('[data-data-reset-list]').innerText(), /Loading/);
  assert.equal(await dialog.locator('[data-data-reset-execute]').isDisabled(), true);
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${SHOTS}password-once-data-reset-loading.png` });
  await dialog.locator('input[data-model="dlux.activitylog"]').check({ force: true });
  await page.waitForTimeout(400);
  const run = dialog.locator('[data-data-reset-execute]');
  await run.click();
  await page.waitForSelector(FIELD, { state: 'visible' });
  await page.waitForTimeout(400);
  await page.keyboard.press('Escape');
  await closed();
  await page.waitForFunction(() => document.activeElement?.matches('[data-data-reset-execute]'));
  for (let i = 0; i < 12; i += 1) {
    await page.keyboard.press('Tab');
    // Past the last control the browser itself has the focus for one step: <body>.
    assert.equal(await page.evaluate(() => document.activeElement === document.body
      || Boolean(document.activeElement.closest('[data-data-reset-modal]')) || document.activeElement.outerHTML.slice(0, 120)), true);
  }
  await run.click();
  await page.fill(FIELD, CREDENTIALS.password);
  await slow('**/data-reset/execute/', 1200, { status: 500, json: { status: 'error', message: 'It failed half way.' } });
  await page.waitForTimeout(400);
  await page.click(CONFIRM);
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => /half way/.test(document.querySelector('[data-dlux-confirm-error]').textContent));
  assert.equal(await page.locator(WINDOW).count(), 1);
  await page.click(`${WINDOW} [data-dlux-confirm-cancel]`);
  await closed();
  await page.waitForFunction(() => document.activeElement?.closest('[data-data-reset-modal]'));
  await page.keyboard.press('Escape');
  await page.locator('[data-data-reset-modal]').waitFor({ state: 'hidden' });
  assert.deepEqual(errors, []);
});

test('the OCR switch saves without the question, and with it when the server asks', async () => {
  const flip = async () => {
    await options();
    await page.locator('[data-dlux-settings-step="extras"]').click();
    await page.waitForSelector('[data-ocr-dependent]');
    await page.waitForTimeout(400);
    await page.locator('input[type="checkbox"][name="ocr_enabled"]').click();
    await page.click('#universalDynamicModal .dlux-btn-submit');
    await page.waitForSelector(CONFIRM);
  };
  await flip();
  assert.equal(await page.isVisible(FIELD), false);
  assert.match(await page.innerText(WINDOW), /starts or stops the ocr service/);
  // The page is shown anew after the save, with a load as the menu changes.
  const shownAnew = page.waitForEvent('load');
  assert.equal((await posted('/sys/settings/step/', () => page.click(CONFIRM))).status, 200);
  await shownAnew;

  await flip();
  await earlier();
  await posted('/sys/settings/step/', () => page.click(CONFIRM));
  await page.waitForSelector('#universalDynamicModal [name="ocr_current_password"].is-invalid', { state: 'visible' });
  await page.click('#universalDynamicModal .dlux-btn-submit');
  await page.fill(FIELD, CREDENTIALS.password);
  await posted('/sys/settings/step/', () => page.click(CONFIRM));
  await page.waitForFunction(() => !document.querySelector('#universalDynamicModal').classList.contains('show'));
  assert.deepEqual(errors, []);
});

test('an authenticator app beside another method asks for the password first', async () => {
  await profile('security');
  const button = 'button.setup-2fa-btn[data-method="totp"]';
  assert.equal(await page.getAttribute(button, 'data-confirm-msg'), null);
  await page.click(button);
  await page.waitForSelector('#totp-qr-container img', { state: 'visible' });

  await profile('security');
  await page.evaluate((selector) => { document.querySelector(selector).dataset.confirmMsg = 'Codes open your account.'; }, button);
  await page.click(button);
  await page.waitForSelector(FIELD, { state: 'visible' });
  await page.fill(FIELD, CREDENTIALS.password);
  const answer = await posted('/2fa/', () => page.click(CONFIRM));
  assert.deepEqual([answer.status, answer.sent.get('current_password')], [200, CREDENTIALS.password]);
  await page.waitForSelector('#totp-qr-container img', { state: 'visible' });
  await closed();
  assert.equal(await page.locator('#otpSetupModal.show').count(), 1);
  assert.deepEqual(errors, []);
});

test('a profile drawn before the other method came on asks after all', async () => {
  await profile('security');
  await slow('**/2fa/setup/totp/', 0, { status: 400, json: { status: 'error', message: 'Please enter your current password.' } });
  await page.click('button.setup-2fa-btn[data-method="totp"]');
  await page.waitForSelector(FIELD, { state: 'visible' });
  await page.fill(FIELD, CREDENTIALS.password);
  await page.waitForTimeout(400);
  await page.click(CONFIRM);
  await page.waitForSelector('#totp-qr-container img', { state: 'visible' });
  await closed();
  assert.deepEqual(errors, []);
});

for (const width of [1280, 390]) {
  test(`the window fits in Arabic, with and without the field (${width}px)`, async () => {
    await speak('ar');
    try {
      await page.setViewportSize({ width, height: 844 });
      await options();
      for (const [name, opener, asks] of [
        ['sure', '[data-force-pass-change-open]', false], ['asked', '[data-force-pass-change-open]', true],
      ]) {
        if (asks) await ctx.clearCookies({ name: 'dlux_password_typed' });
        await click(opener);
        await page.waitForSelector(CONFIRM);
        await page.waitForTimeout(400);
        assert.equal(await page.isVisible(FIELD), asks);
        assert.ok(await page.locator(`${WINDOW} .modal-content`).evaluate((node) => node.scrollWidth - node.clientWidth) <= 1);
        assert.doesNotMatch((await page.innerText(WINDOW)).replace('Google', ''), /[A-Za-z]{4,}/);
        await page.screenshot({ path: `${SHOTS}password-once-${name}-ar-${width}.png` });
        await page.click(`${WINDOW} [data-dlux-confirm-cancel]`);
        await closed();
      }
    } finally { await speak('en'); }
  });
}
