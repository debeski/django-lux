// Pins (dlux/option_pins.py, system/js/option_pins.js): the icon on Options in its three styles, and
// the Overview, where each unit works pinned alone and the pins are put in order by mouse, finger
// and keyboard.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { centre, drag, finger, phoneOf, prefer, said } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { whiteBoxes } from './white_boxes.mjs';

const THEMES = ['light', 'blue', 'gold', 'green', 'red', 'mono', 'dark', 'gothic', 'retro', 'neon', 'prism', 'aether'];
const FOUR = ['option:theme', 'option:accessibility.grayscale', 'option:table-density', 'card:shop.layout'];
const MANY = ['step:branding', 'action:operations', 'settings:e2e.project', ...FOUR, 'option:landing-page', 'option:autofill.sticky',
  'option:scanlink', 'action:reset-data', 'card:shapes.link', 'card:shapes.two'];
let server;
let browser;
before(async () => {
  server = await startServer({ everyChoice: true, scanlink: true, projectSettings: true, environment: { DLUX_E2E_OPTION_CARDS: 'all' } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const toggle = (id) => `[data-dlux-pin="${id}"]`;
const pin = (id) => `[data-dlux-sortable-item="${id}"]`;
const grip = (page, id) => page.locator(`${pin(id)} [data-dlux-sortable-handle]`);
const order = (page) => page.$$eval('.dlux-pin', (pins) => pins.map((one) => one.dataset.dluxSortableItem));
const pressed = (page, id) => page.getAttribute(toggle(id), 'aria-pressed');
const options = (page) => page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
const overview = (page) => page.goto(`${BASE}/accounts/overview/`, { waitUntil: 'networkidle' });

const change = (page, what, ids = []) => page.evaluate(async (body) => (await fetch('/sys/api/preferences/pins/', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
  body: JSON.stringify(body),
})).status, { change: what, ids });

async function pinned(page, ...ids) {
  assert.equal(await change(page, 'clear'), 200);
  if (ids.length) assert.equal(await change(page, 'add', ids), 200);
  await overview(page);
  assert.deepEqual(await order(page), ids);
}

async function inPage(run, { failing = false, leaving = false } = {}) {
  const { ctx, page, errors } = await loggedInPage(browser);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await ctx.route(/:(5443|5000)\//, (route) => route.abort());
  try {
    await options(page);
    await run(page, ctx);
    assert.deepEqual(errors.filter((error) => !/ERR_FAILED/.test(error) && !(failing && /status of 400/.test(error))
      && !(leaving && /ERR_ABORTED/.test(error))), []);
  } finally { await ctx.close(); }
}

/** What the page posts while `act` runs. */
async function posts(page, act) {
  const seen = [];
  const note = (request) => { if (request.method() === 'POST' && /preferences/.test(request.url())) seen.push(request.postDataJSON()); };
  page.on('request', note);
  await act();
  await page.waitForTimeout(400);
  page.off('request', note);
  return seen;
}

test('a click on the icon of a row pins it, and a click on the Overview takes it away', () => inPage(async (page) => {
  await pinned(page);
  assert.match(await page.textContent('[data-dlux-pins-empty]'), /Nothing is pinned yet/);
  await page.click('[data-dlux-pins-empty] a');
  await page.waitForURL('**/sys/options/');
  await page.waitForLoadState('networkidle');
  assert.equal(await pressed(page, 'option:theme'), 'false');
  assert.deepEqual(await posts(page, () => page.click(toggle('option:theme'))), [{ change: 'add', ids: ['option:theme'] }]);
  await page.locator(toggle('option:accessibility.invert')).focus();
  await page.keyboard.press('Enter');
  await page.hover('[data-option-unit="step:branding"]');
  await page.click(toggle('step:branding'));
  assert.equal(await page.locator('.modal.show').count(), 0, 'the pin of a tile does not open it');
  await page.waitForTimeout(300);
  await options(page);
  assert.deepEqual([await pressed(page, 'option:theme'), await pressed(page, 'step:branding')], ['true', 'true']);
  await overview(page);
  assert.deepEqual(await order(page), ['option:theme', 'option:accessibility.invert', 'step:branding']);
  await page.click(toggle('option:theme'));
  await page.waitForFunction(() => document.querySelectorAll('.dlux-pin').length === 2);
  assert.equal(await page.evaluate(() => document.activeElement.dataset.dluxPin), 'option:accessibility.invert');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelectorAll('.dlux-pin').length === 1);
  await page.keyboard.press('Enter');
  await page.waitForSelector('[data-dlux-pins-empty]:not([hidden])');
  assert.equal(await page.isVisible('[data-dlux-pins-clear]'), false);
  assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Open Preferences');
  await overview(page);
  assert.deepEqual(await order(page), []);
}));

test('a card pins all its units, and says when only some are', async () => {
  const styled = await inStyle('cards');
  try {
    await styled(async (page) => {
      const card = '.dlux-options-card[data-options-card="accessibility"] .dlux-pin-toggle';
      const ids = (await page.getAttribute(card, 'data-dlux-pin')).split(' ');
      assert.equal(ids.length, 5);
      await change(page, 'add', [ids[1]]);
      await options(page);
      assert.equal(await page.getAttribute(card, 'aria-pressed'), 'mixed');
      await page.click(card);
      assert.equal(await page.getAttribute(card, 'aria-pressed'), 'true');
      await page.waitForTimeout(300);
      await overview(page);
      assert.deepEqual(await order(page), [ids[1], ids[0], ...ids.slice(2)]);
      await options(page);
      await page.click(card);
      await page.waitForTimeout(300);
      await overview(page);
      assert.deepEqual(await order(page), []);
    });
  } finally { await styled.stop(); }
});

test('in the Tabs style the icon stands on the open page and not in its name', async () => {
  const styled = await inStyle('tabs');
  try {
    await styled(async (page) => {
      await page.click('.dlux-options-tab:has-text("Landing page")');
      assert.deepEqual(await page.$$eval('.dlux-options-card > .dlux-options-panel > .dlux-pin-toggle', (all) => all
        .filter((one) => one.getClientRects().length).map((one) => one.dataset.dluxPin)), ['option:landing-page']);
      assert.equal(await page.locator('.dlux-options-tab .bi-pin-angle').count(), 0);
      await page.click(toggle('option:landing-page'));
      assert.equal(await page.getAttribute('.dlux-options-tab.is-active', 'aria-selected'), 'true');
      await page.waitForTimeout(300);
      await overview(page);
      assert.deepEqual(await order(page), ['option:landing-page']);
    });
  } finally { await styled.stop(); }
});

/** The page in another style: the setting is changed on this server and put back. */
async function inStyle(style) {
  const { ctx, page } = await loggedInPage(browser);
  const choose = async (name) => {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await page.click('[data-dlux-settings-step="layout"]');
    await page.waitForSelector('#universalDynamicModal.show input[name="options_style"]', { state: 'attached' });
    await page.evaluate((value) => {
      const input = document.querySelector(`#universalDynamicModal input[name="options_style"][value="${value}"]`);
      input.click();
    }, name);
    await Promise.all([
      page.waitForResponse((answer) => answer.request().method() === 'POST' && /settings\/step/.test(answer.url())),
      page.click('#universalDynamicModal button[type="submit"]'),
    ]);
    await page.waitForTimeout(800);
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    assert.equal(await page.getAttribute('#dluxOptionsGrid', 'data-options-style'), name);
    await change(page, 'clear');
  };
  await choose(style);
  const run = (body) => inPage(body);
  run.stop = async () => { try { await choose('compact'); } finally { await ctx.close(); } };
  return run;
}

test('each choice works pinned alone, and saves once', () => inPage(async (page) => {
  for (const [id, control, stored] of [
    ['option:table-density', '[data-table-density="roomy"]', { table_density: 'roomy' }],
    ['option:form-density', '[data-form-density="dense"]', { form_density: 'dense' }],
    ['option:modal-size', '[data-modal-size="wide"]', { modal_size: 'wide' }],
    ['option:sidebar-density', '[data-sidebar-density="dense"]', { sidebar_density: 'dense' }],
    ['option:navbar-mode', '[data-navbar-mode="history"]', { navbar_mode: 'history' }],
    ['option:typography', '[data-font="readex_pro"]', { font: 'readex_pro' }],
    ['option:theme', 'button[data-theme="blue"]', { theme: 'blue' }],
    ['option:autofill.sticky', 'input', { sticky_forms: true }],
    ['option:autofill.related', 'input', { autofill_from_related: false }],
  ]) {
    await pinned(page, id);
    assert.deepEqual(await posts(page, () => page.click(`${pin(id)} ${control}`)), [stored], id);
    await page.reload({ waitUntil: 'networkidle' });
    const state = await page.locator(`${pin(id)} ${control}`).evaluate((one) => one.checked ?? one.getAttribute('aria-pressed'));
    assert.equal(state, control === 'input' ? Object.values(stored)[0] : 'true', `${id} after a load`);
  }
  await pinned(page, 'option:landing-page');
  const list = page.locator(`${pin('option:landing-page')} select`);
  assert.deepEqual(await posts(page, () => list.selectOption('/sys/options/')), [{ user_home_url: '/sys/options/' }]);
  await list.selectOption('');
  for (const mode of ['high-contrast', 'grayscale', 'invert', 'large-text', 'no-animations']) {
    await pinned(page, `option:accessibility.${mode}`);
    const input = page.locator(`${pin(`option:accessibility.${mode}`)} input`);
    await input.click();
    assert.ok(await page.evaluate((name) => document.documentElement.classList.contains(`accessibility-${name}`), mode), mode);
    await input.click();
  }
  await pinned(page, 'option:language');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click(`${pin('option:language')} [data-lang="ar"]`)]);
  assert.equal(await page.evaluate(() => [document.documentElement.dir, location.pathname].join()), 'rtl,/accounts/overview/');
  await prefer(page, { language: 'en', theme: 'light', sticky_forms: false, autofill_from_related: true, navbar_mode: 'hierarchy' });
}));

test('each action works pinned alone', () => inPage(async (page) => {
  const ids = (await page.$$eval('.dlux-option-action > [data-dlux-pin]', (all) => all.map((one) => one.dataset.dluxPin)));
  assert.equal(ids.length, 28, ids.join(' '));
  for (const id of ids) {
    await pinned(page, id);
    const action = page.locator(`${pin(id)} .dlux-system-settings-tile`);
    if (id === 'action:import-settings') {
      await Promise.all([page.waitForEvent('filechooser'), action.click()]);
      continue;
    }
    await action.click();
    if (id === 'action:force-passwords') await page.waitForSelector('[data-dlux-confirm-modal].show');
    else if (id === 'action:reset-data') await page.waitForSelector('#dluxDataResetModal.show [data-model]');
    else await page.waitForSelector('#universalDynamicModal.show #universalDynamicModalBody :is(form, section, table, .card, div)', { timeout: 15000 });
  }
}));

test('a project card and ScanLink work pinned alone', () => inPage(async (page) => {
  await page.addInitScript(() => {
    document.addEventListener('dlux:options-ready', (event) => { (window.heard ||= []).push(event.detail.cardIds); });
  });
  await pinned(page, 'card:shop.layout');
  assert.deepEqual(await page.evaluate(() => [window.heard, window.shopCardRuns]), [[['shop.layout']], 1]);
  const sent = await posts(page, () => page.selectOption('[data-dlux-app-pref="shop.rows"]', '20'));
  assert.equal(sent.length, 1);
  await page.route('**/scanlink/update.json', (route) => route.fulfill({ json: {
    latest_version: '0.9.0', notes: 'Scans in colour.', downloads: { x64: '/installer' } } }));
  await pinned(page, 'option:scanlink');
  await page.waitForSelector(`${pin('option:scanlink')} [data-scanlink-actions] a`);
  await page.click('[data-scanlink-notes]');
  await page.waitForSelector('#dluxReleaseNotesModal.show');
}));

test('the pins are put in order by mouse and by keyboard, and stay so', () => inPage(async (page) => {
  await pinned(page, ...FOUR);
  await page.waitForSelector('.dlux-sortable-handle');
  const [theme, gray, table, shop] = FOUR;
  const sent = await posts(page, () => drag(page, grip(page, shop), page.locator(pin(theme)), [0.5, 0.1]));
  assert.deepEqual(sent, [{ change: 'order', ids: [shop, theme, gray, table] }]);
  await grip(page, table).focus();
  await page.keyboard.press('ArrowUp');
  await said(page, 'Table Density: position 3 of 4');
  await page.keyboard.press('Home');
  await said(page, 'Table Density: position 1 of 4');
  await page.waitForTimeout(300);
  await overview(page);
  assert.deepEqual(await order(page), [table, shop, theme, gray]);
  assert.equal(await page.evaluate(() => window.shopCardRuns), 1);
}));

test('the pins are put in order by finger on a phone', () => inPage(async (page, ctx) => {
  await pinned(page, ...FOUR);
  const phoneCtx = await phoneOf(browser, ctx);
  try {
    const phone = await phoneCtx.newPage();
    await overview(phone);
    await phone.waitForSelector('.dlux-sortable-handle');
    const touch = await finger(phone);
    await grip(phone, FOUR[1]).scrollIntoViewIfNeeded();
    await touch.slide(await centre(grip(phone, FOUR[1])), await centre(phone.locator(pin(FOUR[0])), 0.1));
    await phone.waitForTimeout(400);
    assert.deepEqual(await order(phone), [FOUR[1], FOUR[0], FOUR[2], FOUR[3]]);
    await overview(phone);
    assert.deepEqual(await order(phone), [FOUR[1], FOUR[0], FOUR[2], FOUR[3]]);
  } finally { await phoneCtx.close(); }
}));

test('what is not saved goes back, and the page says so', () => inPage(async (page) => {
  await pinned(page, ...FOUR);
  await page.waitForSelector('.dlux-sortable-handle');
  await page.route('**/preferences/pins/', (route) => route.abort());
  await grip(page, FOUR[0]).focus();
  await page.keyboard.press('End');
  await page.waitForSelector('.dlux-pin-note');
  assert.equal(await page.textContent('.dlux-pin-note'), 'The change was not saved. Try again.');
  assert.deepEqual(await order(page), FOUR);
  await page.click(toggle(FOUR[0]));
  await page.waitForFunction((one) => document.querySelector(one).getAttribute('aria-pressed') === 'true'
    && !document.querySelector(one).hasAttribute('aria-busy'), toggle(FOUR[0]));
  assert.equal((await order(page)).length, 4);
  await page.unroute('**/preferences/pins/');
  await page.route('**/preferences/pins/', (route) => route.fulfill({ status: 400, json: { success: false, message: 'You can pin up to 40 things.' } }));
  await options(page);
  await page.click(toggle('option:language'));
  await page.waitForFunction(() => document.querySelector('.dlux-pin-note')?.textContent === 'You can pin up to 40 things.');
  assert.equal(await pressed(page, 'option:language'), 'false');
  assert.equal(await page.locator('.dlux-pin-note').getAttribute('role'), 'alert');
}, { failing: true }));

test('a pin whose request gets no answer goes back, and the next one is sent', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await ctx.addInitScript(() => {
      const limit = AbortSignal.timeout.bind(AbortSignal);
      AbortSignal.timeout = (ms) => { window.e2eLimit = ms; return limit(ms / 20); };
    });
    await pinned(page);
    await options(page);
    let asked = 0;
    await page.route('**/preferences/pins/', (route) => { asked += 1; return asked > 1 ? route.continue() : null; });
    await page.click(toggle('option:theme'));
    await page.click(toggle('option:language'));
    await page.waitForFunction(() => !document.querySelector('[data-dlux-pin][aria-busy]'), null, { timeout: 5000 });
    assert.equal(await page.evaluate(() => window.e2eLimit), 20000);
    assert.equal(await page.textContent('.dlux-pin-note'), 'The change was not saved. Try again.');
    assert.deepEqual([await pressed(page, 'option:theme'), await pressed(page, 'option:language'), asked], ['false', 'true', 2]);
    // The route stays: without it the browser would let the held request go to the server.
    await options(page);
    assert.deepEqual([await pressed(page, 'option:theme'), await pressed(page, 'option:language')], ['false', 'true']);
    await change(page, 'clear');
  } finally { await ctx.close(); }
});

