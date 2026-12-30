// A person's own order of the sidebar (dlux/sidebar/js/reorder.js): grips, a real mouse, an
// emulated finger and the keyboard, in English and Arabic, light and dark, at desktop and
// phone width. Each order is read back from a page load.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { centre, CLEAN, drag, finger, hold, nothingLeft, phoneOf, prefer, said } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SITE = 'people[manage_users,options_view] work[user_activity_log,system_backup_page] reports_overview';
let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ configured: true, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import django; django.setup()
from dlux.models import SystemSettings
item = lambda name: {'kind': 'item', 'id': name, 'url_name': name}
s = SystemSettings.load()
s.sidebar_config = {**(s.sidebar_config or {}), 'enabled': True, 'entries': [
    {'kind': 'group', 'id': 'people', 'label': 'People', 'labels': {'en': 'People', 'ar': 'الأشخاص'}, 'items': [item('manage_users'), item('options_view')]},
    {'kind': 'group', 'id': 'work', 'label': 'Work', 'labels': {'en': 'Work', 'ar': 'العمل'}, 'items': [item('user_activity_log'), item('system_backup_page')]},
    item('reports_overview'),
]}
s.save()`], { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1300, height: 900 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const SHOTS = process.env.E2E_SHOTS;
const shoot = (on, name) => (SHOTS ? on.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

/** The sidebar as text: `folder[entry,entry] entry`. */
const order = (on = page) => on.$eval('#sidebarTreeRoot', (root) => {
  const ids = (list) => Array.from(list.children).filter((child) => child.dataset.entryId);
  return ids(root).map((entry) => (entry.dataset.entryKind === 'group'
    ? `${entry.dataset.entryId}[${ids(entry.querySelector('[data-group-dropzone]')).map((one) => one.dataset.entryId).join()}]`
    : entry.dataset.entryId)).join(' ');
});
const entry = (id, on = page) => on.locator(`#sidebarTreeRoot [data-entry-id="${id}"]`);
const grip = (id, on = page) => entry(id, on).locator('.sidebar-grip').first();
const folder = (id, on = page) => entry(id, on).locator('.sidebar-folder-button');
const toggle = (on = page) => on.locator('#sidebarReorderToggle');
const isOn = (on = page) => on.evaluate(() => document.getElementById('sidebar').classList.contains('reorder-mode'));

async function start(on = page, { open = ['people', 'work'], url = '/sys/users/', ...preferences } = {}) {
  await on.goto(`${BASE}${url}`, { waitUntil: 'load' });
  assert.equal(await prefer(on, { sidebar_tree: null, open_accordions: open, ...preferences }), 200);
  await on.goto(`${BASE}${url}`, { waitUntil: 'networkidle' });
}

async function turnOn(on = page) {
  await toggle(on).click();
  await on.waitForSelector('#sidebar.reorder-mode .sidebar-grip.dlux-sortable-handle');
}

/** The order on the page has reached the server. */
const settled = (on = page) => on.waitForFunction(() => {
  const read = (list) => Array.from(list.children).filter((child) => child.dataset.entryId)
    .map((one) => [one.dataset.entryId, one.dataset.entryKind === 'group' ? read(one.querySelector('[data-group-dropzone]')) : []]);
  const saved = (entries) => entries.map((one) => [one.id, saved(one.items || [])]);
  return JSON.stringify(read(document.getElementById('sidebarTreeRoot'))) === JSON.stringify(saved(window.USER_PREFS.sidebar_tree?.entries || []));
}, null, { timeout: 5000 });
const afterLoad = async (on = page) => {
  await settled(on);
  await on.reload({ waitUntil: 'networkidle' });
  return order(on);
};
const stored = (on = page) => on.evaluate(() => window.USER_PREFS.sidebar_tree);

