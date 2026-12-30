// The bar at the bottom of a phone's screen (dlux/bottom_bar/): its places, More, badges, and what
// gives way to it. The room a page keeps for it is measured in bottom_bar.test.mjs.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { prefer, phoneOf } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { CREDENTIALS } from './routes.mjs';

const HOME_BAR = 21; // What the bar of the home gesture takes, as in a site opened from the home screen.
const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.E2E_SHOTS;
const THEMES = ['light', 'dark', 'blue', 'gold', 'green', 'red', 'aether', 'gothic', 'mono', 'neon', 'prism', 'retro'];
const OPTIONS = '/sys/options/';
const USERS = '/sys/users/';
const LOGS = '/sys/logs/';
const BAR = '.dlux-bottom-bar__places';
const PLACE = '.dlux-bottom-bar__place';
const MORE = '[data-dlux-bottom-more-open]';
const SHEET = '#dluxBottomMore';
const FIVE = ['options_view', 'manage_users', 'reports_overview', 'user_activity_log', 'user_profile'];
const entry = (name, more = {}) => ({ kind: 'item', id: name, url_name: name, ...more });
const SIDEBAR = { entries: [
  entry('options_view'),
  { kind: 'group', id: 'e2e-people', labels: { en: 'People', ar: 'الأشخاص' }, icon: 'bi-people', items: [entry('manage_users'), entry('reports_overview')] },
  entry('user_activity_log'), entry('user_profile'), entry('system_backup_page'), entry('account_overview'),
] };

let server, browser, ctx;

