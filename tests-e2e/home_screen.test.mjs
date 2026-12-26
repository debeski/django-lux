// Adding the site to a home screen: what Chrome says about the manifest, and the colour
// of the browser's bar beside the titlebar.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;

before(async () => {
  server = await startServer();
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

for (const language of ['en', 'ar']) {
  test(`the manifest is one Chrome takes (${language})`, async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
      await page.evaluate((body) => window.updatePreferences(body), { language });
      await page.reload({ waitUntil: 'networkidle' });
      const chrome = await ctx.newCDPSession(page);
      const { url, errors: refused, data } = await chrome.send('Page.getAppManifest');
      assert.ok(url.endsWith(`/${language}.webmanifest`), url);
      assert.deepEqual(refused, []);
      const manifest = JSON.parse(data);
      assert.equal(manifest.dir, language === 'ar' ? 'rtl' : 'ltr');
      const { installabilityErrors } = await chrome.send('Page.getInstallabilityErrors');
      // Only what a test over plain http in a private window cannot have.
      assert.deepEqual(installabilityErrors.map((error) => error.errorId)
        .filter((id) => !['in-incognito', 'not-from-secure-origin'].includes(id)), []);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}

test('the bar has the colour of the titlebar, also after another theme was chosen', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
    const themes = await page.evaluate(() => JSON.parse(document.getElementById('dlux-theme-names').textContent));
    const seen = new Set();
    for (const theme of themes) {
      await page.evaluate((name) => window.setTheme(name), theme);
      await page.waitForFunction((name) => document.documentElement.classList.contains(`theme-${name}`), theme);
      await page.waitForTimeout(700);
      const { bar, light } = await page.evaluate(() => {
        const bar = document.querySelector('meta[name="theme-color"]').content;
        const canvas = document.createElement('canvas').getContext('2d');
        canvas.fillStyle = bar;
        canvas.fillRect(0, 0, 1, 1);
        const own = Array.from(canvas.getImageData(0, 0, 1, 1).data);
        return { bar, light: (own[0] + own[1] + own[2]) / 3 };
      });
      seen.add(bar);
      const shot = await page.locator('.titlebar').screenshot();
      const drawn = await page.evaluate(async (data) => {
        const image = new Image();
        image.src = `data:image/png;base64,${data}`;
        await image.decode();
        const canvas = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height }).getContext('2d');
        canvas.drawImage(image, 0, 0);
        const pixel = canvas.getImageData(3, Math.round(image.height / 2), 1, 1).data;
        return (pixel[0] + pixel[1] + pixel[2]) / 3;
      }, shot.toString('base64'));
      assert.ok(Math.abs(light - drawn) < 40, `${theme}: bar ${bar} (${Math.round(light)}) beside a titlebar of ${Math.round(drawn)}`);
    }
    assert.ok(seen.size > 3, [...seen].join(' '));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
