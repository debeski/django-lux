// Signing in with Google, from the button to the signed-in page.
//
// The pages after the provider's answer post to /finish/. The Python suite posts
// there too, but only a browser sends the Origin header Django's CSRF check
// reads, and only a browser runs the script that posts by itself. Google's page
// is answered here: it sends the browser back with the state it was given, so
// the return is a real navigation from another site.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, chromium, BASE } from './server.mjs';
import { VIEWPORT } from './routes.mjs';

const FINISH = /\/accounts\/social\/google\/finish\/$/;

let server;
let browser;

before(async () => {
  server = await startServer({ configured: true, social: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

/** A visitor whose Google account answers with `code`; records the posts to /finish/. */
async function visitor(code, { javaScriptEnabled = true } = {}) {
  const ctx = await browser.newContext({
    viewport: VIEWPORT, locale: 'en-US', timezoneId: 'UTC', javaScriptEnabled,
  });
  const google = [];
  await ctx.route('https://accounts.google.com/**', (route) => {
    const url = new URL(route.request().url());
    google.push(route.request().headers());
    const back = new URL(url.searchParams.get('redirect_uri'));
    back.searchParams.set('state', url.searchParams.get('state'));
    back.searchParams.set('code', code);
    return route.fulfill({
      contentType: 'text/html',
      body: `<a id="back" href="${back.href.replaceAll('&', '&amp;')}">Back</a>`,
    });
  });
  const page = await ctx.newPage();
  const errors = [];
  const finishes = [];
  page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
  page.on('response', (response) => {
    if (FINISH.test(response.url())) {
      finishes.push({ status: response.status(), origin: response.request().headers().origin });
    }
  });
  return { ctx, page, errors, finishes, google };
}

async function toGoogleAndBack(page) {
  await page.goto(`${BASE}/accounts/login/`, { waitUntil: 'networkidle' });
  await page.click('.dlux-social-signin__button--google');
  await page.click('#back');
}

const signedIn = (url) => !/\/accounts\/(login|social)\//.test(url.pathname);

describe('Google sign-in', { concurrency: 1 }, () => {
  test('a member is signed in without touching the waiting page', async () => {
    const { ctx, page, errors, finishes, google } = await visitor('member@example.com');
    try {
      await toGoogleAndBack(page);
      await page.waitForURL(signedIn, { timeout: 10000 });
      assert.deepEqual(finishes, [{ status: 302, origin: BASE }]);
      assert.equal(google[0].referer, undefined, 'the provider is not told the page it came from');
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('the waiting page goes on by itself once the worker answers', async () => {
    const { ctx, page, errors, finishes } = await visitor('slow:member@example.com');
    try {
      await toGoogleAndBack(page);
      await page.waitForSelector('[data-dlux-social-ready="false"]');
      await page.waitForURL(signedIn, { timeout: 15000 });
      assert.deepEqual(finishes, [{ status: 302, origin: BASE }]);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('the Continue buttons work without the script', async () => {
    const { ctx, page, finishes } = await visitor('member@example.com', { javaScriptEnabled: false });
    try {
      await page.goto(`${BASE}/accounts/login/`);
      await page.click('.dlux-social-signin__button--google');
      await page.click('[data-dlux-social-redirect]');
      await page.click('#back');
      await page.click('[data-dlux-social-finish] button');
      await page.waitForURL(signedIn, { timeout: 10000 });
      assert.deepEqual(finishes, [{ status: 302, origin: BASE }]);
    } finally { await ctx.close(); }
  });

  test('a new person agrees to the terms, then is signed in', async () => {
    const { ctx, page, errors, finishes } = await visitor('newcomer@example.com');
    try {
      await toGoogleAndBack(page);
      await page.click('label[for="dlux-social-consent"]', { position: { x: 2, y: 2 } });
      assert.equal(await page.isChecked('#dlux-social-consent'), true);
      await page.click('button#submit');
      await page.waitForURL(signedIn, { timeout: 10000 });
      assert.deepEqual(finishes, [{ status: 200, origin: BASE }, { status: 302, origin: BASE }]);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('a staff account is told to use its password', async () => {
    const { ctx, page, errors } = await visitor('visual@example.com');
    try {
      await toGoogleAndBack(page);
      await page.waitForSelector('.dlux-public-auth-status__icon--danger', { timeout: 10000 });
      assert.match(await page.innerText('.dlux-social-status'), /signs in with its password/);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
});