/** Set the site up: the bar, the sidebar, and columns of System Settings. */
function site(bar = {}, sidebar = {}, more = {}) {
  execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import django, json, sys; django.setup()
from django.contrib.auth import get_user_model
from dlux.models import SystemSettings
bar, sidebar, more = json.loads(sys.argv[1])
s = SystemSettings.load()
s.bottom_bar_config = {'enabled': True, **bar}
s.sidebar_config = {**(s.sidebar_config or {}), 'enabled': True, 'audience': 'everyone', **sidebar}
s.layout_config = {**(s.layout_config or {}), 'footer_enabled': True, 'footer_text': 'Strip of the footer'}
for name, value in more.items():
    setattr(s, name, {**(getattr(s, name) or {}), **value} if isinstance(value, dict) else value)
s.save()
users = get_user_model()
if not users.objects.filter(username='plain').exists():
    person = users.objects.create_user(username='plain', email='plain@example.com', password=${JSON.stringify(CREDENTIALS.password)})
    person.profile.is_configured = True
    person.profile.save()`, JSON.stringify([bar, { ...SIDEBAR, ...sidebar }, more])],
  { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
}

before(async () => {
  server = await startServer({ sidebarFolder: true, manyLogs: 40, environment: { DLUX_E2E_INPLACE_PAGES: '1', DLUX_E2E_MENU_BADGES: '1' } });
  browser = await chromium.launch();
  ({ ctx } = await loggedInPage(browser));
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

async function onPhone(run, { width = 390, height = 780, address = OPTIONS, preferences = {}, badges = null, modes = [] } = {}) {
  const phone = await phoneOf(browser, ctx);
  try {
    if (badges) await phone.addCookies([{ name: 'e2e_badges', value: Object.entries(badges).map((one) => one.join('=')).join('|'), url: BASE }]);
    if (modes.length) await phone.addInitScript((list) => localStorage.setItem('accessibilityMode', JSON.stringify(list)), modes);
    const page = await phone.newPage();
    page.setDefaultTimeout(10000);
    await page.setViewportSize({ width, height });
    const errors = [];
    page.on('pageerror', (error) => errors.push(String(error)));
    page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
    await page.goto(BASE + LOGS, { waitUntil: 'load' });
    assert.equal(await prefer(page, { language: 'en', theme: 'light', ...preferences }), 200);
    await page.goto(BASE + address, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.e2eKept = true; });
    await run(page);
    assert.deepEqual(errors, []);
  } finally { await phone.close(); }
}

const visible = (page, selector) => page.locator(selector).isVisible();
const pagesIn = (page, selector) => page.$$eval(`${selector} a[href]`, (links) => links.map((link) => link.dataset.urlName || new URL(link.href).pathname));
const sheetOpen = (page, open) => page.waitForFunction(([selector, state]) => document.querySelector(selector).open === state, [SHEET, open]);
const kept = (page) => page.evaluate(() => window.e2eKept === true);
const shot = (page, name) => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

/** Places of equal width inside the screen, high enough for a finger, with nothing over them. */
const places = (page) => page.evaluate(([bar, place]) => {
  const at = document.querySelector(bar).getBoundingClientRect();
  return {
    bar: { left: at.left, right: Math.round(at.right - document.documentElement.getBoundingClientRect().right), bottom: Math.round(window.innerHeight - at.bottom), height: at.height },
    wide: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    list: Array.from(document.querySelectorAll(place), (element) => {
      const box = element.getBoundingClientRect();
      const label = element.querySelector('.dlux-bottom-bar__label').getBoundingClientRect();
      const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
      return { width: box.width, height: box.height, inside: label.left >= box.left - 1 && label.right <= box.right + 1 && label.height > 0, hit: element.contains(hit) };
    }),
  };
}, [BAR, PLACE]);

for (const language of ['en', 'ar']) {
  test(`the places are even and reachable from 320 to 767, and gone from 768 (${language})`, async () => {
    site({ places: 5 });
    await onPhone(async (page) => {
      for (const width of [320, 375, 767, 768, 1099, 1100]) {
        await page.setViewportSize({ width, height: 800 });
        await page.waitForTimeout(150);
        assert.equal(await visible(page, BAR), width < 768, `${width}`);
        assert.equal(await visible(page, '#sidebarToggle'), true);
        const room = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--dlux-bottom-bar').trim());
        assert.equal(room, width < 768 ? '3.5rem' : '0px');
        if (width >= 768) continue;
        const at = await places(page);
        assert.equal(at.list.length, 5);
        assert.equal(at.wide, false);
        assert.deepEqual([at.bar.left, at.bar.right, at.bar.bottom, Math.round(at.bar.height)], [0, 0, 0, 50]);
        for (const place of at.list) assert.ok(Math.abs(place.width - width / 5) < 1 && place.height >= 44 && place.inside && place.hit, `${width}: ${JSON.stringify(place)}`);
        await shot(page, `bar-${width}-${language}`);
      }
    }, { preferences: { language } });
  });

  test(`with large text the bar stays on the screen and More scrolls inside (${language})`, async () => {
    site({ mode: 'replace', places: 6 });
    for (const [width, height] of [[320, 568], [390, 780]]) {
      await onPhone(async (page) => {
        assert.equal(await page.evaluate(() => document.documentElement.classList.contains('accessibility-large-text')), true);
        const at = await places(page);
        assert.equal(at.bar.bottom, 0, JSON.stringify(at.bar));
        assert.ok(at.list.every((place) => place.hit && place.inside), JSON.stringify(at));
        await page.locator(MORE).tap();
        await sheetOpen(page, true);
        await page.waitForTimeout(300);
        const sheet = await page.evaluate((selector) => {
          const { top, bottom, left, right } = document.querySelector(selector).getBoundingClientRect();
          const wide = document.documentElement.getBoundingClientRect();
          const list = document.querySelector('.dlux-bottom-more__list');
          return { top, below: bottom - window.innerHeight, left, right: right - wide.right, slides: list.scrollWidth > list.clientWidth };
        }, SHEET);
        assert.ok(sheet.top > 30 && Math.abs(sheet.below) <= 1 && sheet.left >= 0 && sheet.right <= 1 && !sheet.slides, JSON.stringify(sheet));
        await shot(page, `large-text-${width}-${language}`);
      }, { width, height, modes: ['large-text'], preferences: { language } });
    }
  });
}

test('in its place the sidebar and its toggle are gone below 768, and More holds every other page of it', async () => {
  site({ mode: 'replace', source: 'own', entries: [{ url_name: 'manage_users', labels: { en: 'Staff', ar: 'الموظفون' } }, { url_name: 'user_activity_log' }] });
  await onPhone(async (page) => {
    assert.equal(await visible(page, '#sidebarToggle'), false);
    assert.equal(await visible(page, '#sidebar'), false);
    assert.deepEqual(await pagesIn(page, BAR), ['manage_users', 'user_activity_log']);
    await page.locator(MORE).tap();
    await sheetOpen(page, true);
    const reachable = [...await pagesIn(page, BAR), ...await pagesIn(page, SHEET)];
    for (const name of await pagesIn(page, '#sidebar .sidebar-tree-root')) assert.ok(reachable.includes(name), name);
    assert.deepEqual(await page.$$eval(`${SHEET} h3`, (all) => all.map((one) => one.textContent.trim())), ['People']);
    await page.waitForTimeout(250);
    await shot(page, 'more-en');
    await page.locator('[data-dlux-bottom-more-close]').tap();
    await sheetOpen(page, false);
    await page.setViewportSize({ width: 768, height: 800 });
    assert.equal(await visible(page, '#sidebarToggle'), true);
    await page.locator('#sidebarToggle').tap();
    assert.equal(await visible(page, '#sidebar'), true);
  });
  await onPhone(async (page) => {
    await page.locator(MORE).tap();
    await sheetOpen(page, true);
    await page.waitForTimeout(250);
    await shot(page, 'more-ar');
  }, { preferences: { language: 'ar' } });
});

test('More closes by Back, Escape, its button and a tap beside it, and leaves no step in the history', async () => {
  site({ mode: 'replace', places: 4 });
  await onPhone(async (page) => {
    const steps = () => page.evaluate(() => navigation.currentEntry.index);
    const start = await steps();
    const ways = {
      back: () => page.goBack(),
      escape: () => page.keyboard.press('Escape'),
      button: () => page.locator('[data-dlux-bottom-more-close]').tap(),
      beside: () => page.touchscreen.tap(195, 20),
    };
    for (const [way, close] of Object.entries(ways)) {
      await page.locator(MORE).tap();
      await sheetOpen(page, true);
      await page.waitForTimeout(150);
      assert.equal(await page.locator(MORE).getAttribute('aria-expanded'), 'true');
      assert.equal(await steps(), start + 1, way);
      await close();
      await sheetOpen(page, false);
      await page.waitForTimeout(200);
      assert.equal(await steps(), start, way);
      assert.equal(await page.locator(MORE).getAttribute('aria-expanded'), 'false');
      assert.equal(await page.evaluate((selector) => document.activeElement.matches(selector), MORE), true, `${way}: the focus is back on More`);
    }
    assert.equal(await kept(page), true);
    // One thing at a time: the user menu gives way, and a wider window ends the sheet.
    await page.locator('#dlux-user-dropdown-trigger').tap();
    await page.waitForSelector('#dlux-user-dropdown-card.show');
    await page.locator(MORE).tap();
    await sheetOpen(page, true);
    assert.equal(await page.locator('#dlux-user-dropdown-card.show').count(), 0);
    await page.setViewportSize({ width: 800, height: 780 });
    await sheetOpen(page, false);
  });
});

test('pages switch in place from the bar and from More, and one entry is marked in each menu', async () => {
  site({ mode: 'replace', source: 'own', entries: ['options_view', 'manage_users', 'user_activity_log'].map((url_name) => ({ url_name })) });
  await onPhone(async (page) => {
    const marked = () => page.evaluate(() => ({
      bar: Array.from(document.querySelectorAll('.dlux-bottom-bar__places a.active'), (link) => link.dataset.urlName),
      current: Array.from(document.querySelectorAll('.dlux-bottom-bar a[aria-current]'), (link) => link.dataset.urlName),
      more: Array.from(document.querySelectorAll('#dluxBottomMore a.active'), (link) => link.dataset.urlName),
      open: getComputedStyle(document.querySelector('.dlux-bottom-bar__more')).fontWeight === '800',
    }));
    assert.deepEqual(await marked(), { bar: ['options_view'], current: ['options_view'], more: [], open: false });
    await page.locator(`${BAR} [data-url-name="manage_users"]`).tap();
    await page.waitForURL(BASE + USERS);
    await page.waitForLoadState('networkidle');
    assert.equal(await kept(page), true, 'switched in place');
    assert.deepEqual(await marked(), { bar: ['manage_users'], current: ['manage_users'], more: [], open: false });
    const before = await page.evaluate(() => navigation.currentEntry.index);
    await page.locator(MORE).tap();
    await sheetOpen(page, true);
    await page.locator(`${SHEET} [data-url-name="account_overview"]`).tap();
    await page.waitForURL(`${BASE}/accounts/overview/`);
    await sheetOpen(page, false);
    await page.waitForTimeout(200);
    assert.equal(await kept(page), true, 'switched in place');
    assert.equal(await page.evaluate(() => navigation.currentEntry.index), before + 1, 'one step');
    assert.deepEqual(await marked(), { bar: [], current: ['account_overview'], more: ['account_overview'], open: true });
    assert.equal(await page.evaluate(() => document.activeElement.id), 'mainContent');
    await page.goBack();
    await page.waitForURL(BASE + USERS);
    await page.waitForFunction(() => document.querySelector('.dlux-bottom-bar__places a.active')?.dataset.urlName === 'manage_users');
    assert.equal(await kept(page), true);
  });
});

test('a badge is a number or a dot with a spoken text, in the bar, in More and in the sidebar', async () => {
  site({ source: 'own', places: 4, entries: FIVE.map((url_name) => ({ url_name })) });
  const badge = (page, link) => page.evaluate((selector) => {
    const slot = document.querySelector(selector)?.querySelector('.dlux-menu-badge');
    return slot && [slot.children[0]?.textContent ?? null, slot.children[1]?.textContent ?? null, slot.getClientRects().length > 0];
  }, link);
  const bar = (name) => `.dlux-bottom-bar a[data-url-name="${name}"]`;
  const side = (name) => `#sidebar a[data-url-name="${name}"]`;
  await onPhone(async (page) => {
    assert.deepEqual(await badge(page, bar('manage_users')), ['3', '3 people wait', true]);
    assert.deepEqual((await badge(page, side('manage_users'))).slice(0, 2), ['3', '3 people wait']);
    assert.deepEqual((await badge(page, side('reports_overview'))).slice(0, 2), ['', 'New']);
    assert.deepEqual((await badge(page, '#sidebar .sidebar-folder-button')).slice(0, 2), ['3', '3 new']);
    assert.equal(await badge(page, bar('options_view')), null, 'no slot where nothing is registered');
    assert.match(await page.locator(bar('manage_users')).ariaSnapshot(), /link "User Management 3 people wait"/);
    await shot(page, 'badges');
    // More: nothing in it has a badge, then a script says that something has.
    const dot = () => page.locator('.dlux-bottom-bar__mark .dlux-sidebar-notification-badge').isVisible();
    assert.equal(await dot(), false);
    await page.evaluate(() => window.DluxMenu.setBadge('user_activity_log', true, 'Fresh entries'));
    assert.deepEqual((await badge(page, `${SHEET} a[data-url-name="user_activity_log"]`)).slice(0, 2), ['', 'Fresh entries']);
    assert.equal(await dot(), true);
    assert.match(await page.locator(MORE).ariaSnapshot(), /button "New More"/);
    await page.evaluate(() => { window.DluxMenu.setBadge('user_activity_log', 0); window.DluxMenu.setBadge('manage_users', 120); });
    assert.equal(await dot(), false);
    assert.deepEqual(await badge(page, bar('manage_users')), ['99+', '120 people wait', true]);
    assert.deepEqual((await badge(page, '#sidebar .sidebar-folder-button')).slice(0, 2), ['99+', '120 new']);
    // The next page in place brings the server's number.
    await page.locator(bar('manage_users')).tap();
    await page.waitForURL(BASE + USERS);
    await page.waitForFunction((selector) => document.querySelector(selector).querySelector('.dlux-menu-badge').children[0]?.textContent === '3', bar('manage_users'));
    assert.equal(await kept(page), true);
    await page.evaluate(() => ['manage_users', 'reports_overview'].forEach((name) => window.DluxMenu.setBadge(name, 0)));
    assert.deepEqual(await badge(page, '#sidebar .sidebar-folder-button'), [null, null, false]);
  }, { badges: { manage_users: 3, reports_overview: true } });
  await onPhone(async (page) => {
    await page.locator('#sidebarToggle').tap();
    await page.waitForTimeout(300);
    await shot(page, 'badges-sidebar-ar');
  }, { badges: { manage_users: 3, reports_overview: true }, preferences: { language: 'ar' } });
});

