// The Links window, opened from the admin rail: register an app, change it, see and
// end its sign-ins, and the card on the profile. English and Arabic, computer and phone.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
import { mkdirSync, mkdtempSync, renameSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const BODY = '#universalDynamicModalBody', FOOTER = '#universalDynamicModalFooter', TITLE = '#dynamicModalTitleText';
const BACK = 'http://127.0.0.1/back';
// Composer's agent shows that it runs by this file.
const RUNTIME = mkdtempSync(path.join(tmpdir(), 'dlux-links-'));
const AGENT = path.join(RUNTIME, 'state', 'agent', 'agent-status.json');
let server, browser;

before(async () => {
  server = await startServer({ configured: true, environment: { DLUX_E2E_RUNTIME_ROOT: RUNTIME } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function open({ width = 1280, lang = 'en' } = {}) {
  const { ctx, page, errors } = await loggedInPage(browser);
  page.setDefaultTimeout(10000);
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  page.on('console', (message) => { if (/Content Security Policy/.test(message.text())) errors.push(message.text()); });
  await page.evaluate((value) => fetch('/sys/api/preferences/update/', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language: value }),
  }), lang);
  return { ctx, page, errors };
}

async function openLinks(page) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click('[data-admin-command-toggle]');
  await page.click('[data-dlux-links-open]');
  await page.waitForSelector(`${BODY} [data-dlux-links]`);
}

// A sign-in, made the way an app makes one.
async function signInAnApp(page, device) {
  const verifier = randomBytes(40).toString('hex');
  const query = new URLSearchParams({
    response_type: 'code', client_id: 'e2e-phone-app', redirect_uri: BACK, state: 's', scope: 'write',
    code_challenge: createHash('sha256').update(verifier).digest('base64url'), code_challenge_method: 'S256',
  });
  const code = await page.evaluate(async (url) => {
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const listed = /name="listed" value="([^"]*)"/.exec(await (await fetch(url)).text())[1];
    const answer = await fetch(url, { method: 'POST', headers: { 'X-CSRFToken': csrf }, body: new URLSearchParams({ decision: 'allow', listed }) });
    return /[?&]code=([^&"]+)/.exec(await answer.text())[1];
  }, `/accounts/apps/authorize/?${query}`);
  const answer = await fetch(`${BASE}/accounts/apps/token/`, { method: 'POST', body: new URLSearchParams({
    grant_type: 'authorization_code', code, client_id: 'e2e-phone-app', redirect_uri: BACK, code_verifier: verifier, device_name: device,
  }) });
  assert.equal(answer.status, 200);
  const { access_token: token } = await answer.json();
  return () => fetch(`${BASE}/sys/api/account/`, { headers: { Authorization: `Bearer ${token}` } }).then((response) => response.status);
}

test('register an app, correct a refused address, change it and delete it', async () => {
  const { ctx, page, errors } = await open();
  try {
    await openLinks(page);
    assert.equal(await page.innerText(TITLE), 'Links');
    await page.click(`${FOOTER} button`);
    await page.waitForSelector('[data-dlux-client-app-form]');
    assert.equal(await page.innerText(TITLE), 'Add app');
    await page.fill('[name="name"]', 'Field app');
    await page.fill('[name="redirect_uris"]', 'myapp:/back');
    await page.click(`${FOOTER} [type="submit"]`);
    await page.waitForSelector(`${BODY} .invalid-feedback`);
    assert.match(await page.innerText(`${BODY} .invalid-feedback`), /com\.example\.app/);
    assert.equal(await page.inputValue('[name="name"]'), 'Field app');
    await page.fill('[name="redirect_uris"]', 'com.example.field:/signin');
    await page.click('.permissions-card-header .toggle-icon');
    await page.click('.permission-checkbox >> nth=0');
    await page.click(`${FOOTER} [type="submit"]`);
    const row = page.locator('[data-dlux-link-app]', { hasText: 'Field app' });
    await row.waitFor();
    assert.equal(await page.innerText(TITLE), 'Links');
    assert.match(await row.innerText(), /Permissions: 1/);
    // Copying the client ID.
    await row.locator('[data-dlux-copy]').click();
    await row.locator('.bi-check-lg').waitFor();
    // Edit, back out with Cancel, edit again, delete.
    await row.locator('[data-dynamic-modal]').click();
    await page.waitForSelector('[data-dlux-client-app-form]');
    await page.click(`${FOOTER} .dynamic-back-btn`);
    await row.waitFor();
    assert.equal(await page.innerText(TITLE), 'Links');
    await row.locator('[data-dynamic-modal]').click();
    await page.waitForSelector('[data-dlux-client-app-form]');
    await page.click(`${FOOTER} .btn-outline-danger`);
    await page.waitForSelector('[data-dlux-links-confirm]');
    await page.click(`${FOOTER} .dynamic-back-btn`);
    await page.waitForSelector('[data-dlux-client-app-form]');
    await page.click(`${FOOTER} .btn-outline-danger`);
    await page.waitForSelector('[data-dlux-links-confirm]');
    await page.click(`${FOOTER} [type="submit"]`);
    await page.waitForSelector('[data-dlux-link-app]');
    assert.equal(await row.count(), 0);
    // The browser reports the refused address itself; nothing else may go wrong.
    assert.deepEqual(errors.filter((error) => !/status of 400/.test(error)), []);
    assert.equal(errors.length, 1);
  } finally { await ctx.close(); }
});

test('sign-ins are listed, filtered and ended, by an administrator and by their owner', async () => {
  const { ctx, page, errors } = await open();
  try {
    const works = [await signInAnApp(page, 'Pixel 12'), await signInAnApp(page, 'Tablet'), await signInAnApp(page, 'Old phone')];
    assert.deepEqual(await Promise.all(works.map((status) => status())), [200, 200, 200]);
    await openLinks(page);
    await page.click('[data-dlux-link-app] a[data-dlux-modal-nav]');
    await page.waitForSelector('[data-dlux-link-sign-in]');
    assert.equal(await page.locator('[data-dlux-link-sign-in]').count(), 3);
    await page.locator('[data-dlux-link-sign-in]', { hasText: 'Tablet' }).locator('button').click();
    await page.waitForSelector('[data-dlux-links-confirm]');
    await page.click(`${FOOTER} [type="submit"]`);
    await page.waitForSelector('[data-dlux-link-sign-in]');
    assert.equal(await page.locator('[data-dlux-link-sign-in]').count(), 2);
    assert.ok(await page.isVisible('.dlux-link-filter'));
    assert.equal(await page.innerText(TITLE), 'Links');
    assert.deepEqual(await Promise.all(works.map((status) => status())), [200, 401, 200]);

    await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
    const mine = page.locator('[data-dlux-app-sign-ins] .profile-session-row');
    assert.equal(await mine.count(), 2);
    await mine.filter({ hasText: 'Pixel 12' }).locator('button').click();
    await page.waitForSelector('[data-dlux-links-confirm]');
    await Promise.all([page.waitForEvent('load'), page.click(`${FOOTER} [type="submit"]`)]);
    await page.waitForSelector('[data-dlux-app-sign-ins]');
    assert.equal(await mine.count(), 1);
    assert.deepEqual(await Promise.all(works.map((status) => status())), [401, 401, 200]);

    // The rest at once.
    await openLinks(page);
    await page.click('[data-dlux-link-app] a[data-dlux-modal-nav]');
    await page.click('.dlux-link-filter button');
    await page.waitForSelector('[data-dlux-links-confirm]');
    await page.click(`${FOOTER} [type="submit"]`);
    await page.waitForSelector('.dlux-link-empty');
    assert.equal(await works[2](), 401);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('the old Control Panel address opens the window once, and says what is missing', async () => {
  const { ctx, page, errors } = await open();
  try {
    await page.goto(`${BASE}/sys/control-panel/`);
    await page.waitForSelector(`${BODY} [data-dlux-links] [role="status"]`);
    assert.equal(new URL(page.url()).pathname + new URL(page.url()).hash, '/sys/options/');
    assert.equal(await page.locator('[data-dlux-pairing-form]').count(), 0);
    await page.reload({ waitUntil: 'networkidle' });
    assert.ok(!(await page.isVisible('#universalDynamicModal')));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

for (const [lang, width] of [['en', 1280], ['ar', 390]]) {
  test(`pairing with a central panel (${lang}, ${width}px)`, async () => {
    mkdirSync(path.dirname(AGENT), { recursive: true });
    writeFileSync(AGENT, JSON.stringify({ schema_version: 1, enrolled: false, composer_version: '1.13.0' }));
    const { ctx, page, errors } = await open({ lang, width });
    try {
      await page.goto(`${BASE}/sys/control-panel/`);
      await page.waitForSelector('[data-dlux-pairing-form]');
      const submit = page.locator(`${FOOTER} .btn-primary`);
      await page.fill('[name="control_url"]', 'http://panel.example.org');
      await page.fill('[name="pairing_token"]', 'abcd.longsecret');
      await submit.click();
      await page.waitForSelector(`${BODY} .invalid-feedback`);
      assert.equal(await page.inputValue('[name="control_url"]'), 'http://panel.example.org');
      assert.equal(await page.inputValue('[name="pairing_token"]'), '');
      await page.screenshot({ path: `${SHOTS}links-panel-${lang}-${width}.png` });
      assert.ok(await page.evaluate((s) => { const b = document.querySelector(s); return b.scrollWidth - b.clientWidth <= 1; }, BODY));
      await page.fill('[name="control_url"]', 'https://panel.example.org');
      await page.fill('[name="pairing_token"]', 'abcd.longsecret');
      await submit.click();
      // Waiting: only Cancel is offered, and the window looks again by itself.
      await page.waitForSelector('[data-dlux-pairing-wait]', { state: 'attached' });
      assert.equal(await page.locator('[name="pairing_token"]').count(), 0);
      assert.ok(!(await page.content()).includes('longsecret'));
      await page.waitForRequest((request) => request.url().endsWith('/sys/api/control-panel/status/'));
      await page.screenshot({ path: `${SHOTS}links-panel-wait-${lang}-${width}.png` });
      await page.click(`${FOOTER} [name="cancel"]`);
      await page.waitForSelector('[name="pairing_token"]');
      assert.equal(await page.locator('[data-dlux-pairing-wait]').count(), 0);
      assert.deepEqual(errors.filter((error) => !/status of 400/.test(error)), []);
    } finally {
      await ctx.close();
      renameSync(AGENT, `${AGENT}.gone`);
    }
  });
}

for (const [lang, width] of [['en', 1280], ['ar', 1280], ['ar', 390], ['en', 390]]) {
  test(`the window fits (${lang}, ${width}px)`, async () => {
    const { ctx, page, errors } = await open({ lang, width });
    try {
      const works = await signInAnApp(page, 'Pixel 12');
      await openLinks(page);
      assert.equal(await page.getAttribute('html', 'dir'), lang === 'ar' ? 'rtl' : 'ltr');
      const fits = async (what) => {
        const over = await page.evaluate((selector) => {
          const body = document.querySelector(selector);
          return body.scrollWidth - body.clientWidth;
        }, BODY);
        assert.ok(over <= 1, `${what} is ${over}px too wide`);
        if (lang === 'ar') assert.ok(!/Permissions|Read|Client ID|Sign|Return|Last/.test(await page.innerText(BODY)), what);
        await page.waitForTimeout(350);
        await page.screenshot({ path: `${SHOTS}links-${what}-${lang}-${width}.png` });
      };
      await fits('apps');
      await page.click('[data-dlux-link-app] a[data-dlux-modal-nav]');
      await page.waitForSelector('[data-dlux-link-sign-in]');
      await fits('signins');
      await page.goto(`${BASE}/sys/options/#dlux-links`);
      await page.click('[data-dlux-link-app] [data-dynamic-modal]');
      await page.waitForSelector('[data-dlux-client-app-form]');
      await fits('form');
      await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
      await page.locator('[data-dlux-app-sign-ins]').scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${SHOTS}links-profile-${lang}-${width}.png` });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), 'the profile fits');
      assert.equal(await works(), 200);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}
