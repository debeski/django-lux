// The sidebar and the titlebar on a phone: entries put in order with a finger, panels wide
// enough to read, and a theme button that has its colour before any script runs.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { centre, CLEAN, drag, finger, nothingLeft, phoneOf, prefer } from './drag.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SITE = 'people[manage_users,options_view] work[user_activity_log,system_backup_page] reports_overview';
const SHOTS = process.env.E2E_SHOTS;
let server, browser, ctx, page, errors;

before(async () => {
  server = await startServer({ configured: true });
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
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

const order = (on = page) => on.$eval('#sidebarTreeRoot', (root) => {
  const ids = (list) => Array.from(list.children).filter((child) => child.dataset.entryId);
  return ids(root).map((entry) => (entry.dataset.entryKind === 'group'
    ? `${entry.dataset.entryId}[${ids(entry.querySelector('[data-group-dropzone]')).map((one) => one.dataset.entryId).join()}]`
    : entry.dataset.entryId)).join(' ');
});
const entry = (id, on = page) => on.locator(`#sidebarTreeRoot [data-entry-id="${id}"]`);
const grip = (id, on = page) => entry(id, on).locator('.sidebar-grip').first();
const toggle = (on = page) => on.locator('#sidebarReorderToggle');

async function start(on, { open = ['people', 'work'], url = '/sys/users/', ...preferences } = {}) {
  await on.goto(`${BASE}${url}`, { waitUntil: 'load' });
  assert.equal(await prefer(on, { sidebar_tree: null, open_accordions: open, ...preferences }), 200);
  await on.goto(`${BASE}${url}`, { waitUntil: 'networkidle' });
}

/** The order the server gives on the next load. */
async function afterLoad(on = page) {
  await on.waitForFunction(() => {
    const read = (list) => Array.from(list.children).filter((child) => child.dataset.entryId)
      .map((one) => [one.dataset.entryId, one.dataset.entryKind === 'group' ? read(one.querySelector('[data-group-dropzone]')) : []]);
    const saved = (entries) => entries.map((one) => [one.id, saved(one.items || [])]);
    return JSON.stringify(read(document.getElementById('sidebarTreeRoot'))) === JSON.stringify(saved(window.USER_PREFS.sidebar_tree?.entries || []));
  }, null, { timeout: 5000 });
  await on.reload({ waitUntil: 'networkidle' });
  return order(on);
}

test('the mouse and the keyboard put entries in order, and links are links again afterwards', async () => {
  await start(page, { language: 'en', theme: 'light' });
  assert.equal(await order(), SITE);
  assert.equal(await page.locator('.sidebar-grip').count(), 0);
  await page.evaluate(() => { window.e2eBefore = document.getElementById('sidebarTreeRoot').cloneNode(true); });
  await toggle().click();
  await page.waitForSelector('.sidebar-grip.dlux-sortable-handle');
  assert.equal(await page.locator('#sidebarTreeRoot a[href]').count(), 0);
  await toggle().click();
  assert.equal(await page.evaluate(() => document.getElementById('sidebarTreeRoot').isEqualNode(window.e2eBefore)), true);

  await toggle().click();
  await page.waitForSelector('.sidebar-grip.dlux-sortable-handle');
  await drag(page, grip('manage_users'), entry('system_backup_page'), [0.5, 0.2]);
  assert.equal(await order(), 'people[options_view] work[user_activity_log,manage_users,system_backup_page] reports_overview');
  await grip('reports_overview').focus();
  await page.keyboard.press('Home');
  const now = 'reports_overview people[options_view] work[user_activity_log,manage_users,system_backup_page]';
  assert.equal(await order(), now);
  assert.deepEqual(await nothingLeft(page), CLEAN);
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(() => document.getElementById('sidebar').classList.contains('reorder-mode')), false);
  assert.equal(await afterLoad(), now);
  assert.deepEqual(errors, []);
});

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  test(`a finger takes an entry by its name, selects nothing and opens no menu (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      await on.setViewportSize({ width: 390, height: 420 });
      const failures = [];
      on.on('pageerror', (error) => failures.push(String(error)));
      await start(on, { language, theme, open: ['people'] });
      await on.locator('#sidebarToggle').tap();
      await on.waitForSelector('#sidebar:not(.collapsed)');
      await on.waitForTimeout(300);
      await toggle(on).tap();
      await on.waitForSelector('.sidebar-grip.dlux-sortable-handle');
      await on.evaluate(() => {
        window.e2eMenus = 0;
        window.addEventListener('contextmenu', (event) => { if (!event.defaultPrevented) window.e2eMenus += 1; });
      });
      const touch = await finger(on);
      // By the text, not by the icon, after a long press like the one of a phone's own lists.
      const name = await centre(entry('options_view', on).locator('.sidebar-tree-label'));
      await touch.slide(name, await centre(entry('manage_users', on), 0.2), { rest: 700 });
      assert.equal(await order(on), 'people[options_view,manage_users] work[user_activity_log,system_backup_page] reports_overview');
      assert.equal(await on.evaluate(() => String(window.getSelection())), '');
      assert.equal(await on.evaluate(() => window.e2eMenus), 0);
      assert.equal(await on.evaluate(() => getComputedStyle(document.querySelector('.sidebar-tree-label')).userSelect), 'none');

      // Rest on a closed folder: it opens, and takes the entry.
      const work = await centre(entry('work', on).locator('.sidebar-folder-button'));
      await touch.slide(await centre(entry('manage_users', on).locator('.sidebar-tree-label')), work, { lift: false });
      await on.waitForSelector('#work.collapse.show', { timeout: 5000 });
      if (SHOTS) await on.screenshot({ path: `${SHOTS}/sidebar-${language}-${theme}.png` });
      await touch.lift();
      await on.waitForTimeout(400);
      if (!(await order(on)).includes('work[user_activity_log,manage_users')) {
        const list = await entry('user_activity_log', on).boundingBox();
        await touch.slide(await centre(entry('manage_users', on).locator('.sidebar-tree-label')), { x: list.x + 100, y: list.y + list.height * 0.8 });
      }
      assert.equal(await order(on), 'people[options_view] work[user_activity_log,manage_users,system_backup_page] reports_overview');

      // Beside the names a finger scrolls the list.
      const wrapper = on.locator('.sidebar-items-wrapper');
      await wrapper.evaluate((box) => { box.scrollTop = 0; });
      const row = await entry('options_view', on).boundingBox();
      const x = language === 'ar' ? row.x + 10 : row.x + row.width - 10;
      const before = await order(on);
      await touch.slide({ x, y: 300 }, { x, y: 120 });
      await on.waitForTimeout(400);
      assert.ok(await wrapper.evaluate((box) => box.scrollTop) > 20, 'the list scrolls');
      assert.equal(await order(on), before);
      assert.equal(await afterLoad(on), before);
      assert.deepEqual(failures, []);
    } finally { await phone.close(); }
  });

  test(`the notifications fit on a phone, with all their buttons (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      await start(on, { language, theme });
      await on.locator('[data-dlux-titlebar-rail-toggle]').tap();
      await on.locator('[data-dlux-notifications-toggle]').tap();
      await on.waitForTimeout(400);
      const panel = await on.locator('[data-dlux-notifications-panel]').boundingBox();
      assert.ok(panel.width >= 340 && panel.x >= 0 && panel.x + panel.width <= 390, JSON.stringify(panel));
      for (const button of ['read-all', 'clear-all']) {
        const box = await on.locator(`[data-dlux-notifications-${button}]`).boundingBox();
        assert.ok(box.x >= panel.x && box.x + box.width <= panel.x + panel.width, `${button} is inside`);
        assert.equal(await on.evaluate(([px, py, name]) => Boolean(document.elementFromPoint(px, py)?.closest(`[data-dlux-notifications-${name}]`)),
          [box.x + box.width / 2, box.y + box.height / 2, button]), true, `${button} takes a tap`);
      }
      if (SHOTS) await on.screenshot({ path: `${SHOTS}/notifications-${language}-${theme}.png` });
    } finally { await phone.close(); }
  });
}

test('the theme button has its colour before any script runs, and keeps it', async () => {
  for (const theme of ['light', 'blue', 'mono', 'dark', 'neon']) {
    await start(page, { language: 'en', theme });
    const painted = (on) => on.evaluate(() => { const style = getComputedStyle(document.getElementById('sidebarThemeIndicator')); return style.backgroundImage + style.backgroundColor; });
    const shown = await painted(page);
    const still = await browser.newContext({ storageState: await ctx.storageState(), javaScriptEnabled: false, viewport: { width: 1300, height: 900 } });
    try {
      const plain = await still.newPage();
      await plain.goto(`${BASE}/sys/users/`, { waitUntil: 'load' });
      assert.equal(await painted(plain), shown, theme);
      assert.doesNotMatch(shown, /^nonergba\(0, 0, 0, 0\)$/, theme);
    } finally { await still.close(); }
  }
});