test('the strip of the footer is at the end of the page, and a short page does not scroll', async () => {
  site({});
  await onPhone(async (page) => {
    const strip = await page.evaluate(async () => {
      window.scrollTo(0, 99999);
      await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
      const footer = document.querySelector('.dlux-footer').getBoundingClientRect();
      const main = document.getElementById('mainContent').getBoundingClientRect();
      const bar = document.querySelector('.dlux-bottom-bar__places').getBoundingClientRect();
      return { position: getComputedStyle(document.querySelector('.dlux-footer')).position, underPage: Math.round(footer.top - main.bottom), overBar: Math.round(bar.top - footer.bottom) || 0 };
    });
    assert.deepEqual(strip, { position: 'static', underPage: 0, overBar: 0 });
    await page.evaluate(() => document.getElementById('mainContent').replaceChildren('Short'));
    const rest = await page.evaluate(() => [document.scrollingElement.scrollHeight - window.innerHeight,
      Math.round(document.querySelector('.dlux-bottom-bar__places').getBoundingClientRect().top - document.querySelector('.dlux-footer').getBoundingClientRect().bottom)]);
    assert.ok(Math.abs(rest[0]) <= 1 && Math.abs(rest[1]) <= 1, `${rest}`);
    await page.setViewportSize({ width: 768, height: 800 });
    assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.dlux-footer')).position), 'fixed');
  }, { address: LOGS });
});

