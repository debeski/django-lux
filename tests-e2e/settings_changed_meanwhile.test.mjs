// The same settings step open in two tabs: the one that was opened first and saves last undoes
// nothing. It is told so, in its own language, and keeps what was typed. A window that stays
// open after something of it was stored goes on working.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/settings_changed_meanwhile.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, storedSettings, chromium, BASE } from './server.mjs';

const MODAL = '#universalDynamicModal';
const CHANGED = {
  en: 'Nothing was saved: these settings were changed after you opened them. Open them again and make your change there.',
  ar: 'لم يُحفظ شيء: تغيّرت هذه الإعدادات بعد أن فتحتها. افتحها من جديد وأجرِ تغييرك هناك.',
};

let server;
let browser;
before(async () => {
  server = await startServer({ everySignIn: true, storedSecrets: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

/** `run` with a page of one person and a way to open another tab of the same one. */
async function inTabs(run, { language = 'en' } = {}) {
  const { ctx, page, errors } = await loggedInPage(browser);
  const tab = async () => {
    const other = await ctx.newPage();
    other.setDefaultTimeout(10000);
    other.on('pageerror', (error) => errors.push(error.message));
    return other;
  };
  try {
    await page.goto(`${BASE}/sys/options/`);
    assert.equal(await page.evaluate(async (wanted) => (await fetch('/sys/api/preferences/update/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
      body: JSON.stringify({ language: wanted }),
    })).status, language), 200);
    await run(page, tab);
    // The browser itself reports the refused save.
    assert.deepEqual(errors.filter((error) => !/status of 409/.test(error)), []);
  } finally { await ctx.close(); }
}

async function open(page, step) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`);
  await page.waitForSelector(`${MODAL}.show .dlux-system-setup-form`);
  await page.waitForTimeout(500);
}

/** 'saved', or the status of a refusal. */
async function save(page, root = MODAL) {
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes('/sys/settings/step/'));
  await page.locator(`${root} .dlux-btn-submit`).click();
  const response = await answer;
  return (await response.json()).success ? 'saved' : response.status();
}

const reason = (page) => page.locator(`${MODAL} [data-dlux-not-saved]`).innerText();
const closed = (page) => page.waitForSelector(MODAL, { state: 'hidden' });
const number = (page, name) => page.locator(`${MODAL} [name="${name}"]`);

for (const language of ['en', 'ar']) {
  test(`Access & Security in two tabs, ${language}`, () => inTabs(async (first, tab) => {
    const second = await tab();
    await open(first, 'security');
    await open(second, 'security');
    const held = storedSettings();
    const [attempts, minutes] = [held['auth_config.login_lockout_threshold'], held['auth_config.login_lockout_window_minutes']].map((value) => Number(value));
    await number(first, 'login_lockout_threshold').fill(String(attempts + 1));
    assert.equal(await save(first), 'saved');
    await closed(first);

    await number(second, 'login_lockout_window_minutes').fill(String(minutes + 7));
    for (let tries = 0; tries < 2; tries += 1) {
      assert.equal(await save(second), 409);
      await second.waitForFunction(([root, text]) => document.querySelector(`${root} [data-dlux-not-saved]`)?.textContent.trim() === text, [MODAL, CHANGED[language]]);
    }
    assert.equal(await reason(second), CHANGED[language]);
    assert.equal(await number(second, 'login_lockout_window_minutes').inputValue(), String(minutes + 7), 'what was typed stays');
    let now = storedSettings();
    assert.deepEqual([now['auth_config.login_lockout_threshold'], now['auth_config.login_lockout_window_minutes']].map(Number), [attempts + 1, minutes]);

    // Opened again it shows the other change and takes this one.
    await open(second, 'security');
    assert.equal(await number(second, 'login_lockout_threshold').inputValue(), String(attempts + 1));
    await number(second, 'login_lockout_window_minutes').fill(String(minutes + 7));
    assert.equal(await save(second), 'saved');
    await closed(second);
    now = storedSettings();
    assert.deepEqual([now['auth_config.login_lockout_threshold'], now['auth_config.login_lockout_window_minutes']].map(Number), [attempts + 1, minutes + 7]);
  }, { language }));
}

test('two different steps in two tabs are both kept', () => inTabs(async (first, tab) => {
  const second = await tab();
  await open(first, 'backups');
  await open(second, 'security');
  await number(first, 'backup_retention_days').fill('31');
  await number(second, 'login_lockout_duration_minutes').fill('32');
  assert.deepEqual([await save(first), await save(second)], ['saved', 'saved']);
  const now = storedSettings();
  assert.deepEqual([now['backup_config.retention_days'], now['auth_config.login_lockout_duration_minutes']].map(Number), [31, 32]);
}));

test('a window goes on after Apply and after a secret was removed in it', () => inTabs(async (page) => {
  await open(page, 'email');
  await number(page, 'email_config_timeout').fill('41');
  const applied = page.waitForResponse((r) => r.url().includes('email') && r.request().method() === 'POST');
  await page.locator(`${MODAL} [data-email-apply]`).click();
  assert.equal((await applied).status(), 200);
  await page.waitForFunction((root) => document.querySelector(`${root} [data-email-apply-result]`)?.textContent.trim(), MODAL);
  await number(page, 'email_config_timeout').fill('42');
  assert.equal(await save(page), 'saved');
  await closed(page);
  assert.equal(Number(storedSettings()['email_config.timeout']), 42);

  await open(page, 'security');
  await number(page, 'login_lockout_threshold').fill('17');
  const trash = page.locator(`${MODAL} [data-signin-secret-remove*="/google/"]`);
  const removed = page.waitForResponse((r) => r.url().includes('remove-secret'));
  await trash.click();
  await trash.click();
  assert.equal((await removed).status(), 200);
  await trash.waitFor({ state: 'detached' });
  // Google cannot stay on without its secret.
  await page.locator(`${MODAL} [name="signin_google_enabled"][type="checkbox"]`).click();
  assert.equal(await save(page), 'saved');
  await closed(page);
  const now = storedSettings();
  assert.equal(Number(now['auth_config.login_lockout_threshold']), 17);
  assert.equal(JSON.parse(now['extra_config.signin.google.encrypted_client_secret']), '');
}));

test('a step on a page of its own: refused in place, and it goes on after its own save', () => inTabs(async (page, tab) => {
  const form = 'form[data-dlux-step-page="titlebar"]';
  const status = (text) => page.waitForFunction((wanted) => document.querySelector('[data-dlux-step-status="titlebar"]').textContent.trim() === wanted, text);
  const show = async () => {
    await page.goto(`${BASE}/e2e-settings-steps/titlebar/`, { waitUntil: 'load' });
    await page.waitForFunction(() => window.DluxAssets.missing(document).length === 0);
    await page.waitForTimeout(400);
  };
  await show();
  await page.locator(`${form} [name="titlebar_show_title"][type="checkbox"]`).click();
  // The form is not drawn again when its stored values do not arrive, and can be saved all the same.
  await page.route('**/sys/settings/step/titlebar/', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: {} }) : route.continue()));
  assert.equal(await save(page, form), 'saved');
  await status('Saved.');
  await page.locator(`${form} [name="titlebar_accent_edge"][type="checkbox"]`).click();
  assert.equal(await save(page, form), 'saved');
  await status('Saved.');
  await page.unroute('**/sys/settings/step/titlebar/');

  await show();
  const other = await tab();
  await open(other, 'titlebar');
  await other.locator(`${MODAL} [name="titlebar_show_title"][type="checkbox"]`).click();
  assert.equal(await save(other), 'saved');
  const edge = page.locator(`${form} [name="titlebar_accent_edge"][type="checkbox"]`);
  await edge.click();
  const typed = await edge.isChecked();
  assert.equal(await save(page, form), 409);
  await status(CHANGED.en);
  assert.equal(await edge.isChecked(), typed);
}));
