// The buttons of a file field answer to Enter and Space as they do to a click; the card itself opens the file window.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server, browser;
before(async () => { server = await startServer({ configured: true }); browser = await chromium.launch(); }, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');

test('Enter and Space press the button that has the focus', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    let windows = 0;
    page.on('filechooser', () => { windows += 1; });
    await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
    await page.click('[data-dynamic-modal*="profile/edit"]');
    const field = page.locator('#universalDynamicModal.show [data-dlux-file-widget]').filter({ has: page.locator('[name=profile_picture]') });
    const input = field.locator('input[type=file][name=profile_picture]');
    await input.waitFor({ state: 'attached' });
    await page.waitForFunction(() => document.querySelector('#universalDynamicModal.show [data-dlux-file-widget]')?.dataset.dluxFileReady);
    const press = async (target, key) => {
      const was = windows;
      await target.focus();
      await page.keyboard.press(key);
      await page.waitForTimeout(400);
      return windows - was;
    };
    for (const key of ['Enter', 'Space']) {
      await input.setInputFiles({ name: 'a.png', mimeType: 'image/png', buffer: PIXEL });
      await page.waitForTimeout(400);
      assert.equal(await press(field.locator('[data-dlux-file-clear]'), key), 0, `Clear by ${key} opens no file window`);
      assert.equal(await input.evaluate((node) => node.files.length), 0, `Clear by ${key} clears`);
      assert.equal(await press(field.locator('[data-dlux-file-upload]'), key), 1, `Upload by ${key} opens one`);
      assert.equal(await press(field.locator('[data-dlux-file-drop]'), key), 1, `the card by ${key} opens one`);
    }
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