test('an ordinary page has neither grips nor the component; the mode brings both and takes the links away', async () => {
  const fetched = [];
  const track = (request) => { if (request.url().includes('/helpers/sortable/')) fetched.push(request.url()); };
  page.on('request', track);
  await start();
  assert.equal(await order(), SITE);
  assert.deepEqual(fetched, []);
  assert.equal(await page.locator('.sidebar-grip').count(), 0);
  const box = await entry('manage_users').boundingBox();
  const label = await entry('manage_users').locator('.sidebar-tree-label').boundingBox();
  await page.evaluate(() => { window.e2eBefore = document.getElementById('sidebarTreeRoot').cloneNode(true); });

  await turnOn();
  page.off('request', track);
  assert.equal(fetched.length, 2, 'the script and its stylesheet');
  assert.equal(await toggle().getAttribute('aria-pressed'), 'true');
  assert.deepEqual(await entry('manage_users').boundingBox(), box, 'nothing moves');
  assert.deepEqual(await entry('manage_users').locator('.sidebar-tree-label').boundingBox(), label);
  assert.equal(await page.locator('.sidebar-grip').count(), 7);
  assert.equal(await page.locator('#sidebarTreeRoot a[href]').count(), 0);
  await entry('options_view').click();
  await page.waitForTimeout(200);
  assert.equal(new URL(page.url()).pathname, '/sys/users/');
  assert.equal(await isOn(), true);

  await toggle().click();
  assert.equal(await isOn(), false);
  assert.equal(await page.evaluate(() => document.getElementById('sidebarTreeRoot').isEqualNode(window.e2eBefore)), true, 'as it was');
  await page.waitForLoadState('networkidle');
  await entry('options_view').click();
  await page.waitForURL('**/sys/options/');
});

