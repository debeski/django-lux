// Setting mail up in one pass: type the provider, Apply, send a test, Save.
// The password box still holds the password at Save, and the switches that need
// mail must stay open afterwards. A local SMTP server receives the real test.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { startSmtp } from './smtp.mjs';

const PASSWORD = 'smtp-secret';
const MAIL_SWITCHES = ['email_2fa', 'forgot_password_enabled'];

let server;
let browser;
let smtp;

before(async () => {
  smtp = await startSmtp();
  server = await startServer({ configured: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
  if (smtp) smtp.close();
});

async function openStep(page, step) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`);
  await page.waitForSelector('#universalDynamicModal.show .dlux-system-setup-form');
  await page.waitForTimeout(500);
}

async function choose(page, name, value) {
  const radio = page.locator(`#universalDynamicModal [name="${name}"][value="${value}"]`);
  await page.locator('#universalDynamicModal label').filter({ has: page.locator(`[name="${name}"][value="${value}"]`) }).first().click();
  assert.equal(await radio.isChecked(), true, `${name} = ${value}`);
}

async function save(page) {
  const answer = page.waitForResponse((response) =>
    response.request().method() === 'POST' && new URL(response.url()).pathname.includes('/sys/modals/manager/'));
  await page.locator('#universalDynamicModal .dlux-btn-submit').click();
  assert.equal((await answer).status(), 200);
  await page.waitForSelector('#universalDynamicModal:not(.show)', { state: 'hidden' });
}

async function mailSwitches(page) {
  await openStep(page, 'security');
  return Object.fromEntries(await Promise.all(MAIL_SWITCHES.map(async (name) => {
    const field = page.locator(`#universalDynamicModal [data-dlux-settings-toggle-field="${name}"]`);
    return [name, {
      enabled: await field.locator('input').isEnabled(),
      reason: await field.getAttribute('data-dlux-tooltip') || '',
    }];
  })));
}

test('mail switches stay open after Apply, a passed test and Save', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  const modal = page.locator('#universalDynamicModal');
  try {
    await openStep(page, 'email');
    await modal.locator('[name="email_config_enabled"]').setChecked(true);
    await choose(page, 'email_config_transport', 'direct');
    await choose(page, 'email_config_secret_storage', 'encrypted_db');
    const starttls = modal.locator('[name="email_config_use_tls"]');
    if (await starttls.isChecked()) await starttls.click();
    await modal.locator('[name="email_config_host"]').fill('127.0.0.1');
    await modal.locator('[name="email_config_port"]').fill(String(smtp.port));
    await modal.locator('[name="email_config_username"]').fill('sender@example.com');
    const password = modal.locator('[name="email_config_password"]');
    assert.equal(await password.getAttribute('autocomplete'), 'new-password');
    await password.fill(PASSWORD);
    await modal.locator('[name="email_config_default_from_email"]').fill('sender@example.com');
    await save(page);

    let switches = await mailSwitches(page);
    for (const name of MAIL_SWITCHES) {
      assert.equal(switches[name].enabled, false, name);
      assert.match(switches[name].reason, /^Email is on, but no test email has succeeded/, name);
    }

    await openStep(page, 'email');
    await password.fill(PASSWORD);
    await modal.locator('[data-email-apply]').click();
    await modal.locator('[data-email-apply-result].text-success').waitFor();
    await modal.locator('[data-email-test-recipient]').fill('someone@example.com');
    await modal.locator('[data-email-send-test]').click();
    await modal.locator('[data-email-send-test-result].text-success').waitFor();
    assert.equal(smtp.received.length, 1);
    assert.equal(smtp.logins.at(-1), PASSWORD);
    assert.equal(await password.inputValue(), PASSWORD);
    await save(page);

    switches = await mailSwitches(page);
    for (const name of MAIL_SWITCHES) {
      assert.deepEqual(switches[name], { enabled: true, reason: '' }, name);
      await modal.locator(`[name="${name}"]`).click();
    }
    await save(page);

    await mailSwitches(page);
    for (const name of MAIL_SWITCHES) {
      assert.equal(await modal.locator(`[name="${name}"]`).isChecked(), true, name);
    }
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
});
