// The email connection, "Forgot password?" and the sign-in secrets ask for the current
// password when they change, unless it was typed in the last ten minutes. The settings
// window stays as it was typed while the question is open.

import { test, before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, storedSettings, loggedInPage, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const WINDOW = '[data-dlux-confirm-modal].show';
const FIELD = `${WINDOW} [data-dlux-confirm-password]`;
const CONFIRM = `${WINDOW} [data-dlux-confirm-submit]`;
const CANCEL = `${WINDOW} [data-dlux-confirm-cancel]`;
const ERROR = `${WINDOW} [data-dlux-confirm-error]`;
const SETTINGS = '#universalDynamicModal';
const SAVE = `${SETTINGS} .dlux-btn-submit`;
const GOOGLE = '[data-signin-secret-remove*="/google/"]';
const SECRET = 'extra_config.signin.google.encrypted_client_secret';

let server, browser, ctx, page, errors;
before(async () => {
  server = await startServer({ everySignIn: true, storedSecrets: true, everyOption: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });
beforeEach(async () => {
  ({ ctx, page, errors } = await loggedInPage(browser));
  page.setDefaultTimeout(10000);
});
afterEach(async () => { await ctx.close(); });

const host = () => JSON.parse(storedSettings()['email_config.host']);
const settle = () => page.waitForTimeout(400);
/** Ten minutes passed since the password was typed. */
const earlier = async () => assert.equal(await page.evaluate(() => fetch('/e2e/password-earlier/').then((r) => r.status)), 200);
const settingsClosed = () => page.waitForFunction((modal) => !document.querySelector(modal).classList.contains('show'), SETTINGS);
const asked = async () => { await page.waitForSelector(FIELD, { state: 'visible' }); await settle(); };
const enabled = (selector) => page.waitForFunction((at) => !document.querySelector(at).disabled, selector);
const field = (name) => page.locator(`${SETTINGS} [name="${name}"]`);

async function speak(lang) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  assert.equal(await page.evaluate(async (language) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language }),
  })).status, lang), 200);
}

async function open(step) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.locator(`[data-dlux-settings-step="${step}"]`).click();
  await page.waitForSelector(`${SETTINGS}.show .dlux-system-setup-form`);
  await page.waitForTimeout(500);
}

async function cancel() {
  await page.click(CANCEL);
  await page.locator('[data-dlux-confirm-modal]').waitFor({ state: 'hidden' });
}

async function answer(password) {
  await page.fill(FIELD, password);
  await page.click(CONFIRM);
}

// First: a new mail server locks the switch until a test mail is sent.
test('"Forgot password?" asks in Arabic on a phone', async () => {
  await speak('ar');
  await page.setViewportSize({ width: 390, height: 844 });
  await open('security');
  await earlier();
  const toggle = field('forgot_password_enabled');
  const was = await toggle.isChecked();
  await toggle.click();
  await page.click(SAVE);
  await asked();
  assert.match(await page.innerText(WINDOW), /كلمة مرورك الحالية/);
  const box = await page.locator(`${WINDOW} .modal-content`).boundingBox();
  assert.ok(box.x >= 0 && box.x + box.width <= 390, JSON.stringify(box));
  await page.screenshot({ path: `${SHOTS}settings-password-ar-390.png` });
  await answer(CREDENTIALS.password);
  await settingsClosed();
  assert.equal(storedSettings()['auth_config.forgot_password_enabled'], String(!was));
  await speak('en');
  assert.deepEqual(errors, []);
});

test('a new mail server asks, and the settings window keeps what was typed', async () => {
  const before = host();
  await open('email');
  await earlier();
  await field('email_config_host').fill('one.example.com');
  await field('email_config_password').fill('typed-secret');
  await page.click(SAVE);
  await asked();
  assert.match(await page.innerText(WINDOW), /email settings/);
  assert.equal(host(), before);

  await answer('wrong');
  await page.waitForFunction((at) => document.querySelector(at)?.textContent.includes('incorrect'), ERROR);
  assert.equal(host(), before);

  await cancel();
  assert.equal(await field('email_config_host').inputValue(), 'one.example.com');
  assert.equal(await field('email_config_password').inputValue(), 'typed-secret');
  await enabled(SAVE);
  assert.equal(await page.evaluate((modal) => document.querySelector(modal).contains(document.activeElement), SETTINGS), true);
  assert.equal(host(), before);

  await page.click(SAVE);
  await asked();
  await answer(CREDENTIALS.password);
  await settingsClosed();
  assert.equal(host(), 'one.example.com');

  // Typed just now: the next change is saved without a window.
  await open('email');
  await field('email_config_host').fill('two.example.com');
  await page.click(SAVE);
  await settingsClosed();
  assert.equal(host(), 'two.example.com');
  assert.deepEqual(errors, []);
});

