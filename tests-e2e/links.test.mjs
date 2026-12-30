// The Links window, opened from the admin rail: link an app, change it, see and sign
// out its devices, and the rows on the profile. English and Arabic, computer and phone.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
import { mkdirSync, mkdtempSync, renameSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE, shownAgain } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const BODY = '#universalDynamicModalBody', FOOTER = '#universalDynamicModalFooter', TITLE = '#dynamicModalTitleText';
const APP = 'com.example.phone', BACK = `${APP}:/signin`;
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

// A device linked the way an app does it. The approval runs in a browser session of its
// own, which ends with it.
async function linkADevice(name) {
  const verifier = randomBytes(40).toString('hex');
  const query = new URLSearchParams({
    response_type: 'code', client_id: APP, redirect_uri: BACK, state: 's',
    code_challenge: createHash('sha256').update(verifier).digest('base64url'), code_challenge_method: 'S256',
  });
  const { ctx, page } = await loggedInPage(browser);
  await page.waitForSelector('meta[name="csrf-token"]', { state: 'attached' });
  const code = await page.evaluate(async (url) => {
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const asked = new DOMParser().parseFromString(await (await fetch(url)).text(), 'text/html');
    const listed = asked.querySelector('[name="listed"]').value;
    const answer = await fetch(url, { method: 'POST', headers: { 'X-CSRFToken': csrf }, body: new URLSearchParams({ decision: 'allow', listed }) });
    return /[?&]code=([^&"]+)/.exec(await answer.text())[1];
  }, `/accounts/apps/authorize/?${query}`);
  await ctx.close();
  const answer = await fetch(`${BASE}/accounts/apps/token/`, { method: 'POST', body: new URLSearchParams({
    grant_type: 'authorization_code', code, client_id: APP, redirect_uri: BACK, code_verifier: verifier,
    device_name: name, device_model: 'Pixel 12 Pro', device_system: 'Android 18', app_version: '1.4.0',
  }) });
  assert.equal(answer.status, 200);
  const { access_token: token } = await answer.json();
  return () => fetch(`${BASE}/sys/api/account/`, { headers: { Authorization: `Bearer ${token}` } }).then((response) => response.status);
}

async function typePassword(page) {
  await page.waitForSelector('[data-dlux-confirm-modal].show');
  await page.fill('[data-dlux-confirm-password]', CREDENTIALS.password);
  await page.click('[data-dlux-confirm-submit]');
}

test('link an app, correct a refused ID, change it and unlink it', async () => {
  const { ctx, page, errors } = await open();
  try {
    await openLinks(page);
    assert.equal(await page.innerText(TITLE), 'Links');
    await page.click(`${FOOTER} button`);
    await page.waitForSelector('[data-dlux-client-app-form]');
    assert.equal(await page.innerText(TITLE), 'Link an app');
    await page.fill('[name="name"]', 'Field app');
    await page.fill('[name="app_id"]', 'field');
    await page.click(`${FOOTER} [type="submit"]`);
    await page.waitForSelector(`${BODY} .invalid-feedback`);
    assert.match(await page.innerText(`${BODY} .invalid-feedback`), /com\.example\.cloud/);
    assert.equal(await page.inputValue('[name="name"]'), 'Field app');
    await page.fill('[name="app_id"]', 'com.example.field');
    await page.check('[name="abilities"][value="document_files_app.papers_read"]');
    await page.click(`${FOOTER} [type="submit"]`);
    await typePassword(page);
    const row = page.locator('[data-dlux-link-app]', { hasText: 'Field app' });
    await row.waitFor();
    assert.equal(await page.innerText(TITLE), 'Links');
    assert.match(await row.innerText(), /com\.example\.field/);
    // Edit, back out with Cancel, edit again: fewer abilities asks nothing.
    await row.locator('[data-dynamic-modal]').click();
    await page.waitForSelector('[data-dlux-client-app-form]');
    await page.click(`${FOOTER} .dynamic-back-btn`);
    await row.waitFor();
    assert.equal(await page.innerText(TITLE), 'Links');
    await row.locator('[data-dynamic-modal]').click();
    await page.waitForSelector('[data-dlux-client-app-form]');
    await page.uncheck('[name="abilities"][value="document_files_app.papers_read"]');
    await page.click(`${FOOTER} [type="submit"]`);
    await row.waitFor();
    assert.equal(await page.locator('[data-dlux-confirm-modal].show').count(), 0);
    // Unlink, first called off.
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
    // The browser reports the refused answers itself; nothing else may go wrong.
    assert.deepEqual(errors.filter((error) => !/status of 40[03]/.test(error)), []);
  } finally { await ctx.close(); }
});

test('devices are listed, renamed and signed out, by an administrator and by their owner', async () => {
  const works = [await linkADevice('Pixel 12'), await linkADevice('Tablet'), await linkADevice('Old phone')];
  const states = async () => Promise.all(works.map((status) => status()));
  assert.deepEqual(await states(), [200, 200, 200]);
  const { ctx, page, errors } = await open();
  try {
    await openLinks(page);
    await page.click('[data-dlux-link-app] a[data-dlux-modal-nav]');
    const rows = page.locator(`${BODY} [data-dlux-linked-device]`);
    await rows.first().waitFor();
    assert.equal(await rows.count(), 3);
    await rows.filter({ hasText: 'Tablet' }).locator('button').click();
    await page.waitForSelector('[data-dlux-links-confirm]');
    await page.click(`${FOOTER} [type="submit"]`);
    await rows.first().waitFor();
    assert.equal(await rows.count(), 2);
    assert.ok(await page.isVisible('.dlux-link-filter'));
    assert.equal(await page.innerText(TITLE), 'Links');
    assert.deepEqual(await states(), [200, 401, 200]);

    await page.goto(`${BASE}/accounts/profile/?section=devices`, { waitUntil: 'networkidle' });
    const mine = page.locator('[data-dlux-linked-devices] [data-dlux-linked-device]');
    assert.equal(await mine.count(), 2);
    const pixel = mine.filter({ hasText: 'Pixel 12' }).filter({ hasNotText: 'Old phone' });
    await pixel.locator('[data-dynamic-modal*="name"]').click();
    await page.waitForSelector('[data-dlux-device-name]');
    await page.fill('[data-dlux-device-name] [name="name"]', 'Work phone');
    await shownAgain(page, () => page.click(`${FOOTER} [type="submit"]`));
    const renamed = mine.filter({ hasText: 'Work phone' });
    await renamed.waitFor();
    await renamed.locator('[data-dynamic-modal*="sign-out"]').click();
    await page.waitForSelector('[data-dlux-links-confirm]');
    await shownAgain(page, () => page.click(`${FOOTER} [type="submit"]`));
    await page.waitForSelector('[data-dlux-linked-devices]');
    assert.equal(await mine.count(), 1);
    assert.deepEqual(await states(), [401, 401, 200]);

    // The rest at once. The ID stays as it is while a device uses it.
    await openLinks(page);
    await page.click('[data-dlux-link-app] [data-dynamic-modal]');
    await page.waitForSelector('[data-dlux-client-app-form]');
    assert.ok(!(await page.isEditable('[name="app_id"]')));
    await page.click(`${FOOTER} .dynamic-back-btn`);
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
      // Pairing ends: an open window goes on by itself, a closed one stays closed.
      const STATUS = '**/sys/api/control-panel/status/';
      let ended = true;
      await page.route(STATUS, (route) => (ended ? route.fulfill({ json: { link: { pending: false } } }) : route.continue()));
      await page.waitForRequest(/\/sys\/links\/\?part=panel/);
      ended = false;
      await page.waitForSelector('[data-dlux-pairing-wait]', { state: 'attached' });
      await page.click('#universalDynamicModal .btn-close');
      await page.waitForSelector('#universalDynamicModal', { state: 'hidden' });
      ended = true;
      await page.waitForResponse(STATUS);
      await page.waitForTimeout(500);
      assert.equal(await page.isVisible('#universalDynamicModal'), false);
      await page.unroute(STATUS);
      await page.goto(`${BASE}/sys/control-panel/`);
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
      const works = await linkADevice('Pixel 12');
      await openLinks(page);
      assert.equal(await page.getAttribute('html', 'dir'), lang === 'ar' ? 'rtl' : 'ltr');
      const fits = async (what) => {
        const over = await page.evaluate((selector) => {
          const body = document.querySelector(selector);
          return body.scrollWidth - body.clientWidth;
        }, BODY);
        assert.ok(over <= 1, `${what} is ${over}px too wide`);
        if (lang === 'ar') assert.ok(!/Permissions|Read |See |Devices|Sign|Return|Last/.test(await page.innerText(BODY)), what);
        await page.waitForTimeout(350);
        await page.screenshot({ path: `${SHOTS}links-${what}-${lang}-${width}.png` });
      };
      await fits('apps');
      await page.click('[data-dlux-link-app] a[data-dlux-modal-nav]');
      await page.waitForSelector('[data-dlux-linked-device]');
      await fits('devices');
      await page.goto(`${BASE}/sys/options/#dlux-links`);
      await page.click('[data-dlux-link-app] [data-dynamic-modal]');
      await page.waitForSelector('[data-dlux-client-app-form]');
      await fits('form');
      await page.goto(`${BASE}/accounts/profile/?section=devices`, { waitUntil: 'networkidle' });
      await page.locator('[data-dlux-linked-devices]').scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${SHOTS}links-profile-${lang}-${width}.png` });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), 'the profile fits');
      assert.equal(await works(), 200);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}
