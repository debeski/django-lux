// Google and Apple values set on the server: what System Settings stores wins,
// each field the server also sets names the variable and says which value is in
// use, a server value in use that does not work is said under the switch, and
// the step still saves.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, storedSettings, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';
import { auditSettings } from './settings_layout_audit.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));

let server, browser;
before(async () => {
  server = await startServer({
    everySignIn: true,
    environment: {
      DLUX_GOOGLE_ID: 'server.apps.googleusercontent.com',
      DLUX_GOOGLE_SECRET: 'GOCSPX-on-the-server',
      DLUX_APPLE_KEY_FILE: '/nowhere/signin-apple.p8',
    },
  });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function openSecurity({ language = 'en', width = 1280 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(`console: ${message.text()}`); });
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('[name="username"]', CREDENTIALS.username);
  await page.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([page.waitForURL((url) => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  const status = await page.evaluate(async (wanted) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST', credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '',
    },
    body: JSON.stringify({ language: wanted }),
  })).status, language);
  assert.equal(status, 200);
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.locator('[data-dlux-settings-step="security"]').click();
  const section = page.locator('[data-signin-settings]');
  await section.waitFor({ state: 'visible' });
  await section.scrollIntoViewIfNeeded();
  return { ctx, page, section, errors };
}

for (const [language, width] of [['en', 1280], ['ar', 1280], ['en', 390], ['ar', 390]]) {
  test(`stored values win and the server's are named (${language}, ${width}px)`, async () => {
    const { ctx, page, section, errors } = await openSecurity({ language, width });
    try {
      // The seeded client ID is stored, so it wins; the field never shows the server's.
      const id = page.locator('[name="signin_google_client_id"]');
      assert.equal(await id.inputValue(), 'e2e.apps.googleusercontent.com');
      await page.locator('[name="signin_apple_enabled"]').click();
      for (const name of ['signin_google_enabled', 'signin_google_client_id', 'signin_google_client_secret',
        'signin_apple_enabled', 'signin_apple_client_id', 'signin_apple_private_key']) {
        assert.equal(await page.locator(`[name="${name}"]`).isEnabled(), true, name);
      }
      assert.equal(await page.locator('.is-disabled:has([name="signin_google_client_id"])').count(), 0);
      const text = await section.innerText();
      for (const variable of ['DLUX_GOOGLE_ID', 'DLUX_GOOGLE_SECRET', 'DLUX_APPLE_KEY_FILE']) {
        assert.ok(text.includes(variable), variable);
      }
      assert.ok(!text.includes('server.apps'));
      assert.ok(!(await page.content()).includes('GOCSPX'));
      const problem = section.locator('[data-signin-problem="apple"]');
      assert.ok((await problem.innerText()).includes('DLUX_APPLE_KEY_FILE'));
      assert.equal(await section.locator('[data-signin-problem="google"]').count(), 0);
      const wide = await section.evaluate((node) => node.scrollWidth - node.clientWidth);
      assert.ok(wide <= 1, `${wide}px wider than its panel`);
      assert.deepEqual(await auditSettings(page, '[data-signin-settings]'), []);
      await section.screenshot({ path: `${SHOTS}signin-environment-${language}-${width}.png` });
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}

test('saving the step stores none of the server\'s values', async () => {
  const { ctx, page, errors } = await openSecurity();
  try {
    const id = 'extra_config.signin.google.client_id';
    const before = storedSettings()[id];
    await page.locator('[name="signin_apple_enabled"]').click();
    await page.locator('[name="signin_apple_client_id"]').fill('com.example.site');
    await page.locator('[name="signin_apple_team_id"]').fill('TEAM123456');
    await page.locator('[name="signin_apple_key_id"]').fill('KEY1234567');
    await Promise.all([
      page.waitForResponse((response) => response.request().method() === 'POST' && response.url().includes('/sys/settings/step/')),
      page.click('#universalDynamicModal .dlux-btn-submit'),
    ]);
    await page.waitForLoadState('networkidle');
    const saved = storedSettings();
    assert.equal(saved[id], before);
    assert.equal(saved['extra_config.signin.apple.client_id'], '"com.example.site"');
    assert.ok(!/GOCSPX|server\.apps/.test(JSON.stringify(saved)));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