test('after closing the question the typed values still count as unsaved', async () => {
  const prompt = '[data-dlux-unsaved-modal]';
  await open('email');
  await earlier();
  await field('email_config_host').fill('lost.example.com');
  await page.click(SAVE);
  await asked();
  await cancel();
  await page.click(`${SETTINGS} .modal-header .btn-close`);
  await page.waitForSelector(`${prompt}.show`);
  await settle();

  // Saved from that prompt: the question lies over the dimmed settings window.
  await page.route('**/sys/modals/manager/**', async (route) => {
    await new Promise((done) => setTimeout(done, 200));
    await route.continue();
  });
  await page.click(`${prompt} [data-dlux-unsaved-save]`);
  await asked();
  const layers = await page.evaluate((modal) => [
    Math.max(...Array.from(document.querySelectorAll('.modal-backdrop'), (e) => Number(getComputedStyle(e).zIndex))),
    Number(getComputedStyle(document.querySelector(modal)).zIndex),
  ], SETTINGS);
  assert.ok(layers[0] > layers[1], `backdrop ${layers[0]}, settings window ${layers[1]}`);
  await cancel();
  await page.waitForFunction(() => !document.body.classList.contains('dlux-modal-stacked-open'));
});

test('the question has its own button text after another window', async () => {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.querySelector('[data-force-pass-change-open]').click());
  await page.waitForSelector(CONFIRM);
  await settle();
  const other = (await page.innerText(CONFIRM)).trim();
  await cancel();
  await page.locator('[data-dlux-settings-step="email"]').click();
  await page.waitForSelector(`${SETTINGS}.show .dlux-system-setup-form`);
  await page.waitForTimeout(500);
  await earlier();
  await field('email_config_host').fill('label.example.com');
  await page.click(SAVE);
  await asked();
  assert.equal((await page.innerText(CONFIRM)).trim(), 'Confirm');
  assert.notEqual(other, 'Confirm');
});

test('another change in the same step does not ask', async () => {
  await open('email');
  await earlier();
  await field('email_config_timeout').fill('45');
  await page.click(SAVE);
  await settingsClosed();
  assert.equal(await page.isVisible(WINDOW), false);
  assert.equal(storedSettings()['email_config.timeout'], '45');
  assert.deepEqual(errors, []);
});

test('"Apply email settings" asks in place', async () => {
  const before = host();
  const apply = `${SETTINGS} [data-email-apply]`;
  await open('email');
  await earlier();
  await field('email_config_host').fill('three.example.com');
  await page.click(apply);
  await asked();
  await cancel();
  await enabled(apply);
  assert.equal(await page.innerText(`${SETTINGS} [data-email-apply-result]`), '');
  assert.equal(host(), before);

  await page.click(apply);
  await asked();
  await answer(CREDENTIALS.password);
  await page.locator(`${SETTINGS} [data-email-apply-result].text-success`).waitFor();
  await page.waitForSelector(WINDOW, { state: 'hidden' });
  assert.equal(host(), 'three.example.com');
});

test('the trash icon of a secret asks after its second click', async () => {
  const before = storedSettings()[SECRET];
  await open('security');
  await earlier();
  const trash = page.locator(GOOGLE);
  await trash.scrollIntoViewIfNeeded();
  await trash.click();
  await trash.click();
  await asked();
  await cancel();
  assert.equal(storedSettings()[SECRET], before);
  await enabled(GOOGLE);
  assert.equal(await page.locator('[data-signin-secret-status]').count(), 0);

  await trash.click();
  await trash.click();
  await asked();
  await answer(CREDENTIALS.password);
  await page.locator('[data-signin-secret-status]').waitFor();
  await trash.waitFor({ state: 'detached' });
  assert.equal(storedSettings()[SECRET], '""');
});

test('an import that brings another mail server asks', async () => {
  const before = host();
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await earlier();
  await page.setInputFiles('[data-settings-import-file]', {
    name: 'config.json', mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify({ format: 'django-lux.system-settings', settings: { email_config: { host: 'four.example.com' } } })),
  });
  await page.waitForSelector('[data-settings-import-review]');
  await settle();
  await page.locator('[data-settings-import-group] .permissions-card-header').first().click();
  await settle();
  await page.locator('[value="email_config:host"]').check();
  const apply = '[data-settings-import-apply]';
  await page.click(apply);
  await asked();
  await cancel();
  await enabled(apply);
  assert.deepEqual(errors.filter((line) => line.includes('Import failed')), []);
  assert.equal(host(), before);

  await page.click(apply);
  await asked();
  await Promise.all([page.waitForEvent('load'), answer(CREDENTIALS.password)]);
  assert.equal(host(), 'four.example.com');
});
