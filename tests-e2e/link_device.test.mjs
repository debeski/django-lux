// Linking a device of one's own by QR code: the page with the code, the number the app
// shows, and the token. The "app" is this file. It gets the code's text from the test
// server, since it has no camera (DLUX_E2E_LINK_CODE).

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const APP = 'com.example.phone', PAGE = `${BASE}/accounts/profile/link-device/`;
let server, browser;

before(async () => {
  server = await startServer({ configured: true, environment: { DLUX_E2E_LINK_CODE: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function open({ width = 1280, lang = 'en', theme = 'light' } = {}) {
  const { ctx, page, errors } = await loggedInPage(browser);
  page.setDefaultTimeout(10000);
  page.on('console', (message) => { if (/Content Security Policy/.test(message.text())) errors.push(message.text()); });
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  const status = await page.evaluate(async (values) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify(values),
  })).status, { language: lang, theme });
  assert.equal(status, 200);
  return { ctx, page, errors };
}

// The app: it reads the code, sends it, shows the number and later fetches its token.
const post = (path, body) => fetch(`${BASE}${path}`, { method: 'POST', body: new URLSearchParams(body) });
async function scan() {
  const { text } = await (await fetch(`${BASE}/e2e/link-code/`)).json();
  const address = new URL(text), verifier = randomBytes(40).toString('hex');
  assert.equal(address.origin + address.pathname, `${BASE}/accounts/apps/link/`);
  const answer = await post(address.pathname, {
    link: new URLSearchParams(address.hash.slice(1)).get('link'), client_id: APP,
    code_challenge: createHash('sha256').update(verifier).digest('base64url'), code_challenge_method: 'S256',
  });
  assert.equal(answer.status, 200);
  const { code, number } = await answer.json();
  return {
    number,
    fetchToken: () => post('/accounts/apps/token/', {
      grant_type: 'authorization_code', code, client_id: APP, code_verifier: verifier, device_name: 'Pixel 12', device_system: 'Android 18',
    }),
  };
}

async function showCode(page) {
  await page.goto(PAGE, { waitUntil: 'networkidle' });
  await page.click('button[value="show"]');
  await page.waitForSelector('.dlux-qr');
}

test('from the profile: the page goes on by itself, a wrong number is refused, the right one links', async () => {
  const { ctx, page, errors } = await open();
  try {
    await page.goto(`${BASE}/accounts/profile/?section=devices`, { waitUntil: 'networkidle' });
    await page.click('a[href="/accounts/profile/link-device/"]');
    await page.waitForSelector('button[value="show"]');
    await page.click('button[value="show"]');
    await page.waitForSelector('.dlux-qr');
    const { text } = await (await fetch(`${BASE}/e2e/link-code/`)).json();
    assert.ok(!(await page.content()).includes(new URL(text).hash.slice(6)), 'the secret is only in the picture');
    assert.ok(await page.evaluate(() => document.querySelector('.dlux-qr').naturalWidth > 100));
    const app = await scan();
    assert.equal((await (await app.fetchToken()).json()).error, 'authorization_pending');
    // Nobody presses anything here.
    await page.waitForSelector('[name="number"]');
    assert.match(await page.innerText('.dlux-public-auth-form'), /Phone app/);
    await page.fill('[name="number"]', app.number === '55' ? '56' : '55');
    await page.click('button[value="allow"]');
    await page.waitForSelector('.invalid-feedback');
    assert.equal((await (await app.fetchToken()).json()).error, 'authorization_pending');
    await page.fill('[name="number"]', app.number);
    await page.press('[name="number"]', 'Enter');
    await page.waitForSelector('.dlux-public-auth-status__icon .bi-check-lg');
    const answer = await app.fetchToken();
    assert.equal(answer.status, 200);
    const auth = { Authorization: `Bearer ${(await answer.json()).access_token}` };
    assert.equal((await fetch(`${BASE}/sys/api/account/`, { headers: auth })).status, 200);
    // The browser stays signed in, and the profile lists the device.
    await page.click('a#submit');
    const device = page.locator('[data-dlux-linked-devices] [data-dlux-linked-device]', { hasText: 'Pixel 12' });
    await device.waitFor();
    assert.deepEqual(errors.filter((error) => !/status of 400/.test(error)), []);
  } finally { await ctx.close(); }
});

test('not mine: the app gets nothing', async () => {
  const { ctx, page, errors } = await open();
  try {
    await showCode(page);
    const app = await scan();
    await page.waitForSelector('button[value="deny"]');
    await page.click('button[value="deny"]');
    await page.waitForSelector('.dlux-public-auth-status .bi-x-lg');
    assert.equal((await (await app.fetchToken()).json()).error, 'invalid_grant');
    // A new code is one press away, and its page is not the old one.
    await page.click('button[value="show"]');
    await page.waitForSelector('.dlux-qr');
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test("a phone's own camera: the code leaves the address, and nothing is linked", async () => {
  const { ctx, page, errors } = await open({ width: 390 });
  try {
    await showCode(page);
    const { text } = await (await fetch(`${BASE}/e2e/link-code/`)).json();
    const phone = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const camera = await phone.newPage();
    await camera.goto(text);
    await camera.waitForSelector('[data-dlux-link-camera]');
    await camera.waitForFunction(() => !window.location.hash);
    await camera.screenshot({ path: `${SHOTS}link-device-camera.png` });
    await phone.close();
    // The code still works for the app.
    await scan();
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

for (const [lang, width, theme] of [['en', 1280, 'light'], ['ar', 1280, 'dark'], ['ar', 390, 'light'], ['en', 390, 'dark']]) {
  test(`the pages fit (${lang}, ${width}px, ${theme})`, async () => {
    const { ctx, page, errors } = await open({ lang, width, theme });
    try {
      const fits = async (what) => {
        await page.waitForLoadState('networkidle');
        assert.equal(await page.getAttribute('html', 'dir'), lang === 'ar' ? 'rtl' : 'ltr');
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${what} is too wide`);
        if (lang === 'ar') assert.ok(!/device|code|number|link|allow/i.test(await page.innerText('.dlux-public-auth-form')), what);
        await page.screenshot({ path: `${SHOTS}link-device-${what}-${lang}-${width}.png`, fullPage: true });
      };
      await page.goto(PAGE);
      await fits('start');
      await page.click('button[value="show"]');
      await page.waitForSelector('.dlux-qr');
      await fits('code');
      // Dark or light, the picture keeps a light ground, or no camera reads it.
      assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.dlux-qr')).backgroundColor), 'rgb(255, 255, 255)');
      const app = await scan();
      await page.waitForSelector('[name="number"]');
      await fits('number');
      await page.fill('[name="number"]', app.number);
      await page.click('button[value="allow"]');
      await page.waitForSelector('.dlux-public-auth-status__icon .bi-check-lg');
      await fits('done');
      // A site without https: only its address, or nothing if a phone could not open that.
      await page.goto(`${BASE}/e2e/link-address/192.0.2.20:8080/`);
      await page.waitForSelector('.dlux-qr');
      await fits('address');
      assert.match(await page.innerText('.dlux-public-auth-form'), /http:\/\/192\.0\.2\.20:8080/);
      assert.equal((await (await fetch(`${BASE}/e2e/link-code/`)).json()).text, 'http://192.0.2.20:8080/accounts/apps/link/');
      await page.goto(`${BASE}/e2e/link-address/localhost:8080/`);
      await page.waitForSelector('.bi-pc-display');
      assert.equal(await page.locator('.dlux-qr').count(), 0);
      await fits('elsewhere');
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}
