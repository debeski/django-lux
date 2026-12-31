// Every unit of Options (dlux/option_units.py) alone on a page that holds nothing but what the
// unit asks for: it looks as on Options, does its work, and ends with its markup.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;
before(async () => {
  server = await startServer({
    everyChoice: true, scanlink: true, projectSettings: true, optionsStyle: 'tabs', environment: { DLUX_E2E_OPTION_CARDS: '1' },
  });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const root = (id) => `[data-option-unit="${id}"]`;
const alone = (page, ...ids) => page.goto(`${BASE}/e2e-option-units/${ids.map(encodeURIComponent).join('+')}/`, { waitUntil: 'networkidle' });
const saved = (page) => page.evaluate(() => fetch('/accounts/profile/').then((r) => r.text())
  .then((html) => JSON.parse(new DOMParser().parseFromString(html, 'text/html').getElementById('user-prefs-data').textContent)));

async function inPage(run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  // ScanLink is not on this computer: the card looks for it and says so.
  await page.route(/:(5443|5000)\//, (route) => route.abort());
  try {
    await run(page, errors);
    assert.deepEqual(errors.filter((error) => !/ERR_FAILED/.test(error)), []);
  } finally { await ctx.close(); }
}

async function preferences(page, act) {
  const posts = [];
  const note = (request) => { if (request.method() === 'POST' && /preferences/.test(request.url())) posts.push(request.postDataJSON()); };
  page.on('request', note);
  await act();
  await page.waitForTimeout(500);
  page.off('request', note);
  return posts;
}

const everyUnit = async (page) => {
  await alone(page, 'none');
  return page.evaluate(() => JSON.parse(document.getElementById('seen-units').textContent));
};

const looks = (page, ids) => page.evaluate((names) => {
  // Not compared: variables, and the least size an element gets from standing in a grid.
  const left = /^(--|min-(block|inline)-size|min-(width|height)|animation)/;
  return Object.fromEntries(names.map((id) => {
    const unit = document.querySelector(`[data-option-unit="${id}"]`);
    unit.parentElement.style.cssText = 'width: 300px; display: block;';
    unit.style.width = '300px';
    return [id, [unit, ...unit.querySelectorAll('*')].map((element) => {
      const style = getComputedStyle(element);
      return [element.tagName, ...[...style].filter((name) => !left.test(name)).map((name) => `${name}: ${style.getPropertyValue(name)}`)];
    })];
  }));
}, ids);

test('a unit alone looks as it does on Options', () => inPage(async (page) => {
  const ids = (await everyUnit(page)).filter((id) => /^(option|settings|settings-group):|^step:branding$|^action:.*settings$/.test(id));
  assert.equal(ids.length, 22, ids.join(' '));
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.evaluate(() => {
    document.documentElement.classList.add('dlux-reveal-done');
    // The pins stand on Options only.
    document.querySelectorAll('[data-dlux-pin]').forEach((icon) => icon.remove());
    document.querySelectorAll('.dlux-options-card').forEach((card) => { card.style.setProperty('display', 'block', 'important'); });
  });
  const onOptions = await looks(page, ids);
  const different = [];
  for (const id of ids) {
    await alone(page, id);
    await page.evaluate(() => document.documentElement.classList.add('dlux-reveal-done'));
    const here = (await looks(page, [id]))[id];
    assert.equal(here.length, onOptions[id].length, id);
    here.forEach((element, index) => {
      const there = new Set(onOptions[id][index]);
      const other = element.filter((part) => !there.has(part));
      if (other.length) different.push(`${id} ${element[0]} ${index}: ${other.slice(0, 5).join('; ')}`);
    });
  }
  assert.deepEqual(different, []);
}));

test('each choice shows, applies and saves itself once', () => inPage(async (page) => {
  const choices = [
    ['option:table-density', '[data-table-density="roomy"]', { table_density: 'roomy' }],
    ['option:form-density', '[data-form-density="dense"]', { form_density: 'dense' }, () => document.body.dataset.dluxFormDensity],
    ['option:modal-size', '[data-modal-size="wide"]', { modal_size: 'wide' }, () => document.body.dataset.dluxModalSize],
    ['option:sidebar-density', '[data-sidebar-density="dense"]', { sidebar_density: 'dense' }, () => document.getElementById('sidebar').dataset.sidebarDensity],
    ['option:navbar-mode', '[data-navbar-mode="history"]', { navbar_mode: 'history' }],
    ['option:typography', '[data-font="readex_pro"]', { font: 'readex_pro' }],
  ];
  for (const [id, choice, stored, shown] of choices) {
    await alone(page, id);
    assert.equal(await page.locator(`${root(id)} .is-active`).count(), 1, id);
    const posts = await preferences(page, () => page.click(`${root(id)} ${choice}`));
    assert.deepEqual(posts, [stored], id);
    assert.equal(await page.locator(`${root(id)} .is-active`).count(), 1, id);
    assert.equal(await page.locator(`${root(id)} ${choice}.is-active`).count(), 1, id);
    if (shown) assert.equal(await page.evaluate(shown), Object.values(stored)[0], id);
    await page.reload({ waitUntil: 'networkidle' });
    assert.equal(await page.locator(`${root(id)} ${choice}.is-active`).count(), 1, `${id} after a load`);
  }
}));

test('the landing page is saved as it is chosen', () => inPage(async (page) => {
  await alone(page, 'option:landing-page');
  const second = page.locator(`${root('option:landing-page')} [data-dlux-selector-option]`).nth(1);
  const address = await second.locator('input').getAttribute('value');
  assert.deepEqual(await preferences(page, () => second.click()), [{ user_home_url: address }]);
  await page.reload({ waitUntil: 'networkidle' });
  assert.ok(await second.locator('input').isChecked());
}));

test('the theme and the language change at once', () => inPage(async (page) => {
  await alone(page, 'option:theme');
  assert.deepEqual(await preferences(page, () => page.click(`${root('option:theme')} [data-theme="dark"]`)), [{ theme: 'dark' }]);
  assert.ok(await page.evaluate(() => document.documentElement.classList.contains('theme-dark')));
  await alone(page, 'option:language');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click(`${root('option:language')} [data-lang="ar"]`)]);
  assert.equal(await page.evaluate(() => document.documentElement.dir), 'rtl');
  const stored = await saved(page);
  assert.deepEqual([stored.theme, stored.language], ['dark', 'ar']);
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click(`${root('option:language')} [data-lang="en"]`)]);
  await alone(page, 'option:theme');
  await preferences(page, () => page.click(`${root('option:theme')} [data-theme="light"]`));
}));

