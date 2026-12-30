// Turning on emailed two-factor codes with another address changes the account's
// email, so the dialog asks for the current password, and only then.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const PASSWORD = 'visual-harness-pw';
const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
let server;
let browser;

before(async () => {
  process.env.DLUX_E2E_EMAIL_2FA = '1';
  server = await startServer({ configured: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  delete process.env.DLUX_E2E_EMAIL_2FA;
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function openSetup(page) {
  await page.goto(`${BASE}/accounts/profile/?section=security`, { waitUntil: 'networkidle' });
  await page.click('.setup-2fa-btn[data-method="email"]');
  await page.waitForSelector('#email2faAddressInput', { state: 'visible' });
}

test('another address asks for the current password', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const thrown = [];
  page.on('pageerror', (error) => thrown.push(String(error)));
  try {
    await openSetup(page);
    const password = page.locator('#email2faPasswordInput');
    const own = await page.inputValue('#email2faAddressInput');
    assert.equal(await password.isVisible(), false);
    await page.fill('#email2faAddressInput', 'other@example.net');
    assert.equal(await password.isVisible(), true);
    await page.screenshot({ path: `${SHOTS}email-code-password.png` });
    await page.fill('#email2faAddressInput', own.toUpperCase());
    assert.equal(await password.isVisible(), false);

    await page.fill('#email2faAddressInput', 'other@example.net');
    await page.click('#email2faConfirmBtn');
    await page.waitForSelector('#otpSetupError:not(.d-none)');
    assert.match(await page.innerText('#otpSetupError'), /Please enter your current password/);
    await password.fill('not it');
    await page.click('#email2faConfirmBtn');
    await page.waitForFunction(() => /incorrect/i.test(document.querySelector('#otpSetupError').innerText));
    await password.fill(PASSWORD);
    await page.click('#email2faConfirmBtn');
    await page.waitForSelector('#otpSetupInput', { state: 'visible' });
    await page.fill('#otpSetupInput', '123456');
    await page.click('#otpSetupForm button[type="submit"]');
    await page.waitForSelector('#otpSetupSuccess:not(.d-none)');
    await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
    assert.match(await page.innerText('.glass-profile'), /other@example\.net/);
    assert.deepEqual(thrown, []);
  } finally { await ctx.close(); }
});
