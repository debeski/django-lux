// An app signs in through the browser: the approval page, the way back to the app,
// and the token it gets. The "app" is a small server here, on a port of its own.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { createHash, randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
let server, browser, app, back;
const arrivals = [];

before(async () => {
  server = await startServer({ configured: true, environment: { DLUX_E2E_OLD_SESSION: '1', DLUX_E2E_EMAIL_2FA: '1' } });
  browser = await chromium.launch();
  app = http.createServer((request, response) => {
    if (request.url.startsWith('/signin')) arrivals.push(new URL(request.url, back));
    response.setHeader('Content-Type', 'text/html');
    response.end('<p id="arrived">The app</p>');
  });
  await new Promise((resolve) => app.listen(0, '127.0.0.1', resolve));
  back = `http://127.0.0.1:${app.address().port}/signin`;
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); if (app) app.close(); });

const verifier = randomBytes(40).toString('hex');
const ask = (changes = {}) => `${BASE}/accounts/apps/authorize/?${new URLSearchParams({
  response_type: 'code', client_id: 'com.example.phone', redirect_uri: back, state: 'st&1',
  code_challenge: createHash('sha256').update(verifier).digest('base64url'), code_challenge_method: 'S256', ...changes,
})}`;
const post = (path, body, headers = {}) => fetch(`${BASE}${path}`, { method: 'POST', body: new URLSearchParams(body), headers });

async function open({ width = 1280, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (message) => { if (/Content Security Policy/.test(message.text())) errors.push(message.text()); });
  return { ctx, page, errors };
}

