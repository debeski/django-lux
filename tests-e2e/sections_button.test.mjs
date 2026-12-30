// The Sections button in the user menu: in the card and among the titlebar buttons, on a wide
// screen and on a phone. It switches the page in place, the menus keep their highlight, and
// only whoever may open the page has it. `window.e2eKept` is lost with a page load.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/sections_button.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { prefer } from './drag.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const TRIGGER = '#dlux-user-dropdown-trigger';
const CARD = '#dlux-user-dropdown-card';
const CARET = '[data-dlux-titlebar-rail-toggle]';
const RAIL = '#dlux-titlebar-rail';
const IN_CARD = `${CARD} [data-dlux-sections-link]`;
const AS_BUTTON = '[data-titlebar-action-key="sections"]';
const USERS = '/sys/users/';
const SECTIONS = '/sys/sections/';
const MODAL = '#universalDynamicModal';
const WIDE = { width: 1300, height: 900 };
const PHONE = { width: 390, height: 780 };
let server, browser;

function python(code, ...values) {
  return execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import json, sys, django; django.setup()
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from dlux.models import SystemSettings
s = SystemSettings.load()
${code}`, ...values.map((value) => JSON.stringify(value))], {
    cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' },
  });
}

const titlebar = (values) => python('s.titlebar_config = {**s.titlebar_config, **json.loads(sys.argv[1])}; s.save()', values);
const CARD_STYLE = { user_hub_style: 'dropdown', actions_layout: 'scattered', show_sections_button: true };
const BUTTONS = { ...CARD_STYLE, user_hub_style: 'titlebar_actions' };
/** What the signed-in person of the tests may do: everything, or only what is named. */
const person = (superuser, permissions = []) => python(`
user = get_user_model().objects.get(username='visual')
user.is_superuser = json.loads(sys.argv[1]); user.save()
user.user_permissions.set(Permission.objects.filter(codename__in=json.loads(sys.argv[2])))`, superuser, permissions);

before(async () => {
  server = await startServer({ configured: true, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  python(`
item = lambda name: {'kind': 'item', 'id': name, 'url_name': name}
s.sidebar_config = {**(s.sidebar_config or {}), 'enabled': True, 'entries': [item('manage_sections'), item('manage_users')]}
s.save()`);
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

async function withPage(size, run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    page.setDefaultTimeout(15000);
    await page.setViewportSize(size);
    await run(page);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
}

const open = (page, address) => page.goto(BASE + address, { waitUntil: 'networkidle' });
const active = (page) => page.$$eval('#sidebar a.active', (links) => links.map((link) => link.getAttribute('href')));
const settled = (page) => page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));

async function openCard(page) {
  if (!await page.locator(`${CARD}.show`).count()) await page.click(TRIGGER);
  await page.waitForFunction((card) => {
    const box = document.querySelector(card);
    return box.classList.contains('show') && box.getAnimations({ subtree: true }).every((one) => one.playState === 'finished');
  }, CARD);
}

const openRail = async (page) => {
  if (!await page.locator(`${RAIL}.show`).count()) await page.click(CARET);
  await page.waitForSelector(`${RAIL}.show ${AS_BUTTON}`);
};

/** Press the button, there and back and there again, and once more after a real load. */
async function thereAndBack(page, show, button) {
  await open(page, USERS);
  for (const time of ['first', 'second']) {
    await show(page);
    assert.deepEqual(await active(page), [USERS], time);
    assert.equal(await page.locator(button).getAttribute('aria-label'), 'Section Management');
    assert.equal(await page.locator(button).getAttribute('data-dlux-tooltip'), 'Section Management');
    await page.evaluate(() => { window.e2eKept = true; });
    await page.click(button);
    await page.waitForURL(BASE + SECTIONS);
    await page.waitForSelector('#sectionData', { state: 'attached' });
    await settled(page);
    assert.equal(await page.evaluate(() => window.e2eKept === true), true, `${time}: the page was loaded`);
    assert.deepEqual(await active(page), [SECTIONS], time);
    // The highlight belongs to the sidebar's entry, not to the button with the same address.
    assert.equal(await page.locator(`${button}.active, ${button}[aria-current]`).count(), 0, time);
    if (time === 'second') break;
    await page.evaluate(() => window.history.back());
    await page.waitForURL(BASE + USERS);
    await page.waitForSelector('[data-dlux-users-page]', { state: 'attached' });
    await settled(page);
    await page.waitForLoadState('networkidle');
  }
  const inPlace = await active(page);
  await page.reload({ waitUntil: 'networkidle' });
  assert.deepEqual(await active(page), inPlace);
}

test('in the card on a wide screen it switches in place, and the menu stays open', () => withPage(WIDE, async (page) => {
  await thereAndBack(page, openCard, IN_CARD);
  await openCard(page);
  await page.click(`${CARD} [data-dlux-options-link]`);
  await page.waitForURL('**/accounts/overview/');
  await settled(page);
  await page.click(`${CARD}.show [data-dlux-sections-link]`);
  await page.waitForURL(BASE + SECTIONS);
  await settled(page);
  assert.equal(await page.locator(`${CARD}.show`).count(), 1);
}));

test('in the card on a phone it switches in place, and the menu closes', () => withPage(PHONE, async (page) => {
  await thereAndBack(page, openCard, IN_CARD);
  assert.equal(await page.locator(`${CARD}.show`).count(), 0);
}));

for (const [name, size, layout] of [['scattered', WIDE, 'scattered'], ['grouped', WIDE, 'grouped'], ['on a phone', PHONE, 'scattered']]) {
  test(`as a titlebar button it stands before the gear and switches in place, ${name}`, async () => {
    titlebar({ ...BUTTONS, actions_layout: layout });
    try {
      await withPage(size, async (page) => {
        const show = name === 'scattered' ? async () => {} : openRail;
        await thereAndBack(page, show, AS_BUTTON);
        assert.equal(await page.locator(CARD).count(), 0);
        const keys = await page.$$eval('[data-titlebar-action-key]', (all) => all.map((one) => one.dataset.titlebarActionKey));
        assert.equal(keys[keys.indexOf('sections') + 1], 'settings', keys.join(' '));
        await show(page);
        const [one, gear] = await Promise.all([AS_BUTTON, '[data-titlebar-action-key="settings"]'].map((key) => page.locator(key).boundingBox()));
        assert.deepEqual([one.width, one.height], [gear.width, gear.height]);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false);
      });
    } finally { titlebar(CARD_STYLE); }
  });
}

test('whoever may see Sections has it, and nobody else', async () => {
  const shown = async (style) => {
    titlebar(style);
    let found;
    await withPage(WIDE, async (page) => {
      await open(page, '/accounts/profile/');
      found = await page.locator(`${IN_CARD}, .titlebar ${AS_BUTTON}`).count();
    });
    return found > 0;
  };
  try {
    for (const [permissions, expected] of [[[], false], [['view_sections'], true], [['manage_sections'], true]]) {
      person(false, permissions);
      for (const style of [CARD_STYLE, BUTTONS]) assert.equal(await shown(style), expected, `${permissions} ${style.user_hub_style}`);
    }
    person(true);
    for (const style of [CARD_STYLE, BUTTONS]) assert.equal(await shown({ ...style, show_sections_button: false }), false);
  } finally { person(true); titlebar(CARD_STYLE); }
});

test('the card keeps its width and one row of buttons, on the smallest phone and in large text', async () => {
  for (const large of [false, true]) {
    await withPage(PHONE, async (page) => {
      if (large) await page.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
      for (const language of ['en', 'ar']) {
        await open(page, '/accounts/overview/');
        await prefer(page, { language });
        for (const width of large ? [320, 340, 355, 360, 361, 365, 370, 375, 380, 389, 390, 400, 768, 1280] : [320, 360, 390, 768, 1280]) {
          await page.setViewportSize({ width, height: 780 });
          await open(page, '/accounts/overview/');
          await openCard(page);
          const seen = await page.evaluate((selector) => {
            const card = document.querySelector(selector);
            const box = card.getBoundingClientRect();
            const all = Array.from(card.querySelectorAll('.dlux-tool-btn'), (one) => one.getBoundingClientRect());
            const button = card.querySelector('[data-dlux-sections-link]');
            const measure = () => [Math.round(card.getBoundingClientRect().width), Math.round(card.getBoundingClientRect().height)];
            const withIt = measure();
            button.hidden = true;
            button.style.setProperty('display', 'none', 'important');
            const without = measure();
            button.style.removeProperty('display');
            button.hidden = false;
            return {
              tops: new Set(all.map((one) => Math.round(one.top))).size, count: all.length, withIt, without,
              inside: box.left >= 0 && box.right <= window.innerWidth + 1 && card.scrollWidth <= card.clientWidth
                && all.every((one) => one.left >= box.left && one.right <= box.right),
            };
          }, CARD);
          const where = `${language} ${width} ${large ? 'large text' : ''} ${JSON.stringify(seen)}`;
          assert.deepEqual([seen.tops, seen.count, seen.inside], [1, 4, true], where);
          assert.deepEqual(seen.withIt, seen.without, where);
        }
      }
      await prefer(page, { language: 'en' });
    });
  }
});

test('the Titlebar step has its switch and its place in the order, and the preview follows', () => withPage(WIDE, async (page) => {
  await open(page, '/sys/options/');
  await page.click('[data-dlux-settings-step="titlebar"]');
  await page.waitForSelector(`${MODAL}.show [data-titlebar-actions-order-list] .dlux-sortable-handle`);
  const item = `${MODAL} [data-action-key="sections"]`;
  assert.equal(await page.locator(item).isVisible(), false, 'The card holds it, so there is no place to choose.');
  await page.locator(`${MODAL} [name="titlebar_user_hub_style"][value="titlebar_actions"]`).check({ force: true });
  assert.equal(await page.locator(item).isVisible(), true);
  assert.equal(await page.locator(`${item} .dlux-titlebar-action-order-label`).textContent(), 'Section Management');
  assert.equal(await page.locator(`${item} + *`).getAttribute('data-action-key'), 'settings');
  // An order kept from before the button existed takes it in at its place.
  assert.deepEqual(await page.evaluate(() => window.DluxSetupPreview.normalizeTitlebarActionsOrder(['auth', 'home', 'settings']).slice(0, 4)),
    ['auth', 'home', 'sections', 'settings']);
  const drawn = () => page.waitForFunction((key) => Array.from(document.querySelectorAll('.dlux-preview-backdrop iframe'))
    .some((frame) => frame.dataset.dluxPreviewStale === undefined && frame.contentDocument?.querySelector(`.titlebar ${key}`)), AS_BUTTON);
  await drawn();
  await page.locator(`${MODAL} [name="titlebar_show_sections_button"]`).uncheck({ force: true });
  await page.waitForFunction((key) => Array.from(document.querySelectorAll('.dlux-preview-backdrop iframe'))
    .some((frame) => frame.dataset.dluxPreviewStale === undefined && frame.contentDocument?.querySelector('.titlebar') && !frame.contentDocument.querySelector(key)), AS_BUTTON);
}));
