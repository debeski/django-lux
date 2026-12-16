// Changing the email on your own account asks for the current password, and the
// user manager does not offer to reset your own password.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const PASSWORD = 'visual-harness-pw';
const MODAL = '.modal.show';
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

async function openEdit(page) {
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  await page.click('[data-dynamic-modal*="/accounts/profile/edit/"]');
  await page.waitForSelector(`${MODAL} input[name="email"]`);
}

const saveButton = (page) => page.locator(`${MODAL} button[type="submit"]:visible`).first();

test('the email changes only with the current password', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const thrown = [];
  page.on('pageerror', (e) => thrown.push(String(e)));
  try {
    await openEdit(page);
    await page.fill(`${MODAL} input[name="email"]`, 'new@example.com');
    await page.fill(`${MODAL} input[name="current_password"]`, '');
    await saveButton(page).click();
    await page.waitForSelector(`${MODAL} input[name="current_password"].is-invalid`);
    assert.match(await page.innerText(MODAL), /Please enter your current password\./);
    assert.equal(await page.inputValue(`${MODAL} input[name="email"]`), 'new@example.com');

    await page.fill(`${MODAL} input[name="current_password"]`, PASSWORD);
    await Promise.all([page.waitForNavigation(), saveButton(page).click()]);
    await openEdit(page);
    assert.equal(await page.inputValue(`${MODAL} input[name="email"]`), 'new@example.com');
    assert.deepEqual(thrown, []);
  } finally { await ctx.close(); }
});

test('the rest of the profile saves without it', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await openEdit(page);
    await page.fill(`${MODAL} input[name="first_name"]`, 'Augusta');
    await Promise.all([page.waitForNavigation(), saveButton(page).click()]);
    await openEdit(page);
    assert.equal(await page.inputValue(`${MODAL} input[name="first_name"]`), 'Augusta');
  } finally { await ctx.close(); }
});

test('the user menu resets other passwords, not your own', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    const menus = await page.evaluate(() => Object.fromEntries(
      [...document.querySelectorAll('tr[data-dlux-actions]')].map((row) => [
        row.innerText.includes('member') ? 'other' : 'self',
        JSON.parse(row.dataset.dluxActions).map((action) => action.event || ''),
      ]),
    ));
    assert.ok(menus.other.includes('dlux:reset-password'));
    assert.ok(menus.self.length && !menus.self.includes('dlux:reset-password'));
  } finally { await ctx.close(); }
});