test('the mode ends with Escape and with a click outside, and starts once more', async () => {
  await start();
  await turnOn();
  await grip('work').focus();
  await page.keyboard.press('Escape');
  assert.equal(await isOn(), false);
  assert.equal(await page.evaluate(() => document.activeElement.id), 'sidebarReorderToggle');
  await turnOn();
  await page.mouse.click(900, 700);
  assert.equal(await isOn(), false);
  assert.equal(await page.locator('.sidebar-grip').count(), 0);
  await turnOn();
  await grip('reports_overview').focus();
  await page.keyboard.press('ArrowUp');
  assert.equal(await order(), 'people[manage_users,options_view] reports_overview work[user_activity_log,system_backup_page]', 'one press, one place');
});

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  const rtl = language === 'ar';

  test(`the mouse: within a folder, between folders, out of them, and the folders themselves (${language}, ${theme})`, async () => {
    await start(page, { language, theme });
    assert.equal(await page.getAttribute('html', 'dir'), rtl ? 'rtl' : 'ltr');
    await turnOn();
    assert.deepEqual(await page.evaluate(faintText, '#sidebarTreeRoot'), {});

    await drag(page, grip('manage_users'), entry('options_view'), [0.5, 0.8]);
    assert.equal(await order(), 'people[options_view,manage_users] work[user_activity_log,system_backup_page] reports_overview');
    // Into a folder further down.
    await hold(page, grip('manage_users'), entry('system_backup_page'), [0.5, 0.2]);
    await shoot(page, `sidebar-${language}-${theme}-drag`);
    await page.mouse.up();
    const into = 'people[options_view] work[user_activity_log,manage_users,system_backup_page] reports_overview';
    assert.equal(await order(), into);
    assert.deepEqual(await nothingLeft(page), CLEAN);
    await said(page, rtl
      ? `${(await entry('manage_users').textContent()).trim()}: العمل، الموضع 2 من 3`
      : `${(await entry('manage_users').textContent()).trim()}: Work, position 2 of 3`);
    assert.equal(await afterLoad(), into);

    // Out of a folder, below it; it looks like an entry of the top level then.
    await turnOn();
    await drag(page, grip('user_activity_log'), entry('reports_overview'), [0.5, 0.8]);
    const out = 'people[options_view] work[manage_users,system_backup_page] reports_overview user_activity_log';
    assert.equal(await order(), out);
    assert.match(await entry('user_activity_log').getAttribute('class'), /sidebar-root-item/);
    assert.equal(await afterLoad(), out);

    // A folder past an open one, and never into it.
    await turnOn();
    await drag(page, grip('people'), entry('system_backup_page'), [0.5, 0.8]);
    const past = 'work[manage_users,system_backup_page] people[options_view] reports_overview user_activity_log';
    assert.equal(await order(), past);
    await settled();
    assert.deepEqual(await stored(), { entries: [
      { kind: 'group', id: 'work', items: [{ kind: 'item', id: 'manage_users' }, { kind: 'item', id: 'system_backup_page' }] },
      { kind: 'group', id: 'people', items: [{ kind: 'item', id: 'options_view' }] },
      { kind: 'item', id: 'reports_overview' }, { kind: 'item', id: 'user_activity_log' },
    ] }, 'the order alone is saved');
    const names = await page.$eval('#sidebarTreeData', (data) => JSON.parse(data.textContent).map((one) => [one.id, Boolean(one.label && one.icon)]));
    assert.deepEqual(names, [['work', true], ['people', true], ['reports_overview', true], ['user_activity_log', true]]);
    assert.equal(await afterLoad(), past);
    assert.deepEqual(errors, []);
  });

  test(`the keyboard: up and down, the ends, into a folder and out of it (${language}, ${theme})`, async () => {
    await start(page, { language, theme });
    await toggle().focus();
    await page.keyboard.press('Enter');
    await page.waitForSelector('.sidebar-grip.dlux-sortable-handle');
    const name = async (id) => (await entry(id).locator('.sidebar-tree-label').textContent()).trim();
    assert.equal(await grip('reports_overview').getAttribute('aria-label'), `${rtl ? 'إعادة الترتيب' : 'Reorder'}: ${await name('reports_overview')}`);
    await grip('reports_overview').focus();
    await page.keyboard.press('Home');
    assert.equal(await order(), 'reports_overview people[manage_users,options_view] work[user_activity_log,system_backup_page]');
    await said(page, rtl ? `${await name('reports_overview')}: خارج المجلدات، الموضع 1 من 3` : `${await name('reports_overview')}: Outside the folders, position 1 of 3`);
    await page.keyboard.press('PageDown');
    await page.keyboard.press('ArrowUp');
    assert.equal(await order(), 'people[manage_users,reports_overview,options_view] work[user_activity_log,system_backup_page]');
    assert.equal(await page.evaluate(() => document.activeElement.closest('[data-entry-id]').dataset.entryId), 'reports_overview');
    await page.keyboard.press('PageDown');
    assert.equal(await order(), 'people[manage_users,options_view] work[user_activity_log,system_backup_page,reports_overview]');
    await grip('work').focus();
    await page.keyboard.press('PageDown');
    await page.keyboard.press('ArrowUp');
    const last = 'work[user_activity_log,system_backup_page,reports_overview] people[manage_users,options_view]';
    assert.equal(await order(), last, 'a folder stays on the top level');
    // Many quick presses: the last order is the one that stays.
    await grip('manage_users').focus();
    for (let press = 0; press < 7; press += 1) await page.keyboard.press(press % 2 ? 'ArrowUp' : 'ArrowDown');
    assert.equal(await afterLoad(), 'work[user_activity_log,system_backup_page,reports_overview] people[options_view,manage_users]');
    assert.deepEqual(errors, []);
  });

  test(`the keyboard: a closed folder opens for the entry, and a key that moves nothing says so (${language}, ${theme})`, async () => {
    await start(page, { language, theme, open: ['people'] });
    await turnOn();
    assert.equal(await folder('work').getAttribute('aria-expanded'), 'false');
    await grip('people').focus();
    await page.keyboard.press('PageDown');
    await said(page, rtl ? 'لم يُنقل' : 'Not moved');
    assert.equal(await folder('work').getAttribute('aria-expanded'), 'false');
    await grip('options_view').focus();
    await page.keyboard.press('PageDown');
    const into = 'people[manage_users] work[user_activity_log,system_backup_page,options_view] reports_overview';
    assert.equal(await order(), into);
    const name = (await entry('options_view').locator('.sidebar-tree-label').textContent()).trim();
    await said(page, rtl ? `${name}: العمل، الموضع 3 من 3` : `${name}: Work, position 3 of 3`);
    await page.waitForSelector('#work.collapse.show');
    assert.equal(await page.evaluate(() => document.activeElement.closest('[data-entry-id]').dataset.entryId), 'options_view');
    await page.waitForFunction(() => window.USER_PREFS.open_accordions.length === 2);
    assert.equal(await afterLoad(), into);
    assert.equal(await folder('work').getAttribute('aria-expanded'), 'true');
    assert.deepEqual(errors, []);
  });

  test(`a finger on a phone: the grip drags, the sidebar still scrolls, a closed folder opens (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      await on.setViewportSize({ width: 390, height: 420 });
      const failures = [];
      on.on('pageerror', (error) => failures.push(String(error)));
      await start(on, { language, theme, open: ['people'] });
      // The folder of the page itself is open; the other one is closed.
      await on.locator('#sidebarToggle').tap();
      await on.waitForSelector('#sidebar:not(.collapsed)');
      await on.waitForTimeout(300);
      assert.equal(await folder('work', on).getAttribute('aria-expanded'), 'false');
      await toggle(on).tap();
      await on.waitForSelector('.sidebar-grip.dlux-sortable-handle');
      const size = await grip('manage_users', on).boundingBox();
      assert.ok(size.width >= 32 && size.height >= 40, `room for a finger: ${size.width} x ${size.height}`);

      const touch = await finger(on);
      await touch.slide(await centre(grip('options_view', on)), await centre(entry('manage_users', on), 0.2));
      assert.equal(await order(on), 'people[options_view,manage_users] work[user_activity_log,system_backup_page] reports_overview');

      // Rest on the closed folder: it opens, and the entry goes into it.
      await touch.slide(await centre(grip('manage_users', on)), await centre(folder('work', on)), { lift: false });
      await on.waitForSelector('#work.collapse.show', { timeout: 5000 });
      await shoot(on, `sidebar-${language}-${theme}-phone`);
      await touch.lift();
      await on.waitForTimeout(200);
      const list = await entry('user_activity_log', on).boundingBox();
      if (!(await order(on)).includes('work[user_activity_log,manage_users')) {
        await touch.slide(await centre(grip('manage_users', on)), { x: list.x + 100, y: list.y + list.height * 0.8 });
      }
      assert.equal(await order(on), 'people[options_view] work[user_activity_log,manage_users,system_backup_page] reports_overview');
      assert.equal(await isOn(on), true);

      const wrapper = on.locator('.sidebar-items-wrapper');
      await wrapper.evaluate((box) => { box.scrollTop = 0; });
      const row = await entry('options_view', on).boundingBox();
      const x = language === 'ar' ? row.x + 10 : row.x + row.width - 10;
      await touch.slide({ x, y: 300 }, { x, y: 120 });
      await on.waitForTimeout(400);
      assert.ok(await wrapper.evaluate((box) => box.scrollTop) > 20, 'a finger beside the grips scrolls');
      assert.equal(await order(on), 'people[options_view] work[user_activity_log,manage_users,system_backup_page] reports_overview');
      assert.equal(await afterLoad(on), 'people[options_view] work[user_activity_log,manage_users,system_backup_page] reports_overview');
      assert.deepEqual(await on.evaluate(() => [...window.USER_PREFS.open_accordions].sort()), ['people', 'work'], 'the opened folder is remembered');
      assert.deepEqual(failures, []);
    } finally {
      await phone.close();
    }
  });
}

test('a closed folder is opened by its own button, and an emptied one can be filled again', async () => {
  await start(page, { language: 'en', theme: 'light', open: ['people'], url: '/sys/reports/' });
  await page.setViewportSize({ width: 1300, height: 480 });
  try {
    await turnOn();
    await folder('work').click();
    await page.waitForSelector('#work.collapse.show');
    await page.waitForTimeout(400);
    assert.equal(await folder('people').getAttribute('aria-expanded'), 'true', 'no other folder closes meanwhile');
    await grip('manage_users').focus();
    await page.keyboard.press('PageDown');
    await grip('options_view').focus();
    await page.keyboard.press('PageDown');
    assert.equal(await order(), 'people[] work[user_activity_log,system_backup_page,manage_users,options_view] reports_overview');
    await grip('options_view').scrollIntoViewIfNeeded();
    await page.locator('.sidebar-items-wrapper').evaluate((box) => { box.scrollTop = 0; });
    await drag(page, grip('user_activity_log'), page.locator('#people [data-group-dropzone]'), [0.5, 0.5]);
    assert.equal(await order(), 'people[user_activity_log] work[system_backup_page,manage_users,options_view] reports_overview');
  } finally {
    await page.setViewportSize({ width: 1300, height: 900 });
  }
  // Below the last folder, which reaches to the end of the list.
  await page.evaluate(() => document.querySelector('[data-entry-id="reports_overview"]').scrollIntoView());
  await grip('reports_overview').focus();
  await page.keyboard.press('Home');
  const root = await page.locator('#sidebarTreeRoot').boundingBox();
  const from = await centre(grip('reports_overview'));
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(root.x + 80, root.y + root.height - 10, { steps: 6 });
  await page.waitForTimeout(100);
  await page.mouse.up();
  assert.equal(await order(), 'people[user_activity_log] work[system_backup_page,manage_users,options_view] reports_overview');
});

test('Escape ends a drag before it ends the mode, and a cancelled drag saves nothing', async () => {
  await start();
  await turnOn();
  await hold(page, grip('manage_users'), entry('system_backup_page'), [0.5, 0.8]);
  await page.keyboard.press('Escape');
  await page.mouse.up();
  assert.equal(await isOn(), true);
  assert.equal(await order(), SITE);
  assert.equal(await stored(), undefined);
  // Let go outside the sidebar: a drop at the nearest place, and no click that ends the mode.
  await hold(page, grip('manage_users'), page.locator('#mainContent'), [0.5, 0.5]);
  await page.mouse.up();
  await page.waitForTimeout(150);
  assert.equal(await isOn(), true);
});

test('an order saved by an older version is shown, and pages change in place with the new one', async () => {
  await start();
  const old = (id, extra) => ({ id, url_name: id, label: 'Old name', icon: 'bi-link', permissions: ['x'], kind: 'item', ...extra });
  assert.equal(await prefer(page, { sidebar_tree: { entries: [
    old('reports_overview'),
    old('work', { kind: 'group', items: [old('system_backup_page'), old('user_activity_log')] }),
    old('people', { kind: 'group', items: [old('options_view'), old('manage_users')] }),
  ] } }), 200);
  const shown = 'reports_overview work[system_backup_page,user_activity_log] people[options_view,manage_users]';
  await page.reload({ waitUntil: 'networkidle' });
  assert.equal(await order(), shown);
  assert.equal((await page.locator('#sidebar').textContent()).includes('Old name'), false);

  await turnOn();
  await grip('system_backup_page').focus();
  await page.keyboard.press('ArrowDown');
  await settled();
  await page.keyboard.press('Escape');
  // The page knows the order it was loaded with, so the first link after a change loads.
  await page.reload({ waitUntil: 'networkidle' });
  await page.evaluate(() => { window.e2eSamePage = true; });
  await entry('options_view').click();
  await page.waitForURL('**/sys/options/');
  await page.waitForLoadState('networkidle');
  assert.equal(await page.evaluate(() => window.e2eSamePage), true, 'the page changed in place');
  assert.equal(await page.locator('#sidebarTreeRoot .active').getAttribute('data-entry-id'), 'options_view');
  await turnOn();
  await grip('system_backup_page').focus();
  await page.keyboard.press('ArrowUp');
  assert.equal(await order(), shown, 'one press, one place');
  await toggle().click();
  assert.equal(await afterLoad(), shown);
  assert.deepEqual(errors, []);
});

const siteOrder = (on = page) => on.locator('#sidebarSiteOrder');
const dialog = (on = page) => on.locator('#dluxConfirmModal.show');

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  const rtl = language === 'ar';

  test(`"Site order" shows with an order of one's own and brings the site's back, emptied folders too (${language}, ${theme})`, async () => {
    await start(page, { language, theme });
    assert.equal(await siteOrder().isVisible(), false);
    await turnOn();
    assert.equal(await siteOrder().isVisible(), false, 'nothing to give up');
    await grip('manage_users').focus();
    await page.keyboard.press('PageDown');
    await page.keyboard.press('Escape');
    assert.equal(await siteOrder().isVisible(), false, 'only in the mode');
    await turnOn();
    await grip('options_view').focus();
    await page.keyboard.press('PageDown');
    assert.equal(await siteOrder().isVisible(), true);
    const emptied = 'work[user_activity_log,system_backup_page,manage_users,options_view] reports_overview';
    assert.equal(await afterLoad(), emptied, 'an empty folder is not drawn');

    await turnOn();
    assert.equal(await siteOrder().textContent().then((text) => text.trim()), rtl ? 'ترتيب الموقع' : 'Site order');
    assert.deepEqual(await page.evaluate(faintText, '.sidebar-items-wrapper'), {});
    await siteOrder().focus();
    await page.keyboard.press('Enter');
    await dialog().waitFor();
    await page.waitForTimeout(400);
    await shoot(page, `sidebar-site-order-${language}-${theme}-asks`);
    assert.ok((await dialog().textContent()).includes(rtl ? 'سيُزال ترتيبك الخاص' : 'Your own order of the sidebar is removed'));
    assert.deepEqual(await page.evaluate(faintText, '#dluxConfirmModal'), {});
    await dialog().locator('[data-dlux-confirm-cancel]').click();
    await page.waitForSelector('#dluxConfirmModal', { state: 'hidden' });
    assert.equal(await isOn(), true, 'a click in the question does not end the mode');
    await page.waitForFunction(() => document.activeElement.id === 'sidebarSiteOrder', null, { timeout: 3000 });
    assert.equal(await order(), emptied);

    await shoot(page, `sidebar-site-order-${language}-${theme}`);
    await siteOrder().click();
    await dialog().waitFor();
    const sent = page.waitForRequest('**/preferences/update/');
    await Promise.all([page.waitForEvent('load'), dialog().locator('[data-dlux-confirm-submit]').click()]);
    assert.deepEqual((await sent).postDataJSON(), { sidebar_tree: null });
    assert.equal(await order(), SITE);
    assert.equal(await stored(), undefined);
    await turnOn();
    assert.equal(await siteOrder().isVisible(), false);
    assert.deepEqual(errors, []);
  });

  test(`"Site order" on a phone (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      await start(on, { language, theme });
      assert.equal(await prefer(on, { sidebar_tree: { entries: [{ kind: 'item', id: 'reports_overview' }] } }), 200);
      await on.reload({ waitUntil: 'networkidle' });
      const open = async () => {
        await on.locator('#sidebarToggle').tap();
        await on.waitForSelector('#sidebar:not(.collapsed)');
        await on.waitForTimeout(300);
      };
      await open();
      await toggle(on).tap();
      await on.waitForSelector('.sidebar-grip.dlux-sortable-handle');
      const [button, toolbar] = [await siteOrder(on).boundingBox(), await on.locator('.sidebar-toolbar').boundingBox()];
      assert.ok(button.height >= 38 && button.y + button.height <= toolbar.y, 'above the toolbar, for a finger');
      await shoot(on, `sidebar-site-order-${language}-${theme}-phone`);
      await siteOrder(on).tap();
      await dialog(on).waitFor();
      await on.waitForTimeout(400);
      await dialog(on).locator('[data-dlux-confirm-cancel]').tap();
      await on.waitForSelector('#dluxConfirmModal', { state: 'hidden' });
      // The window took the place of the sidebar, as every window does on a phone.
      await on.waitForFunction(() => document.activeElement?.id === 'sidebarToggle');
      await open();
      await toggle(on).tap();
      await siteOrder(on).tap();
      await dialog(on).waitFor();
      await on.waitForTimeout(400);
      await Promise.all([on.waitForEvent('load'), dialog(on).locator('[data-dlux-confirm-submit]').tap()]);
      assert.equal(await order(on), SITE);
    } finally {
      await phone.close();
    }
  });
}

