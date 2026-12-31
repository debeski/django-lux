// The small menu under a person's name (users/user_hub.html), the line they write themselves, the
// tour of these places, and the ribbon under the strip of tabs on a phone.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { whiteBoxes } from './white_boxes.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const THEMES = ['light', 'blue', 'gold', 'green', 'red', 'mono', 'dark', 'gothic', 'retro', 'neon', 'prism', 'aether'];
const TRIGGER = '#dlux-user-dropdown-trigger';
const CARD = '#dlux-user-dropdown-card';
const OVERVIEW = '/accounts/overview/';
const LONG = 'Head of the archive, second floor, always happy to help you!';
const ARABIC = 'رئيس الأرشيف في الطابق الثاني، يسعدني دائمًا أن أساعدك هنا';

let server;
let browser;
let storageState;

before(async () => {
  server = await startServer({ manyLogs: 30, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  const first = await loggedInPage(browser);
  storageState = await first.ctx.storageState();
  await first.ctx.close();
}, { timeout: 120000 });

after(async () => {
  await browser?.close();
  await server?.stop();
});

/** The titlebar settings and the line of the signed-in person, straight into the database. */
function store({ titlebar, line }) {
  execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import json, sys, django; django.setup()
from dlux.models import Profile, SystemSettings
values = json.loads(sys.argv[1])
if values.get('titlebar'):
    s = SystemSettings.load(); s.titlebar_config = {**(s.titlebar_config or {}), **values['titlebar']}; s.save()
if values.get('line') is not None:
    Profile.all_objects.filter(user__username='visual').update(tagline=values['line'])
`, JSON.stringify({ titlebar, line })], {
    cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' },
  });
}

async function withPage(options, run) {
  const ctx = await browser.newContext({ storageState, locale: 'en-US', viewport: { width: 1280, height: 800 }, reducedMotion: 'reduce', ...options });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });
  try {
    await run(page);
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
}

const phone = (width) => ({ viewport: { width, height: 780 }, hasTouch: true, isMobile: true });
const open = (page, address) => page.goto(BASE + address, { waitUntil: 'networkidle' });

async function openMenu(page) {
  if (!await page.locator(`${CARD}.show`).count()) await page.click(TRIGGER);
  await page.waitForFunction((card) => {
    const box = document.querySelector(card);
    return box.classList.contains('show') && box.getAnimations({ subtree: true }).every((one) => one.playState === 'finished');
  }, CARD);
}

/** Where the parts of the menu stand, from its start edge, so both directions read alike. */
const look = (page) => page.evaluate((selector) => {
  const card = document.querySelector(selector);
  const box = card.getBoundingClientRect();
  const rtl = document.documentElement.dir === 'rtl';
  const at = (name) => {
    const element = card.querySelector(name);
    if (!element) return null;
    const b = element.getBoundingClientRect();
    return {
      start: Math.round(rtl ? box.right - b.right : b.left - box.left), end: Math.round(rtl ? b.left - box.left : box.right - b.right),
      top: Math.round(b.top), bottom: Math.round(b.bottom), width: b.width, height: b.height,
    };
  };
  return {
    help: at('[data-dlux-start-tour]'), sections: at('[data-dlux-sections-link]'), gear: at('[data-dlux-options-link]'), out: at('form button'),
    name: at('.dlux-display-name'), line: at('.dlux-user-tagline'), role: at('.dlux-user-role'), picture: at('.dlux-avatar-preview'),
    inside: box.left >= 0 && box.right <= window.innerWidth && card.scrollWidth <= card.clientWidth,
    trigger: Math.round(rtl ? document.querySelector('#dlux-user-dropdown-trigger').getBoundingClientRect().left
      : window.innerWidth - document.querySelector('#dlux-user-dropdown-trigger').getBoundingClientRect().right),
    pageWide: document.documentElement.scrollWidth > window.innerWidth,
  };
}, CARD);

for (const language of ['en', 'ar']) {
  test(`help on one end, sections, the gear and sign out on the other, at every width (${language})`, () => withPage({}, async (page) => {
    await open(page, OVERVIEW);
    await prefer(page, { language });
    for (const line of [LONG, ARABIC, 'x'.repeat(60), '']) {
      store({ line });
      for (const width of [320, 360, 390, 430, 768, 1280]) {
        await page.setViewportSize({ width, height: 780 });
        await open(page, OVERVIEW);
        await openMenu(page);
        const seen = await look(page);
        const where = `${width}px, ${line.slice(0, 12)}: ${JSON.stringify(seen)}`;
        assert.ok(seen.inside && !seen.pageWide, `fits, ${where}`);
        assert.ok(seen.help.start < 40 && seen.out.end < 40, `at both ends, ${where}`);
        assert.ok(seen.sections.start > seen.help.start + 80 && seen.sections.end > seen.gear.end && seen.gear.end > seen.out.end,
          `sections and the gear before sign out, ${where}`);
        assert.equal(new Set([seen.help.top, seen.sections.top, seen.gear.top, seen.out.top]).size, 1, `one row, ${where}`);
        assert.ok([seen.help, seen.sections, seen.gear, seen.out].every((one) => one.width >= 40 && one.height >= 40), `finger room, ${where}`);
        if (!line) { assert.equal(seen.line, null); continue; }
        assert.ok(seen.name.bottom <= seen.line.top + 1 && seen.line.bottom <= seen.role.top + 1, `between name and role, ${where}`);
        assert.ok(seen.line.height < 45, `two lines at most, ${where}`);
        assert.ok(seen.line.end >= seen.picture.end + seen.picture.width - 1, `beside the picture, ${where}`);
      }
      // One more button of the same size still stands in the row.
      await page.setViewportSize({ width: 360, height: 780 });
      await page.evaluate((card) => {
        const gear = document.querySelector(`${card} [data-dlux-options-link]`);
        gear.after(gear.cloneNode(true));
      }, CARD);
      const more = await look(page);
      assert.ok(more.inside && more.help.top === more.out.top);
    }
    await prefer(page, { language: 'en' });
  }));
}

test('the line takes no part of the page with it, whichever way it runs', () => withPage({}, async (page) => {
  store({ line: ARABIC });
  await open(page, OVERVIEW);
  await openMenu(page);
  const line = page.locator(`${CARD} .dlux-user-tagline`);
  assert.deepEqual(await line.evaluate((one) => {
    const range = document.createRange();
    range.selectNodeContents(one);
    const text = Array.from(range.getClientRects());
    return [getComputedStyle(one).direction, Math.min(...text.map((row) => Math.round(row.left - one.getBoundingClientRect().left)))];
  }), ['rtl', 0]);
}));

test('the head of the menu opens the account, and the keyboard goes through all of it', () => withPage({}, async (page) => {
  store({ line: LONG });
  await open(page, OVERVIEW);
  await openMenu(page);
  const picture = await page.locator(`${CARD} .dlux-avatar-preview`).boundingBox();
  await page.mouse.click(picture.x + picture.width / 2, picture.y + picture.height / 2);
  await page.waitForURL('**/accounts/profile/');
  await page.waitForLoadState('networkidle');
  // The menu stays for the next choice on a wide screen.
  assert.equal(await page.locator(`${CARD}.show`).count(), 1);
  await page.keyboard.press('Escape');
  await page.waitForSelector(`${CARD}:not(.show)`, { state: 'attached' });

  await page.focus(TRIGGER);
  await page.keyboard.press('Enter');
  await openMenu(page);
  const stops = [];
  for (let i = 0; i < 12; i += 1) {
    await page.keyboard.press('Tab');
    const stop = await page.evaluate((card) => {
      const one = document.activeElement;
      const drawn = getComputedStyle(one, one.matches('.dlux-display-name') ? '::after' : null);
      return one.closest(card) && [one.getAttribute('aria-label'), drawn.outlineStyle !== 'none' || drawn.boxShadow !== 'none'];
    }, CARD);
    if (stop) stops.push(stop);
    else if (stops.length) break;
  }
  assert.deepEqual(stops, [['Account: visual', true], ['Help', true], ['Section Management', true], ['Options', true], ['Logout', true]]);
}));

test('the line is written in the account and shows at once', () => withPage({}, async (page) => {
  store({ line: '' });
  await open(page, '/accounts/profile/');
  await page.click('[data-dynamic-modal^="/accounts/profile/edit/"]');
  const field = page.locator('.modal.show [name="tagline"]');
  await field.waitFor();
  assert.equal(await field.evaluate((one) => one.dir), 'auto');
  await field.fill('  Always   on time ');
  await Promise.all([
    page.waitForSelector('.glass-profile .dlux-profile-tagline'),
    page.locator('.modal.show button[type="submit"]:visible').first().click(),
  ]);
  await page.waitForLoadState('networkidle');
  assert.equal(await page.textContent('.glass-profile .dlux-profile-tagline'), 'Always on time');
  assert.equal(await page.textContent(`${CARD} .dlux-user-tagline`), 'Always on time');
}));

test('the menu and the line are readable in every theme', () => withPage({}, async (page) => {
  store({ line: LONG });
  await open(page, '/accounts/profile/');
  const bad = {};
  for (const theme of THEMES) {
    await prefer(page, { theme });
    await open(page, '/accounts/profile/');
    await openMenu(page);
    await page.mouse.move(5, 5);
    const faint = { ...await page.evaluate(faintText, CARD), ...await page.evaluate(faintText, '.dlux-profile-tagline') };
    const white = ['dark', 'gothic', 'neon', 'aether'].includes(theme) ? await page.evaluate(whiteBoxes, CARD) : [];
    if (Object.keys(faint).length || white.length) bad[theme] = { faint, white };
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(bad, {});
}));

for (const language of ['en', 'ar']) {
  test(`on a phone the ribbon stands close under the strip and does not repeat the tab (${language})`, () => withPage(phone(390), async (page) => {
    await open(page, OVERVIEW);
    await prefer(page, { language });
    for (const width of [360, 390, 430]) {
      await page.setViewportSize({ width, height: 780 });
      for (const address of ['/sys/users/', '/sys/reports/', '/sys/logs/', '/sys/options/']) {
        await open(page, address);
        const seen = await page.evaluate(() => {
          const strip = document.querySelector('.dlux-account-tabs').getBoundingClientRect();
          const next = document.querySelector('.dlux-ribbon-header, #dluxOptionsGrid').getBoundingClientRect();
          const title = document.querySelector('#mainContent h1');
          return {
            gap: Math.round(next.top - strip.bottom), title: title.getBoundingClientRect().height, text: title.textContent.trim(),
            tab: document.querySelector('.dlux-account-tabs [aria-current]').textContent.trim(),
            wide: document.documentElement.scrollWidth > window.innerWidth,
          };
        });
        assert.ok(seen.gap >= 4 && seen.gap <= 20 && seen.title <= 1 && !seen.wide, `${width} ${address}: ${JSON.stringify(seen)}`);
        assert.equal(seen.text, seen.tab);
      }
    }
    await page.setViewportSize({ width: 1280, height: 800 });
    await open(page, '/sys/logs/');
    assert.ok(await page.locator('.dlux-ribbon-header h1').evaluate((one) => one.getBoundingClientRect().height) > 15);
    await page.setViewportSize({ width: 390, height: 780 });
    await page.emulateMedia({ media: 'print' });
    assert.ok(await page.locator('.dlux-ribbon-header h1').evaluate((one) => one.getBoundingClientRect().height) > 15, 'on paper');
    await prefer(page, { language: 'en' });
  }));
}

async function tour(page) {
  await page.evaluate(() => document.querySelector('[data-dlux-start-tour]').click());
  await page.waitForSelector('.driver-popover-title');
  const titles = [];
  const total = Number((await page.textContent('#tut-progress')).trim().split(' ').at(-1));
  for (let i = 1; i <= total; i += 1) {
    // The step's text follows its number.
    await page.waitForFunction(([n, last]) => document.querySelector('#tut-progress').textContent.trim().startsWith(`${n} `)
      && ![null, undefined, last].includes(document.querySelector('.driver-popover-title')?.textContent.trim()), [i, titles.at(-1)]);
    titles.push((await page.textContent('.driver-popover-title')).trim());
    if (i < total) await page.click('#tut-next');
  }
  await page.click('#tut-skip');
  return titles;
}

test('the tour knows the menu, the tabs and each page, and the log shows its categories', () => withPage({}, async (page) => {
  for (const [address, expected] of [
    [OVERVIEW, ['Needs attention', 'Pinned', 'Sign-ins', 'Your Totals']], ['/accounts/profile/', ['Account', 'Personal Information']],
    ['/accounts/profile/?section=security', ['Account', 'Security Settings (2FA)']], ['/sys/options/', ['Preferences', 'Admin Panel']],
    ['/sys/logs/', ['Log Categories']],
  ]) {
    await open(page, address);
    const titles = await tour(page);
    for (const title of ['User Menu', 'Your Pages', ...expected]) assert.ok(titles.includes(title), `${address}: ${title} in ${titles.join(' | ')}`);
    assert.ok(!titles.includes('Titlebar Buttons'));
    assert.equal(new Set(titles).size, titles.length, titles.join(' | '));
  }
}));

test('a site with the shortcuts as titlebar buttons keeps them, and the tour says so', async () => {
  try {
    for (const layout of ['scattered', 'grouped']) {
      store({ titlebar: { user_hub_style: 'titlebar_actions', actions_layout: layout } });
      await withPage({}, async (page) => {
        await open(page, '/accounts/profile/');
        assert.equal(await page.locator(CARD).count(), 0);
        if (layout === 'grouped') await page.click('[data-dlux-titlebar-rail-toggle]');
        const keys = await page.$$eval('[data-titlebar-action-key]', (all) => all
          .filter((one) => one.checkVisibility({ visibilityProperty: true })).map((one) => one.dataset.titlebarActionKey));
        for (const key of ['profile', 'help', 'users', 'activity', 'reports', 'sections', 'settings', 'auth']) assert.ok(keys.includes(key), `${layout}: ${key} in ${keys}`);
        await page.locator('[data-titlebar-action-key="settings"]').click();
        await page.waitForURL(`**${OVERVIEW}`);
        await page.waitForLoadState('networkidle');
        await page.keyboard.press('Control+u');
        await page.waitForURL('**/sys/users/');
        await open(page, OVERVIEW);
        const titles = await tour(page);
        assert.ok(titles.includes('Titlebar Buttons') && titles.includes('Your Pages') && !titles.includes('User Menu'), titles.join(' | '));
      });
    }
  } finally {
    store({ titlebar: { user_hub_style: 'dropdown', actions_layout: 'scattered' } });
  }
});

test('the shortcuts work in every keyboard layout, and leave the browser its own', () => withPage({}, async (page) => {
  await open(page, OVERVIEW);
  // Playwright's keyboard has no Arabic layout; the browser itself takes any letter for a key.
  const devtools = await page.context().newCDPSession(page);
  await page.evaluate(() => {
    window.addEventListener('click', (event) => {
      event.preventDefault();
      event.stopPropagation();
      window.followed = event.target.closest('a')?.pathname;
    }, true);
    window.addEventListener('keydown', (event) => { window.stopped = event.defaultPrevented; });
  });
  const press = async (key, code, modifiers) => {
    await page.evaluate(() => { document.activeElement?.blur(); window.followed = null; window.stopped = null; });
    const event = { key, code, modifiers, windowsVirtualKeyCode: code.charCodeAt(3) };
    await devtools.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...event });
    await devtools.send('Input.dispatchKeyEvent', { type: 'keyUp', ...event });
    return page.evaluate(() => ({ followed: window.followed, stopped: window.stopped, search: !!document.activeElement?.closest('[data-global-search]') }));
  };
  const [ALT, CTRL, META, SHIFT] = [1, 2, 4, 8];
  const home = await page.$eval('[data-titlebar-home]', (link) => link.pathname);
  const went = (followed) => ({ followed, stopped: true, search: false });
  const nothing = { followed: null, stopped: false, search: false };
  for (const [key, code, modifiers, expected] of [
    ['j', 'KeyJ', CTRL, went(OVERVIEW)], ['J', 'KeyJ', CTRL, went(OVERVIEW)],
    ['ت', 'KeyJ', CTRL, went(OVERVIEW)], ['ت', 'KeyJ', META, went(OVERVIEW)],
    ['ا', 'KeyH', CTRL, went(home)], ['ع', 'KeyU', CTRL, went('/sys/users/')],
    ['ن', 'KeyK', CTRL, { followed: null, stopped: true, search: true }],
    // Dvorak: the letter counts, not the place.
    ['h', 'KeyJ', CTRL, went(home)], [',', 'KeyW', CTRL, nothing],
    ['J', 'KeyJ', CTRL | SHIFT, nothing], ['ت', 'KeyJ', CTRL | ALT, nothing], ['ت', 'KeyJ', 0, nothing],
    ['ن', 'KeyK', CTRL | SHIFT, nothing],
  ]) assert.deepEqual(await press(key, code, modifiers), expected, `${key} on ${code} with ${modifiers}`);
}));

test('sign out is posted, and signs out', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, OVERVIEW);
    await openMenu(page);
    const [request] = await Promise.all([
      page.waitForRequest((one) => one.url().endsWith('/accounts/logout/')),
      page.click(`${CARD} form button`),
    ]);
    assert.equal(request.method(), 'POST');
    await page.waitForLoadState('networkidle');
    await open(page, OVERVIEW);
    assert.match(page.url(), /\/accounts\/login\//);
  } finally { await ctx.close(); }
});
