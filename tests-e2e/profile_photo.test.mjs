// A photo taken with the phone upright, added in the profile dialog, shows upright;
// "Clear file" takes it off again.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const PY = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '.venv', 'bin', 'python');
const MODAL = '#universalDynamicModal.show';

let server;
let browser;

before(async () => {
  server = await startServer({ configured: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

/** What a phone held upright stores: a sideways picture with orientation 6. */
function uprightPhonePhoto() {
  return execFileSync(PY, ['-c', `
import io, sys
from PIL import Image
image = Image.new('RGB', (1600, 1200), (200, 30, 30)); exif = Image.Exif(); exif[0x0112] = 6
out = io.BytesIO(); image.save(out, 'JPEG', exif=exif); sys.stdout.buffer.write(out.getvalue())`]);
}

async function openDialog(page) {
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  await page.click('[data-dynamic-modal*="profile/edit"]');
  await page.waitForSelector(`${MODAL} input[type=file][name=profile_picture]`, { state: 'attached' });
}

async function save(page) {
  const answer = page.waitForResponse((response) => response.request().method() === 'POST' && response.url().includes('profile/edit'));
  await page.locator(`${MODAL} button[type=submit]`).click();
  assert.equal((await answer).status(), 200);
  await page.waitForTimeout(800);
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
}

const photo = (page) => page.locator('.profile-img-container img').evaluate((img) => ({
  src: new URL(img.src).pathname, width: img.naturalWidth, height: img.naturalHeight,
}));

test('a profile photo shows upright, and can be cleared', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await openDialog(page);
    await page.setInputFiles(`${MODAL} input[name=profile_picture]`, {
      name: 'IMG_2041.jpg', mimeType: 'image/jpeg', buffer: uprightPhonePhoto(),
    });
    await save(page);
    const shown = await photo(page);
    assert.match(shown.src, /profile_pictures\/IMG_2041.*\.webp$/);
    assert.deepEqual([shown.width, shown.height], [225, 300]);

    await openDialog(page);
    await page.click(`${MODAL} [data-dlux-file-clear]`);
    await save(page);
    assert.match((await photo(page)).src, /default_profile/);
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
});
