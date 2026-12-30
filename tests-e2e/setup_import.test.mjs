// The first setup, filled from a settings file, in a real browser.
//
// The browser once copied the file's values into the form from a list of its own,
// and whatever that list had missed was dropped without a word: backups, mail,
// notifications, password rules. The server draws the wizard from the file now.
// Here a system with every option changed is exported, a new one takes the file,
// setup is finished with real clicks, and the two are compared.

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, openWizard, storedSettings, chromium } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PY = path.join(HERE, '..', '.venv', 'bin', 'python');
const FILE = '[data-settings-import-file]';
const CARD = '[data-settings-import-loaded]';
const FINISH = `${CARD} [data-settings-import-finish]`;

// What a file never carries (its secrets, for one), or what follows from the password typed here.
const NOT_IN_A_FILE = /^(id|is_configured|email_config\.(encrypted_password|password_configured|verified.*|last_.*)|extra_config\.signin\.(google|apple)\.encrypted_\w+|.*_asset_id)$/;

let server, browser, exported, source;

const python = (code) => execFileSync(PY, ['-c', `import json, django; django.setup()\n${code}`], {
  cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' },
});

before(async () => {
  execFileSync(PY, [path.join(HERE, 'seed.py'), '--every-option', '--options-style=tabs'], { cwd: HERE, stdio: 'pipe' });
  source = storedSettings();
  exported = python(`from dlux.models import SystemSettings
from dlux.utils import export_system_settings_payload
print('OUT' + json.dumps(export_system_settings_payload(SystemSettings.load()), default=str))`).split('OUT')[1];
  server = await startServer({ configured: false });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

const choose = (page, body, name = 'office-settings.json') => page.setInputFiles(FILE, {
  name, mimeType: 'application/json', buffer: Buffer.from(body),
});

async function wizardAgain(page) {
  await page.waitForFunction(() => window.DluxSetupPreview?.openPreview, null, { timeout: 15000 });
  await page.waitForLoadState('networkidle');
}

async function chooseAndWait(page, body, name = 'office-settings.json') {
  await choose(page, body, name);
  // Attached, not visible: a wizard that needs the mail password leaves the card's step at once.
  await page.locator(CARD, { hasText: name }).waitFor({ state: 'attached', timeout: 15000 });
  await wizardAgain(page);
}

const openStepOf = async (page, field) => {
  const index = await page.evaluate((name) => [...document.querySelectorAll('.wizard-step')]
    .findIndex((step) => step.querySelector(`[name="${name}"]`)), field);
  await page.click(`[data-dlux-wizard-step-target="${index}"]`);
};

const secretsAskedFor = (page) => page.$$eval(`${CARD} [data-settings-import-secret]:not(.d-none)`,
  (items) => items.map((item) => item.dataset.settingsImportSecret));

const visibleStep = (page) => page.evaluate(() => [...document.querySelectorAll('.wizard-step')]
  .findIndex((step) => step.offsetParent !== null));

const stepOf = (page, field) => page.evaluate((name) => [...document.querySelectorAll('.wizard-step')]
  .findIndex((step) => step.querySelector(`[name="${name}"]`)), field);

const WEATHER_ON = JSON.stringify({ extra_config: { weather: { enabled: true } } });

describe('a settings file in the first setup', { concurrency: 1 }, () => {
  test('a file that is not a settings export is refused where it was chosen', async () => {
    const { ctx, page } = await loggedInPage(browser);
    await openWizard(page);
    await page.fill('[data-system-name-input] >> nth=0', 'Typed before');
    await choose(page, '[1, 2]');
    const error = page.locator('[data-settings-import-error]');
    await error.waitFor({ state: 'visible' });
    assert.match(await error.innerText(), /not a settings export/i);
    assert.equal(await page.locator(CARD).count(), 0);
    assert.equal(await page.inputValue('[data-system-name-input] >> nth=0'), 'Typed before');
    assert.equal(await page.$eval(FILE, (input) => input.files.length), 0, 'the refused file would go out with the form');
    assert.equal(await page.evaluate((file) => document.activeElement === document.querySelector(file).closest('[data-dlux-file-widget]').querySelector('[data-dlux-file-drop]'), FILE), true);
    await ctx.close();
  });

  test('removing the file brings the empty wizard back', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    await openWizard(page);
    await chooseAndWait(page, JSON.stringify({ backup_config: { max_backups_to_keep: 9 } }));
    assert.match(await page.innerText(CARD), /office-settings\.json/);
    assert.equal(await page.inputValue('[name="backup_max_backups_to_keep"]'), '9');
    await page.click(`${CARD} [data-settings-import-discard]`);
    await page.waitForFunction((card) => !document.querySelector(card) && window.DluxSetupPreview?.openPreview, CARD);
    assert.notEqual(await page.inputValue('[name="backup_max_backups_to_keep"]'), '9');
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test('nothing can be pressed while the file is sent', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    await openWizard(page);
    let let_go;
    const held = new Promise((resolve) => { let_go = resolve; });
    await page.route('**/sys/setup/', async (route) => {
      if (route.request().method() === 'POST') await held;
      await route.continue();
    });
    await choose(page, JSON.stringify({ backup_config: { max_backups_to_keep: 9 } }));
    await page.locator('[data-settings-import-busy]').waitFor({ state: 'visible' });
    assert.match(await page.locator('[data-settings-import-status]').textContent(), /Loading the file/);
    const step = await visibleStep(page);
    await page.locator('.dlux-btn-next').click({ force: true, timeout: 2000 }).catch(() => {});
    await page.keyboard.press('Enter');
    assert.equal(await visibleStep(page), step);
    let_go();
    await page.waitForSelector(CARD);
    await wizardAgain(page);
    assert.equal(await page.inputValue('[name="backup_max_backups_to_keep"]'), '9');
    await page.waitForFunction((card) => document.activeElement === document.querySelector(card), CARD);
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test('the keyboard presses the button it is on', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    await openWizard(page);
    await chooseAndWait(page, JSON.stringify({ backup_config: { max_backups_to_keep: 9 } }));
    await page.focus(`${CARD} [data-settings-import-discard]`);
    await page.keyboard.press('Enter');
    await page.waitForFunction((card) => !document.querySelector(card) && window.DluxSetupPreview?.openPreview, CARD);
    assert.equal(await visibleStep(page), 0);
    await page.waitForFunction((file) => document.activeElement === document.querySelector(file).closest('[data-dlux-file-widget]').querySelector('[data-dlux-file-drop]'), FILE);
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test('a finish the server refuses opens the step and says why', async () => {
    const { ctx, page } = await loggedInPage(browser);
    await openWizard(page);
    await chooseAndWait(page, WEATHER_ON);
    assert.deepEqual(await secretsAskedFor(page), ['weather_api_key']);
    assert.equal(await page.locator(FINISH).isVisible(), false);
    const last = await page.locator('.wizard-step').count() - 1;
    await page.click(`[data-dlux-wizard-step-target="${last}"]`);
    const answer = page.waitForResponse((response) => response.request().method() === 'POST');
    await page.locator('.dlux-btn-submit:visible').click();
    assert.equal((await answer).status(), 200);
    await wizardAgain(page);
    const step = await stepOf(page, 'weather_api_key');
    await page.waitForFunction((index) => document.querySelectorAll('.wizard-step')[index].offsetParent !== null, step);
    assert.equal(await page.locator('.wizard-step .invalid-feedback:visible').count(), 1);
    assert.equal(await page.getAttribute(`[data-dlux-wizard-step-target="${step}"]`, 'aria-invalid'), 'true');
    // The switch the file turned on is the operator's to turn off again.
    await page.locator('input[type="checkbox"][name="weather_enabled"]').uncheck({ force: true });
    await page.click('[data-dlux-wizard-step-target="0"]');
    await page.locator(FINISH).waitFor({ state: 'visible' });
    assert.deepEqual(await secretsAskedFor(page), []);
    await ctx.close();
  });

  test('a page of another file sends nothing of its own into the new one', async () => {
    const { ctx, page } = await loggedInPage(browser);
    await openWizard(page);
    await chooseAndWait(page, JSON.stringify({ backup_config: { max_backups_to_keep: 9 } }), 'first.json');
    const other = await ctx.newPage();
    await openWizard(other);
    await chooseAndWait(other, JSON.stringify({ backup_config: { max_backups_to_keep: 7 } }), 'second.json');
    await page.fill('[data-system-name-input] >> nth=0', 'Typed for the first');
    await page.locator(FINISH).click();
    await page.locator('.dlux-flash', { hasText: /replaced or removed in another tab/i }).waitFor({ state: 'visible', timeout: 15000 });
    await page.waitForFunction((card) => /second\.json/.test(document.querySelector(card)?.innerText || ''), CARD, { timeout: 15000 });
    await wizardAgain(page);
    assert.equal(await page.inputValue('[name="backup_max_backups_to_keep"]'), '7');
    assert.notEqual(await page.inputValue('[data-system-name-input] >> nth=0'), 'Typed for the first');
    await ctx.close();
  });

  test('what went wrong is named', async () => {
    const { ctx, page } = await loggedInPage(browser);
    await openWizard(page);
    const error = page.locator('[data-settings-import-error]');
    const answers = async (handler, expected) => {
      await page.route('**/sys/setup/', (route) => (route.request().method() === 'POST' ? handler(route) : route.continue()));
      await choose(page, '{"default_theme": "dark"}');
      await error.filter({ hasText: expected }).waitFor({ state: 'visible' });
      assert.equal(await page.$eval('form.dlux-system-setup-form', (form) => form.inert), false);
      await page.unroute('**/sys/setup/');
    };
    await answers((route) => route.abort(), /Check the connection/);
    await answers((route) => route.fulfill({ status: 403, contentType: 'text/html', body: 'CSRF' }), /Reload the page/);
    // The server says yes and forgets the file: a session too small for it.
    await page.route('**/sys/setup/', (route) => (route.request().method() === 'POST'
      ? route.fulfill({ json: { ok: true, message: '' } }) : route.continue()));
    await choose(page, '{"default_theme": "dark"}');
    await error.filter({ hasText: /did not keep the file/ }).waitFor({ state: 'visible' });
    // The same while it still holds an earlier one.
    await page.unroute('**/sys/setup/');
    await wizardAgain(page);
    await chooseAndWait(page, '{"default_theme": "dark"}', 'small.json');
    await page.route('**/sys/setup/', (route) => (route.request().method() === 'POST'
      ? route.fulfill({ json: { ok: true, message: '' } }) : route.continue()));
    await choose(page, '{"default_theme": "light"}', 'large.json');
    await error.filter({ hasText: /did not keep the file/ }).waitFor({ state: 'visible' });
    assert.match(await page.locator(CARD).innerText(), /small\.json/);
    await ctx.close();
  });

  test('going back shows the file as it is, not what the page before it held', async () => {
    const { ctx, page } = await loggedInPage(browser);
    await openWizard(page);
    const held = () => page.evaluate(() => [
      document.querySelector('[name="backup_max_backups_to_keep"]').value,
      document.querySelector('input[type="checkbox"][name="weather_enabled"]').checked,
      document.querySelector('input[type="checkbox"][name="enforce_strong_passwords"]').checked,
    ]);
    // A finish the server refuses leaves this page in the history.
    await openStepOf(page, 'weather_enabled');
    await page.locator('input[type="checkbox"][name="weather_enabled"]').check({ force: true });
    await page.click(`[data-dlux-wizard-step-target="${await page.locator('.wizard-step').count() - 1}"]`);
    const answer = page.waitForResponse((response) => response.request().method() === 'POST');
    await page.locator('.dlux-btn-submit:visible').click();
    assert.equal((await answer).status(), 200);
    await wizardAgain(page);
    await page.click('[data-dlux-wizard-step-target="0"]');
    await chooseAndWait(page, JSON.stringify({
      backup_config: { max_backups_to_keep: 9 }, auth_config: { enforce_strong_passwords: true },
    }));
    const drawn = await held();
    assert.deepEqual(drawn, ['9', false, true]);
    await page.goBack();
    await wizardAgain(page);
    await page.locator(CARD).waitFor();
    assert.deepEqual(await held(), drawn);
    await ctx.close();
  });

  test('the mail buttons say that they work after setup', async () => {
    const { ctx, page } = await loggedInPage(browser);
    await openWizard(page);
    await openStepOf(page, 'email_config_enabled');
    await page.locator('input[type="checkbox"][name="email_config_enabled"]').check({ force: true });
    await page.click('[data-email-apply]');
    await page.locator('[data-email-apply-result]', { hasText: 'This works after setup is finished.' }).waitFor({ state: 'visible' });
    await ctx.close();
  });

  test('a session that ended leads to the sign-in page', async () => {
    const { ctx, page } = await loggedInPage(browser);
    await openWizard(page);
    const cookies = await ctx.cookies();
    await ctx.clearCookies({ name: 'sessionid' });
    assert.ok(cookies.some((cookie) => cookie.name === 'sessionid'));
    await choose(page, '{"default_theme": "dark"}');
    await page.waitForURL(/accounts\/login/, { timeout: 15000 });
    await ctx.close();
  });

  test('every setting of the exported system is saved', async () => {
    const secrets = Object.values(source).filter((value) => String(value).startsWith('"gAAAA'));
    assert.ok(secrets.length >= 3, 'the exported system has secrets on record');
    assert.deepEqual(secrets.filter((secret) => exported.includes(JSON.parse(secret))), [], 'a secret in the file');
    const { ctx, page, errors } = await loggedInPage(browser);
    await openWizard(page);
    await chooseAndWait(page, exported);
    // The export never holds the mail password: the wizard opens where it is asked for.
    const notice = page.locator('[data-import-email-password-notice]');
    await notice.waitFor({ state: 'visible' });
    await page.click('[data-dlux-wizard-step-target="0"]');
    assert.equal(await page.locator(`${CARD} [data-settings-import-waits]`).isVisible(), true);
    assert.equal(await page.locator(FINISH).isVisible(), false);
    assert.deepEqual(await secretsAskedFor(page), ['email_config_password']);
    await page.click(`${CARD} [data-settings-import-open="email_config_password"]`);
    await page.waitForFunction(() => document.activeElement.name === 'email_config_password');
    await page.fill('[name="email_config_password"]', 'typed-by-hand');
    assert.equal(await notice.isVisible(), false);
    await page.click('[data-dlux-wizard-step-target="0"]');
    await page.locator(FINISH).click();
    // The file turned OCR on, which starts its service: the operator confirms. They typed
    // their password at the sign-in just now, so it is not asked for again.
    const confirm = page.locator('[data-dlux-confirm-modal].show');
    await confirm.locator('[data-dlux-confirm-submit]').waitFor({ state: 'visible' });
    assert.equal(await confirm.locator('[data-dlux-confirm-password]').isVisible(), false);
    await confirm.locator('[data-dlux-confirm-submit]').click();
    await page.waitForURL((url) => !url.pathname.includes('/sys/setup/'), { timeout: 20000 });
    const stored = storedSettings();
    assert.equal(stored.is_configured, 'true');
    const lost = Object.keys(source)
      .filter((key) => !NOT_IN_A_FILE.test(key) && !['null', undefined].includes(source[key]) && source[key] !== stored[key])
      .map((key) => `${key}: ${source[key]} -> ${stored[key]}`);
    assert.deepEqual(lost, []);
    assert.ok(Object.keys(source).length > 200);
    assert.deepEqual(errors, []);
    await ctx.close();
  });
});