test('a choice the server did not keep says so', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    for (const fail of [(route) => route.fulfill({ status: 500, body: 'x' }), (route) => route.abort()]) {
      for (const [id, choice] of [['option:theme', '[data-theme="dark"]'], ['option:table-density', '[data-table-density]:not(.is-active)']]) {
        await alone(page, id);
        await page.route('**/preferences/update/', fail);
        await page.locator(`${root(id)} ${choice}`).first().click();
        await page.waitForSelector('.alert-danger[role="alert"]');
        assert.match(await page.textContent('.alert-danger[role="alert"]'), /The change was not saved\. Try again\./);
        await page.unroute('**/preferences/update/');
      }
    }
    await alone(page, 'option:theme');
    await page.click(`${root('option:theme')} [data-theme="light"]`);
    await page.waitForTimeout(500);
    assert.equal(await page.locator('.alert-danger[role="alert"]').count(), 0);
  } finally { await ctx.close(); }
});

test('a switch works alone and beside the others of its card', () => inPage(async (page) => {
  await alone(page, 'option:accessibility.grayscale');
  assert.equal(await page.locator('.accessibility-switch').count(), 1);
  await page.click(`${root('option:accessibility.grayscale')} input`);
  assert.ok(await page.evaluate(() => document.documentElement.classList.contains('accessibility-grayscale')));
  await alone(page, 'option:accessibility.invert', 'option:accessibility.grayscale', 'option:autofill.sticky');
  assert.deepEqual(await page.$$eval('.accessibility-switch', (all) => all.map((input) => input.checked)), [false, true]);
  await page.click(`${root('option:accessibility.grayscale')} label`);
  assert.equal(await page.evaluate(() => localStorage.getItem('accessibilityMode')), null);
  const sticky = `${root('option:autofill.sticky')} input`;
  assert.equal(await page.isChecked(sticky), false);
  assert.deepEqual(await preferences(page, () => page.click(sticky)), [{ sticky_forms: true }]);
  await alone(page, 'option:autofill.sticky', 'option:autofill.related');
  assert.deepEqual(await page.$$eval('[data-assist-pref]', (all) => all.map((input) => input.checked)), [true, true]);
}));