test('a keyboard that makes the page shorter hides the bar while somebody types', async () => {
  site({});
  await onPhone(async (page) => {
    const field = page.locator('#mainContent input[type="search"], #mainContent input[type="text"]').first();
    await field.focus();
    await page.setViewportSize({ width: 390, height: 440 });
    await page.waitForFunction(() => document.documentElement.hasAttribute('data-dlux-keyboard'));
    assert.equal(await visible(page, BAR), false);
    assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--dlux-bottom-bar').trim()), '0px');
    await page.setViewportSize({ width: 390, height: 780 });
    await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-keyboard'));
    assert.equal(await visible(page, BAR), true);
    // A keyboard that lies over the page leaves the bar under it. A smaller window without typing changes nothing.
    await page.evaluate(() => document.activeElement.blur());
    await page.setViewportSize({ width: 390, height: 440 });
    await page.waitForTimeout(150);
    assert.equal(await visible(page, BAR), true);
  }, { address: LOGS });
});

test('it is not printed, and the paper keeps the page as it was', async () => {
  site({ mode: 'replace' });
  await onPhone(async (page) => {
    await page.emulateMedia({ media: 'print' });
    assert.equal(await visible(page, BAR), false);
    assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--dlux-bottom-bar').trim()), '0px');
    assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.dlux-footer')).position), 'fixed');
  }, { width: 700 });
});

