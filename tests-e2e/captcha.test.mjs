// The browser check (captcha) on the public forms, with the real script.
//
// The page's script finds the answer and puts it into the form; a click before
// that waits and sends the form once it has the answer. These tests sign in
// after two wrong passwords, ask for a password reset, and time the check with
// the processor slowed down six times, about a cheap phone.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

let server;
let browser;

before(async () => {
  server = await startServer({ everySignIn: true, captcha: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function open(path, { lang = 'en', slowdown = 0, viewport = { width: 1280, height: 800 } } = {}) {
  const ctx = await browser.newContext({ viewport, locale: 'en-US', reducedMotion: 'reduce' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });
  if (slowdown) {
    const cdp = await ctx.newCDPSession(page);
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: slowdown });
  }
  await page.goto(`${BASE}${path}?lang=${lang}`, { waitUntil: 'domcontentloaded' });
  return { ctx, page, errors };
}

const state = (page) => page.getAttribute('[data-dlux-captcha]', 'data-state');

async function failTwice(page) {
  for (let i = 0; i < 2; i++) {
    await page.fill('input[name="username"]', CREDENTIALS.username);
    await page.fill('input[name="password"]', 'not the password');
    await Promise.all([page.waitForNavigation(), page.click('#submit')]);
  }
}

describe('the browser check', { concurrency: 1 }, () => {
  test('sign-in asks for it after two wrong passwords, and an early click waits for it', async () => {
    const { ctx, page, errors } = await open('/accounts/login/');
    assert.equal(await page.locator('[data-dlux-captcha]').count(), 0, 'no check before any failure');
    await failTwice(page);
    assert.equal(await page.locator('[data-dlux-captcha]').count(), 1, 'the check after two failures');
    await page.fill('input[name="username"]', CREDENTIALS.username);
    await page.fill('input[name="password"]', CREDENTIALS.password);
    // Click at once: the form waits for the answer, then sends itself.
    await Promise.all([page.waitForURL((url) => !url.pathname.startsWith('/accounts/login/'), { timeout: 20000 }), page.click('#submit')]);
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test('a password reset goes through with the answer the page found', async () => {
    const { ctx, page, errors } = await open('/accounts/password-reset/');
    await page.waitForFunction(() => document.querySelector('[data-dlux-captcha]')?.dataset.state === 'done', null, { timeout: 20000 });
    assert.match(await page.textContent('[data-dlux-captcha-status]'), /Browser checked/);
    await page.fill('input[name="email"]', 'admin@example.com');
    await Promise.all([page.waitForURL(/password-reset\/sent|password-reset\/done/, { timeout: 20000 }), page.click('#submit')]);
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test('Arabic pages say it in Arabic', async () => {
    const { ctx, page, errors } = await open('/accounts/password-reset/', { lang: 'ar' });
    await page.waitForFunction(() => document.querySelector('[data-dlux-captcha]')?.dataset.state === 'done', null, { timeout: 20000 });
    assert.match(await page.textContent('[data-dlux-captcha-status]'), /[\u0600-\u06ff]/);
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test('a processor six times slower still finishes within a few seconds', async () => {
    const times = [];
    for (let i = 0; i < 5; i++) {
      const { ctx, page, errors } = await open('/accounts/password-reset/', { slowdown: 6, viewport: { width: 390, height: 844 } });
      const started = Date.now();
      await page.waitForFunction(() => document.querySelector('[data-dlux-captcha]')?.dataset.state === 'done', null, { timeout: 30000, polling: 50 });
      times.push(Date.now() - started);
      assert.deepEqual(errors, []);
      await ctx.close();
    }
    console.log(`check times at 6x slowdown (ms): ${times.join(', ')}`);
    assert.ok(Math.max(...times) < 8000, `slowest ${Math.max(...times)} ms`);
  });
});
