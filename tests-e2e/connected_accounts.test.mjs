// Google accounts on the profile: disconnect, connect again, and an account without
// a password confirming itself. Google's page is answered here, as in
// social_signin.test.mjs, so the way back is a real navigation from another site.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const MODAL = '#universalDynamicModal';
const ACCOUNTS = '[data-dlux-connected-accounts]';
let server, browser;

before(async () => {
  server = await startServer({ configured: true, social: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function open(code, { width = 1280, height = 1000 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  await ctx.route('https://accounts.google.com/**', (route) => {
    const url = new URL(route.request().url());
    const back = new URL(url.searchParams.get('redirect_uri'));
    back.searchParams.set('state', url.searchParams.get('state'));
    back.searchParams.set('code', code);
    return route.fulfill({ contentType: 'text/html', body: `<a id="back" href="${back.href.replaceAll('&', '&amp;')}">Back</a>` });
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  return { ctx, page, errors };
}

async function signIn(page) {
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('[name="username"]', CREDENTIALS.username);
  await page.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([page.waitForURL((url) => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
  await page.goto(`${BASE}/e2e/password-earlier/`);
}

async function language(page, wanted) {
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  const status = await page.evaluate(async (value) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '' },
    body: JSON.stringify({ language: value }),
  })).status, wanted);
  assert.equal(status, 200);
}

const profile = (page, section = 'security') => page.goto(`${BASE}/accounts/profile/?section=${section}`, { waitUntil: 'networkidle' });
const submit = (page) => page.click(`${MODAL} button[type="submit"]:visible`);
const onSection = (section) => (url) => url.pathname === '/accounts/profile/' && url.search === `?section=${section}`;

for (const [lang, width] of [['en', 1280], ['ar', 1280], ['ar', 390], ['en', 390]]) {
  test(`the list and the dialog fit (${lang}, ${width}px)`, async () => {
    const { ctx, page, errors } = await open('x@example.com', { width });
    try {
      await signIn(page);
      await language(page, lang);
      await profile(page);
      const list = page.locator(ACCOUNTS);
      assert.match(await list.innerText(), /stranger@example\.net/);
      assert.ok(await list.evaluate((node) => node.scrollWidth - node.clientWidth) <= 1);
      await list.scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${SHOTS}connected-accounts-${lang}-${width}.png` });
      await list.locator('[data-dynamic-modal*="/disconnect/"]').click();
      await page.waitForSelector(`${MODAL} [name="current_password"]`, { state: 'visible' });
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${SHOTS}disconnect-account-${lang}-${width}.png` });
      if (lang === 'ar') assert.ok(!/Cancel|Disconnect|Continue/.test(await page.innerText(MODAL)));
      assert.deepEqual(errors, []);
      await language(page, 'en');
    } finally { await ctx.close(); }
  });
}

test('an unknown account is disconnected with the password, and the own one connected', async () => {
  const { ctx, page, errors } = await open('visual@example.com');
  try {
    await signIn(page);
    await profile(page);
    await page.click(`${ACCOUNTS} [data-dynamic-modal*="/disconnect/"]`);
    await page.fill(`${MODAL} [name="current_password"]`, 'not it');
    await submit(page);
    await page.waitForSelector(`${MODAL} .invalid-feedback`);
    await page.fill(`${MODAL} [name="current_password"]`, CREDENTIALS.password);
    await Promise.all([page.waitForNavigation(), submit(page)]);
    await page.waitForSelector(`${ACCOUNTS} [data-dynamic-modal*="/connect/google/"]`);
    assert.ok(!(await page.innerText(ACCOUNTS)).includes('stranger@example.net'));

    await page.click(`${ACCOUNTS} [data-dynamic-modal*="/connect/google/"]`);
    await page.fill(`${MODAL} [name="current_password"]`, CREDENTIALS.password);
    await submit(page);
    await page.click('#back');
    await page.waitForURL(onSection('security'));
    assert.match(await page.innerText(ACCOUNTS), /visual@example\.com/);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('an account without a password confirms with Google, then trusts its device', async () => {
  const { ctx, page, errors } = await open('nopass@example.com');
  try {
    await page.goto(`${BASE}/accounts/login/`, { waitUntil: 'networkidle' });
    await page.click('.dlux-social-signin__button--google');
    await page.click('#back');
    await page.waitForURL((url) => !/\/accounts\/(login|social)\//.test(url.pathname));
    await profile(page, 'devices');
    await page.click('.profile-session-trust-form button');
    await page.waitForURL('**/accounts/confirm/**');
    await page.screenshot({ path: `${SHOTS}confirm-identity.png` });
    await page.click('.dlux-social-signin__button--google');
    await page.click('#back');
    await page.waitForURL(onSection('devices'));
    await page.waitForLoadState('networkidle');
    await page.click('.profile-session-trust-form button');
    await page.waitForSelector('[data-dlux-confirm-submit]', { state: 'visible' });
    assert.equal(await page.locator('[data-dlux-confirm-password]').isVisible(), false);
    await Promise.all([page.waitForNavigation(), page.click('[data-dlux-confirm-submit]')]);
    assert.ok(onSection('devices')(new URL(page.url())), page.url());
    assert.equal(await page.locator('.profile-session-trust-form').count(), 0);
    await profile(page);
    assert.equal(await page.locator('[data-bs-target="#resetPasswordModal"]').count(), 0);
    // Google is the only way in, so leaving it asks for a password first.
    await page.click(`${ACCOUNTS} [data-dynamic-modal*="/disconnect/"]`);
    await page.waitForSelector(`${MODAL} [name="new_password1"]`, { state: 'visible' });
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

/** The user details of the member with a connected account; a row's menu opens the same dialog. */
async function openDetails(page) {
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  const address = await page.evaluate(async () => {
    for (let pk = 1; pk < 10; pk += 1) {
      const response = await fetch(`/sys/users/${pk}/modal/`);
      if (response.ok && (await response.text()).includes('nopass@example.com')) return `/sys/users/${pk}/modal/`;
    }
    return '';
  });
  await page.evaluate((url) => {
    const button = document.createElement('button');
    button.id = 'open-details';
    button.textContent = 'Details';
    button.setAttribute('data-dynamic-modal', url);
    document.querySelector('.page-title, h1, h2, main').append(button);
  }, address);
  await page.click('#open-details');
  await page.waitForSelector(`${MODAL} [data-dlux-remove-account]`, { state: 'visible' });
  await page.waitForTimeout(400);
}

test('disconnecting after the session ended leads to the sign-in', async () => {
  const { ctx, page, errors } = await open('x@example.com');
  try {
    await signIn(page);
    await openDetails(page);
    await ctx.clearCookies({ name: 'sessionid' });
    await page.locator('[data-dlux-remove-account]').click();
    await page.waitForSelector('[data-dlux-confirm-modal].show');
    await page.waitForTimeout(400);
    await page.click('[data-dlux-confirm-submit]');
    await page.waitForURL('**/accounts/login/**');
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a superuser disconnects a member\'s account from the user details', async () => {
  const { ctx, page, errors } = await open('x@example.com');
  try {
    await signIn(page);
    await openDetails(page);
    await page.screenshot({ path: `${SHOTS}user-details-accounts.png` });
    await page.locator('[data-dlux-remove-account]').click();
    // The browser still thinks nothing will be asked; the server knows better.
    await page.click('[data-dlux-confirm-submit]');
    await page.waitForSelector('[data-dlux-confirm-password]', { state: 'visible' });
    assert.equal(await page.locator('[data-dlux-account-row]').count(), 1);
    await page.fill('[data-dlux-confirm-password]', CREDENTIALS.password);
    const [answer] = await Promise.all([page.waitForResponse('**/remove/'), page.click('[data-dlux-confirm-submit]')]);
    assert.equal(answer.status(), 200, await answer.text().catch(() => ''));
    await page.waitForFunction(() => !document.querySelector('[data-dlux-account-row]'));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
