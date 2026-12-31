// The settings form keeps a copy of what was entered in the tab, so a refused save
// loses nothing. That copy must never outlive its form: a step opened afresh shows
// what is stored, or saving it untouched would undo another admin's change.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, chromium, BASE, shownAgain } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const MODAL = '#universalDynamicModal';
const STEP_ADDRESS = /\/sys\/settings\/step\/branding\//;

let server, browser;
before(async () => {
  server = await startServer();
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function admin() {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('[name="username"]', CREDENTIALS.username);
  await page.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([page.waitForURL((url) => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
  return { ctx, page, errors };
}

async function openStep(page, step) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
  await page.locator(`[data-dlux-settings-step="${step}"]`).click();
  await page.locator(`${MODAL} form.dlux-system-setup-form`).waitFor();
  // The copy goes back in an animation frame after the form is scanned.
  await page.waitForTimeout(600);
}

const field = (page, name) => page.locator(`${MODAL} [name="${name}"]`);

const copies = (page) => page.evaluate(() => Object.keys(sessionStorage)
  .filter((key) => key.startsWith('dlux.systemSetupState:'))
  .map((key) => sessionStorage.getItem(key)));

async function submit(page) {
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes('/sys/settings/step/'));
  await page.locator(`${MODAL} .dlux-btn-submit`).click();
  return answer;
}

async function save(page) {
  await shownAgain(page, async () => assert.equal((await submit(page)).status(), 200));
}

test('a step opened after a save shows what another admin stored since', async () => {
  const first = await admin();
  const second = await admin();
  try {
    await openStep(first.page, 'security');
    await field(first.page, 'login_lockout_threshold').fill('7');
    await save(first.page);

    await openStep(second.page, 'security');
    assert.equal(await field(second.page, 'login_lockout_threshold').inputValue(), '7');
    await field(second.page, 'login_lockout_threshold').fill('4');
    await save(second.page);

    await openStep(first.page, 'security');
    assert.equal(await field(first.page, 'login_lockout_threshold').inputValue(), '4');
    await save(first.page);
    await openStep(second.page, 'security');
    assert.equal(await field(second.page, 'login_lockout_threshold').inputValue(), '4',
      'saving an untouched step undid the other admin\'s change');
    assert.deepEqual([...first.errors, ...second.errors], []);
  } finally { await first.ctx.close(); await second.ctx.close(); }
});

test('an accepted save leaves no copy of the form in the tab', async () => {
  const { ctx, page, errors } = await admin();
  try {
    await openStep(page, 'security');
    await field(page, 'login_lockout_threshold').fill('6');
    await save(page);
    assert.deepEqual(await copies(page), []);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('changes abandoned without saving do not come back', async () => {
  const { ctx, page, errors } = await admin();
  try {
    await openStep(page, 'titlebar');
    const stored = await field(page, 'titlebar_actions_order').inputValue();
    await page.locator(`${MODAL} [data-titlebar-action-move="1"]:visible`).first().click();
    const moved = await field(page, 'titlebar_actions_order').inputValue();
    assert.notEqual(moved, stored, 'the button did not move, so this test proves nothing');
    await openStep(page, 'titlebar');
    assert.equal(await field(page, 'titlebar_actions_order').inputValue(), stored);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

// The server never sends a password back, so only the tab's copy can keep this one.
async function fillMail(page, sender) {
  await openStep(page, 'email');
  await page.locator(`${MODAL} #id_email_config_enabled`).check({ force: true });
  await page.locator(`${MODAL} [name="email_config_secret_storage"][value="encrypted_db"]`).check({ force: true });
  await field(page, 'email_config_password').fill('typed-once');
  await field(page, 'email_config_default_from_email').fill(sender);
}

test('nothing typed while a step is saved is lost: the window takes nothing meanwhile', async () => {
  const { ctx, page, errors } = await admin();
  const footer = field(page, 'footer_text');
  const held = () => page.evaluate((modal) => document.querySelector(`${modal} form`).inert, MODAL);
  // Answers late, so somebody can go on typing; returns once the save is under way.
  const typeWhileSaving = async (first, typed) => {
    await footer.fill(first);
    const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().includes('/sys/settings/step/'));
    await footer.press('Enter');
    await sent;
    await page.keyboard.type(typed);
    assert.equal(await footer.inputValue(), first);
    assert.equal(await held(), true);
    assert.equal(await page.evaluate((modal) => document.activeElement.closest(modal) !== null, MODAL), true, 'the keyboard left the window');
  };
  try {
    await page.route(STEP_ADDRESS, async (route) => {
      if (route.request().method() === 'POST') await new Promise((r) => setTimeout(r, 1200));
      await route.continue();
    });
    await openStep(page, 'branding');
    await shownAgain(page, () => typeWhileSaving('One footer', 'lost'));
    await openStep(page, 'branding');
    assert.equal(await footer.inputValue(), 'One footer');

    // Called off at the password question, it goes on where it was, and is still unsaved.
    await page.unroute(STEP_ADDRESS);
    await page.route(STEP_ADDRESS, (route) => (route.request().method() === 'POST'
      ? route.fulfill({ json: { success: false, confirm_password: { title: 'Password', description: 'Again' } } }) : route.continue()));
    await typeWhileSaving('Two footers', '');
    const question = page.locator('[data-dlux-confirm-modal].show');
    await question.locator('[data-dlux-confirm-password]').waitFor();
    await page.waitForTimeout(400);
    await question.locator('[data-bs-dismiss="modal"]').first().click();
    await page.waitForFunction((modal) => !document.querySelector(`${modal} form`).inert, MODAL);
    await page.waitForTimeout(400);
    await page.keyboard.press('End');
    await page.keyboard.type('!');
    assert.equal(await footer.inputValue(), 'Two footers!');
    assert.equal(await page.evaluate((modal) => window.dluxUnsavedGuard.isDirty(document.querySelector(`${modal} form`)), MODAL), true);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a refused save keeps everything typed, then an accepted one drops the password', async () => {
  const { ctx, page, errors } = await admin();
  try {
    await fillMail(page, 'not a mailbox');
    assert.equal((await submit(page)).status(), 200);
    await page.locator(`${MODAL} .invalid-feedback:visible`).first().waitFor();
    await page.waitForTimeout(600);
    assert.equal(await field(page, 'email_config_password').inputValue(), 'typed-once');
    assert.equal(await field(page, 'email_config_default_from_email').inputValue(), 'not a mailbox');

    await field(page, 'email_config_default_from_email').fill('office@example.com');
    await save(page);
    assert.equal((await copies(page)).join('').includes('typed-once'), false,
      'the mail password stayed readable in the tab after the save');
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
