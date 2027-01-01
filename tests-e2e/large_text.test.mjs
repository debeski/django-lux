// Large Display (Options, Accessibility) on a small and a usual phone, in English and Arabic: the page is drawn 1.5
// times as large (accessibility/css/main.css). Nothing may be wider than the screen or than its card, and what a
// script puts somewhere must stand on the screen, beside what it belongs to. DluxDom.zoom() is what they share.
//
// E2E_SHOTS=<folder> also keeps pictures.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/large_text.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { finger, phoneOf, prefer } from './drag.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.E2E_SHOTS;
const SCREENS = [[320, 568], [390, 780]];
const PAGES = ['/accounts/overview/', '/accounts/profile/', '/accounts/profile/?section=security', '/accounts/profile/?section=devices',
  '/sys/options/', '/sys/users/', '/sys/logs/', '/sys/reports/', '/sys/backup/', '/e2e-downloads/list/', '/e2e-settings-steps/titlebar/'];

let server;
let browser;
let ctx;

before(async () => {
  server = await startServer({ downloads: true, weather: true, environment: { DLUX_E2E_SAVE_ORDER: '1' } });
  execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import django; django.setup()
from django.contrib.auth import get_user_model
from dlux.models import SystemSettings
from dlux.notifications import notify
s = SystemSettings.load()
s.tables_config = {**(s.tables_config or {}), 'row_actions_style': 'both'}
s.extra_config = {**(s.extra_config or {}), 'entry_clipboard': {'enabled': True}}
s.save()
User = get_user_model()
for number in range(1, 16):
    User.objects.create_user(username=f'marine{number}', email=f'marine{number}@example.com')
for number in range(1, 8):
    notify.info(f'Record {number} was changed by somebody else today', user=User.objects.get(username='visual'))`],
  { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
  browser = await chromium.launch();
  ({ ctx } = await loggedInPage(browser));
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

/** `run(page, name)` on both phones in both languages. */
async function everywhere(run, screens = SCREENS) {
  for (const language of ['en', 'ar']) {
    for (const [width, height] of screens) {
      const phone = await phoneOf(browser, ctx);
      await phone.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
      const page = await phone.newPage();
      page.setDefaultTimeout(10000);
      const errors = [];
      page.on('pageerror', (error) => errors.push(String(error)));
      try {
        await page.setViewportSize({ width, height });
        await page.goto(`${BASE}/accounts/overview/`, { waitUntil: 'load' });
        assert.equal(await prefer(page, { language }), 200);
        await run(page, `${language} ${width}`);
        assert.deepEqual(errors, []);
      } finally { await phone.close(); }
    }
  }
}

const open = async (page, address) => { await page.goto(BASE + address, { waitUntil: 'load' }); await page.waitForTimeout(500); };
const shoot = async (page, name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name.replace(' ', '_')}.png` }); };

/** Where the shown element is on the screen. */
const at = (page, selector) => page.evaluate((wanted) => {
  const element = Array.from(document.querySelectorAll(wanted)).findLast((one) => one.checkVisibility({ visibilityProperty: true }));
  if (!element) return null;
  const { left, right, top, bottom } = element.getBoundingClientRect();
  return { left, right, top, bottom };
}, selector);

async function onScreen(page, selector, name) {
  const box = await at(page, selector);
  assert.ok(box, `${name}: ${selector} is not shown`);
  const { width, height } = page.viewportSize();
  assert.ok(box.left >= -1 && box.right <= width + 1 && box.top >= -1 && box.bottom <= height + 1, `${name}: ${selector} ${JSON.stringify(box)}`);
  return box;
}

const pressable = (page, selector) => page.$$eval(selector, (all) => all.map((one) => {
  one.scrollIntoView({ block: 'nearest' });
  const { left, top, width, height } = one.getBoundingClientRect();
  return one.contains(document.elementFromPoint(left + width / 2, top + height / 2));
}));