const PINS = '**/preferences/pins/';
const SWITCHES = ['invert', 'grayscale', 'high-contrast', 'large-text'].map((mode) => `option:accessibility.${mode}`);

test('pins clicked while one is on its way go together, and stay in order', () => inPage(async (page) => {
  await change(page, 'clear');
  await options(page);
  const slow = async (route) => { await new Promise((done) => { setTimeout(done, 500); }); await route.continue().catch(() => {}); };
  await page.route(PINS, slow);
  const sent = await posts(page, async () => {
    for (const id of SWITCHES) await page.click(toggle(id));
    await page.waitForFunction(() => !document.querySelector('[data-dlux-pin][aria-busy]'));
  });
  assert.deepEqual(sent, [{ change: 'add', ids: [SWITCHES[0]] }, { change: 'add', ids: SWITCHES.slice(1) }]);
  await page.unroute(PINS, slow);
  await overview(page);
  assert.deepEqual(await order(page), SWITCHES);
}));

test('the Overview opened by a load before the pins are saved shows them all', () => inPage(async (page) => {
  for (const wait of [600, 1500]) {
    await change(page, 'clear');
    await options(page);
    assert.equal(await page.evaluate(() => 'DluxInplace' in window), false, 'a site with cards loads the page');
    await page.route(PINS, async (route) => { await new Promise((done) => { setTimeout(done, wait); }); await route.continue().catch(() => {}); });
    for (const id of SWITCHES) await page.click(toggle(id));
    await page.click('.dlux-account-tabs__tab[href="/accounts/overview/"]');
    await page.waitForURL('**/accounts/overview/');
    await page.waitForFunction((count) => document.querySelectorAll('.dlux-pin').length === count, SWITCHES.length, { timeout: 15000 });
    await page.waitForTimeout(500);
    assert.deepEqual((await order(page)).sort(), [...SWITCHES].sort());
    assert.equal(await page.evaluate(() => sessionStorage.getItem('dlux-pins-left')), null);
    await page.unroute(PINS);
  }
}, { leaving: true }));

