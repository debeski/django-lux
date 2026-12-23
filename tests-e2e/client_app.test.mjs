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
  server = await startServer({ configured: true });
  browser = await chromium.launch();
  app = http.createServer((request, response) => {
    if (request.url.startsWith('/back')) arrivals.push(new URL(request.url, back));
    response.setHeader('Content-Type', 'text/html');
    response.end('<p id="arrived">The app</p>');
  });
  await new Promise((resolve) => app.listen(0, '127.0.0.1', resolve));
  back = `http://127.0.0.1:${app.address().port}/back`;
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); if (app) app.close(); });

const verifier = randomBytes(40).toString('hex');
const ask = (changes = {}) => `${BASE}/accounts/apps/authorize/?${new URLSearchParams({
  response_type: 'code', client_id: 'e2e-phone-app', redirect_uri: back, state: 'st&1', scope: 'write',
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
    const answer = await post('/accounts/apps/token/', {
      grant_type: 'authorization_code', code: arrivals[0].searchParams.get('code'),
      client_id: 'e2e-phone-app', redirect_uri: back, code_verifier: verifier,
    });
    assert.equal(answer.status, 200);
    const token = (await answer.json()).access_token;
    const auth = { Authorization: `Bearer ${token}` };
    const me = await (await fetch(`${BASE}/sys/api/account/`, { headers: auth })).json();
    assert.deepEqual([me.username, me.permissions.length], [CREDENTIALS.username, 4]);
    assert.equal((await post('/sys/api/notifications/read-all/', {}, auth)).status, 200);
    assert.equal((await fetch(`${BASE}/sys/options/`, { headers: auth, redirect: 'manual' })).status, 403);
    assert.equal((await post('/accounts/apps/revoke/', { token })).status, 200);
    assert.equal((await fetch(`${BASE}/sys/api/account/`, { headers: auth })).status, 401);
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
    assert.ok(!(await page.content()).includes('evil.example'));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

for (const [lang, width] of [['en', 1280], ['ar', 1280], ['ar', 390], ['en', 390]]) {
  test(`the approval page fits (${lang}, ${width}px)`, async () => {
    const { ctx, page, errors } = await open({ width, height: width === 390 ? 844 : 900 });
    try {
      await page.goto(`${BASE}/accounts/login/`);
      await signIn(page);
      const status = await page.evaluate(async (value) => (await fetch('/sys/api/preferences/update/', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '' },
        body: JSON.stringify({ language: value }),
      })).status, lang);
      assert.equal(status, 200);
      await page.goto(ask(), { waitUntil: 'networkidle' });
      assert.equal(await page.getAttribute('html', 'dir'), lang === 'ar' ? 'rtl' : 'ltr');
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth) <= 1);
      assert.ok(await page.isVisible('button[value="allow"]'));
      if (lang === 'ar') assert.ok(!/Allow|account name|Days until/.test(await page.innerText('.dlux-public-auth-form')));
      await page.screenshot({ path: `${SHOTS}client-app-${lang}-${width}.png` });
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}
