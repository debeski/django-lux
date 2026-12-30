// The profile's sections Profile, Security and Devices at one address (dlux/views/profile.py):
// switched in place, each from its top, with every way back in the section it began in.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const PROFILE = '/accounts/profile/';
const SECURITY = `${PROFILE}?section=security`;
const DEVICES = `${PROFILE}?section=devices`;
const tab = (name) => `[data-dlux-account-section="${name}"]`;
const WINDOW = '#resetPasswordModal';

let server;
let browser;
let storageState;

before(async () => {
  server = await startServer({});
  browser = await chromium.launch();
  const first = await loggedInPage(browser);
  storageState = await first.ctx.storageState();
  await first.ctx.close();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function withPage(width, run) {
  const phone = width < 600;
  const ctx = await browser.newContext({
    storageState, locale: 'en-US', viewport: { width, height: 780 }, hasTouch: phone, isMobile: phone,
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });
  try {
    await run(page, errors);
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
}

const open = (page, address) => page.goto(BASE + address, { waitUntil: 'networkidle' });
const at = (page) => { const url = new URL(page.url()); return url.pathname + url.search + url.hash; };
const settled = (page, address) => page.waitForFunction((wanted) => window.location.pathname + window.location.search === wanted
  && !document.documentElement.hasAttribute('data-dlux-inplace-busy'), address);
const scrolled = (page) => page.evaluate(() => window.DluxDom.scroller().scrollTop);

test('another section starts at its top, and Back returns to the place', () => withPage(390, async (page) => {
  // Lower than a phone is: the whole profile fits on one.
  await page.setViewportSize({ width: 390, height: 240 });
  await open(page, PROFILE);
  await page.evaluate(() => { window.e2eKept = true; });
  await page.evaluate(() => { window.DluxDom.scroller().scrollTop = 320; });
  const before = await scrolled(page);
  assert.ok(before > 300, `${before}`);
  // Clicked where the page stands: a tap would scroll up to the tab first.
  await page.locator(tab('security')).evaluate((link) => link.click());
  await settled(page, SECURITY);
  await page.waitForTimeout(200);
  assert.equal(await scrolled(page), 0);
  assert.equal(await page.evaluate(() => document.activeElement.id), 'mainContent');
  assert.equal(await page.getAttribute(tab('security'), 'aria-current'), 'page');
  assert.match(await page.title(), /Security$/);
  await page.goBack();
  await settled(page, PROFILE);
  await page.waitForTimeout(200);
  assert.ok(Math.abs(await scrolled(page) - before) < 3);
  for (const [name, address] of [['devices', DEVICES], ['security', SECURITY], ['profile', PROFILE]]) {
    await page.click(tab(name));
    await settled(page, address);
  }
  assert.equal(await page.evaluate(() => window.e2eKept === true), true, 'a page was loaded');
}));

for (const [name, start] of [['in place', PROFILE], ['with a load', null]]) {
  test(`"Change password" on the profile opens the window in Security, once (${name})`, () => withPage(1280, async (page) => {
    await open(page, start || SECURITY);
    if (start) await page.click('a[href$="#change-password"]');
    else await page.evaluate((address) => { window.location.assign(address); window.location.reload(); }, `${SECURITY}#change-password`);
    await page.waitForSelector(`${WINDOW}.show`);
    await page.waitForFunction(() => document.activeElement?.name === 'old_password');
    assert.equal(at(page), SECURITY);
    await page.reload({ waitUntil: 'networkidle' });
    await page.waitForTimeout(300);
    assert.equal(await page.locator(`${WINDOW}.show`).count(), 0);
  }));
}

test('the window that opened by itself gives the focus to the button of Security', () => withPage(1280, async (page) => {
  const closes = async (how) => {
    await page.waitForFunction(() => document.activeElement?.closest('#resetPasswordModal'));
    await how();
    await page.waitForFunction((id) => document.activeElement?.dataset.bsTarget === id, WINDOW);
    assert.equal(await page.locator(`${WINDOW}.show`).count(), 0);
  };
  const escape = () => page.keyboard.press('Escape');
  for (const how of [escape, () => page.click(`${WINDOW} .btn-close`)]) {
    await open(page, PROFILE);
    await page.focus('a[href$="#change-password"]');
    await page.keyboard.press('Enter');
    await closes(how);
  }
  await page.keyboard.press('Enter');
  await closes(escape);
  await page.keyboard.press('Enter');
  await page.waitForSelector(`${WINDOW}.show`);
  await page.fill(`${WINDOW} [name="old_password"]`, 'not it');
  await page.fill(`${WINDOW} [name="new_password1"]`, 'a-Long-passphrase-9');
  await page.fill(`${WINDOW} [name="new_password2"]`, 'a-Long-passphrase-9');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click(`${WINDOW} [name="change_password"]`)]);
  await closes(escape);
}));

test('a refused password shows its window again, a changed one stays in Security', () => withPage(1280, async (page) => {
  const change = async (from, to) => {
    await page.waitForSelector(`${WINDOW}.show`);
    await page.fill(`${WINDOW} [name="old_password"]`, from);
    await page.fill(`${WINDOW} [name="new_password1"]`, to);
    await page.fill(`${WINDOW} [name="new_password2"]`, to);
    await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click(`${WINDOW} [name="change_password"]`)]);
  };
  await open(page, SECURITY);
  await page.click(`[data-bs-target="${WINDOW}"]`);
  await change('not it', 'a-Long-passphrase-9');
  await change(CREDENTIALS.password, 'a-Long-passphrase-9');
  assert.equal(at(page), SECURITY);
  assert.equal(await page.locator(`${WINDOW}.show`).count(), 0);
  await page.click(`[data-bs-target="${WINDOW}"]`);
  await change('a-Long-passphrase-9', CREDENTIALS.password);
  storageState = await page.context().storageState();
}));

test('trusting this browser stays in Devices', () => withPage(1280, async (page) => {
  await open(page, DEVICES);
  await page.click('.profile-session-trust-form button');
  await page.waitForSelector('[data-dlux-confirm-password]', { state: 'visible' });
  await page.fill('[data-dlux-confirm-password]', CREDENTIALS.password);
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('[data-dlux-confirm-submit]')]);
  assert.equal(at(page), DEVICES);
  assert.equal(await page.locator('.profile-session-trust-form').count(), 0);
}));

for (const language of ['en', 'ar']) {
  test(`the sections stand in one row on a phone (${language})`, () => withPage(390, async (page) => {
    await open(page, PROFILE);
    const speak = (value) => page.evaluate(async (lang) => (await fetch('/sys/api/preferences/update/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
      body: JSON.stringify({ language: lang }),
    })).status, value);
    assert.equal(await speak(language), 200);
    for (const width of [360, 390, 430]) {
      await page.setViewportSize({ width, height: 780 });
      for (const address of [PROFILE, SECURITY, DEVICES]) {
        await open(page, address);
        const tops = await page.locator('[data-dlux-account-section]').evaluateAll((all) => all.map((el) => Math.round(el.getBoundingClientRect().top)));
        assert.equal(new Set(tops).size, 1, `${width} ${address}: ${tops}`);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false, `${width} ${address}`);
      }
    }
    assert.equal(await speak('en'), 200);
  }));
}