test('ScanLink says what it found and opens the notes of the published version', () => inPage(async (page) => {
  await page.route('**/scanlink/update.json', (route) => route.fulfill({ json: {
    latest_version: '0.9.0', notes: 'Scans in colour.', downloads: { x64: '/installer' } } }));
  await alone(page, 'option:scanlink');
  await page.waitForSelector(`${root('option:scanlink')} [data-scanlink-actions] a`);
  await page.click('[data-scanlink-notes]');
  await page.waitForSelector('#dluxReleaseNotesModal.show');
  assert.match(await page.textContent('#dluxReleaseNotesModal .modal-body'), /Scans in colour\./);
}));

test('each action opens what it names', () => inPage(async (page) => {
  const ids = (await everyUnit(page)).filter((id) => !/^(option|card):/.test(id));
  for (const id of ids) {
    await alone(page, id);
    const action = page.locator(`${root(id)} .dlux-system-settings-tile`);
    if (id === 'action:export-settings') {
      assert.equal(await action.getAttribute('href'), '/sys/settings/export/');
    } else if (id === 'action:import-settings') {
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'), action.click()]);
      assert.equal(chooser.isMultiple(), false);
    } else if (id === 'action:force-passwords') {
      await action.click();
      await page.waitForSelector('[data-dlux-confirm-modal].show');
    } else if (id === 'action:reset-data') {
      await action.click();
      await page.waitForSelector('#dluxDataResetModal.show [data-model]');
    } else {
      await action.click();
      await page.waitForSelector('#universalDynamicModal.show #universalDynamicModalBody :is(form, section, table, .card, div)', { timeout: 15000 });
      const title = await action.getAttribute('data-modal-title');
      assert.match(await page.textContent('#universalDynamicModal .modal-title'), new RegExp(title.replace(/[^\w ]/g, '.')), id);
    }
  }
}));

test('a card of a project saves its field and hears that the page is ready', () => inPage(async (page) => {
  await page.addInitScript(() => {
    document.addEventListener('dlux:options-ready', (event) => { (window.heard ||= []).push(event.detail.cardIds); });
  });
  await alone(page, 'card:shop.layout');
  assert.deepEqual(await page.evaluate(() => [window.heard, window.shopCardRuns]), [[['shop.layout']], 1]);
  const posts = await preferences(page, () => page.selectOption('[data-dlux-app-pref="shop.rows"]', '20'));
  assert.equal(posts.length, 1);
  assert.equal((await saved(page)).app['shop.rows'], '20');
}));

test('a unit ends with its markup, and markup that arrives later starts once', () => inPage(async (page) => {
  await alone(page, 'option:table-density', 'action:links', 'action:import-settings');
  await page.evaluate(() => {
    const density = document.querySelector('[data-option-unit="option:table-density"]');
    window.fresh = density.outerHTML;
    window.home = density.parentElement;
    density.remove();
    // Moved, not drawn again: it goes on as it was.
    const importer = document.querySelector('[data-option-unit="action:import-settings"]');
    document.querySelector('[data-dlux-options]').prepend(importer);
  });
  assert.equal(await page.locator('[data-settings-import-file]').count(), 1);
  await page.evaluate(() => { window.home.insertAdjacentHTML('beforeend', window.fresh); });
  const posts = await preferences(page, () => page.click('[data-table-density="dense"]'));
  assert.deepEqual(posts, [{ table_density: 'dense' }]);

  // On Options the admin panel listens to the whole page, until it goes.
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.evaluate(() => {
    const add = window.fetch;
    window.asked = [];
    window.fetch = (...args) => { window.asked.push(String(args[0]?.url || args[0])); return add(...args); };
    document.querySelector('.dlux-admin-panel-card').remove();
  });
  await page.evaluate(() => { window.location.hash = '#dlux-links'; });
  await page.waitForTimeout(500);
  assert.equal(await page.locator('#universalDynamicModal.show').count(), 0);
  assert.equal(await page.evaluate(() => window.asked.filter((url) => url.includes('/links/')).length), 0);
}));