test('"Site order" says so when the server did not save it, and nothing changes', async () => {
  await start(page, { language: 'en', theme: 'light' });
  await turnOn();
  await grip('reports_overview').focus();
  await page.keyboard.press('Home');
  await settled();
  const own = await order();
  await page.route('**/preferences/update/', (route) => route.fulfill({ status: 500, body: 'no' }));
  await siteOrder().click();
  await dialog().waitFor();
  await page.waitForTimeout(400);
  await dialog().locator('[data-dlux-confirm-submit]').click();
  await page.locator('[data-dlux-confirm-error]:not(.d-none)').waitFor();
  assert.match(await page.locator('[data-dlux-confirm-error]').textContent(), /may not have been done/);
  await page.unroute('**/preferences/update/');
  await dialog().locator('[data-dlux-confirm-cancel]').click();
  await page.waitForSelector('#dluxConfirmModal', { state: 'hidden' });
  assert.equal(await order(), own);
  assert.equal(await afterLoad(), own);
  errors.length = 0;
});

for (const pending of [false, true]) {
  test(`"Site order" without an answer in time: the own order stays${pending ? ', a move that still waits too' : ''}`, async () => {
    await start(page, { language: 'en', theme: 'light' });
    await turnOn();
    await grip('reports_overview').focus();
    await page.keyboard.press('Home');
    await settled();
    await page.route('**/preferences/update/', () => {});
    if (pending) await page.keyboard.press('ArrowDown');
    const own = await order();
    await siteOrder().click();
    await dialog().waitFor();
    await page.waitForTimeout(400);
    await dialog().locator('[data-dlux-confirm-submit]').click();
    await page.locator('[data-dlux-confirm-error]:not(.d-none)').waitFor({ timeout: 25000 });
    assert.match(await page.locator('[data-dlux-confirm-error]').textContent(), /may not have been done/);
    await page.unroute('**/preferences/update/');
    const sent = [];
    const track = (request) => { if (request.url().includes('/preferences/update/')) sent.push(request.postDataJSON()); };
    page.on('request', track);
    await dialog().locator('[data-dlux-confirm-cancel]').click();
    await page.waitForSelector('#dluxConfirmModal', { state: 'hidden' });
    assert.equal(await order(), own);
    // Another save, which takes along what still waits.
    await folder('work').click();
    await page.waitForFunction(() => !window.USER_PREFS.open_accordions.includes('work'), null, { timeout: 5000 });
    await page.reload({ waitUntil: 'networkidle' });
    page.off('request', track);
    assert.equal(sent.some((change) => change.sidebar_tree === null), false, 'nothing deletes it later');
    assert.equal(await order(), own);
    errors.length = 0;
  });
}