test('a visitor and a person who may open none of its pages have no bar, and the second keeps the sidebar', async () => {
  site({ mode: 'replace', source: 'own', entries: [{ url_name: 'manage_users' }, { url_name: 'system_backup_page' }] });
  const plain = await browser.newContext({ viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true });
  try {
    const page = await plain.newPage();
    await page.goto(`${BASE}/accounts/login/`, { waitUntil: 'networkidle' });
    assert.equal(await page.locator('.dlux-bottom-bar').count(), 0);
    assert.equal(await page.locator('link[href*="bottom_bar"], script[src*="bottom_bar"]').count(), 0);
    await page.fill('input[name="username"]', 'plain');
    await page.fill('input[name="password"]', CREDENTIALS.password);
    await Promise.all([page.waitForURL((url) => !url.pathname.includes('login')), page.click('button[type="submit"]')]);
    await page.goto(BASE + OPTIONS, { waitUntil: 'networkidle' });
    assert.equal(await page.locator('.dlux-bottom-bar').count(), 0);
    assert.equal((await page.content()).includes('system_backup_page'), false);
    await page.locator('#sidebarToggle').tap();
    assert.equal(await visible(page, '#sidebar a[data-url-name="user_profile"]'), true);
    site({ mode: 'replace', source: 'own', entries: [{ url_name: 'manage_users' }, { url_name: 'user_profile' }] });
    await page.goto(BASE + OPTIONS, { waitUntil: 'networkidle' });
    assert.deepEqual(await pagesIn(page, BAR), ['user_profile']);
    assert.equal(await page.locator('.dlux-bottom-bar').innerHTML().then((html) => /manage_users|backup/.test(html)), false);
    assert.equal(await visible(page, '#sidebarToggle'), false);
  } finally { await plain.close(); }
});

