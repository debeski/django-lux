// The sidebar toggle as a tab at the sidebar's edge (sidebar_config.toggle_position).

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE, storedSettings } from './server.mjs';
import { prefer } from './drag.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.E2E_SHOTS;
const USERS = '/sys/users/';
const TAB = '.sidebar-tab__button';
const TITLEBAR = '#sidebarToggle';
let server, browser, ctx, page, errors;

function site(sidebar) {
  execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import django, json, sys; django.setup()
from dlux.models import SystemSettings
s = SystemSettings.load()
s.sidebar_config = {**(s.sidebar_config or {}), 'enabled': True, 'show_icons': True, 'collapse_mode': 'icons', 'toggle_position': 'sidebar', **json.loads(sys.argv[1])}
s.save()`, JSON.stringify(sidebar)], { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
}

before(async () => {
  server = await startServer({ sidebarFolder: true, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1300, height: 900 });
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

async function start({ url = USERS, collapsed = false, language = 'en', theme = 'light' } = {}) {
  await page.goto(BASE + url, { waitUntil: 'load' });
  assert.equal(await prefer(page, { sidebar_collapsed: collapsed, language, theme }), 200);
  await page.goto(BASE + url, { waitUntil: 'networkidle' });
}

/** The distances that matter, measured from the side the page starts on. */
const measure = () => page.evaluate((selector) => {
  const rtl = document.documentElement.dir === 'rtl';
  const wide = document.documentElement.clientWidth;
  const box = (element) => {
    const { left, right, top, bottom, width } = element.getBoundingClientRect();
    return rtl ? { start: wide - right, end: wide - left, top, bottom, width } : { start: left, end: right, top, bottom, width };
  };
  const tab = document.querySelector(selector);
  const main = document.getElementById('mainContent');
  const icon = tab.querySelector('.bi');
  const at = tab.getBoundingClientRect();
  return {
    tab: box(tab), sidebar: box(document.getElementById('sidebar')),
    content: box(main).start + parseFloat(getComputedStyle(main).paddingInlineStart),
    footer: document.querySelector('.dlux-footer')?.getBoundingClientRect().top ?? window.innerHeight,
    hit: tab.contains(document.elementFromPoint(at.x + at.width / 2, at.y + at.height / 2)),
    // Whether the chevron, drawn to the left, has been turned round.
    pointsLeft: new DOMMatrix(getComputedStyle(icon).transform).a > 0,
    expanded: tab.getAttribute('aria-expanded'),
    titlebar: getComputedStyle(document.getElementById('sidebarToggle')).display !== 'none',
    collapsed: document.getElementById('sidebar').classList.contains('collapsed'),
  };
}, TAB);

for (const mode of ['icons', 'hidden']) {
  for (const language of ['en', 'ar']) {
    test(`the tab follows the edge of the sidebar and covers nothing (${mode}, ${language})`, async () => {
      site({ collapse_mode: mode });
      for (const collapsed of [false, true]) {
        await start({ collapsed, language });
        const at = await measure();
        assert.equal(at.collapsed, collapsed);
        assert.ok(Math.abs(at.tab.start - at.sidebar.end) <= 1, JSON.stringify(at));
        assert.equal(Math.round(at.sidebar.width) === (mode === 'icons' ? 65 : 0), collapsed);
        assert.ok(at.tab.end <= at.content + 0.5, `within the padding: ${JSON.stringify(at)}`);
        assert.ok(at.tab.bottom <= at.footer && at.tab.top > 450, `low, above the footer: ${JSON.stringify(at)}`);
        assert.equal(at.hit, true);
        assert.equal(at.expanded, String(!collapsed));
        assert.equal(at.titlebar, false);
        // Towards the sidebar to close it, away from it to open it.
        assert.equal(at.pointsLeft, (language === 'en') !== collapsed);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/tab-${mode}-${collapsed ? 'closed' : 'open'}-${language}.png` });
      }
      assert.deepEqual(errors, []);
    });
  }
}