test('the button "Site order" is readable in every theme', async () => {
  await start(page, { language: 'en', theme: 'light', sidebar_tree: { entries: [{ kind: 'item', id: 'reports_overview' }] } });
  await turnOn();
  for (const theme of THEMES) {
    await page.evaluate((name) => window.setTheme(name), theme);
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(400);
    assert.deepEqual(await page.evaluate(faintText, '.sidebar-items-wrapper'), {}, theme);
  }
  assert.deepEqual(errors, []);
});

/** The site through a slow line: every answer to a save waits `delay` ms. */
async function slowLine(delay) {
  const saves = [];
  const line = http.createServer((asked, answer) => {
    const saving = asked.url.includes('/preferences/update/');
    const parts = [];
    asked.on('data', (part) => parts.push(part));
    asked.on('end', () => {
      const body = Buffer.concat(parts);
      if (saving) saves.push(JSON.parse(body));
      http.request(BASE + asked.url, { method: asked.method, headers: asked.headers }, (got) => {
        setTimeout(() => {
          answer.writeHead(got.statusCode, got.headers);
          got.pipe(answer);
        }, saving ? delay : 0);
      }).end(body);
    });
  });
  await new Promise((ready) => { line.listen(0, '127.0.0.1', ready); });
  return {
    url: `http://127.0.0.1:${line.address().port}/sys/users/`,
    saves,
    async stop() {
      line.closeAllConnections();
      await new Promise((ended) => { line.close(ended); });
    },
  };
}

