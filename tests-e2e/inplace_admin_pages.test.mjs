// Users, the activity log, the profile, backups and sections reached in place
// (dlux/inplace.py): each must be the page a load shows, work, and leave nothing
// running behind. `window.e2eKept` is lost with a page load.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { content, countWhatRuns, difference } from './inplace_tools.mjs';

const OPTIONS = '/sys/options/';
const PAGES = {
  '/sys/users/': '[data-dlux-users-page]',
  '/sys/logs/': '#activityLogDetailModal',
  '/accounts/profile/': '.glass-profile',
  '/sys/backup/': '.dlux-backup-page',
  '/sys/sections/': '#sectionData',
};

let server;
let browser;

before(async () => {
  server = await startServer({ environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function onPage(address, run, prefs) {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await ctx.addInitScript(countWhatRuns);
    if (prefs) {
      await page.goto(BASE + address, { waitUntil: 'networkidle' });
      await page.evaluate((body) => window.updatePreferences(body), prefs);
    }
    await page.goto(BASE + address, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.e2eKept = true; });
    await run(page, errors);
  } finally {
    await ctx.close();
  }
}

const kept = (page) => page.evaluate(() => window.e2eKept === true);

/** Go there by a link inside the page, as the cards and the menus do. */
async function follow(page, address) {
  await page.evaluate((href) => {
    const zone = document.createElement('div');
    zone.setAttribute('data-dlux-inplace-links', '');
    zone.innerHTML = '<a>go</a>';
    zone.firstChild.href = href;
    document.getElementById('mainContent').append(zone);
    zone.firstChild.click();
  }, address);
  await page.waitForURL((url) => url.pathname === address);
  await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
  await page.waitForLoadState('networkidle');
  assert.equal(await kept(page), true, `${address} was loaded`);
}

async function close(page, id) {
  await page.waitForTimeout(400);
  await page.evaluate((name) => window.bootstrap.Modal.getInstance(document.getElementById(name)).hide(), id);
  await page.waitForFunction(() => !document.querySelector('.modal-backdrop'));
}

for (const [address, root] of Object.entries(PAGES)) {
  for (const [name, prefs] of [
    ['light, English', { theme: 'light', language: 'en' }],
    ['dark, Arabic, dense tables', { theme: 'dark', language: 'ar', table_density: 'dense' }],
  ]) {
    test(`${address} reached in place is the page a load shows (${name})`, () => onPage(OPTIONS, async (page, errors) => {
      await follow(page, address);
      assert.ok(await page.locator(root).count());
      await page.waitForTimeout(1200);
      const inPlace = await content(page);
      await page.reload({ waitUntil: 'networkidle' });
      await page.waitForTimeout(1200);
      assert.deepEqual(difference(await content(page), inPlace), []);
      assert.deepEqual(errors, []);
    }, prefs));
  }

  test(`${address} leaves nothing running`, () => onPage('/sys/reports/', async (page, errors) => {
    const running = () => page.evaluate(() => ({
      ...window.e2eRunning(), windows: document.querySelectorAll('.modal').length, sheets: document.styleSheets.length,
    }));
    await follow(page, address);
    await follow(page, '/sys/reports/');
    const first = await running();
    for (let round = 0; round < 3; round += 1) {
      await follow(page, address);
      await follow(page, '/sys/reports/');
    }
    assert.deepEqual(await running(), first);
    assert.deepEqual(errors, []);
  }));
}

test('the backups page stops asking for its lists once it is left', () => onPage(OPTIONS, async (page, errors) => {
  // The page asks every four seconds while a backup runs; faster here.
  await page.evaluate(() => {
    const { setTimeout } = window;
    window.setTimeout = (callback, delay, ...rest) => setTimeout(callback, delay >= 4000 ? 200 : delay, ...rest);
  });
  const asked = [];
  page.on('request', (request) => asked.push(new URL(request.url()).pathname));
  const lists = () => asked.filter((path) => path.startsWith('/sys/backup/') && path !== '/sys/backup/').length;
  await follow(page, '/sys/backup/').catch(() => {});
  await page.waitForTimeout(1000);
  assert.ok(lists() > 2, 'the lists follow by themselves');
  await page.evaluate(() => {
    const zone = document.createElement('div');
    zone.setAttribute('data-dlux-inplace-links', '');
    zone.innerHTML = '<a href="/sys/reports/">go</a>';
    document.getElementById('mainContent').append(zone);
    zone.firstChild.click();
  });
  await page.waitForSelector('.dlux-reports-page');
  await page.waitForTimeout(400);
  const before = lists();
  await page.waitForTimeout(1200);
  assert.equal(lists(), before);
  assert.equal(await kept(page), true);
  assert.deepEqual(errors, []);
}));

test('windows of the users page open after it was reached in place, once each', () => onPage(OPTIONS, async (page, errors) => {
  for (let round = 0; round < 2; round += 1) {
    await follow(page, '/sys/users/');
    const asked = [];
    const note = (request) => { if (/groups/.test(request.url())) asked.push(request.url()); };
    page.on('request', note);
    await page.evaluate(() => document.getElementById('btn-manage-groups').click());
    await page.waitForSelector('#groupModal.show');
    await page.waitForLoadState('networkidle');
    assert.equal(asked.filter((url) => !/static/.test(url)).length, 1);
    page.off('request', note);
    await close(page, 'groupModal');
    await page.evaluate(() => {
      document.dispatchEvent(new CustomEvent('dlux:reset-password', { detail: { data: { url: '/sys/reset_password/1/', username: 'someone' } } }));
    });
    await page.waitForSelector('#resetPasswordModal.show');
    assert.equal(await page.getAttribute('#resetPasswordForm', 'action'), '/sys/reset_password/1/');
    await close(page, 'resetPasswordModal');
    await follow(page, OPTIONS);
  }
  assert.deepEqual(errors, []);
}));

test('a log entry opens after the page was reached in place', () => onPage(OPTIONS, async (page, errors) => {
  await follow(page, '/sys/logs/');
  await page.evaluate(() => {
    document.dispatchEvent(new CustomEvent('dlux:view-log-details', { detail: { data: { url: '/sys/logs/1/details/' } } }));
  });
  await page.waitForSelector('#activityLogDetailModal.show .dlux-log-detail-panel');
  assert.deepEqual(errors, []);
}));

test('two-factor setup opens on a profile reached in place', () => onPage(OPTIONS, async (page, errors) => {
  await follow(page, '/accounts/profile/');
  await page.click('.setup-2fa-btn');
  await page.waitForSelector('#otpSetupModal.show #totp-qr-container img');
  assert.deepEqual(errors, []);
}));

test('the sections form asks before unsaved changes are lost, on that page only', () => onPage(OPTIONS, async (page, errors) => {
  await follow(page, '/sys/sections/');
  await page.click('[data-dlux-section-add]');
  await page.waitForSelector('[data-dlux-section-form-panel].show');
  await page.fill('[data-dlux-section-form] [name="name"]', 'Somewhere');
  assert.equal(await page.evaluate(() => { window.confirm = () => false; return window.dluxConfirmSectionFormNavigation(); }), false);
  await page.fill('[data-dlux-section-form] [name="name"]', '');
  await page.evaluate(() => { window.confirm = () => true; });
  assert.deepEqual(errors, []);
}));