test('what was left is sent again only for the same person and not much later', () => inPage(async (page) => {
  await pinned(page);
  for (const left of [{ at: Date.now() - 60000 }, { owner: 'someone else' }]) {
    await page.evaluate(([given, id]) => sessionStorage.setItem('dlux-pins-left', JSON.stringify({
      at: Date.now(), owner: sessionStorage.getItem('dlux:entry-clipboard-owner'), changes: [{ change: 'add', ids: [id] }], ...given,
    })), [left, SWITCHES[0]]);
    assert.deepEqual(await posts(page, () => page.reload({ waitUntil: 'networkidle' })), []);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('dlux-pins-left')), null);
  }
}));

test('Back to an Overview the browser kept shows a pin made since', { timeout: 60000 }, async (t) => {
  // The browser's back/forward cache, which Playwright switches off and the headless shell lacks.
  const full = await chromium.launch({ channel: 'chromium', ignoreDefaultArgs: ['--disable-back-forward-cache'] }).catch(() => null);
  if (!full) { t.skip('full Chromium is not installed'); return; }
  try {
    const { ctx, page } = await loggedInPage(full);
    await ctx.addInitScript(() => window.addEventListener('pageshow', (event) => {
      if (event.persisted) sessionStorage.setItem('e2e-kept', '1');
    }));
    await overview(page);
    await change(page, 'clear');
    await overview(page);
    await page.click('[data-dlux-pins-empty] a');
    await page.waitForURL('**/sys/options/');
    await page.waitForLoadState('networkidle');
    await page.click(toggle('option:theme'));
    await page.waitForFunction(() => !document.querySelector('[data-dlux-pin][aria-busy]'));
    await page.evaluate(() => history.back());
    await page.waitForSelector(pin('option:theme'), { timeout: 10000 });
    assert.equal(await page.evaluate(() => sessionStorage.getItem('e2e-kept')), '1', 'the page did not come from the cache');
    assert.deepEqual(await order(page), ['option:theme']);
  } finally { await full.close(); }
});