test('no page is wider than the screen, and nothing is wider than its card', () => everywhere(async (page, name) => {
  for (const address of PAGES) {
    await open(page, address);
    // On the first day of a week the period is one date.
    await page.$$eval('.dlux-report-period-preview strong', (all) => all.forEach((period) => { period.textContent = '2026-12-21 – 2026-12-27'; }));
    const seen = await page.evaluate(() => {
      const wide = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      const out = [];
      document.querySelectorAll('#mainContent :is(button, a, span, h4, h5, p, strong, label, input, .badge)').forEach((one) => {
        if (!one.checkVisibility({ visibilityProperty: true, opacityProperty: true })
          || one.closest('.visually-hidden, .dlux-table-scroll, .dlux-account-tabs__list, .dlux-ribbon-header .dlux-ribbon-tabs')) return;
        const box = one.getBoundingClientRect();
        if (box.width < 3 || box.height < 3) return;
        for (let card = one.parentElement; card && card.id !== 'mainContent'; card = card.parentElement) {
          const { overflowX, borderLeftWidth, backgroundColor } = getComputedStyle(card);
          const around = card.getBoundingClientRect();
          if (around.width < 60 || (overflowX === 'visible' && borderLeftWidth === '0px' && backgroundColor === 'rgba(0, 0, 0, 0)')) continue;
          if (box.left < around.left - 2 || box.right > around.right + 2) out.push(`${one.outerHTML.slice(0, 90)} ${box.left}..${box.right} in ${around.left}..${around.right}`);
          return;
        }
      });
      return { wide, out };
    });
    assert.deepEqual(seen, { wide: 0, out: [] }, `${name} ${address}`);
  }
}));

test('the badges of a person stay in their card on a tablet', () => everywhere(async (page, name) => {
  await open(page, '/accounts/profile/');
  assert.ok(await page.locator('.dlux-account-person__badges .badge-role').count() > 1);
  const wide = await page.evaluate(() => {
    const { left, right } = document.querySelector('.dlux-account-person__badges').getBoundingClientRect();
    return [document.documentElement.scrollWidth - document.documentElement.clientWidth,
      ...Array.from(document.querySelectorAll('.badge-role'), (badge) => badge.getBoundingClientRect())
        .filter((box) => box.left < left - 1 || box.right > right + 1).map((box) => box.width)];
  });
  assert.deepEqual(wide, [0], name);
}, [[768, 1024], [820, 1024]]));

