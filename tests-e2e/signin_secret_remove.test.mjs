// Google and Apple: a saved secret is removed by the trash icon inside the end of
// its field. The first click turns it into a red check and says to click again;
// the second removes the secret at once. Waiting, Escape or a click elsewhere
// puts the trash can back, and nothing is removed.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, storedSettings, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const GOOGLE = '[data-signin-secret-remove*="/google/"]';
const APPLE = '[data-signin-secret-remove*="/apple/"]';
const SECRET = 'extra_config.signin.google.encrypted_client_secret';
const KEY = 'extra_config.signin.apple.encrypted_private_key';

let server, browser;
before(async () => {
  server = await startServer({ everySignIn: true, storedSecrets: true });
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
  await page.locator(GOOGLE).scrollIntoViewIfNeeded();
  return { ctx, page, section, errors };
}

const look = (button) => button.evaluate((node) => ({
  armed: node.classList.contains('is-armed'),
  icon: node.querySelector('i').className,
  label: node.getAttribute('aria-label'),
}));

for (const [language, width] of [['en', 1280], ['ar', 390]]) {
  test(`the trash icon sits inside each saved secret field and arms before it removes (${language}, ${width}px)`, async () => {
    const { ctx, page, errors } = await openSecurity({ language, width });
    try {
      for (const selector of [GOOGLE, APPLE]) {
        const button = page.locator(selector);
        await button.scrollIntoViewIfNeeded();
        const { own, box, round, plain } = await button.evaluate((node) => {
          const field = node.parentElement.querySelector('input:not([type="hidden"]), textarea');
          const other = document.querySelector('[name="signin_google_client_id"]');
          return {
            own: node.getBoundingClientRect().toJSON(),
            box: field.getBoundingClientRect().toJSON(),
            round: getComputedStyle(field).borderStartEndRadius,
            plain: getComputedStyle(other).borderStartEndRadius,
          };
        });
        // Inside the field, at its inline end: the right in English, the left in Arabic.
        const gap = language === 'ar' ? own.left - box.left : box.right - own.right;
        assert.ok(gap > 2 && gap < 16, `${selector} inside the field's end (${gap}px)`);
        assert.ok(own.top >= box.top && own.bottom <= box.bottom, `${selector} within the field's height`);
        if (selector === GOOGLE) {
          const offset = Math.abs((own.top + own.height / 2) - (box.top + box.height / 2));
          assert.ok(offset <= 1.5, `centred on the field (${offset}px off)`);
        }
        assert.equal(round, plain, `${selector}: the field keeps its rounding`);
      }

      // Typing a new secret brings the show-password eye: it sits just before the icon.
      const secretBox = page.locator('[name="signin_google_client_secret"]');
      await secretBox.fill('typed-but-not-saved');
      await page.waitForSelector('.dlux-reveal--active .dlux-reveal__toggle');
      const [eye, trash] = await Promise.all([
        page.locator('.dlux-reveal--active .dlux-reveal__toggle').boundingBox(),
        page.locator(GOOGLE).boundingBox(),
      ]);
      if (language === 'ar') assert.ok(eye.x >= trash.x + trash.width, 'the eye before the icon');
      else assert.ok(eye.x + eye.width <= trash.x, 'the eye before the icon');
      await page.screenshot({ path: `${SHOTS}signin-secret-typing-${language}-${width}.png` });
      await secretBox.fill('');

      const button = page.locator(GOOGLE);
      await button.scrollIntoViewIfNeeded();
      const resting = await look(button);
      assert.equal(resting.armed, false);
      assert.match(resting.icon, /bi-trash3/);
      await button.hover();
      await page.waitForSelector('.dlux-tooltip.show');
      assert.equal(await page.locator('.dlux-tooltip.show').innerText(), resting.label);

      // First click: a red check, and the tooltip says to click again.
      await button.click();
      await page.waitForTimeout(150);
      const ready = await look(button);
      assert.equal(ready.armed, true);
      assert.match(ready.icon, /bi-check-lg/);
      assert.notEqual(ready.label, resting.label);
      assert.equal(await page.locator('.dlux-tooltip.show').innerText(), ready.label);
      await page.screenshot({ path: `${SHOTS}signin-secret-armed-${language}-${width}.png` });
      assert.notEqual(storedSettings()[SECRET], '""', 'one click removes nothing');

      // Left alone, it goes back.
      await page.waitForTimeout(4300);
      assert.deepEqual(await look(button), resting);

      // Escape, and a click elsewhere, put it back too.
      await button.click();
      await page.keyboard.press('Escape');
      assert.deepEqual(await look(button), resting);
      assert.ok(await page.locator('[data-signin-settings]').isVisible(), 'Escape leaves the settings open');
      await button.click();
      await page.locator('[name="signin_google_client_id"]').click();
      assert.deepEqual(await look(button), resting);
      assert.notEqual(storedSettings()[SECRET], '""');
      assert.deepEqual(errors, []);
    } finally {
      await ctx.close();
    }
  });
}

test('a removal under way is not sent twice, and a failed one leaves the icon as its switch says', async () => {
  const { ctx, page } = await openSecurity();
  try {
    const asked = [];
    let answer;
    const held = new Promise((resolve) => { answer = resolve; });
    await page.route((url) => url.pathname.includes('/google/') && url.pathname.includes('secret'), async (route) => {
      asked.push(route.request().method());
      await held;
      await route.fulfill({ json: { ok: false, message: 'refused' } });
    });
    const button = page.locator(GOOGLE);
    await button.click();
    await button.click();
    await page.waitForFunction((selector) => document.querySelector(selector).disabled, GOOGLE);
    // Any other change makes the page's script open every field whose switch is on.
    await page.locator('[name="captcha_enabled"]').click();
    await button.dispatchEvent('click');
    await button.dispatchEvent('click');
    await page.locator('[name="signin_google_enabled"]').click();
    answer();
    await page.locator('[data-signin-secret-status].text-danger').waitFor({ state: 'attached' });
    assert.deepEqual(asked, ['POST']);
    assert.equal(await button.isDisabled(), true, 'greyed with its field');
    await page.locator('[name="signin_google_enabled"]').click();
    assert.equal(await button.isDisabled(), false);
    assert.notEqual(storedSettings()[SECRET], '""');
  } finally {
    await ctx.close();
  }
});

test('the second click removes the secret at once and says so', async () => {
  const { ctx, page, section, errors } = await openSecurity();
  try {
    const keyBefore = storedSettings()[KEY];
    const button = page.locator(GOOGLE);
    await button.click();
    await button.click();
    const status = page.locator('[data-signin-secret-status]');
    await status.waitFor();
    assert.match(await status.innerText(), /saved secret is removed/);
    assert.equal(await page.locator(GOOGLE).count(), 0, 'the button goes with the secret');
    const help = await page.locator('#id_signin_google_client_secret_helptext').innerText();
    assert.ok(!help.startsWith('Saved.'), help);
    assert.equal(storedSettings()[SECRET], '""');
    assert.equal(storedSettings()[KEY], keyBefore, 'the Apple key stays');
    assert.ok(!(await page.content()).includes('GOCSPX'));
    await section.screenshot({ path: `${SHOTS}signin-secret-removed.png` });
    assert.deepEqual(errors, []);

    // Opened again: Google has nothing to remove, Apple still has its button.
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await page.locator('[data-dlux-settings-step="security"]').click();
    await page.locator('[data-signin-settings]').waitFor({ state: 'visible' });
    assert.equal(await page.locator(GOOGLE).count(), 0);
    assert.equal(await page.locator(APPLE).count(), 1);
  } finally {
    await ctx.close();
  }
});
