// Users, the activity log, the Overview, the profile, backups and sections reached in place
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
  '/accounts/overview/': '.dlux-overview .stats-card',
  '/accounts/profile/': '.glass-profile .completeness-container',
  '/accounts/profile/?section=security': '#resetPasswordModal',
  '/accounts/profile/?section=devices': '.profile-session-list',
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
  await page.waitForURL((url) => url.pathname + url.search === address);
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
  // The page asks every four seconds while a backup runs; faster here, but not the time limit of a page switch.
  await page.evaluate(() => {
    const { setTimeout } = window;
    window.setTimeout = (callback, delay, ...rest) => setTimeout(
      callback, delay >= 4000 && !/inplace\.js/.test(new Error().stack) ? 200 : delay, ...rest);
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
  await follow(page, '/accounts/profile/?section=security');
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

test('pins still on their way when the page is switched show once they are saved', () => onPage(OPTIONS, async (page, errors) => {
  const switches = ['invert', 'grayscale', 'high-contrast'].map((mode) => `option:accessibility.${mode}`);
  const drawn = () => page.$$eval('.dlux-pin', (pins) => pins.map((pin) => pin.dataset.dluxSortableItem));
  await page.route('**/preferences/pins/', async (route) => {
    await new Promise((done) => { setTimeout(done, 900); });
    await route.continue().catch(() => {});
  });
  for (const id of switches) await page.click(`[data-dlux-pin="${id}"]`);
  await follow(page, '/accounts/overview/');
  await page.waitForFunction(() => document.querySelectorAll('.dlux-pin').length === 3, null, { timeout: 10000 });
  assert.deepEqual(await drawn(), switches);
  // And the other way round: Options says what is pinned once it is known.
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => { window.e2eKept = true; });
  await page.click(`[data-dlux-pin="${switches[0]}"]`);
  await follow(page, OPTIONS);
  await page.waitForFunction((id) => document.querySelector(`[data-dlux-pin="${id}"]`)?.getAttribute('aria-pressed') === 'false', switches[0]);
  assert.equal(await page.getAttribute(`[data-dlux-pin="${switches[1]}"]`, 'aria-pressed'), 'true');
  await page.unroute('**/preferences/pins/');
  for (const id of switches.slice(1)) await page.click(`[data-dlux-pin="${id}"]`);
  await page.waitForFunction(() => !document.querySelector('[data-dlux-pin][aria-busy]'));
  assert.deepEqual(errors, []);
}));

test('a setting pinned on Options works on the Overview reached in place', () => onPage(OPTIONS, async (page, errors) => {
  await page.click('[data-dlux-pin="option:table-density"]');
  await page.hover('[data-option-unit="action:import-settings"]');
  await page.click('[data-dlux-pin="action:import-settings"]');
  await page.waitForFunction(() => !document.querySelector('[data-dlux-pin][aria-busy]'));
  await follow(page, '/accounts/overview/');
  await Promise.all([page.waitForEvent('filechooser'), page.click('.dlux-pin [data-settings-import-open]')]);
  await page.locator('[data-dlux-sortable-item="action:import-settings"] .dlux-sortable-handle').focus();
  await page.keyboard.press('Home');
  await page.waitForFunction(() => document.querySelector('.dlux-pin').dataset.dluxSortableItem === 'action:import-settings');
  await follow(page, OPTIONS);
  assert.equal(await page.getAttribute('[data-dlux-pin="option:table-density"]', 'aria-pressed'), 'true');
  await follow(page, '/accounts/overview/');
  assert.deepEqual(await page.$$eval('.dlux-pin', (pins) => pins.map((pin) => pin.dataset.dluxSortableItem)),
    ['action:import-settings', 'option:table-density']);
  await page.click('[data-dlux-pin="action:import-settings"]');
  await page.waitForFunction(() => document.querySelectorAll('.dlux-pin').length === 1);
  const saved = page.waitForRequest((request) => request.method() === 'POST' && /preferences\/update/.test(request.url()));
  await page.click('.dlux-pin [data-table-density="roomy"]');
  assert.deepEqual((await saved).postDataJSON(), { table_density: 'roomy' });
  await page.click('.dlux-pin [data-table-density="balanced"]');
  await page.click('[data-dlux-pin="option:table-density"]');
  await page.waitForSelector('[data-dlux-pins-empty]:not([hidden])');
  assert.deepEqual(errors, []);
}));
