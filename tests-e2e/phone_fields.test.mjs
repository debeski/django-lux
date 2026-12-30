// No field zooms the page on an iPhone.
//
// Safari zooms into a focused field whose text is under 16 px. This opens every page,
// settings step and dialog on a phone with a touch screen and names the fields that
// are too small. With a mouse the fields keep their compact size.

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, openWizard, chromium, BASE } from './server.mjs';
import { smallFields } from './small_fields.mjs';

const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, locale: 'en-US' };
const PUBLIC = ['/accounts/login/', '/accounts/email-code/', '/accounts/password-reset/'];
const PAGES = [
  '/sys/options/', '/sys/users/', '/accounts/overview/', '/accounts/profile/', '/accounts/profile/?section=security', '/accounts/profile/?section=devices',
  '/sys/logs/', '/sys/reports/', '/sys/backup/', '/sys/registrations/',
];
// page, what to press, in order
const DIALOGS = [
  ['/sys/options/', '.dlux-admin-command-toggle', '[data-dynamic-modal="/sys/assets/"]'],
  ['/sys/options/', '[data-dynamic-modal^="/sys/options/app-settings/"]'],
  ['/sys/users/', '[data-dynamic-modal="/sys/modals/users/"]'],
  ['/sys/users/', '[data-dlux-ribbon-more]', '.dlux-ribbon-menu button:last-child'], // the columns of the table
  ['/accounts/profile/', '[data-dynamic-modal$="/report/"]'],
  ['/accounts/profile/', '[data-dynamic-modal^="/accounts/profile/edit/"]'],
];
const STEP = '.dlux-system-settings-tile[data-dlux-settings-step]';

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

/** Sign in once, then go on as a phone. */
async function phoneSession() {
  const { ctx } = await loggedInPage(browser);
  const storageState = await ctx.storageState();
  await ctx.close();
  const phone = await browser.newContext({ ...PHONE, storageState });
  const page = await phone.newPage();
  page.setDefaultTimeout(10000);
  return { ctx: phone, page, storageState };
}

async function open(page, url) {
  await page.goto(`${BASE}${url}`, { waitUntil: 'load' });
  await page.waitForTimeout(300);
}

async function openStep(page, step) {
  await open(page, '/sys/options/');
  await page.click(`${STEP}[data-dlux-settings-step="${step}"]`);
  await page.waitForSelector('#universalDynamicModal.show .dlux-system-setup-form');
  await page.waitForTimeout(400);
}

describe('Fields on a phone are large enough not to zoom the page', { concurrency: 1 }, () => {
  let server;
  let session;

  before(async () => {
    server = await startServer({
      configured: true, projectSettings: true, weather: true, ocrEnabled: true, ocrModels: true,
      everySignIn: true, everyOption: true, scanlink: true,
    });
    session = await phoneSession();
  }, { timeout: 120000 });

  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  test('public pages', async () => {
    const ctx = await browser.newContext(PHONE);
    try {
      const page = await ctx.newPage();
      for (const url of PUBLIC) {
        await open(page, url);
        const { measured, small } = await smallFields(page);
        assert.ok(measured, `${url}: no fields measured`);
        assert.deepEqual(small, [], url);
      }
    } finally {
      await ctx.close();
    }
  });

  test('pages', async () => {
    const found = {};
    for (const url of PAGES) {
      await open(session.page, url);
      const { measured, small } = await smallFields(session.page);
      assert.ok(measured, `${url}: no fields measured`);
      if (small.length) found[url] = small;
    }
    assert.deepEqual(found, {});
  });

  test('settings steps', async () => {
    const { page } = session;
    await open(page, '/sys/options/');
    const steps = await page.$$eval(STEP, (tiles) => tiles.map((el) => el.dataset.dluxSettingsStep));
    assert.equal(steps.length, 20, steps.join(' '));
    const found = {};
    for (const step of steps) {
      await openStep(page, step);
      const { small } = await smallFields(page);
      if (small.length) found[step] = small.slice(0, 20);
    }
    assert.deepEqual(found, {});
  });

  test('dialogs', async () => {
    const { page } = session;
    const found = {};
    for (const [url, ...buttons] of DIALOGS) {
      await open(page, url);
      for (const button of buttons) await page.locator(`${button}:visible`).first().click();
      await page.waitForFunction(() => {
        const dialog = document.querySelector('.modal.show');
        return dialog && dialog.querySelectorAll('button').length > 1 && !dialog.querySelector('.spinner-border:not(.d-none)');
      });
      await page.waitForTimeout(400);
      const { small } = await smallFields(page);
      if (small.length) found[buttons.at(-1)] = small;
    }
    assert.deepEqual(found, {});
  });

  test('a mouse keeps the compact size', async () => {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, storageState: session.storageState });
    try {
      const page = await ctx.newPage();
      await open(page, '/sys/users/');
      const { small } = await smallFields(page);
      assert.ok(small.some((line) => line.startsWith('15.36px') && line.includes('id_keyword')), small.join('\n'));
    } finally {
      await ctx.close();
    }
  });
});

describe('Fields in the setup wizard on a phone', { concurrency: 1 }, () => {
  let server;
  let session;

  before(async () => {
    server = await startServer({ configured: false });
    session = await phoneSession();
  }, { timeout: 120000 });

  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  test('every step', async () => {
    await openWizard(session.page);
    const { measured, small } = await smallFields(session.page);
    assert.ok(measured > 50, `${measured} fields`);
    assert.deepEqual(small.slice(0, 20), []);
  });
});
