// Leaving the page while a window holds unsaved settings (system/js/unsaved_guard.js): Back where the pages are
// switched in place, a load of the page, and the sign-out of somebody who went away.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/unsaved_guard_leave.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf } from './drag.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OPTIONS = '/sys/options/';
const REPORTS = '/sys/reports/';
const WINDOW = '#universalDynamicModal.show';
const FIELD = `${WINDOW} form input[type="text"]:visible`;
const PROMPT = '#dluxUnsavedModal';

let server;
let browser;
let ctx;

before(async () => {
  server = await startServer({ environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  ({ ctx } = await loggedInPage(browser));
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

/** Reports, then the options in place, a settings window there and a change in it. */
let count = 0;
async function changed(on) {
  await on.goto(BASE + REPORTS, { waitUntil: 'networkidle' });
  await on.locator(`.dlux-account-tabs__tab[href="${OPTIONS}"]`).click();
  await on.waitForFunction((address) => window.location.pathname === address
    && !document.documentElement.hasAttribute('data-dlux-inplace-busy') && document.querySelector('.dlux-system-settings-tile'), OPTIONS);
  await on.evaluate(() => { window.e2eKept = true; });
  await on.locator('.dlux-system-settings-tile[data-dlux-settings-step="branding"]').click();
  await on.waitForFunction((modal) => document.querySelector(`${modal} form`)?.dataset.dluxUnsavedBaseline
    && !window.bootstrap.Modal.getInstance(document.querySelector(modal))._isTransitioning, WINDOW);
  const field = on.locator(FIELD).first();
  const typed = `Typed ${count += 1}`;
  await field.fill(typed);
  return { typed, value: () => field.inputValue() };
}

const answer = async (on, name) => {
  await on.locator(`${PROMPT}.show`).waitFor();
  await on.waitForTimeout(350);
  await on.locator(`${PROMPT} [data-dlux-unsaved-${name}]`).last().click();
  await on.locator(PROMPT).waitFor({ state: 'hidden' });
};
const here = (on) => new URL(on.url()).pathname;

/** The questions of the browser itself, each answered with "stay" or "leave". */
function browserAsks(on, leave) {
  const asked = [];
  on.on('dialog', (dialog) => { asked.push(dialog.type()); return leave() ? dialog.accept() : dialog.dismiss(); });
  return asked;
}

for (const [name, open] of [
  ['a desktop', async () => { const page = await ctx.newPage(); await page.setViewportSize({ width: 1280, height: 800 }); return page; }],
  ['a phone', async () => (await phoneOf(browser, ctx)).newPage()],
]) {
  test(`Back over changed settings asks once, on ${name}`, async () => {
    const page = await open();
    const asked = browserAsks(page, () => true);
    try {
      const field = await changed(page);
      await page.goBack();
      await answer(page, 'stay');
      await page.waitForTimeout(200);
      assert.equal(here(page), OPTIONS);
      assert.equal(await field.value(), field.typed);
      assert.equal(await page.evaluate(() => window.e2eKept), true, 'a page was loaded');

      await page.goBack();
      await Promise.all([page.waitForURL((url) => url.pathname === REPORTS), answer(page, 'discard').catch(() => {})]);
      await page.waitForLoadState('load');
      await page.waitForTimeout(400);
      assert.equal(await page.locator('.modal.show').count(), 0);
      assert.deepEqual(asked, [], 'the browser asked a second time');
    } finally { await (name === 'a phone' ? page.context() : page).close(); }
  });
}

test('Save changes in the question saves and stays', async () => {
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await changed(page);
    await page.goBack();
    const posted = page.waitForResponse((response) => response.request().method() === 'POST' && response.url().includes('/sys/settings/step/'));
    await answer(page, 'save');
    assert.equal((await posted).status(), 200);
    await page.waitForFunction((modal) => !document.querySelector(modal), WINDOW);
    assert.equal(here(page), OPTIONS);
  } finally { await page.close(); }
});

test('a load of the page asks with the question of the browser, and only over a change', async () => {
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  let leave = false;
  const asked = browserAsks(page, () => leave);
  try {
    const field = await changed(page);
    await page.evaluate(() => { window.location.assign('/sys/logs/'); });
    await page.waitForTimeout(500);
    assert.deepEqual(asked, ['beforeunload']);
    assert.equal(await field.value(), field.typed);
    // "Don't ask again, always discard" holds here too.
    await page.evaluate(() => { window.USER_PREFS.skip_unsaved_settings_prompt = true; });
    await page.reload({ waitUntil: 'load' });
    assert.equal(asked.length, 1);
    await page.evaluate(() => { window.USER_PREFS.skip_unsaved_settings_prompt = false; });
    leave = true;
    await page.locator('.dlux-system-settings-tile[data-dlux-settings-step="branding"]').click();
    await page.waitForFunction((modal) => document.querySelector(`${modal} form`)?.dataset.dluxUnsavedBaseline, WINDOW);
    await page.reload({ waitUntil: 'load' });
    assert.equal(asked.length, 1, 'nothing was changed');
  } finally { await page.close(); }
});

test('somebody who went away is signed out without a question', async () => {
  const idle = (on) => execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import django; django.setup()
from dlux.models import SystemSettings
s = SystemSettings.load()
s.auth_config = {**(s.auth_config or {}), 'inactivity_timeout_enabled': ${on ? 'True' : 'False'}, 'inactivity_timeout_minutes': 1}
s.save()`], { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
  idle(true);
  const own = await loggedInPage(browser);
  const asked = browserAsks(own.page, () => false);
  try {
    await own.page.clock.install();
    await changed(own.page);
    await own.page.clock.runFor(62000);
    await own.page.waitForURL((url) => url.pathname.startsWith('/accounts/'));
    assert.deepEqual(asked, []);
  } finally {
    await own.ctx.close();
    idle(false);
  }
});