/** The pin icons of tiles and commands that lie on the words beside them. */
const onWords = (page) => page.evaluate(() => Array.from(document.querySelectorAll('.dlux-option-action > .dlux-pin-toggle')).filter((button) => {
  const icon = Array.from(button.children).find((one) => one.getClientRects().length).getBoundingClientRect();
  const words = document.createRange();
  words.selectNodeContents(button.parentElement.querySelector('.dlux-system-settings-tile-title, .dlux-admin-command-chip > span'));
  return Array.from(words.getClientRects()).some((line) => icon.left < line.right && icon.right > line.left
    && icon.top < line.bottom && icon.bottom > line.top);
}).map((button) => button.dataset.dluxPin));

test('the icon of a tile or command does not lie on its words', () => inPage(async (page, ctx) => {
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    const phoneCtx = await phoneOf(browser, ctx);
    try {
      const phone = await phoneCtx.newPage();
      for (const width of [390, 820, 1180]) {
        await phone.setViewportSize({ width, height: 900 });
        await options(phone);
        await phone.click('.dlux-admin-command-toggle');
        await phone.waitForTimeout(400);
        assert.deepEqual(await onWords(phone), [], `${language}, touch, ${width}`);
        // A tap on the label is the command, and the icon has a place of its own.
        assert.equal(await phone.evaluate(() => {
          const label = document.querySelector('[data-option-unit="action:operations"] .dlux-admin-command-chip > span').getBoundingClientRect();
          return [0.02, 0.5, 0.98].every((x) => [0.1, 0.9].every((y) => document
            .elementFromPoint(label.left + label.width * x, label.top + label.height * y).closest('.dlux-admin-command-chip')));
        }), true, `${language} ${width}`);
      }
    } finally { await phoneCtx.close(); }
    for (const width of [1280, 1000, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await options(page);
      assert.deepEqual((await onWords(page)).filter((id) => !id.startsWith('action:') || id === 'action:import-settings'), [], `${language}, mouse, ${width}`);
    }
  }
  await prefer(page, { language: 'en' });
}));