test('mouse and keyboard work it, the choice is remembered, and the keyboard passes the links of a hidden sidebar', async () => {
  site({ collapse_mode: 'hidden' });
  await start();
  await page.locator(TAB).click();
  await page.waitForFunction(() => window.USER_PREFS.sidebar_collapsed === true);
  assert.equal((await measure()).expanded, 'false');
  await page.waitForTimeout(300);
  await page.reload({ waitUntil: 'networkidle' });
  assert.equal((await measure()).collapsed, true);

  await page.locator('#dlux-user-dropdown-trigger').focus();
  const passed = [];
  for (let presses = 0; presses < 60; presses += 1) {
    await page.keyboard.press('Tab');
    const focused = await page.evaluate((selector) => [document.activeElement.matches(selector), !!document.activeElement.closest('#sidebar')], TAB);
    passed.push(focused[1]);
    if (focused[0]) break;
  }
  assert.equal(await page.evaluate((selector) => document.activeElement.matches(selector), TAB), true, 'reached with Tab');
  assert.equal(passed.includes(true), false, 'nothing in the hidden sidebar takes the focus');
  assert.notEqual(await page.evaluate((selector) => getComputedStyle(document.querySelector(selector), '::before').outlineStyle, TAB), 'none');
  for (const [key, open] of [['Enter', 'true'], ['Space', 'false']]) {
    await page.keyboard.press(key);
    await page.waitForFunction(([selector, state]) => document.querySelector(selector).getAttribute('aria-expanded') === state, [TAB, open]);
    assert.equal(await page.evaluate((selector) => document.activeElement.matches(selector), TAB), true);
  }
  assert.deepEqual(errors, []);
});

test('below 1100 pixels the button of the titlebar takes over, and both say the same', async () => {
  site({});
  await start();
  for (const [width, tab] of [[1100, true], [1099, false], [700, false], [1300, true]]) {
    await page.setViewportSize({ width, height: 900 });
    await page.waitForTimeout(150);
    assert.equal(await page.locator(TAB).isVisible(), tab, `${width}`);
    assert.equal(await page.locator(TITLEBAR).isVisible(), !tab, `${width}`);
    if (!tab) {
      await page.locator(TITLEBAR).click();
      assert.deepEqual(await page.$$eval('[data-dlux-sidebar-toggle]', (all) => all.map((one) => one.getAttribute('aria-expanded'))), ['true', 'true']);
      await page.locator(TITLEBAR).click();
    }
  }
});

test('after a page switched in place the tab still works and tells the truth', async () => {
  site({});
  await start({ url: '/sys/options/' });
  await page.evaluate(() => { window.e2eKept = true; });
  await page.locator(TAB).click();
  await page.waitForTimeout(300);
  await page.locator('#dlux-user-dropdown-trigger').click();
  await page.locator('#dlux-user-dropdown-card [data-dlux-options-link]').click();
  await page.waitForURL((url) => url.pathname === '/accounts/overview/');
  await page.waitForLoadState('networkidle');
  assert.equal(await page.evaluate(() => window.e2eKept), true);
  let at = await measure();
  assert.deepEqual([at.collapsed, at.expanded], [true, 'false']);
  await page.locator(TAB).click();
  at = await measure();
  assert.deepEqual([at.collapsed, at.expanded], [false, 'true']);
  assert.deepEqual(errors, []);
});

test('always expanded there is no tab, and the tour shows whichever toggle is there', async () => {
  const target = async () => {
    await page.evaluate(() => document.querySelector('[data-dlux-start-tour]').click());
    await page.waitForSelector('.driver-active-element');
    const shown = await page.evaluate(() => {
      const found = document.querySelector('.driver-active-element');
      return found.id || found.className.split(' ')[0];
    });
    await page.locator('#tut-skip').click();
    return shown;
  };
  site({});
  await start();
  assert.equal(await target(), 'sidebar-tab__button');
  site({ toggle_position: 'titlebar' });
  await start();
  assert.equal(await page.locator(TAB).count(), 0);
  assert.equal(await target(), 'sidebarToggle');
  site({ collapse_mode: 'locked_expanded' });
  await start();
  assert.equal(await page.locator(TAB).count(), 0);
  assert.equal(await page.locator(TITLEBAR).isVisible(), false);
  assert.equal(await target(), 'sidebar');
});

