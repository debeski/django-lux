// The users page resets a password with a background request. When that request
// fails, the form is posted the plain way, so the click is never lost.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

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

test('a failed request falls back to a plain post', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const thrown = [];
  const posts = [];
  page.on('pageerror', (e) => thrown.push(String(e)));
  try {
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    const action = await page.evaluate(() => {
      const form = document.getElementById('resetPasswordForm');
      return { button: typeof form.submit, method: form.method };
    });
    assert.equal(action.button, 'object', 'the button hides the form method here');

    await page.route('**/*', (route) => {
      const request = route.request();
      if (request.method() !== 'POST') return route.continue();
      posts.push(request.resourceType());
      if (request.resourceType() === 'fetch') return route.abort('connectionreset');
      return route.fulfill({ contentType: 'text/html', body: '<p id="posted">posted</p>' });
    });
    await page.evaluate((path) => {
      const form = document.getElementById('resetPasswordForm');
      form.action = path;
      form.querySelector('input[name$="new_password1"]').value = 'a-Long-passphrase-9';
      form.querySelector('input[name$="new_password2"]').value = 'a-Long-passphrase-9';
      form.querySelector('[type="submit"]').click();
    }, '/sys/users/2/reset-password/');
    await page.waitForSelector('#posted', { timeout: 10000 });
    assert.deepEqual(posts, ['fetch', 'document']);
    assert.deepEqual(thrown, []);
  } finally { await ctx.close(); }
});