test('a pinned command that is dangerous is red, and a filled pin says what a click does', () => inPage(async (page) => {
  await pinned(page, 'action:reset-data', 'step:branding', 'action:force-passwords');
  const red = (id) => page.locator(`${pin(id)} .dlux-system-settings-tile`).evaluate((tile) => {
    const [r, g, b] = getComputedStyle(tile).color.match(/[\d.]+/g).map(Number);
    return r > 1.4 * g && r > 1.4 * b;
  });
  for (const theme of ['light', 'dark']) {
    await prefer(page, { theme });
    await overview(page);
    assert.deepEqual([await red('action:reset-data'), await red('step:branding'), await red('action:force-passwords')], [true, false, true], theme);
  }
  await prefer(page, { theme: 'light' });
  assert.equal(await page.getAttribute(toggle('step:branding'), 'title'), 'Remove from Overview');
  await options(page);
  const title = () => page.getAttribute(toggle('option:theme'), 'title');
  assert.equal(await title(), 'Pin to Overview');
  await page.click(toggle('option:theme'));
  assert.equal(await title(), 'Remove from Overview');
  await page.waitForFunction(() => !document.querySelector('[data-dlux-pin][aria-busy]'));
  await page.click(toggle('option:theme'));
  assert.equal(await title(), 'Pin to Overview');
}));

