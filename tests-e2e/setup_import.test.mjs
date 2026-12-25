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
import { startServer, loggedInPage, openWizard, storedSettings, chromium, BASE } from './server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PY = path.join(HERE, '..', '.venv', 'bin', 'python');
const FILE = '[data-settings-import-file]';
const CARD = '[data-settings-import-loaded]';
const FINISH = `${CARD} [data-settings-import-finish]`;

// What a file never carries, or what follows from the password typed here.
const NOT_IN_A_FILE = /^(id|is_configured|email_config\.(encrypted_password|password_configured|verified.*|last_.*)|.*_asset_id)$/;

let server, browser, exported, source;

const python = (code) => execFileSync(PY, ['-c', `import json, django; django.setup()\n${code}`], {
  cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' },
});

before(async () => {
  execFileSync(PY, [path.join(HERE, 'seed.py'), '--every-option'], { cwd: HERE, stdio: 'pipe' });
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

async function chooseAndWait(page, body, name) {
  await choose(page, body, name);
  await page.waitForSelector(CARD, { timeout: 15000 });
  await wizardAgain(page);
}

const openStepOf = async (page, field) => {
  const index = await page.evaluate((name) => [...document.querySelectorAll('.wizard-step')]
    .findIndex((step) => step.querySelector(`[name="${name}"]`)), field);
  await page.click(`[data-dlux-wizard-step-target="${index}"]`);
};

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

  test('every setting of the exported system is saved', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    await openWizard(page);
    await chooseAndWait(page, exported);
    // The export never holds the mail password: the wizard opens where it is asked for.
    const notice = page.locator('[data-import-email-password-notice]');
    await notice.waitFor({ state: 'visible' });
    await page.click('[data-dlux-wizard-step-target="0"]');
    assert.equal(await page.locator(`${CARD} [data-settings-import-waits]`).isVisible(), true);
    assert.equal(await page.locator(FINISH).isVisible(), false);
    await openStepOf(page, 'email_config_password');
    await page.fill('[name="email_config_password"]', 'typed-by-hand');
    assert.equal(await notice.isVisible(), false);
    await page.click('[data-dlux-wizard-step-target="0"]');
    await page.locator(FINISH).click();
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