test('the Sidebar step offers the place, greys it out with the reason, and saves it', async () => {
  site({ toggle_position: 'titlebar' });
  await start({ url: '/sys/options/' });
  const FORM = '#universalDynamicModal.show .dlux-system-setup-form';
  const openStep = async () => {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await page.click('.dlux-system-settings-tile[data-dlux-settings-step="sidebar"]');
    await page.waitForSelector(FORM);
    await page.waitForTimeout(400);
  };
  const choose = (name, value) => page.evaluate(([selector, field, wanted]) => {
    const input = Array.from(document.querySelectorAll(`${selector} [name="${field}"]`)).find((one) => one.value === wanted);
    input.click();
  }, [FORM, name, value]);
  const part = () => page.$eval(`${FORM} [data-sidebar-toggle-position]`, (box) => ({
    greyed: box.getAttribute('aria-disabled'), reason: box.getAttribute('data-dlux-tooltip') || '',
    off: Array.from(box.querySelectorAll('input')).every((input) => input.disabled),
  }));
  await openStep();
  assert.deepEqual(await part(), { greyed: 'false', reason: '', off: false });
  await choose('sidebar_toggle_position', 'sidebar');
  await choose('sidebar_collapse_mode', 'locked_expanded');
  let now = await part();
  assert.deepEqual([now.greyed, now.off], ['true', true]);
  assert.match(now.reason, /always expanded/);
  await choose('sidebar_collapse_mode', 'hidden');
  now = await part();
  assert.deepEqual([now.greyed, now.reason, now.off], ['false', '', false]);
  if (SHOTS) {
    await page.locator(`${FORM} [data-sidebar-toggle-position]`).scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SHOTS}/step.png` });
  }
  await Promise.all([page.waitForLoadState('load'), page.click('#universalDynamicModal .dlux-btn-submit')]);
  await page.waitForSelector(TAB, { state: 'visible' });
  const stored = storedSettings();
  assert.deepEqual([stored['sidebar_config.toggle_position'], stored['sidebar_config.collapse_mode']], ['"sidebar"', '"hidden"']);
  assert.deepEqual(errors, []);
});

test('with large text the tab and the toolbar are still on the screen', async () => {
  site({});
  await page.setViewportSize({ width: 1700, height: 900 });
  await start();
  await page.evaluate(() => document.documentElement.classList.add('accessibility-large-text'));
  for (const part of [TAB, '.sidebar-toolbar']) {
    const box = await page.locator(part).boundingBox();
    assert.ok(box.y > 0 && box.y + box.height <= 901, `${part}: ${JSON.stringify(box)}`);
  }
  await page.setViewportSize({ width: 1300, height: 900 });
});

test('the tab can be seen in every theme', async () => {
  site({});
  for (const theme of ['light', 'blue', 'gold', 'green', 'red', 'dark', 'mono', 'retro', 'gothic', 'neon', 'prism', 'aether']) {
    await start({ theme });
    const ratio = await page.evaluate((selector) => {
      const canvas = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
      const light = (colour) => {
        canvas.fillStyle = colour;
        canvas.fillRect(0, 0, 1, 1);
        const [r, g, b] = Array.from(canvas.getImageData(0, 0, 1, 1).data, (value) => {
          const part = value / 255;
          return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const tab = document.querySelector(selector);
      const pair = [light(getComputedStyle(tab, '::before').backgroundColor), light(getComputedStyle(tab.querySelector('.bi')).color)].sort((a, b) => b - a);
      return (pair[0] + 0.05) / (pair[1] + 0.05);
    }, TAB);
    assert.ok(ratio >= 3, `${theme}: ${ratio.toFixed(2)}`);
  }
});
