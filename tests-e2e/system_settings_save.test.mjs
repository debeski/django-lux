// Real Options modal saves must work when a hidden Email field contains a
// display-name address that a browser type=email control would reject.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE, shownAgain } from './server.mjs';

let server;
let browser;

before(async () => {
  server = await startServer({ configured: true, displayNameEmail: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

test('unchanged settings save from every Options category with a display-name sender', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    const categories = await page.locator('.dlux-system-settings-tile[data-dlux-settings-step]')
      .evaluateAll((tiles) => tiles.map((tile) => tile.dataset.dluxSettingsStep));
    assert.equal(categories.length, 19);

    for (const category of categories) {
      // The window keeps the last form until the next one is there.
      await page.evaluate(() => document.querySelectorAll('#universalDynamicModal form').forEach((form) => form.classList.add('e2e-last')));
      await page.click(`.dlux-system-settings-tile[data-dlux-settings-step="${category}"]`);
      const sender = page.locator('#universalDynamicModal form:not(.e2e-last) [name="email_config_default_from_email"]');
      await sender.waitFor({ state: 'attached' });
      assert.equal(await sender.inputValue(), 'Office <info@example.com>');
      assert.equal(await sender.getAttribute('type'), 'text');
      if (category !== 'email') {
        await sender.evaluate((input) => {
          input.type = 'email';
          input.value = 'Office <info@example.com>';
        });
        assert.equal(await sender.evaluate((input) => input.checkValidity()), false);
      }

      const saveResponse = page.waitForResponse((response) =>
        response.request().method() === 'POST' && new URL(response.url()).pathname.includes('/sys/modals/manager/')
      );
      await shownAgain(page, async () => {
        await page.locator('#universalDynamicModal .dlux-btn-submit').click();
        assert.equal((await saveResponse).status(), 200, `category ${category}`);
      });
    }

    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
});
