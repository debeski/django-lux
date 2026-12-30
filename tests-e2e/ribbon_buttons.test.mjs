// A button that the code declares: its new name, its icon and its removal in the Ribbon step reach the list page.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server, browser, page, errors;
before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  ({ page, errors } = await loggedInPage(browser));
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const MODAL = '#universalDynamicModal.show';
const pill = (text) => page.locator(`${MODAL} [data-model]`).filter({ has: page.locator('[data-model-key]', { hasText: /^manage_users$/ }) })
  .locator('.dlux-ribbon-builder__pill').filter({ hasText: text }).first();
const inspector = (selector) => page.locator(`${MODAL} [data-ribbon-inspector-shell] ${selector}`);
const button = (text) => page.locator('.dlux-ribbon-actions :is(a, button)').filter({ hasText: text });

async function change(steps) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click('.dlux-system-settings-tile[data-dlux-settings-step="ribbon"]');
  await page.locator(`${MODAL} [data-ribbon-system-toggle]`).check();
  await page.waitForLoadState('networkidle');
  await steps();
  await page.locator(`${MODAL} button[type="submit"]:visible`).first().click();
  await page.waitForSelector(MODAL, { state: 'detached', timeout: 15000 });
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'load' });
}

test('a changed button of the code is drawn as it was changed, and can be brought back', async () => {
  await change(async () => {
    await pill('Add New User').click();
    await inspector('[data-inspector-field="label-en"] input').first().fill('Invite');
    await inspector('[data-icon-input]').first().fill('bi-star');
    await inspector('[data-icon-input]').first().dispatchEvent('change');
    await pill('Manage Groups').click();
    await inspector('[data-inspector-action="remove-action"]').click();
  });
  assert.equal(await button('Invite').locator('.bi-star').count(), 1);
  assert.equal(await button('Add New User').count(), 0);
  assert.equal(await button('Manage Groups').count(), 0);
  await change(async () => {
    for (const name of ['Invite', 'Manage Groups']) {
      await pill(name).click();
      await inspector('[data-inspector-action="restore-action"]').click();
    }
  });
  assert.equal(await button('Add New User').count(), 1);
  assert.equal(await button('Manage Groups').count(), 1);
  assert.deepEqual(errors, []);
});

test('the window of a button on the first card is whole, and a name reads in the language of the page', async () => {
  const { ctx, page: arabic } = await loggedInPage(browser);
  try {
    await arabic.setViewportSize({ width: 1280, height: 900 });
    const open = async () => {
      await arabic.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await arabic.click('.dlux-system-settings-tile[data-dlux-settings-step="ribbon"]');
      await arabic.locator(`${MODAL} [data-ribbon-system-toggle]`).check();
    };
    await open();
    const first = arabic.locator(`${MODAL} .dlux-ribbon-builder__pill`).first();
    await first.click();
    const field = (code) => arabic.locator(`${MODAL} [data-inspector-field="label-${code}"] input`).first();
    const hidden = await arabic.evaluate(() => Array.from(document.querySelectorAll('#universalDynamicModal .dlux-inspector-shell__panel button'))
      .filter((button) => !button.disabled && button.offsetParent && !button.contains(document.elementFromPoint(button.getBoundingClientRect().x + 8, button.getBoundingClientRect().y + 8)))
      .map((button) => button.textContent.trim()));
    assert.deepEqual(hidden, []);
    await field('en').fill('My name');
    await field('ar').fill('اسمي');
    await arabic.locator(`${MODAL} button[type="submit"]:visible`).first().click();
    await arabic.waitForSelector(MODAL, { state: 'detached', timeout: 15000 });
    await arabic.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await arabic.evaluate(() => { document.documentElement.lang = 'ar'; });
    await arabic.click('.dlux-system-settings-tile[data-dlux-settings-step="ribbon"]');
    await arabic.locator(`${MODAL} [data-ribbon-system-toggle]`).check();
    assert.equal(await first.locator('[data-action-label]').innerText(), 'اسمي');
    await first.click();
    await arabic.locator(`${MODAL} [data-inspector-action="restore-action"]`).click();
    await arabic.locator(`${MODAL} button[type="submit"]:visible`).first().click();
    await arabic.waitForSelector(MODAL, { state: 'detached', timeout: 15000 });
  } finally { await ctx.close(); }
});