async function signIn(page) {
  await page.fill('[name="username"]', CREDENTIALS.username);
  await page.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([page.waitForURL((url) => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
}

test('sign in, allow, and the app has a token that works until it signs out', async () => {
  const { ctx, page, errors } = await open();
  try {
    await page.goto(ask());
    await signIn(page);
    await page.waitForSelector('button[value="allow"]');
    assert.match(await page.innerText('.dlux-public-auth-form'), /Phone app/);
    arrivals.length = 0;
    await page.click('button[value="allow"]');
    await page.waitForSelector('#arrived');
    assert.equal(arrivals[0].searchParams.get('state'), 'st&1');
    assert.equal(arrivals[0].searchParams.get('iss'), BASE);
    const answer = await post('/accounts/apps/token/', {
      grant_type: 'authorization_code', code: arrivals[0].searchParams.get('code'),
      client_id: 'com.example.phone', redirect_uri: back, code_verifier: verifier, device_name: 'Pixel 12',
    });
    assert.equal(answer.status, 200);
    const token = (await answer.json()).access_token;
    const auth = { Authorization: `Bearer ${token}` };
    const me = await (await fetch(`${BASE}/sys/api/account/`, { headers: auth })).json();
    assert.deepEqual([me.username, me.device.name], [CREDENTIALS.username, 'Pixel 12']);
    assert.deepEqual(me.abilities, ['document_files_app.papers_read', 'document_files_app.own_notes']);
    // The browser was only for this: its session is over.
    await page.goto(`${BASE}/accounts/profile/`);
    assert.match(page.url(), /\/accounts\/login\//);
    assert.equal((await post('/sys/api/notifications/read-all/', {}, auth)).status, 200);
    assert.equal((await fetch(`${BASE}/sys/options/`, { headers: auth, redirect: 'manual' })).status, 403);
    assert.equal((await post('/accounts/apps/revoke/', { token })).status, 200);
    assert.equal((await fetch(`${BASE}/sys/api/account/`, { headers: auth })).status, 401);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('one session per person: allowing an app leaves the one at the desk alone', async () => {
  const desk = await open(), phone = await open({ width: 390, height: 844 });
  try {
    await desk.page.goto(`${BASE}/accounts/login/`);
    await signIn(desk.page);
    await desk.page.goto(`${BASE}/e2e/one-session/?on`);
    // The approval page loads everything it loads in a browser, and is left open for a moment.
    await phone.page.goto(ask());
    await signIn(phone.page);
    await phone.page.waitForSelector('button[value="allow"]');
    await phone.page.waitForLoadState('networkidle');
    await phone.page.reload({ waitUntil: 'networkidle' });
    await desk.page.goto(`${BASE}/accounts/profile/`);
    assert.match(desk.page.url(), /\/accounts\/profile\//);
    arrivals.length = 0;
    await phone.page.click('button[value="allow"]');
    await phone.page.waitForSelector('#arrived');
    assert.ok(arrivals[0].searchParams.get('code'));
    await desk.page.reload();
    assert.match(desk.page.url(), /\/accounts\/profile\//);
    // Opened for something else, the phone's browser is a session like any other.
    await phone.page.goto(ask());
    await signIn(phone.page);
    await phone.page.waitForSelector('button[value="allow"]');
    await phone.page.goto(`${BASE}/accounts/profile/`);
    await desk.page.reload();
    assert.doesNotMatch(desk.page.url(), /\/accounts\/profile\//);
    await phone.page.goto(`${BASE}/e2e/one-session/`);
    assert.deepEqual([...desk.errors, ...phone.errors], []);
  } finally { await desk.ctx.close(); await phone.ctx.close(); }
});

test('the page was left open too long: after the next sign-in the app is still the one that asks', async () => {
  const { ctx, page, errors } = await open();
  try {
    await page.goto(`${BASE}/accounts/login/`);
    await signIn(page);
    await page.goto(`${BASE}/e2e/one-session/?idle`);
    await page.clock.install();
    await page.goto(ask());
    await page.waitForSelector('button[value="allow"]');
    await page.clock.runFor(32000);
    await page.waitForSelector('.dlux-idle-modal__dialog');
    await page.clock.runFor(32000);
    await page.waitForURL((url) => url.pathname.includes('/login/'));
    await page.clock.resume();
    await signIn(page);
    await page.waitForSelector('button[value="allow"]');
    assert.match(await page.innerText('.dlux-public-auth-form'), /Phone app/);
    await page.goto(`${BASE}/e2e/one-session/`);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('refusing goes back without a code; a foreign address gets no way back', async () => {
  const { ctx, page, errors } = await open();
  try {
    await page.goto(ask());
    await signIn(page);
    arrivals.length = 0;
    await page.click('button[value="deny"]');
    await page.waitForSelector('#arrived');
    assert.equal(arrivals[0].searchParams.get('error'), 'access_denied');
    assert.equal(arrivals[0].searchParams.get('code'), null);
    await page.goto(ask({ redirect_uri: 'https://evil.example/' }));
    await signIn(page);
    await page.waitForSelector('.dlux-public-auth-status__icon--danger');
    assert.ok(!(await page.content()).includes('evil.example'));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('an app nobody has linked: the administrator links it from the same page', async () => {
  const { ctx, page, errors } = await open();
  try {
    await page.goto(ask({ client_id: 'com.example.new', redirect_uri: 'com.example.new:/signin', scope: 'document_files_app.papers_write x' }));
    await signIn(page);
    assert.match(await page.innerText('.dlux-public-auth-form'), /not linked yet[\s\S]*com\.example\.new/);
    await page.click('button[value="link"]');
    const form = page.locator('[data-dlux-client-app-form]');
    await form.waitFor();
    assert.equal(await page.inputValue('[name="app_id"]'), 'com.example.new');
    assert.match(await page.innerText('[data-dlux-app-that-asked]'), /com\.example\.new/);
    const asked = form.locator('.dlux-link-ability', { hasText: 'the app asks for this' });
    assert.match(await asked.innerText(), /Add papers and change them/);
    assert.equal(await form.locator('[name="abilities"]:checked').count(), 0);
    await page.fill('[name="name"]', 'New app');
    await page.click('#universalDynamicModalFooter [type="submit"]');
    // Linking asks for the password every time, also a moment after signing in.
    await page.waitForSelector('[data-dlux-confirm-modal].show');
    await page.fill('[data-dlux-confirm-password]', CREDENTIALS.password);
    await page.click('[data-dlux-confirm-submit]');
    await page.locator('[data-dlux-link-app]', { hasText: 'New app' }).waitFor();
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

async function prefer(page, preferences) {
  const status = await page.evaluate(async (values) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '' },
    body: JSON.stringify(values),
  })).status, preferences);
  assert.equal(status, 200);
}
const fits = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth <= 1);

test('a session from earlier types the password and the emailed code', async () => {
  const { ctx, page, errors } = await open();
  try {
    await page.goto(`${BASE}/accounts/login/`);
    await signIn(page);
    await page.goto(`${BASE}/e2e/old-session/?code`);
    await page.goto(ask());
    arrivals.length = 0;
    await page.fill('[name="current_password"]', 'not it');
    await page.press('[name="current_password"]', 'Enter');
    await page.waitForSelector('.invalid-feedback');
    assert.match(await page.innerText('.dlux-public-auth-form'), /Phone app/);
    await page.click('[data-dlux-send-identity-code]');
    await page.waitForFunction(() => document.querySelector('[data-dlux-identity-code-status]').textContent.trim());
    await page.fill('[name="current_password"]', CREDENTIALS.password);
    await page.fill('[name="code"]', '123456');
    await page.click('button[value="allow"]');
    await page.waitForSelector('#arrived');
    assert.ok(arrivals[0].searchParams.get('code'));
    assert.equal(arrivals.length, 1);
    await page.goto(`${BASE}/e2e/old-session/`);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

for (const [lang, width] of [['en', 1280], ['ar', 1280], ['ar', 390], ['en', 390]]) {
  test(`the approval page fits (${lang}, ${width}px)`, async () => {
    const { ctx, page, errors } = await open({ width, height: width === 390 ? 844 : 900 });
    try {
      await page.goto(`${BASE}/accounts/login/`);
      await signIn(page);
      await prefer(page, { language: lang });
      await page.goto(ask(), { waitUntil: 'networkidle' });
      assert.equal(await page.getAttribute('html', 'dir'), lang === 'ar' ? 'rtl' : 'ltr');
      assert.ok(await fits(page));
      assert.ok(await page.isVisible('button[value="allow"]'));
      if (lang === 'ar') assert.ok(!/Allow|account name|papers|stays signed/.test(await page.innerText('.dlux-public-auth-form')));
      await page.screenshot({ path: `${SHOTS}client-app-${lang}-${width}.png` });
      await page.goto(`${BASE}/e2e/old-session/?code`);
      for (const theme of ['light', 'dark']) {
        await page.goto(`${BASE}/accounts/profile/`);
        await prefer(page, { theme });
        await page.goto(ask(), { waitUntil: 'networkidle' });
        assert.ok(await fits(page));
        for (const name of ['current_password', 'code']) assert.ok(await page.isVisible(`[name="${name}"]`));
        if (lang === 'ar') assert.ok(!/password|code/i.test(await page.innerText('.dlux-public-auth-form')));
        await page.screenshot({ path: `${SHOTS}client-app-proof-${theme}-${lang}-${width}.png`, fullPage: true });
      }
      await page.goto(`${BASE}/accounts/profile/`);
      await prefer(page, { theme: 'light', language: 'en' });
      await page.goto(`${BASE}/e2e/old-session/`);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}

// Last: the account has no password after it.
test('an account without a password confirms on its own page and comes back', async () => {
  const { ctx, page, errors } = await open({ width: 390, height: 844 });
  try {
    await page.goto(`${BASE}/accounts/login/`);
    await signIn(page);
    await page.goto(`${BASE}/e2e/old-session/?no-password`);
    await page.goto(ask(), { waitUntil: 'networkidle' });
    assert.equal(await page.locator('button[value="allow"], [name="current_password"]').count(), 0);
    await page.screenshot({ path: `${SHOTS}client-app-no-password.png`, fullPage: true });
    await page.click('a#submit');
    await page.waitForSelector('button[name="send"]');
    await page.screenshot({ path: `${SHOTS}client-app-confirm.png`, fullPage: true });
    await page.click('button[name="send"]');
    await page.waitForSelector('[role="status"]');
    await page.fill('[name="code"]', '123456');
    await page.click('button#submit');
    await page.waitForSelector('button[value="allow"]');
    arrivals.length = 0;
    await page.click('button[value="allow"]');
    await page.waitForSelector('#arrived');
    assert.ok(arrivals[0].searchParams.get('code'));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
