// Google and Apple in System Settings: each provider's fields are greyed and
// locked while its own switch is off, with a tooltip that names the switch, and
// open at once when it is clicked. The redirect URI stays usable. Fields locked
// by a missing relay give that reason and no switch opens them.

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, openWizard, chromium, BASE } from './server.mjs';
import { auditSettings } from './settings_layout_audit.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const FIELDS = {
  google: ['client_id', 'client_secret'],
  apple: ['client_id', 'team_id', 'key_id', 'private_key'],
};
const TURN_ON = {
  en: { google: 'Turn on “Sign in with Google” to change these settings.', apple: 'Turn on “Sign in with Apple” to change these settings.' },
  ar: { google: 'فعّل «تسجيل الدخول باستخدام Google» لتتمكن من تغيير هذه الإعدادات.', apple: 'فعّل «تسجيل الدخول باستخدام Apple» لتتمكن من تغيير هذه الإعدادات.' },
};

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

const input = (page, provider, name) => page.locator(`[name="signin_${provider}_${name}"]`);

// A late scroll event hides a tooltip, so the pointer comes back until it says what is expected.
async function tooltipOver(page, target, expected) {
  await target.scrollIntoViewIfNeeded();
  let said;
  for (let tries = 0; tries < 5; tries += 1) {
    await page.mouse.move(1, 1);
    await page.waitForTimeout(80);
    const box = await target.boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 3 });
    await page.waitForTimeout(200);
    said = await page.evaluate(() => [...document.querySelectorAll('[role="tooltip"]')]
      .filter((node) => getComputedStyle(node).visibility !== 'hidden' && Number(getComputedStyle(node).opacity) > 0)
      .map((node) => node.textContent.trim()).join(' | '));
    if (said === expected) break;
  }
  return said;
}

async function check(page, provider, on, reason) {
  for (const name of FIELDS[provider]) {
    const field = input(page, provider, name);
    const what = `${provider} ${name}`;
    assert.equal(await field.isEnabled(), on, `${what} ${on ? 'open' : 'locked'}`);
    const wrapper = page.locator(`.dlux-dependent-settings:has([name="signin_${provider}_${name}"])`);
    assert.equal(await wrapper.count(), 1, what);
    assert.equal(await wrapper.evaluate((node) => node.classList.contains('is-disabled')), !on, `${what} greyed`);
    const says = on ? '' : reason;
    assert.equal(await tooltipOver(page, field, says), says, `${what} tooltip`);
  }
  const redirect = page.locator(`#signin_${provider}_redirect_uri`);
  assert.equal(await redirect.isEnabled(), true);
  assert.equal(await redirect.evaluate((node) => Boolean(node.closest('.is-disabled'))), false);
  assert.equal(await page.locator(`[data-signin-redirect]:has(#signin_${provider}_redirect_uri) [data-signin-copy]`).isEnabled(), true);
}

const flip = (page, provider) => page.locator(`[name="signin_${provider}_enabled"]`).click();

describe('in Options', { concurrency: 1 }, () => {
  let server;
  // Google is on, Apple is off; both have a secret on record.
  before(async () => { server = await startServer({ everySignIn: true, storedSecrets: true }); }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  for (const [language, width] of [['en', 1280], ['ar', 1280], ['en', 390], ['ar', 390]]) {
    test(`each switch opens and locks its own fields (${language}, ${width}px)`, async () => {
      const { ctx, page, errors } = await loggedInPage(browser);
      try {
        await page.setViewportSize({ width, height: 1000 });
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
        const status = await page.evaluate(async (wanted) => (await fetch('/sys/api/preferences/update/', {
          method: 'POST', credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '' },
          body: JSON.stringify({ language: wanted }),
        })).status, language);
        assert.equal(status, 200);
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
        await page.locator('[data-dlux-settings-step="security"]').click();
        const section = page.locator('[data-signin-settings]');
        await section.waitFor({ state: 'visible' });
        await page.waitForTimeout(400);
        const said = TURN_ON[language];

        await check(page, 'google', true);
        await check(page, 'apple', false, said.apple);
        await page.mouse.move(1, 1);
        await section.screenshot({ path: `${SHOTS}signin-switches-${language}-${width}.png` });
        assert.deepEqual(await auditSettings(page, '[data-signin-settings]'), []);

        // The trash icon is locked with its field, which says why.
        const trash = page.locator('[data-signin-secret-remove*="/apple/"]');
        assert.equal(await trash.isDisabled(), true);
        assert.equal(await tooltipOver(page, trash, said.apple), said.apple);

        await flip(page, 'apple');
        await check(page, 'apple', true);
        assert.equal(await trash.isDisabled(), false);
        await check(page, 'google', true);

        await flip(page, 'google');
        await check(page, 'google', false, said.google);
        await check(page, 'apple', true);
        await flip(page, 'google');
        await check(page, 'google', true);
        assert.equal(await input(page, 'google', 'client_id').inputValue(), 'e2e.apps.googleusercontent.com');
        assert.deepEqual(errors, []);
      } finally { await ctx.close(); }
    });
  }
});

describe('in the setup wizard', { concurrency: 1 }, () => {
  let server;
  before(async () => {
    server = await startServer({ configured: false, environment: { DLUX_E2E_SOCIAL: 'google,apple' } });
  }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  test('both start locked and each opens with its switch', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await openWizard(page);
      const index = await page.evaluate(() => [...document.querySelectorAll('.wizard-step')]
        .findIndex((step) => step.querySelector('[data-signin-settings]')));
      await page.click(`[data-dlux-wizard-step-target="${index}"]`);
      await page.locator('[data-signin-settings]').waitFor({ state: 'visible' });
      await check(page, 'google', false, TURN_ON.en.google);
      await check(page, 'apple', false, TURN_ON.en.apple);
      await flip(page, 'google');
      await check(page, 'google', true);
      await check(page, 'apple', false, TURN_ON.en.apple);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
});

describe('with a relay that offers Google only', { concurrency: 1 }, () => {
  let server;
  before(async () => { server = await startServer({ social: true }); }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  test('Apple stays locked with the relay as the reason', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await page.locator('[data-dlux-settings-step="security"]').click();
      await page.locator('[data-signin-settings]').waitFor({ state: 'visible' });
      await page.waitForTimeout(400);
      const reason = 'Unavailable: the Composer agent is not answering or does not offer this sign-in. It needs Composer 1.12.4 or later.';
      await check(page, 'google', true);
      await check(page, 'apple', false, reason);
      // Any change makes the page's script look at every switch again.
      await flip(page, 'google');
      await check(page, 'apple', false, reason);
      await check(page, 'google', false, TURN_ON.en.google);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
});