test('all pins are removed after a question', () => inPage(async (page) => {
  await pinned(page, ...FOUR);
  await page.click('[data-dlux-pins-clear]');
  await page.waitForSelector('#dluxConfirmModal.show');
  assert.equal((await order(page)).length, 4);
  await page.waitForTimeout(300);
  await page.click('#dluxConfirmModal [data-dlux-confirm-submit]');
  await page.waitForFunction(() => !document.querySelector('.modal.show, .modal-backdrop'));
  assert.ok(await page.isVisible('[data-dlux-pins-empty]'));
  await overview(page);
  assert.deepEqual(await order(page), []);
}));

test('the Overview fits its screen in both languages', () => inPage(async (page) => {
  await pinned(page, ...MANY);
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    for (const width of [1440, 1100, 820, 430, 390, 360]) {
      await page.setViewportSize({ width, height: 900 });
      await overview(page);
      const problems = await page.evaluate(() => {
        const rtl = document.documentElement.dir === 'rtl';
        const box = (element) => element.getBoundingClientRect();
        const found = [];
        if (document.documentElement.scrollWidth > innerWidth) found.push('the page scrolls sideways');
        document.querySelectorAll('.dlux-pin').forEach((one) => {
          const [own, start, body, end] = [one, ...one.children].map(box);
          const name = one.dataset.dluxSortableItem;
          if (own.left < box(one.parentElement).left - 1 || own.right > box(one.parentElement).right + 1) found.push(`${name} is wider than the list`);
          const inOrder = rtl ? start.left >= body.right - 1 && body.left >= end.right - 1 : start.right <= body.left + 1 && body.right <= end.left + 1;
          if (!inOrder) found.push(`${name}: parts lie over each other`);
          if (body.width < 150) found.push(`${name} is ${body.width} wide`);
        });
        const actions = Array.from(document.querySelectorAll('.dlux-pin--action')).slice(0, 2).map(box);
        found.push(`beside: ${actions[0].top === actions[1].top}`);
        return found;
      });
      assert.deepEqual(problems, [`beside: ${width >= 768}`], `${language} ${width}`);
    }
  }
  await prefer(page, { language: 'en' });
}));

test('the Overview and the icons are readable in all themes', () => inPage(async (page) => {
  await pinned(page, ...MANY);
  for (const theme of THEMES) {
    assert.equal(await prefer(page, { theme, language: theme === 'dark' || theme === 'gold' ? 'ar' : 'en' }), 200);
    await overview(page);
    assert.deepEqual(await page.evaluate(faintText), {}, theme);
    assert.deepEqual(await page.evaluate(whiteBoxes), [], theme);
  }
  await prefer(page, { theme: 'light', language: 'en' });
}));
