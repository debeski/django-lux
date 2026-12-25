// In-place navigation between DjangoLux's own ready pages, Options and Reports
// (dlux/inplace.py). A page reached in place must be the page a load shows, and
// leave nothing running behind. `window.e2eKept` is lost with a page load.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const OPTIONS = '/sys/options/';
const REPORTS = '/sys/reports/';
const ROOTS = { [OPTIONS]: '#dluxOptionsGrid', [REPORTS]: '.dlux-reports-page' };

let server;
let browser;

before(async () => {
  server = await startServer({ scanlink: true, sidebarFolder: true, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

/** Counts the listeners on the document and window, and the intervals, that are still on. */
function countWhatRuns() {
  const live = new Set();
  const intervals = new Set();
  [document, window].forEach((target) => {
    const add = target.addEventListener;
    const remove = target.removeEventListener;
    target.addEventListener = function (type, listener, options) {
      const capture = typeof options === 'object' && options ? !!options.capture : !!options;
      const known = Array.from(live).some((e) => e.target === target && e.type === type && e.listener === listener && e.capture === capture);
      if (listener && !known) {
        const item = { target, type, listener, capture };
        live.add(item);
        options?.signal?.addEventListener('abort', () => live.delete(item));
        if (options?.once) add.call(target, type, () => live.delete(item), { capture, once: true });
      }
      return add.call(target, type, listener, options);
    };
    target.removeEventListener = function (type, listener, options) {
      const capture = typeof options === 'object' && options ? !!options.capture : !!options;
      live.forEach((e) => {
        if (e.target === target && e.type === type && e.listener === listener && e.capture === capture) live.delete(e);
      });
      return remove.call(target, type, listener, options);
    };
  });
  const { setInterval, clearInterval, clearTimeout } = window;
  window.setInterval = (...args) => { const id = setInterval(...args); intervals.add(id); return id; };
  window.clearInterval = (id) => { intervals.delete(id); clearInterval(id); };
  window.clearTimeout = (id) => { intervals.delete(id); clearTimeout(id); };
  window.e2eRunning = () => ({
    listeners: Array.from(live, (e) => `${e.target === window ? 'window' : 'document'} ${e.type}`).sort(),
    intervals: intervals.size,
  });
}

async function onPage(address, run, { viewport, prefs } = {}) {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await ctx.addInitScript(countWhatRuns);
    // A ScanLink helper on this computer, so its card finds the same one each time.
    await ctx.route(/^https?:\/\/localhost:/, (route) => route.fulfill({
      status: 200, contentType: 'application/json', headers: { 'Access-Control-Allow-Origin': '*' }, body: '{"status":"ok"}',
    }));
    if (viewport) await page.setViewportSize(viewport);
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

async function arrived(page, address) {
  await page.waitForURL((url) => url.pathname === address);
  await page.waitForSelector(ROOTS[address]);
  await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
  await page.waitForLoadState('networkidle');
}

/** Follow the link of the menus; it may sit in a closed card or rail. */
async function follow(page, address) {
  await page.evaluate((href) => {
    const link = Array.from(document.querySelectorAll('[data-dlux-inplace-links] a')).find((a) => a.getAttribute('href') === href);
    link.click();
  }, address);
  await arrived(page, address);
}

/** The page part as it stands, without what differs between any two loads. */
const content = (page) => page.evaluate(() => {
  const copy = document.getElementById('mainContent').cloneNode(true);
  copy.querySelectorAll('script').forEach((e) => e.remove());
  copy.querySelectorAll('[name="csrfmiddlewaretoken"]').forEach((e) => e.setAttribute('value', ''));
  copy.querySelectorAll('[data-csrf]').forEach((e) => e.setAttribute('data-csrf', ''));
  copy.querySelectorAll('.dlux-flash-container').forEach((e) => e.remove());
  // The history trail names the pages visited, so it differs by design.
  copy.querySelectorAll('[data-navbar-trail]').forEach((e) => { e.textContent = String(e.children.length > 0); });
  copy.removeAttribute('tabindex');
  const walk = (element, depth, lines) => {
    const attrs = Array.from(element.attributes)
      .filter((a) => a.name !== 'nonce')
      .map((a) => `${a.name}="${a.value.replace(/\s+/g, ' ').trim()}"`).sort().join(' ');
    lines.push(`${' '.repeat(depth)}<${element.localName} ${attrs}>`);
    element.childNodes.forEach((node) => {
      if (node.nodeType === 1) walk(node, depth + 1, lines);
      else if (node.nodeType === 3 && node.nodeValue.trim()) lines.push(`${' '.repeat(depth + 1)}${node.nodeValue.trim().replace(/\s+/g, ' ').replace(/\d\d:\d\d:\d\d/g, 'time')}`);
    });
    return lines;
  };
  return walk(copy, 0, []);
});

function difference(own, other) {
  const lines = [];
  for (let i = 0; i < Math.max(own.length, other.length) && lines.length < 12; i += 1) {
    if (own[i] !== other[i]) lines.push(`load:     ${own[i]}`, `in place: ${other[i]}`);
  }
  return lines;
}

const LIGHT = { theme: 'light', language: 'en' };
const DARK_ARABIC = { theme: 'dark', language: 'ar' };
for (const [from, to, name, prefs] of [
  [REPORTS, OPTIONS, 'light, English', LIGHT], [OPTIONS, REPORTS, 'light, English', LIGHT],
  [REPORTS, OPTIONS, 'dark, Arabic', DARK_ARABIC], [OPTIONS, REPORTS, 'dark, Arabic', DARK_ARABIC],
]) {
  test(`${to} reached in place is the page a load shows (${name})`, () => onPage(from, async (page, errors) => {
    await follow(page, to);
    assert.equal(await kept(page), true);
    // Entrance classes are gone and late answers are in.
    await page.waitForTimeout(2500);
    const inPlace = await content(page);
    const files = await page.evaluate(() => Array.from(document.styleSheets, (s) => new URL(s.href || location.href).pathname).sort());
    await page.reload({ waitUntil: 'networkidle' });
    await page.waitForTimeout(2500);
    assert.deepEqual(difference(await content(page), inPlace), []);
    assert.deepEqual(files.filter((f) => /options|overview/.test(f)),
      await page.evaluate(() => Array.from(document.styleSheets, (s) => new URL(s.href || location.href).pathname).sort()
        .filter((f) => /options|overview/.test(f))));
    assert.equal(await page.evaluate(() => document.documentElement.dir), prefs === LIGHT ? 'ltr' : 'rtl');
    assert.deepEqual(errors, []);
  }, { prefs }));
}

test('ten round trips leave nothing behind', () => onPage(OPTIONS, async (page, errors) => {
  const running = () => page.evaluate(() => ({
    ...window.e2eRunning(),
    windows: document.querySelectorAll('.modal').length,
    sheets: document.styleSheets.length,
    scripts: document.scripts.length,
  }));
  // The first trip loads each page's files.
  await follow(page, REPORTS);
  await follow(page, OPTIONS);
  // Options fetches the settings editors once the browser is idle, which may be later.
  await page.evaluate(() => Promise.all(Array.from(document.querySelectorAll('[data-dlux-assets-warm]'))
    .flatMap((element) => element.dataset.dluxAssetsWarm.split(/\s+/)).map(window.DluxAssets.load)));
  const first = await running();
  for (let round = 0; round < 9; round += 1) {
    await follow(page, REPORTS);
    await follow(page, OPTIONS);
  }
  assert.deepEqual(await running(), first);
  assert.equal(await kept(page), true);

  await follow(page, REPORTS);
  const asked = [];
  page.on('request', (request) => asked.push(new URL(request.url()).pathname));
  await page.waitForTimeout(3000);
  assert.deepEqual(asked.filter((path) => /update|ops/.test(path)), []);
  assert.deepEqual(errors, []);
}));

test('Options works after it was reached in place', () => onPage(REPORTS, async (page, errors) => {
  await follow(page, OPTIONS);
  await page.click('[data-admin-command-toggle]');
  assert.equal(await page.getAttribute('[data-admin-command-toggle]', 'aria-expanded'), 'true');
  await page.keyboard.press('Escape');
  assert.equal(await page.getAttribute('[data-admin-command-toggle]', 'aria-expanded'), 'false');
  await page.click('[data-dlux-expand]');
  assert.equal(await page.getAttribute('[data-dlux-expand]', 'aria-expanded'), 'true');
  await page.click('.dlux-system-settings-tile[data-dlux-settings-step="email"]');
  await page.waitForSelector('#universalDynamicModal.show [name="email_config_default_from_email"]', { state: 'attached' });
  assert.equal(await kept(page), true);
  assert.deepEqual(errors, []);
}));

test('the report builder works after it was reached in place', () => onPage(OPTIONS, async (page, errors) => {
  await follow(page, REPORTS);
  const before = await page.textContent('[data-report-model-count]');
  await page.click('[data-report-choice-panel] [data-report-select="none"]');
  assert.notEqual(await page.textContent('[data-report-model-count]'), before);
  // One guard and one date picker, no more.
  await page.selectOption('[data-report-window]', 'custom');
  await page.click('#reports-custom-start');
  await page.waitForSelector('.datepicker.active');
  assert.equal(await page.locator('.datepicker.active').count(), 1);
  assert.deepEqual(errors, []);
}));

test('the menu shows the folder of the current page', () => onPage(REPORTS, async (page, errors) => {
  const menu = () => page.evaluate(() => ({
    open: !!document.querySelector('#e2e-people.show'),
    folder: document.querySelector('[data-bs-target="#e2e-people"]').classList.contains('has-active-child'),
    expanded: document.querySelector('[data-bs-target="#e2e-people"]').getAttribute('aria-expanded'),
    active: Array.from(document.querySelectorAll('#sidebar a.active'), (a) => a.getAttribute('href')),
  }));
  assert.deepEqual(await menu(), { open: false, folder: false, expanded: 'false', active: [REPORTS] });
  await page.click('[data-bs-target="#e2e-people"]');
  await page.waitForSelector('#e2e-people.show');
  await page.click(`#e2e-people a[href="${OPTIONS}"]`);
  await arrived(page, OPTIONS);
  assert.equal(await kept(page), true);
  const inPlace = await menu();
  assert.deepEqual(inPlace, { open: true, folder: true, expanded: 'true', active: [OPTIONS] });
  await page.reload({ waitUntil: 'networkidle' });
  assert.deepEqual(await menu(), inPlace);
  await page.evaluate(() => { window.e2eKept = true; });
  await page.click(`#sidebar a[href="${REPORTS}"]`);
  await arrived(page, REPORTS);
  assert.equal(await kept(page), true);
  assert.deepEqual((await menu()).active, [REPORTS]);
  assert.equal((await menu()).folder, false);
  // Closing a folder is remembered on the server, as before.
  await page.click('[data-bs-target="#e2e-people"]');
  await page.waitForSelector('#e2e-people:not(.show):not(.collapsing)', { state: 'attached' });
  await page.waitForLoadState('networkidle');
  assert.deepEqual(errors, []);
}));

test('the menus close, the current page is marked and Back returns', () => onPage(REPORTS, async (page) => {
  await page.click('#dlux-user-dropdown-trigger');
  await page.click('#dlux-user-dropdown-card a[data-dlux-options-link]');
  await arrived(page, OPTIONS);
  assert.equal(await kept(page), true);
  await page.waitForSelector('#dlux-user-dropdown-card:not(.show)', { state: 'attached' });
  assert.equal(await page.evaluate(() => document.activeElement.id), 'mainContent');
  await page.goBack();
  await arrived(page, REPORTS);
  assert.equal(await kept(page), true);
}));

test('Back and Forward keep the place while the page fills in', () => onPage(REPORTS, async (page, errors) => {
  const place = () => page.evaluate(() => [
    Math.round(document.getElementById('mainContent').scrollTop),
    document.documentElement.hasAttribute('data-dlux-inplace-place'),
  ]);
  await follow(page, OPTIONS);
  await page.waitForTimeout(500);
  const bottom = await page.evaluate(() => {
    const main = document.getElementById('mainContent');
    return Math.round(main.scrollHeight - main.clientHeight);
  });
  assert.ok(bottom > 500);
  for (const wanted of [500, 500, bottom]) {
    await page.evaluate((top) => { document.getElementById('mainContent').scrollTop = top; }, wanted);
    await page.goBack();
    await arrived(page, REPORTS);
    await page.goForward();
    await arrived(page, OPTIONS);
    await page.waitForTimeout(500);
    const [top, held] = await place();
    // The last few pixels at the very bottom arrive with a later request.
    assert.ok(Math.abs(top - wanted) <= (wanted === bottom ? 10 : 0), `${top} for ${wanted}`);
    assert.equal(held, true);
  }
  await page.mouse.move(200, 400);
  await page.mouse.wheel(0, -100);
  await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-place'));
  assert.equal(await kept(page), true);
  assert.deepEqual(errors, []);
}, { viewport: { width: 402, height: 714 } }));

test('a save that changes nothing around the page shows without a load', () => onPage(OPTIONS, async (page, errors) => {
  await page.click('.dlux-system-settings-tile[data-dlux-settings-step="email"]');
  await page.waitForSelector('#universalDynamicModal.show .dlux-btn-submit');
  await page.waitForTimeout(500);
  await page.evaluate(() => { document.querySelector('#dluxOptionsGrid').e2eOld = true; });
  const answer = page.waitForResponse((response) => new URL(response.url()).pathname === OPTIONS);
  await page.locator('#universalDynamicModal .dlux-btn-submit').click();
  await page.waitForSelector('#universalDynamicModal:not(.show)', { state: 'hidden' });
  await answer;
  await arrived(page, OPTIONS);
  assert.equal(await kept(page), true);
  assert.equal(await page.evaluate(() => document.querySelector('#dluxOptionsGrid').e2eOld), undefined);
  assert.equal(await page.evaluate(() => document.querySelectorAll('.modal-backdrop').length), 0);
  await page.waitForFunction(() => !document.body.classList.contains('modal-open'));
  assert.deepEqual(errors, []);
}));

const brand = (page) => page.evaluate(() => ({
  name: document.querySelector('[data-titlebar-title-text]').textContent,
  footer: document.querySelector('.dlux-footer').textContent.trim(),
  link: document.querySelector('.dlux-footer__link')?.getAttribute('href') || null,
  logo: document.querySelector('.titlebar__logo').getAttribute('src'),
  icon: document.querySelector('link[rel="icon"]').getAttribute('href'),
  title: document.title,
}));

test('a new name, logo, icon and footer show without a load', () => onPage(OPTIONS, async (page, errors) => {
  // The saved page also carries another logo and icon.
  await page.route((url) => url.pathname === OPTIONS, async (route) => {
    const response = await route.fetch();
    const body = (await response.text())
      .replace(/(<img src=")[^"]+(" alt="Logo")/, '$1/static/img/base_logo.svg?new=1$2')
      .replace(/(<link rel="icon" href=")[^"]+/, '$1/static/img/base_logo.svg?icon=1');
    await route.fulfill({ response, body });
  });
  await page.click('.dlux-system-settings-tile[data-dlux-settings-step="branding"]');
  const form = page.locator('#universalDynamicModal.show');
  const name = form.locator('[data-language-code="en"][data-bound="true"] [data-system-name-input]');
  await name.waitFor();
  await name.fill('A <b>new</b> & much longer system name for this place');
  await form.locator('[name="footer_text"]').fill('Changed footer');
  await form.locator('[name="footer_link_url"]').fill('https://example.com/about');
  await page.locator('#universalDynamicModal .dlux-btn-submit').click();
  await page.waitForFunction(() => document.querySelector('.dlux-footer').textContent.includes('Changed footer'));
  await arrived(page, OPTIONS);
  assert.equal(await kept(page), true);
  const inPlace = await brand(page);
  assert.equal(inPlace.name, 'A <b>new</b> & much longer system name for this place');
  assert.equal(inPlace.logo, '/static/img/base_logo.svg?new=1');
  assert.equal(inPlace.icon, '/static/img/base_logo.svg?icon=1');
  assert.equal(inPlace.link, 'https://example.com/about');
  await page.reload({ waitUntil: 'networkidle' });
  assert.deepEqual(await brand(page), inPlace);
  assert.deepEqual(errors, []);
}, { prefs: LIGHT }));

test('a save that changes how the bars are built loads the page', () => onPage(OPTIONS, async (page) => {
  await page.click('.dlux-system-settings-tile[data-dlux-settings-step="branding"]');
  await page.waitForSelector('#universalDynamicModal.show [name="footer_enabled"]', { state: 'attached' });
  await page.waitForTimeout(500);
  await page.evaluate(() => document.querySelector('#universalDynamicModal [name="footer_enabled"]').click());
  await page.locator('#universalDynamicModal .dlux-btn-submit').click();
  await page.waitForFunction(() => window.e2eKept !== true && document.readyState === 'complete');
  assert.equal(await page.locator('.dlux-footer').count(), 0);
}));

test('the kept copy of a settings form goes with its page', () => onPage(OPTIONS, async (page) => {
  await page.evaluate(() => sessionStorage.setItem('dlux.systemSetupState:/sys/modals/x/', 'typed'));
  await follow(page, REPORTS);
  assert.equal(await kept(page), true);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('dlux.systemSetupState:/sys/modals/x/')), null);
}));

test('the form token follows a sign-in renewed in another tab', () => onPage(OPTIONS, async (page) => {
  await page.evaluate(() => { document.querySelector('meta[name="csrf-token"]').content = 'old'; });
  await follow(page, REPORTS);
  const token = await page.evaluate(() => document.querySelector('meta[name="csrf-token"]').content);
  assert.ok(token.length > 20);
}));

test('signed out in another tab, the link leads to the sign-in page', () => onPage(OPTIONS, async (page) => {
  await page.context().clearCookies();
  await page.evaluate((href) => {
    Array.from(document.querySelectorAll('[data-dlux-inplace-links] a')).find((a) => a.getAttribute('href') === href).click();
  }, REPORTS);
  await page.waitForURL(/\/accounts\/login\//);
}));

test('on a phone the rail and the menu close behind a link', () => onPage(OPTIONS, async (page, errors) => {
  await page.evaluate(() => {
    window.__dluxTitlebarRail?.open();
    document.getElementById('sidebar')?.classList.remove('collapsed');
  });
  await follow(page, REPORTS);
  assert.equal(await kept(page), true);
  assert.deepEqual(await page.evaluate(() => ({
    rail: !!document.querySelector('.dlux-titlebar-rail.show'),
    menu: !!document.querySelector('#sidebar:not(.collapsed)'),
    wide: document.documentElement.scrollWidth > window.innerWidth,
  })), { rail: false, menu: false, wide: false });
  assert.deepEqual(errors, []);
}, { viewport: { width: 390, height: 844 } }));