test('with two themes and the switch in the sidebar, Options keeps its theme card where the bar replaces the sidebar', async () => {
  const two = { allowed_themes: ['light', 'dark'], theme_picker_location: 'sidebar_toolbar' };
  const card = (page) => page.evaluate(() => !!document.querySelector('#mainContent [data-theme="dark"], #mainContent [data-dlux-theme-option], #mainContent .dlux-theme-choice'));
  site({ mode: 'beside' }, {}, two);
  await onPhone(async (page) => assert.equal(await card(page), false));
  site({ mode: 'replace' }, {}, two);
  await onPhone(async (page) => assert.equal(await card(page), true));
  site({}, {}, { allowed_themes: THEMES });
});

test('the tour shows the bar, and not the toggle that gave way', async () => {
  site({ mode: 'replace' });
  await onPhone(async (page) => {
    await page.evaluate(() => document.querySelector('[data-dlux-start-tour]').click());
    await page.waitForSelector('.driver-active-element');
    assert.equal(await page.evaluate((selector) => document.querySelector('.driver-active-element').matches(selector), BAR), true);
    await page.waitForTimeout(500);
    await shot(page, 'tour');
    await page.locator('#tut-skip').click();
  });
});

/** Bar and sheet whose own ground lets the page behind them show through. */
const seeThrough = (page) => page.evaluate((all) => all.filter((selector) => {
  const { backgroundColor, opacity } = getComputedStyle(document.querySelector(selector));
  return !/^rgb\(/.test(backgroundColor) || opacity !== '1';
}), [BAR, SHEET]);

test('one badge on a folder, for its own page, its pages and what is unread', async () => {
  site({ mode: 'beside' }, { entries: [{ kind: 'group', id: 'e2e-staff', url_name: 'manage_users', labels: { en: 'Staff' }, icon: 'bi-people',
    items: [entry('reports_overview'), entry('user_activity_log'), entry('account_overview')] }] });
  await onPhone(async (page) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    let unread = 5;
    await page.route(/\/sys\/api\/notifications\/(\?.*)?$/, (route) => (route.request().method() === 'GET'
      ? route.fulfill({ json: { items: [], unread_count: 0, unread_level: 'info', section_counts: { 'dlux.activitylog': unread } } }) : route.continue()));
    const learn = async (count) => {
      unread = count;
      const bell = page.locator('[data-dlux-notifications-toggle]:visible').first();
      if (await page.locator('[data-dlux-notifications-panel]:visible').count()) await bell.click();
      const answer = page.waitForResponse(/\/sys\/api\/notifications\//);
      await bell.click();
      await (await answer).finished();
      await page.waitForTimeout(150);
    };
    const folder = () => page.evaluate(() => Array.from(document.querySelectorAll('#sidebar .sidebar-folder-button .dlux-sidebar-notification-badge'))
      .filter((mark) => mark.getClientRects().length).map((mark) => mark.textContent));
    const set = (name, value) => page.evaluate(([one, shown]) => window.DluxMenu.setBadge(one, shown), [name, value]);
    assert.deepEqual(await folder(), ['7'], 'its own page and one in it');
    const link = page.locator('#sidebar .group-url-btn');
    assert.match(await link.ariaSnapshot(), /link "Staff 4 people wait"/);
    assert.equal(await link.locator('[data-dlux-menu-badge-value]').isVisible(), false);
    await learn(5);
    assert.deepEqual(await folder(), ['12']);
    await shot(page, 'badges-folder');
    await set('manage_users', 1);
    assert.deepEqual(await folder(), ['9']);
    await set('manage_users', 0);
    await set('reports_overview', 0);
    assert.deepEqual(await folder(), ['5'], 'the unread ones alone');
    await set('account_overview', true);
    assert.deepEqual(await folder(), ['5']);
    await set('user_activity_log', 2);
    assert.deepEqual(await folder(), ['2'], 'in place of its unread ones');
    await learn(6);
    assert.deepEqual(await folder(), ['2']);
    await set('user_activity_log', 0);
    assert.deepEqual(await folder(), [''], 'a dot is left');
    await set('account_overview', 0);
    assert.deepEqual(await folder(), []);
  }, { badges: { manage_users: 4, reports_overview: 3 } });
});

for (const contrast of [false, true]) {
  test(`its texts are readable and nothing shows through it in all 12 themes${contrast ? ' with high contrast' : ''}`, async () => {
    site({ mode: 'replace', source: 'own', places: 4, entries: FIVE.map((url_name) => ({ url_name })) }, {}, { allowed_themes: THEMES });
    const faint = {};
    const thin = {};
    for (const theme of THEMES) {
      await onPhone(async (page) => {
        assert.equal(await page.evaluate((name) => document.documentElement.classList.contains(`theme-${name}`), theme), true, theme);
        Object.assign(faint, Object.fromEntries(Object.entries(await page.evaluate(faintText, BAR)).map(([key, value]) => [`${theme} bar ${key}`, value])));
        await shot(page, `${contrast ? 'contrast' : 'theme'}-${theme}`);
        await page.locator(MORE).tap();
        await sheetOpen(page, true);
        await page.waitForTimeout(250);
        Object.assign(faint, Object.fromEntries(Object.entries(await page.evaluate(faintText, SHEET)).map(([key, value]) => [`${theme} more ${key}`, value])));
        thin[theme] = await seeThrough(page);
        await shot(page, `${contrast ? 'contrast' : 'theme'}-${theme}-more`);
      }, { badges: { manage_users: 3, reports_overview: true }, address: USERS, modes: contrast ? ['high-contrast'] : [], preferences: { theme } });
    }
    assert.deepEqual(faint, {});
    assert.deepEqual(thin, Object.fromEntries(THEMES.map((theme) => [theme, []])));
  });
}

test('opened from the home screen, bar and sheet keep clear of the home gesture', async () => {
  site({ mode: 'replace', places: 4 });
  await onPhone(async (page) => {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets: { bottom: HOME_BAR } });
    await page.waitForTimeout(100);
    const at = await places(page);
    assert.deepEqual([at.bar.bottom, Math.round(at.bar.height)], [0, 50 + HOME_BAR]);
    assert.ok(await page.evaluate((selector) => Array.from(document.querySelectorAll(selector))
      .every((one) => window.innerHeight - one.getBoundingClientRect().bottom >= 21), PLACE));
    await page.locator(MORE).tap();
    await sheetOpen(page, true);
    assert.ok(await page.evaluate(() => parseFloat(getComputedStyle(document.querySelector('.dlux-bottom-more__list')).paddingBottom)) > 10 + HOME_BAR);
  });
});