test('no window of the settings is wider than the screen, and the switches of the logs stand apart', () => everywhere(async (page, name) => {
  await open(page, '/sys/options/');
  const steps = await page.$$eval('.dlux-system-settings-tile[data-dlux-settings-step]', (all) => all.map((tile) => tile.dataset.dluxSettingsStep));
  assert.ok(steps.includes('logging') && steps.includes('email'));
  for (const step of page.viewportSize().width === 320 ? steps : ['logging']) {
    await open(page, '/sys/options/');
    await page.locator(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`).tap();
    await page.locator('#universalDynamicModal.show form').waitFor();
    await page.waitForFunction(() => window.DluxAssets.missing(document).length === 0
      && !window.bootstrap.Modal.getInstance(document.getElementById('universalDynamicModal'))._isTransitioning);
    await page.waitForTimeout(200);
    const seen = await page.evaluate(() => Array.from(document.querySelectorAll('#universalDynamicModal :is(button, a, span, h4, h5, p, strong, label, input, select, textarea)')).filter((one) => {
      if (!one.checkVisibility({ visibilityProperty: true, opacityProperty: true })
        || one.closest('.visually-hidden, .table-responsive, .dlux-table-columns__headers')) return false;
      const { left, right, width, height } = one.getBoundingClientRect();
      return width > 3 && height > 3 && (left < -1 || right > window.innerWidth + 1);
    }).map((one) => `${one.outerHTML.slice(0, 90)} ${one.textContent.trim()}`));
    assert.deepEqual(seen, [], `${name} ${step}`);
    if (step !== 'logging') continue;
    const over = await page.$$eval('.dlux-log-model-row', (rows) => rows.filter((row) => row.checkVisibility()).flatMap((row) => {
      const boxes = Array.from(row.querySelectorAll('.dlux-log-action-toggle > *'), (part) => part.getBoundingClientRect());
      return boxes.filter((one, index) => boxes.slice(index + 1).some((other) => one.left < other.right - 1 && one.right > other.left + 1
        && one.top < other.bottom - 1 && one.bottom > other.top + 1)).length;
    }));
    assert.ok(over.length && over.every((count) => !count), `${name}: ${over}`);
    await shoot(page, `logging_${name}`);
  }
}));

test('without Large Display, what a small screen needs changes nothing', async () => {
  const page = await ctx.newPage();
  try {
    for (const language of ['en', 'ar']) {
      await open(page, '/sys/reports/');
      assert.equal(await prefer(page, { language }), 200);
      for (const width of [1280, 700]) {
        await page.setViewportSize({ width, height: 900 });
        await open(page, '/sys/reports/');
        const tops = await page.$$eval('.dlux-ribbon-actions .btn', (all) => all.filter((one) => one.checkVisibility()).map((one) => one.getBoundingClientRect().top));
        assert.ok(tops.length === 3 && Math.max(...tops) - Math.min(...tops) < 2, `${language} ${width}: ${tops}`);
      }
      await open(page, '/accounts/profile/?section=devices');
      const badge = await page.locator('.glass-profile .badge').first().evaluate((one) => one.getBoundingClientRect().height / parseFloat(getComputedStyle(one).fontSize));
      assert.ok(badge < 2.2, `${language}: the label has more than one line, ${badge}`);
      for (const width of [1280, 320]) {
        await page.setViewportSize({ width, height: 900 });
        await open(page, '/accounts/profile/?section=security');
        const widths = await page.$$eval('.security-method-row .btn', (all) => all.map((one) => one.getBoundingClientRect().width));
        assert.ok(widths.length && widths.every((one) => one >= (width < 768 ? 78 : 87)), `${language} ${width}: ${widths}`);
      }
    }
  } finally { await page.close(); }
});

test('the search, the notifications and the menu of the person', () => everywhere(async (page, name) => {
  const rail = async () => { await open(page, '/sys/users/'); await page.tap('[data-dlux-titlebar-rail-toggle]'); await page.waitForTimeout(300); };
  await rail();
  await page.tap('[data-global-search-toggle]');
  await page.fill('[data-global-search-input]', 'ma');
  await page.locator('.dlux-global-search__item').nth(7).waitFor({ state: 'attached' });
  for (const part of ['.dlux-global-search__box', '[data-global-search-results]', '.dlux-global-search__foot']) await onScreen(page, part, name);
  await shoot(page, `search_${name}`);
  await rail();
  await page.tap('.dlux-titlebar-rail .dlux-notifications__trigger');
  await page.locator('.dlux-notifications__item').nth(6).waitFor({ state: 'attached' });
  await page.waitForTimeout(300);
  await page.locator('.dlux-notifications__item').last().scrollIntoViewIfNeeded();
  await onScreen(page, '.dlux-notifications__panel', name);
  await onScreen(page, '.dlux-notifications__item', name);
  await open(page, '/sys/users/');
  await page.tap('.dlux-user-trigger');
  await page.waitForTimeout(600);
  await onScreen(page, '.dlux-user-dropdown-card', name);
}));

test('the menu of a row stands beside its button', () => everywhere(async (page, name) => {
  await open(page, '/sys/users/');
  for (const row of [0, 9]) {
    const button = page.locator('.dlux-row-actions-trigger').nth(row);
    await button.scrollIntoViewIfNeeded();
    await button.tap();
    await page.waitForTimeout(300);
    const menu = await onScreen(page, '.context-menu.show', `${name}, row ${row}`);
    const { x, y, width, height } = await button.boundingBox();
    assert.ok(menu.left < x + width && menu.right > x && menu.top < y + height + 8 && menu.bottom > y - 8, `${name}: ${JSON.stringify([menu, x, y])}`);
    assert.deepEqual(await pressable(page, '.context-menu.show .context-menu-item').then((all) => all.every(Boolean)), true);
    await shoot(page, `row_menu_${row}_${name}`);
    await page.touchscreen.tap(5, 5);
  }
}));

test('the Download menu: in the ribbon and under a table', () => everywhere(async (page, name) => {
  for (const [where, address] of [['page', '/e2e-downloads/list/?title=i'], ['table', '/e2e-downloads/bare/']]) {
    await open(page, address);
    if (where === 'page') { // Behind the three dots, each file by itself.
      await page.tap('[data-dlux-ribbon-more]');
      const menu = await onScreen(page, '.dlux-ribbon-menu', `${name} ${where}`);
      assert.ok(menu.top > 0);
      assert.equal(await page.locator('.dlux-ribbon-menu button').count(), 5);
      assert.deepEqual((await pressable(page, '.dlux-ribbon-menu button')).includes(false), false, `${name} ${where}`);
      await shoot(page, `download_${where}_${name}`);
      continue;
    }
    const button = page.locator('[data-dlux-downloads] > .btn').first();
    await button.scrollIntoViewIfNeeded();
    await button.tap();
    await page.waitForTimeout(500);
    const menu = await at(page, '[data-dlux-downloads] .dropdown-menu.show');
    assert.ok(menu.left >= 0 && menu.right <= page.viewportSize().width, `${name} ${where}: ${JSON.stringify(menu)}`);
    assert.ok(menu.top < page.viewportSize().height - 100, `${name} ${where}: opened below the edge, ${menu.top}`);
    assert.equal(await page.$$eval('[data-dlux-downloads] .dropdown-menu.show .dropdown-item', (all) => all.every((one) => one.scrollWidth <= one.clientWidth)), true);
    assert.deepEqual((await pressable(page, '[data-dlux-downloads] .dropdown-menu.show .dropdown-item')).includes(false), false, `${name} ${where}`);
    await shoot(page, `download_${where}_${name}`);
  }
}));

test('dragging: the label is above the finger and the line at the new place', () => everywhere(async (page, name) => {
  await open(page, '/cards/');
  await page.evaluate(() => { document.getElementById('cards').scrollIntoView(); });
  await page.waitForFunction(() => window.DluxSortable?.get(document.getElementById('cards')));
  const box = (selector) => page.locator(selector).first().boundingBox();
  const cards = await page.$$eval('#cards [data-number]', (all) => all.map((one) => one.dataset.number));
  const grip = await box(`#cards [data-number="${cards[0]}"] button`);
  const second = await box(`#cards [data-number="${cards[1]}"]`);
  const to = { x: second.x + second.width / 2, y: second.y + second.height * 0.85 };
  const touch = await finger(page);
  await touch.slide({ x: grip.x + grip.width / 2, y: grip.y + grip.height / 2 }, to, { rest: 450, lift: false });
  const line = await onScreen(page, '.dlux-sortable-line', name);
  const label = await onScreen(page, '.dlux-sortable-chip', name);
  assert.ok(Math.abs((line.top + line.bottom) / 2 - second.y - second.height) < 16, `${name}: line ${line.top}, card ends at ${second.y + second.height}`);
  assert.ok(Math.abs(line.left - second.x) < 2 && Math.abs(line.right - second.x - second.width) < 2, `${name}: as wide as the card`);
  assert.ok(label.bottom < to.y - 20 && label.bottom > to.y - 80 && label.left < to.x && label.right > to.x, `${name}: ${JSON.stringify([label, to])}`);
  await shoot(page, `drag_${name}`);
  await touch.cancel();
}));

test('hint, calendar, clipboard, weather and the note of the tour', () => everywhere(async (page, name) => {
  await open(page, '/e2e-search/?ribbon_layout=compact');
  const hinted = page.locator('.dlux-ribbon-header [data-personal-columns-launch]').first();
  await hinted.scrollIntoViewIfNeeded();
  await hinted.dispatchEvent('pointerover');
  await page.waitForTimeout(300);
  const hint = await onScreen(page, '.dlux-tooltip.show', name);
  const target = await hinted.boundingBox();
  assert.ok(Math.abs(hint.bottom - target.y) < 20 || Math.abs(hint.top - target.y - target.height) < 20, `${name}: ${JSON.stringify([hint, target])}`);

  await open(page, '/sys/users/');
  await page.tap('.dlux-ribbon-main');
  await page.locator('#universalDynamicModal.show .dlux-entry-clipboard-trigger').waitFor();
  await page.waitForTimeout(500);
  await page.tap('#universalDynamicModal .dlux-entry-clipboard-trigger');
  await page.waitForTimeout(200);
  await onScreen(page, '.dlux-entry-clipboard-popover:popover-open', name);

  await open(page, '/e2e-letters/');
  await page.tap('[data-dlux-ribbon-filters]');
  await page.waitForTimeout(500);
  await page.locator('[name="sent__gte"]').focus();
  await page.waitForTimeout(300);
  await onScreen(page, '.datepicker.active', name);
  await shoot(page, `calendar_${name}`);

  await open(page, '/weather-dashboard/');
  const bubble = page.locator('.dlux-weather--floating [data-weather-toggle]');
  const from = await bubble.boundingBox();
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(150, 300, { steps: 5 });
  const held = await bubble.boundingBox();
  assert.ok(Math.abs(held.x + held.width / 2 - 150) < 3 && Math.abs(held.y + held.height / 2 - 300) < 3, `${name}: ${JSON.stringify(held)}`);
  await page.mouse.up();
  await page.waitForTimeout(300);
  await bubble.tap();
  await page.waitForTimeout(400);
  await onScreen(page, '.dlux-weather--floating [data-weather-panel]', name);

  await open(page, '/sys/options/');
  await page.evaluate(() => document.querySelector('[data-dlux-start-tour]').click());
  for (let step = 0; step < 4; step += 1) {
    await page.locator('.driver-popover').waitFor();
    await page.waitForTimeout(700);
    const note = await onScreen(page, '.driver-popover', `${name}, step ${step}`);
    const bar = await onScreen(page, '#tutorial-controls', name);
    assert.ok(note.bottom <= bar.top, `${name}, step ${step}: the note lies over the buttons`);
    for (const button of ['#tut-next', '#tut-skip']) await onScreen(page, button, name);
    await page.tap('#tut-next');
  }
}));

test('the popover of a settings builder hangs at what it edits, its icons too', () => everywhere(async (page, name) => {
  await open(page, '/e2e-settings-steps/tables/');
  await page.waitForFunction(() => window.DluxAssets.missing(document).length === 0);
  const column = page.locator('[data-column-handle]').first();
  await column.scrollIntoViewIfNeeded();
  await column.tap();
  await page.waitForTimeout(500);
  const edited = `[data-column-header="${await column.evaluate((handle) => handle.closest('[data-column-header]').dataset.columnHeader)}"]`;
  const away = await page.evaluate(([panel, header]) => {
    const shown = Array.from(document.querySelectorAll(header)).find((one) => one.checkVisibility());
    return Math.abs(document.querySelector(panel).getBoundingClientRect().top - shown.getBoundingClientRect().bottom);
  }, ['.dlux-inspector-shell__panel:not([hidden])', edited]);
  assert.ok(away < 16, `${name}: ${away}`);
  await page.locator('[data-icon-toggle]:visible').first().tap();
  await page.waitForTimeout(400);
  const icons = await at(page, '[data-icon-picker-body]');
  const field = await at(page, '[data-icon-toggle][aria-expanded="true"]');
  const room = { above: field.top - 90, below: page.viewportSize().height - field.bottom };
  const wanted = icons.bottom - icons.top + 60 > room.below && room.above > room.below ? 'above' : 'below';
  assert.equal(icons.bottom <= field.top ? 'above' : 'below', wanted, `${name}: ${JSON.stringify([icons, field])}`);
  await shoot(page, `builder_${name}`);
}));
