// What lies over the page on a phone (base/js/phone_overlays.js): one at a time, Back closes
// it, and the page is then on the history step it was on before. The step of the menu stays
// ahead of it, in the place of what Forward could reach. `window.e2eKept` is lost with a load.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf } from './drag.mjs';

const OPTIONS = '/sys/options/';
const REPORTS = '/sys/reports/';
const LOGS = '/sys/logs/';
const OVERVIEW = '/accounts/overview/';
let server, browser, ctx;

before(async () => {
  server = await startServer({ sidebarFolder: true, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  ({ ctx } = await loggedInPage(browser));
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

const SIDEBAR = { opens: '#sidebarToggle', shown: '#sidebar:not(.collapsed)' };
const HUB = { opens: '#dlux-user-dropdown-trigger', shown: '#dlux-user-dropdown-card.show' };
const RAIL = { opens: '[data-dlux-titlebar-rail-toggle]', shown: '#dlux-titlebar-rail.show, .dlux-user-hub-rail.show, [data-dlux-titlebar-rail].show' };
const BELL = { opens: '[data-dlux-notifications-toggle]', shown: '[data-dlux-notifications-panel]:not([hidden])' };

const shown = (page, what) => page.evaluate((selector) => !!document.querySelector(selector), what.shown);
const quiet = (page) => page.waitForTimeout(120);
const where = (page) => page.evaluate(() => ({
  steps: navigation.entries().map((entry) => new URL(entry.url).pathname), at: navigation.currentEntry.index,
}));
const kept = (page) => page.evaluate(() => window.e2eKept === true);

async function open(page, what) {
  await page.locator(what.opens).tap();
  await page.waitForFunction((selector) => !!document.querySelector(selector), what.shown);
  await quiet(page);
}

async function closed(page, ...all) {
  await page.waitForFunction((selectors) => selectors.every((one) => !document.querySelector(one)), all.map((one) => one.shown));
  await quiet(page);
}

/** On Options, with one page of the site before it. */
async function onPhone(run, { width = 390, height = 780, address = OPTIONS } = {}) {
  const phone = await phoneOf(browser, ctx);
  try {
    const page = await phone.newPage();
    await page.setViewportSize({ width, height });
    const errors = [];
    page.on('pageerror', (error) => errors.push(String(error)));
    page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
    await page.goto(BASE + LOGS, { waitUntil: 'networkidle' });
    await page.goto(BASE + address, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.e2eKept = true; });
    await run(page, await where(page));
    assert.deepEqual(errors, []);
  } finally { await phone.close(); }
}

for (const [name, chain] of [['the sidebar', [SIDEBAR]], ['the user menu', [HUB]], ['the titlebar buttons', [RAIL]],
  ['the notifications in the titlebar buttons', [RAIL, BELL]]]) {
  test(`Back closes ${name} and stays on the page, and the next Back leaves it`, () => onPhone(async (page, start) => {
    for (const what of chain) await open(page, what);
    const over = await where(page);
    assert.equal(over.at, start.at + 1, 'one step for all that is open');
    await page.goBack();
    await closed(page, ...chain);
    assert.equal(await kept(page), true);
    assert.equal((await where(page)).at, start.at);
    await page.goBack({ waitUntil: 'networkidle' });
    assert.equal(new URL(page.url()).pathname, LOGS);
  }));

  test(`closed another way, ${name} leaves no step behind`, () => onPhone(async (page, start) => {
    const ways = {
      outside: () => page.touchscreen.tap(380, 770),
      again: () => page.locator(chain[0].opens).tap(),
      escape: () => page.keyboard.press('Escape'),
    };
    for (const [way, close] of Object.entries(ways)) {
      for (const what of chain) await open(page, what);
      await close();
      await closed(page, ...chain);
      assert.equal((await where(page)).at, start.at, way);
      assert.equal(await kept(page), true, way);
    }
    await page.goBack({ waitUntil: 'networkidle' });
    assert.equal(new URL(page.url()).pathname, LOGS);
  }));
}

test('opening one closes the other, with one step for both', () => onPhone(async (page, start) => {
  const all = [SIDEBAR, HUB, RAIL];
  for (const [from, to] of [[SIDEBAR, HUB], [HUB, RAIL], [RAIL, SIDEBAR], [SIDEBAR, RAIL], [RAIL, HUB], [HUB, SIDEBAR]]) {
    await open(page, from);
    await open(page, to);
    for (const what of all) assert.equal(await shown(page, what), what === to, JSON.stringify([from, to, what]));
    assert.equal((await where(page)).at, start.at + 1);
    await page.goBack();
    await closed(page, ...all);
    assert.equal((await where(page)).at, start.at);
  }
}));

test('the focus goes back to the button after Escape and after Back', () => onPhone(async (page) => {
  for (const [what, inside] of [[SIDEBAR, '#sidebar a[href]'], [HUB, '#dlux-user-dropdown-card a']]) {
    for (const close of [() => page.keyboard.press('Escape'), () => page.goBack()]) {
      await open(page, what);
      await page.locator(inside).first().focus();
      await close();
      await closed(page, what);
      assert.equal(await page.evaluate((selector) => document.activeElement?.matches(selector), what.opens), true, what.opens);
    }
  }
}));

test('the hint of the button goes with the tap and does not come back with the focus; the keyboard still gets it', () => onPhone(async (page) => {
  const hint = async () => { await page.waitForTimeout(300); return page.locator('.dlux-tooltip.show').count(); };
  await open(page, RAIL);
  assert.equal(await hint(), 0, 'after the tap');
  await page.goBack();
  await closed(page, RAIL);
  assert.equal(await page.evaluate((selector) => document.activeElement.matches(selector), RAIL.opens), true);
  assert.equal(await hint(), 0, 'after Back');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Shift+Tab');
  assert.equal(await hint(), 1);
}));

test('a link to a page shown in place takes the step of the menu', () => onPhone(async (page, start) => {
  await open(page, HUB);
  await page.locator('#dlux-user-dropdown-card [data-dlux-options-link]').tap();
  await page.waitForURL((url) => url.pathname === OVERVIEW);
  await page.waitForLoadState('networkidle');
  await closed(page, HUB);
  assert.equal(await kept(page), true);
  const now = await where(page);
  assert.deepEqual([now.steps, now.at], [[...start.steps, OVERVIEW], start.at + 1]);
  await page.goBack();
  await page.waitForURL((url) => url.pathname === OPTIONS);
  assert.equal((await where(page)).at, start.at);
}));

test('a link that loads its page takes the step of the menu too', () => onPhone(async (page, start) => {
  await open(page, SIDEBAR);
  await page.evaluate(() => {
    const link = document.createElement('a');
    link.id = 'e2eLink';
    link.href = '/sys/logs/?tab=system';
    link.textContent = 'x';
    document.querySelector('#sidebar .sidebar-items-wrapper').prepend(link);
  });
  await page.evaluate(() => document.getElementById('e2eLink').click());
  await page.waitForURL((url) => url.pathname === LOGS);
  await page.waitForLoadState('networkidle');
  await quiet(page);
  const now = await where(page);
  assert.deepEqual([now.steps, now.at], [[...start.steps, LOGS], start.at + 1]);
  await page.goBack({ waitUntil: 'networkidle' });
  assert.equal(new URL(page.url()).pathname, OPTIONS);
  assert.equal((await where(page)).at, start.at);
}));

test('the tap that closes the menu may follow a link of the page', () => onPhone(async (page, start) => {
  await page.evaluate(() => {
    const link = document.createElement('a');
    link.id = 'e2eLink';
    link.href = '/sys/logs/?tab=system';
    link.textContent = 'a link of the page';
    link.className = 'position-fixed bottom-0 end-0 p-4 bg-body z-3';
    document.getElementById('mainContent').append(link);
  });
  await open(page, SIDEBAR);
  await page.locator('#e2eLink').tap();
  await page.waitForURL((url) => url.pathname === LOGS);
  await page.waitForLoadState('networkidle');
  await quiet(page);
  assert.deepEqual((await where(page)).steps, [...start.steps, LOGS]);
}));

test('signing out from the user menu leaves no step of the menu', () => onPhone(async (page, start) => {
  const cookies = await page.context().cookies();
  await page.route('**/accounts/logout/', (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<title>out</title>' }));
  await open(page, HUB);
  await page.locator('#dlux-user-dropdown-card form button').tap();
  await page.waitForFunction(() => document.title === 'out');
  const now = await where(page);
  assert.deepEqual([now.steps, now.at], [[...start.steps, '/accounts/logout/'], start.at + 1]);
  assert.ok(cookies.length);
}));

test('a file from a menu, and a step left over, cost no press of Back', () => onPhone(async (page) => {
  await page.route('**/e2e-file', (route) => route.fulfill({
    status: 200, headers: { 'Content-Type': 'text/plain', 'Content-Disposition': 'attachment; filename="a.txt"' }, body: 'x' }));
  await open(page, HUB);
  const download = page.waitForEvent('download');
  await page.evaluate(() => {
    const link = Object.assign(document.createElement('a'), { href: '/e2e-file', textContent: 'x' });
    document.getElementById('dlux-user-dropdown-card').append(link);
    link.click();
  });
  await download;
  await page.keyboard.press('Escape');
  await closed(page, HUB);
  await page.goBack({ waitUntil: 'networkidle' });
  await page.waitForURL((url) => url.pathname === LOGS);
}));

test('a page opened by a script over the menu: Back passes the step left under it', () => onPhone(async (page, start) => {
  await open(page, SIDEBAR);
  await page.evaluate(() => { window.location.assign('/sys/logs/?tab=system'); });
  await page.waitForURL((url) => url.pathname === LOGS);
  await page.waitForLoadState('networkidle');
  await page.goBack({ waitUntil: 'networkidle' });
  await page.waitForFunction((at) => navigation.currentEntry.index === at, start.at);
  assert.equal(new URL(page.url()).pathname, OPTIONS);
  assert.equal(await shown(page, SIDEBAR), false);
  await page.goBack({ waitUntil: 'networkidle' });
  assert.equal(new URL(page.url()).pathname, LOGS);
}));

test('opening a menu takes away what Forward could reach', () => onPhone(async (page, start) => {
  await page.goBack({ waitUntil: 'networkidle' });
  assert.deepEqual(await where(page), { steps: start.steps, at: start.at - 1 });
  await open(page, SIDEBAR);
  await page.keyboard.press('Escape');
  await closed(page, SIDEBAR);
  assert.deepEqual(await where(page), { steps: [...start.steps.slice(0, -1), LOGS], at: start.at - 1 });
}));

test('a reload with the menu open, and Forward onto its step', () => onPhone(async (page, start) => {
  await open(page, SIDEBAR);
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForFunction((at) => navigation.currentEntry.index === at, start.at);
  assert.equal(await shown(page, SIDEBAR), false);
  await page.evaluate(() => { window.e2eKept = true; });
  await open(page, HUB);
  await page.goBack();
  await closed(page, HUB);
  await page.goForward();
  await quiet(page);
  await page.waitForFunction((at) => navigation.currentEntry.index === at, start.at);
  assert.equal(await kept(page), true);
  assert.equal(await shown(page, HUB), false);
}));

test('a window opened from a menu closes it first and gives the focus back to its button', () => onPhone(async (page, start) => {
  await open(page, HUB);
  await page.evaluate(() => {
    const button = Object.assign(document.createElement('button'), { type: 'button', id: 'e2eOpens', textContent: 'x' });
    button.dataset.bsToggle = 'modal';
    button.dataset.bsTarget = '#dluxConfirmModal';
    document.getElementById('dlux-user-dropdown-card').append(button);
  });
  await page.locator('#e2eOpens').tap();
  await page.waitForSelector('#dluxConfirmModal.show');
  await closed(page, HUB);
  assert.equal((await where(page)).at, start.at);
  await page.waitForTimeout(400);
  await page.evaluate(() => window.bootstrap.Modal.getInstance(document.getElementById('dluxConfirmModal')).hide());
  await page.waitForFunction((selector) => document.activeElement?.matches(selector), HUB.opens);

  await open(page, SIDEBAR);
  await page.evaluate(() => { document.body.append(Object.assign(document.createElement('dialog'), { id: 'e2eDialog' })); document.getElementById('e2eDialog').showModal(); });
  await closed(page, SIDEBAR);
  assert.equal((await where(page)).at, start.at);
}));

test('the page stays where it was scrolled to while the menu was open', () => onPhone(async (page) => {
  const top = () => page.evaluate(() => window.DluxDom.scroller().scrollTop);
  for (const close of [() => page.goBack(), () => page.keyboard.press('Escape')]) {
    await page.evaluate(() => { window.DluxDom.scroller().scrollTop = 40; });
    await quiet(page);
    await open(page, HUB);
    await page.evaluate(() => { window.DluxDom.scroller().scrollTop = 260; });
    await quiet(page);
    const before = await top();
    assert.ok(before > 100, 'the page is long enough');
    await close();
    await closed(page, HUB);
    await quiet(page);
    assert.equal(await top(), before);
    assert.equal(await page.evaluate(() => window.history.scrollRestoration), 'auto');
  }
}));

test('a listener of a project hears nothing of these steps, and its own state is kept', () => onPhone(async (page) => {
  await page.evaluate(() => {
    window.history.replaceState({ ...window.history.state, project: 7 }, '');
    window.e2ePops = 0;
    window.addEventListener('popstate', () => { window.e2ePops += 1; });
  });
  await open(page, SIDEBAR);
  assert.equal(await page.evaluate(() => window.history.state.project), 7);
  await page.goBack();
  await closed(page, SIDEBAR);
  await open(page, HUB);
  await page.keyboard.press('Escape');
  await closed(page, HUB);
  assert.deepEqual(await page.evaluate(() => [window.e2ePops, window.history.state.project, 'dluxOverlay' in window.history.state]), [0, 7, false]);
}));

test('the public modal, opened by the tap that closes the menu, keeps its own steps', () => onPhone(async (page, start) => {
  const dialog = '<dialog data-dlux-public-modal-dialog><h2 data-dlux-public-modal-heading></h2><button type="button" data-dlux-public-modal-close>x</button><div data-dlux-public-modal-content></div></dialog>';
  await page.route('**/e2e-item', (route) => route.fulfill({
    contentType: 'text/html', body: `<title>item</title><div data-dlux-public-modal-body><p id="e2eItem">item</p></div>${dialog}` }));
  await page.evaluate((markup) => new Promise((resolve) => {
    document.body.insertAdjacentHTML('beforeend', markup);
    document.getElementById('mainContent').insertAdjacentHTML('beforeend',
      '<a id="e2eLink" class="position-fixed bottom-0 end-0 p-4 bg-body z-3" href="/e2e-item" data-dlux-public-modal>item</a>');
    const known = document.querySelector('script[nonce][src*="/dlux/"]');
    const script = Object.assign(document.createElement('script'), { nonce: known.nonce, onload: resolve });
    script.src = `${known.src.split('/dlux/')[0]}/dlux/public/js/public_modal.js`;
    document.head.append(script);
  }), dialog);
  const shownItem = (open) => page.waitForFunction((wanted) => !!document.querySelector('dialog[open] #e2eItem') === wanted, open);
  for (const close of [() => page.goBack(), () => page.locator('[data-dlux-public-modal-close]').tap()]) {
    await open(page, SIDEBAR);
    await page.locator('#e2eLink').tap();
    await shownItem(true);
    await closed(page, SIDEBAR);
    assert.equal(new URL(page.url()).pathname, '/e2e-item');
    await close();
    await shownItem(false);
    await page.waitForFunction((at) => navigation.currentEntry.index === at, start.at);
    assert.equal(new URL(page.url()).pathname, OPTIONS);
    assert.equal(await kept(page), true);
  }
}));

test('a part of a project registers itself, and closes when the page is switched in place', () => onPhone(async (page, start) => {
  await page.evaluate(() => {
    const panel = Object.assign(document.createElement('div'), { id: 'e2ePanel', hidden: true });
    document.body.append(panel);
    window.e2eReasons = [];
    const overlay = window.DluxPhoneOverlays.register({
      element: panel, isOpen: () => !panel.hidden,
      close: (reason) => { window.e2eReasons.push(reason); panel.hidden = true; overlay.changed(); },
    });
    window.e2eShow = () => { panel.hidden = false; overlay.changed(); };
  });
  const PANEL = { shown: '#e2ePanel:not([hidden])' };
  await open(page, SIDEBAR);
  await page.evaluate(() => window.e2eShow());
  await closed(page, SIDEBAR);
  await page.evaluate((href) => {
    const link = Object.assign(document.createElement('a'), { href, textContent: 'x' });
    document.getElementById('mainContent').append(link);
    link.click();
  }, REPORTS);
  await page.waitForURL((url) => url.pathname === REPORTS);
  await page.waitForLoadState('networkidle');
  await closed(page, PANEL);
  await page.evaluate(() => window.e2eShow());
  await page.goBack();
  await closed(page, PANEL);
  assert.equal(new URL(page.url()).pathname, REPORTS);
  await page.evaluate(() => window.e2eShow());
  await open(page, HUB);
  await page.goBack();
  await closed(page, HUB);
  assert.deepEqual(await page.evaluate(() => window.e2eReasons), ['page', 'back', 'other']);
}));

test('in a window made wider meanwhile the menu stays, and Back leaves the page at once', () => onPhone(async (page) => {
  await open(page, HUB);
  await page.setViewportSize({ width: 1200, height: 800 });
  await quiet(page);
  assert.equal(await shown(page, HUB), true);
  await page.goBack({ waitUntil: 'networkidle' });
  await page.waitForURL((url) => url.pathname === LOGS);
}));

test('the tap that closes the menu may open a page by a script', () => onPhone(async (page) => {
  for (const opens of ['assign', 'later']) {
    await page.evaluate((how) => {
      document.getElementById('e2eRow')?.remove();
      const row = Object.assign(document.createElement('div'), { id: 'e2eRow', textContent: 'a row' });
      row.className = 'position-fixed bottom-0 end-0 p-4 bg-body z-3';
      row.addEventListener('click', () => {
        const go = () => { window.location.href = `/sys/logs/?by=${how}`; };
        if (how === 'later') window.setTimeout(go, 30);
        else go();
      });
      document.getElementById('mainContent').append(row);
    }, opens);
    await open(page, SIDEBAR);
    await page.locator('#e2eRow').tap();
    await page.waitForURL((url) => url.search === `?by=${opens}`);
    await page.waitForLoadState('networkidle');
    await page.goBack({ waitUntil: 'networkidle' });
    await page.waitForURL((url) => url.pathname === OPTIONS);
    await quiet(page);
  }
}));

/** A link with a script of its own, which may open a page (`opens`). */
const addLink = (page, { href = '#', into = '#mainContent', opens = '' } = {}) => page.evaluate((given) => {
  document.getElementById('e2eLink')?.remove();
  const link = Object.assign(document.createElement('a'), { id: 'e2eLink', textContent: 'a link of a script' });
  link.setAttribute('href', given.href);
  if (given.into === '#mainContent') link.className = 'position-fixed bottom-0 end-0 p-4 bg-body z-3';
  window.e2eClicks = 0;
  link.addEventListener('click', () => {
    window.e2eClicks += 1;
    if (given.opens) window.location.href = given.opens;
  });
  document.querySelector(given.into).append(link);
}, { href, into, opens });

test('a link to # only runs its script, in the page and in a menu', () => onPhone(async (page, start) => {
  await page.evaluate(() => {
    document.getElementById('mainContent').append(Object.assign(document.createElement('input'), { id: 'e2eField', value: 'typed' }));
  });
  const done = () => page.evaluate(() => [window.e2eKept, window.e2eClicks, document.getElementById('e2eField')?.value]);

  await addLink(page);
  await open(page, SIDEBAR);
  await page.locator('#e2eLink').tap();
  await closed(page, SIDEBAR);
  assert.deepEqual(await done(), [true, 1, 'typed']);
  assert.equal((await where(page)).at, start.at + 1, 'the step any link to # adds');

  await addLink(page, { into: HUB.shown.split('.')[0] });
  await open(page, HUB);
  const { at } = await where(page);
  for (const clicks of [1, 2]) {
    await page.locator('#e2eLink').tap();
    await quiet(page);
    assert.deepEqual(await done(), [true, clicks, 'typed']);
    assert.equal(await shown(page, HUB), true, 'the menu is left as it is');
  }
  assert.equal((await where(page)).at, at, 'no step for a # the page is at');
  await page.goBack();
  await closed(page, HUB);
  assert.equal((await where(page)).at, at - 1);
  assert.deepEqual(await done(), [true, 2, 'typed']);
}));

test('a link in a menu to a place in the page closes the menu and shows the place', () => onPhone(async (page, start) => {
  await page.evaluate(() => {
    document.getElementById('mainContent').insertAdjacentHTML('beforeend', '<p id="e2ePlace">place</p>');
  });
  await addLink(page, { href: '#e2ePlace', into: '#dlux-user-dropdown-card' });
  for (let time = 0; time < 2; time += 1) {
    await page.evaluate(() => { window.DluxDom.scroller().scrollTop = 0; });
    await quiet(page);
    await open(page, HUB);
    await page.locator('#e2eLink').tap();
    await closed(page, HUB);
    await quiet(page);
    assert.equal(await page.evaluate(() => {
      const { top, bottom } = document.getElementById('e2ePlace').getBoundingClientRect();
      return top >= 0 && bottom <= window.innerHeight && window.DluxDom.scroller().scrollTop > 0;
    }), true);
    assert.equal((await where(page)).at, start.at + 1, 'one step, as without the menu');
    assert.equal(await kept(page), true);
  }
}));

test('a link to # whose script opens a page opens it', () => onPhone(async (page) => {
  for (const [what, into] of [[SIDEBAR, '#mainContent'], [HUB, '#dlux-user-dropdown-card']]) {
    await addLink(page, { into, opens: '/sys/logs/?by=script' });
    await open(page, what);
    await page.locator('#e2eLink').tap();
    await page.waitForURL((url) => url.search === '?by=script');
    await page.goto(BASE + OPTIONS, { waitUntil: 'networkidle' });
  }
}));

test('a form in a menu that answers with a file: the menu closes and Back leaves the page', () => onPhone(async (page, start) => {
  await page.route('**/e2e-file', (route) => route.fulfill({
    status: 200, headers: { 'Content-Type': 'text/plain', 'Content-Disposition': 'attachment; filename="a.txt"' }, body: 'x' }));
  await page.evaluate(() => {
    document.getElementById('dlux-user-dropdown-card').insertAdjacentHTML('beforeend',
      '<form method="post" action="/e2e-file"><button id="e2eSend" name="kind" value="all">x</button></form>');
  });
  for (let time = 0; time < 2; time += 1) {
    await open(page, HUB);
    const download = page.waitForEvent('download');
    await page.locator('#e2eSend').tap();
    await download;
    await closed(page, HUB);
    assert.equal((await where(page)).at, start.at);
    assert.equal(await page.evaluate((selector) => document.activeElement?.matches(selector), HUB.opens), true);
  }
  await open(page, HUB);
  await page.goBack();
  await closed(page, HUB);
  assert.equal(await kept(page), true);
}));

for (const named of [true, false]) {
  test(`a step a script adds stays its own, with a copy of the state too${named ? '' : ', where the browser names no steps'}`, () => onPhone(async (page) => {
    if (!named) {
      await page.addInitScript(() => Object.defineProperty(window, 'navigation', { value: undefined }));
      await page.reload({ waitUntil: 'networkidle' });
      await page.evaluate(() => { window.e2eKept = true; });
    }
    await page.evaluate(() => {
      window.e2ePops = [];
      window.addEventListener('popstate', (event) => window.e2ePops.push(event.state?.card ?? null));
      for (const [id, into] of [['e2eCard', '#mainContent'], ['e2eInside', '#dlux-user-dropdown-card']]) {
        const button = Object.assign(document.createElement('button'), { type: 'button', id, textContent: 'a card' });
        if (id === 'e2eCard') button.className = 'position-fixed bottom-0 end-0 p-4 z-3';
        button.addEventListener('click', () => window.history.pushState({ ...window.history.state, card: 1 }, '', window.location.href));
        document.querySelector(into).append(button);
      }
    });
    const card = () => page.evaluate(() => window.history.state.card ?? null);
    const pops = () => page.evaluate(() => window.e2ePops.splice(0));

    await open(page, SIDEBAR);
    await page.locator('#e2eCard').tap();
    await closed(page, SIDEBAR);
    await page.waitForTimeout(1300);
    assert.equal(await card(), 1);
    assert.deepEqual(await pops(), []);
    await page.goBack();
    await quiet(page);
    assert.equal(await card(), null);
    assert.deepEqual(await pops(), [null], 'its script hears of one Back');
    assert.equal(await page.evaluate(() => 'dluxOverlay' in window.history.state), false);

    await open(page, HUB);
    await page.locator('#e2eInside').tap();
    await quiet(page);
    assert.equal(await shown(page, HUB), true);
    await page.goBack();
    await quiet(page);
    assert.deepEqual(await pops(), [null], 'and so it does with the menu still open');
    assert.equal(await shown(page, HUB), true);
    await page.goBack();
    await closed(page, HUB);
    assert.deepEqual(await pops(), []);
    assert.equal(await kept(page), true);
  }));
}

test('a panel taken out twice takes no other with it', () => onPhone(async (page, start) => {
  await page.evaluate(() => {
    const add = () => {
      const panel = Object.assign(document.createElement('div'), { hidden: true });
      document.body.append(panel);
      const overlay = window.DluxPhoneOverlays.register({
        element: panel, isOpen: () => !panel.hidden, close: () => { panel.hidden = true; overlay.changed(); } });
      return { panel, overlay };
    };
    const one = add();
    window.e2eTwo = add();
    one.overlay.remove();
    one.overlay.remove();
    window.e2eTwo.panel.hidden = false;
    window.e2eTwo.overlay.changed();
  });
  assert.equal((await where(page)).at, start.at + 1);
  await page.goBack();
  await page.waitForFunction(() => window.e2eTwo.panel.hidden);
  assert.equal((await where(page)).at, start.at);
}));

test('a page chosen in the search takes the step of the titlebar buttons', () => onPhone(async (page, start) => {
  await open(page, RAIL);
  await page.locator('[data-global-search-toggle]').tap();
  await page.locator('[data-global-search-input]').fill('user');
  await page.locator('a[data-search-item]').first().tap();
  await page.waitForURL((url) => url.pathname !== OPTIONS);
  await page.waitForLoadState('networkidle');
  await quiet(page);
  const now = await where(page);
  assert.deepEqual([now.steps, now.at], [[...start.steps, new URL(page.url()).pathname], start.at + 1]);
  await page.goBack({ waitUntil: 'networkidle' });
  assert.equal(new URL(page.url()).pathname, OPTIONS);
  assert.equal((await where(page)).at, start.at);
}));

test('between a phone and a wide screen only the sidebar is an overlay', () => onPhone(async (page, start) => {
  await open(page, HUB);
  assert.equal((await where(page)).at, start.at);
  await page.keyboard.press('Escape');
  await open(page, SIDEBAR);
  assert.equal((await where(page)).at, start.at + 1);
  await page.goBack();
  await closed(page, SIDEBAR);
}, { width: 900, height: 900 }));

test('on a wide screen the user menu stays open across pages and adds no step', () => onPhone(async (page, start) => {
  await open(page, HUB);
  assert.equal((await where(page)).at, start.at);
  await page.locator('#dlux-user-dropdown-card [data-dlux-options-link]').tap();
  await page.waitForURL((url) => url.pathname === OVERVIEW);
  await page.waitForLoadState('networkidle');
  await quiet(page);
  assert.equal(await kept(page), true);
  assert.equal(await shown(page, HUB), true);
  assert.deepEqual((await where(page)).steps, [...start.steps, OVERVIEW]);
}, { width: 1300, height: 900 }));