test('the warning before an idle sign-out is not under the sheet', async () => {
  const idle = (on) => ({ auth_config: { inactivity_timeout_enabled: on, inactivity_timeout_minutes: 1 } });
  site({ mode: 'replace', places: 4 }, {}, idle(true));
  try {
    await onPhone(async (page) => {
      await page.clock.install();
      await page.reload({ waitUntil: 'load' });
      await page.locator(MORE).tap();
      await page.waitForSelector(`${SHEET}[open]`);
      await page.clock.runFor(35000);
      await page.waitForSelector('.dlux-idle-modal--open');
      assert.equal(await page.locator(`${SHEET}[open]`).count(), 0);
      const stay = page.locator('.dlux-idle-modal .btn-primary');
      await stay.tap();
      await page.waitForSelector('.dlux-idle-modal--open', { state: 'detached' });
      assert.equal(new URL(page.url()).pathname, OPTIONS);
    });
  } finally { site({}, {}, idle(false)); }
});

test('the way to Sections is in the user menu, and More does not repeat it', async () => {
  const sections = '/sys/sections/';
  site({ mode: 'replace', source: 'own', entries: [{ url_name: 'options_view' }] },
    { show_toolbar: true, entries: [...SIDEBAR.entries, { kind: 'item', id: 'root', label: 'Root', url: '/sys/' }] });
  await onPhone(async (page) => {
    const marked = () => page.$$eval('.dlux-bottom-bar [aria-current]', (links) => links.map((link) => new URL(link.href).pathname));
    const inMore = await page.$$eval(`${SHEET} a`, (links) => links.map((link) => new URL(link.href).pathname));
    assert.ok(inMore.includes('/sys/') && !inMore.includes(sections), inMore.join(' '));
    // The nearest page above the open one, as for every page that the bar does not have.
    assert.deepEqual(await marked(), ['/sys/']);
    await page.locator('#dlux-user-dropdown-trigger').tap();
    await page.waitForSelector('#dlux-user-dropdown-card.show [data-dlux-sections-link]');
  }, { address: sections });
});

test('DLUX_PHONE_PAGE_SCROLL = False: the box ends above the bar and the strip of the footer is not shown', async () => {
  await server.stop();
  server = await startServer({ sidebarFolder: true, manyLogs: 40, environment: { DLUX_E2E_PHONE_BOX: '1' } });
  await ctx.close();
  ({ ctx } = await loggedInPage(browser));
  site({ mode: 'replace' });
  await onPhone(async (page) => {
    const at = await page.evaluate(() => ({
      box: Math.round(document.getElementById('mainContent').getBoundingClientRect().bottom),
      bar: Math.round(document.querySelector('.dlux-bottom-bar__places').getBoundingClientRect().top),
      strip: getComputedStyle(document.querySelector('.dlux-footer')).display,
      page: document.scrollingElement.scrollHeight - window.innerHeight,
    }));
    assert.deepEqual(at, { box: 730, bar: 730, strip: 'none', page: 0 });
    await page.locator(MORE).tap();
    await sheetOpen(page, true);
    await page.goBack();
    await sheetOpen(page, false);
  }, { address: LOGS });
});