test('moves that wait for the answer to an earlier one are kept when the page is left', async () => {
  const slow = await slowLine(1500);
  const moved = 'people[options_view,manage_users] work[system_backup_page,user_activity_log] reports_overview';
  try {
    for (const leaveBy of ['closing', 'loading another page']) {
      await start(page, { language: 'en', theme: 'light' });
      slow.saves.length = 0;
      const on = await ctx.newPage();
      await on.goto(slow.url, { waitUntil: 'networkidle' });
      await turnOn(on);
      await grip('manage_users', on).focus();
      await on.keyboard.press('ArrowDown');
      await grip('user_activity_log', on).focus();
      await on.keyboard.press('ArrowDown');
      assert.equal(await order(on), moved);
      assert.equal(slow.saves.length, 1, 'the second one waits');
      if (leaveBy === 'closing') await on.close();
      else await on.goto('about:blank');
      let shown = '';
      for (let look = 0; look < 10 && shown !== moved; look += 1) {
        await page.waitForTimeout(200);
        await page.reload({ waitUntil: 'load' });
        shown = await order();
      }
      assert.equal(shown, moved, leaveBy);
      assert.equal(slow.saves.length, 2);
      await on.close();
    }
  } finally {
    await slow.stop();
  }
});

test('a save that gets no answer does not hold up the next ones', async () => {
  await start(page, { language: 'en', theme: 'light' });
  const on = await ctx.newPage();
  try {
    await on.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    await turnOn(on);
    let asked = 0;
    await on.route('**/preferences/update/', (route) => {
      asked += 1;
      if (asked > 1) route.continue();
    });
    await grip('manage_users', on).focus();
    await on.keyboard.press('ArrowDown');
    await grip('reports_overview', on).focus();
    await on.keyboard.press('Home');
    await on.waitForTimeout(300);
    assert.equal(asked, 1);
    const last = 'reports_overview people[options_view,manage_users] work[user_activity_log,system_backup_page]';
    assert.equal(await order(on), last);
    await on.waitForFunction(() => window.USER_PREFS.sidebar_tree?.entries[0].id === 'reports_overview', null, { timeout: 15000 });
    assert.equal(asked, 2);
    assert.equal(await afterLoad(on), last);
  } finally {
    await on.close();
  }
});

test('a sidebar without icons makes room for the grips', async () => {
  await start();
  await page.evaluate(() => { document.getElementById('sidebar').dataset.sidebarShowIcons = 'false'; });
  await turnOn();
  for (const id of ['people', 'manage_users', 'reports_overview']) {
    const [own, label] = await entry(id).evaluate((one) => ['.sidebar-grip', '.sidebar-folder-button .text-start, .sidebar-tree-label']
      .map((selector) => { const box = one.querySelector(selector).getBoundingClientRect(); return [box.left, box.right]; }));
    assert.ok(own[1] <= label[0] && own[1] - own[0] >= 32, `${id}: grip ${own}, name ${label}`);
    assert.equal(await grip(id).locator('i').isVisible(), true);
  }
});

test('the mode ends when the sidebar is drawn again', async () => {
  await start();
  await turnOn();
  await page.evaluate(() => {
    const root = document.getElementById('sidebarTreeRoot');
    window.e2eOld = root;
    const next = root.cloneNode(true);
    next.querySelectorAll('.sidebar-grip').forEach((one) => one.remove());
    root.replaceWith(next);
  });
  await page.waitForFunction(() => !document.getElementById('sidebar').classList.contains('reorder-mode'));
  assert.equal(await page.evaluate(() => DluxSortable.get(window.e2eOld)), null);
  await turnOn();
  await grip('reports_overview').focus();
  await page.keyboard.press('Home');
  assert.equal((await order()).startsWith('reports_overview '), true);
  await toggle().click();
  assert.equal(await prefer(page, { sidebar_tree: null, language: 'en', theme: 'light' }), 200);
});
