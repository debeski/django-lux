// The Bottom Bar step of System Settings (setup/js/bottom_bar.js): its choices, the list of its own,
// the sample, and that a phone shows what was saved.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, openWizard, chromium, BASE, storedSettings, shownAgain } from './server.mjs';
import { drag, finger, centre, phoneOf, prefer, said } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.E2E_SHOTS;
const MODAL = '#universalDynamicModal';
const STEP = '[data-dlux-setup-step="bottom_bar"]';
const ITEMS = '[data-tree-list] > .dlux-tree__item';
const SEEDED = ['manage_users', 'options_view', 'reports_overview'];

let server, browser, ctx, page, errors;
before(async () => {
  server = await startServer({ sidebarFolder: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  page.setDefaultTimeout(10000);
  await page.setViewportSize({ width: 1280, height: 1400 });
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

const shoot = (on, name) => (SHOTS ? on.screenshot({ path: `${SHOTS}/${name}.png` }) : null);
const quiet = () => assert.deepEqual(errors, []);

async function openStep(on = page) {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.locator('.dlux-system-settings-tile[data-dlux-settings-step="bottom_bar"]').click();
  // The sample site has only DjangoLux's own pages, which a switch adds to the list.
  await on.waitForSelector(`${MODAL}.show ${STEP} [data-tree-catalog-empty]:not([hidden])`, { state: 'attached' });
  await on.waitForTimeout(500);
}

const flip = (on = page) => on.locator(`${STEP} input[type="checkbox"][name="bottom_bar_enabled"]`).click();
const pick = (name, value, on = page) => on.locator(`${STEP} label:has([name="bottom_bar_${name}"][value="${value}"])`).first().click();
const posted = (on = page) => on.locator(`${STEP} [name="bottom_bar_config"], [name="bottom_bar_config"]`).first().inputValue().then(JSON.parse);
const listed = async (on = page) => (await posted(on)).entries.map((entry) => entry.url_name);
const sample = (on = page) => on.$$eval(`${STEP} [data-bottom-bar-sample] li`, (all) => all.map((one) => one.textContent));
const name = (index, on = page) => on.locator(`${STEP} ${ITEMS}`).nth(index).locator('.dlux-tree__name');
const grip = (index, on = page) => on.locator(`${STEP} ${ITEMS}`).nth(index).locator('.dlux-tree__grip');
const marks = () => page.$$eval(`${STEP} ${ITEMS}`, (all) => all.map((one) => one.querySelector('.dlux-tree__marks').textContent));
const offer = (text, on = page) => on.locator(`${STEP} .dlux-tree-catalog__add`).filter({ hasText: text }).first();
const load = (config, on = page) => on.evaluate((value) => {
  const input = document.querySelector('[name="bottom_bar_config"]');
  input.value = JSON.stringify(value);
  input.dispatchEvent(new Event('change', { bubbles: true }));
}, config);

/** What a project without a page any more, or an import, left behind. */
function store(entries) {
  execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import django, json, sys; django.setup()
from dlux.models import SystemSettings
s = SystemSettings.load()
s.bottom_bar_config = {'enabled': True, 'source': 'own', 'entries': json.loads(sys.argv[1])}
s.save()`, JSON.stringify(entries)], { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
}

async function save(on = page) {
  const answer = on.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes('/sys/settings/step/'));
  await shownAgain(on, async () => {
    await on.click(`${MODAL} .dlux-btn-submit`);
    assert.equal((await answer).status(), 200);
  });
}

const stored = () => Object.fromEntries(Object.entries(storedSettings())
  .filter(([key]) => key.startsWith('bottom_bar_config.')).map(([key, value]) => [key.split('.')[1], JSON.parse(value)]));

test('it is off, greyed out, and opening it changes nothing', async () => {
  await openStep();
  assert.equal(await page.locator(`${STEP} [name="bottom_bar_mode"]`).first().isDisabled(), true);
  assert.equal(await page.locator(`${STEP} [data-bottom-bar-dependent]`).getAttribute('aria-disabled'), 'true');
  assert.equal(await page.evaluate(() => window.dluxUnsavedGuard.isDirty(document.querySelector('#universalDynamicModal .dlux-system-setup-form'))), false);
  assert.equal(await page.locator(`${STEP} [data-bottom-bar-own]`).isVisible(), false);
  quiet();
});

test('following the sidebar, the sample shows its pages, and More as the server would', async () => {
  await openStep();
  await flip();
  assert.deepEqual(await sample(), ['User Management', 'Preferences', 'Reports']);
  await pick('places', '4');
  // In its place nothing of the sidebar is lost, and here everything has a place.
  await pick('mode', 'replace');
  assert.deepEqual(await sample(), ['User Management', 'Preferences', 'Reports']);
  quiet();
});

test('a list of its own: from the sidebar, added to, named, given an icon, ordered and saved', async () => {
  await openStep();
  await flip();
  await pick('source', 'own');
  assert.equal(await page.locator(`${STEP} [data-bottom-bar-sample-empty]`).isVisible(), true);
  assert.equal(await page.locator(`${STEP} [data-tree-add-group]`).count(), 0);
  await page.locator(`${STEP} [data-bottom-bar-copy]`).click();
  assert.deepEqual(await listed(), SEEDED);
  await page.locator(`${STEP} [data-tree-switch="system"]`).check();
  assert.equal(await offer('manage_users').count(), 0, 'each page once');
  await pick('places', '4');
  for (const text of ['user_activity_log', 'user_profile']) await offer(text).click();
  assert.deepEqual(await marks(), ['', '', '', 'In More', 'In More']);
  assert.deepEqual(await sample(), ['User Management', 'Preferences', 'Reports', 'More']);

  await name(0).click();
  await page.locator(`${STEP} [data-inspector-field="label-en"] input`).fill('Staff');
  assert.equal(await page.locator(`${STEP} [data-inspector-action="move-in"], ${STEP} [data-inspector-action="move-root"]`).count(), 0);
  await page.locator(`${STEP} [data-icon-field="bottom_bar_entry_icon"] [data-icon-input]`).fill('bi-star');
  await page.keyboard.press('Escape');
  assert.equal(await page.locator(`${MODAL}.show`).count(), 1);
  assert.equal((await sample())[0], 'Staff');

  await grip(4).focus();
  await page.keyboard.press('Home');
  assert.deepEqual(await listed(), ['user_profile', ...SEEDED, 'user_activity_log']);
  await said(page, 'Account: Entries of the bar, position 1 of 5');
  await drag(page, grip(1), grip(0), [0.5, 0.05]);
  assert.deepEqual(await listed(), ['manage_users', 'user_profile', 'options_view', 'reports_overview', 'user_activity_log']);
  assert.deepEqual(await marks(), ['', '', '', 'In More', 'In More']);
  await shoot(page, 'step-en');
  await save();
  const saved = stored();
  assert.deepEqual([saved.enabled, saved.mode, saved.source, saved.places], [true, 'beside', 'own', 4]);
  assert.deepEqual(saved.entries[0], { id: 'manage_users', url_name: 'manage_users', labels: { en: 'Staff' }, icon: 'bi-star' });
  assert.deepEqual(saved.entries[1], { id: 'user_profile', url_name: 'user_profile' });

  const phone = await phoneOf(browser, ctx);
  const shown = await phone.newPage();
  await shown.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  assert.deepEqual(await shown.$$eval('.dlux-bottom-bar__places .dlux-bottom-bar__label', (all) => all.map((one) => one.textContent)),
    ['Staff', 'Account', 'Preferences', 'More']);
  await phone.close();
  quiet();
});

test('switched off, what was chosen stays', async () => {
  const before = stored();
  await openStep();
  await flip();
  assert.equal(await page.locator(`${STEP} [data-bottom-bar-copy]`).isDisabled(), true);
  await name(0).click({ force: true });
  assert.equal(await page.locator(`${STEP} .dlux-inspector-shell__panel`).isVisible(), false);
  await save();
  assert.deepEqual(stored(), { ...before, enabled: false });
  await openStep();
  await flip();
  assert.deepEqual(await listed(), before.entries.map((entry) => entry.url_name));
  await save();
  assert.deepEqual(stored(), before);
  quiet();
});

test('an entry without a page is marked, and the list says when it is full', async () => {
  store([{ url_name: 'gone_page' }, { url_name: 'manage_users' }]);
  await openStep();
  assert.deepEqual(await marks(), ['Not shown', '']);
  assert.deepEqual(await sample(), ['User Management']);
  assert.equal(await page.locator(`${STEP} [data-tree-full]`).isVisible(), false);
  const many = Array.from({ length: 12 }, (_, index) => ({ id: `gone:${index}`, url_name: `gone:${index}` }));
  await load({ enabled: true, mode: 'beside', source: 'own', places: 5, entries: many });
  assert.equal(await page.locator(`${STEP} [data-tree-full]`).isVisible(), true);
  await page.locator(`${STEP} [data-tree-switch="system"]`).check();
  await offer('manage_users').click();
  assert.equal((await listed()).length, 12);
  await said(page, 'No more than 12 entries');
  quiet();
});

test('on a phone in Arabic a finger orders the list', async () => {
  store(SEEDED.map((url_name) => ({ url_name })));
  const phone = await phoneOf(browser, ctx);
  try {
    const on = await phone.newPage();
    await on.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
    await prefer(on, { language: 'ar' });
    await openStep(on);
    assert.equal(await on.evaluate(() => { const body = document.querySelector('#universalDynamicModal .modal-body'); return body.scrollWidth - body.clientWidth; }), 0);
    await grip(0, on).scrollIntoViewIfNeeded();
    const order = await listed(on);
    const [from, to] = [await centre(grip(0, on)), await centre(grip(1, on), 0.95)];
    await (await finger(on)).slide(from, to);
    assert.deepEqual(await listed(on), [order[1], order[0], ...order.slice(2)]);
    await shoot(on, 'step-phone-ar');
    await prefer(on, { language: 'en' });
  } finally { await phone.close(); }
});

test('the step is readable in all 12 themes', async () => {
  const faint = {};
  for (const theme of THEMES) {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
    await prefer(page, { theme, language: 'en' });
    await openStep();
    const found = await page.evaluate(faintText, STEP);
    if (Object.keys(found).length) faint[theme] = found;
    await shoot(page, `step-${theme}`);
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(faint, {});
  quiet();
});

test('in the first setup it follows the sidebar as it stands in the step before', async () => {
  await server.stop();
  server = await startServer({ configured: false });
  await ctx.close();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 1400 });
  await openWizard(page);
  const goTo = (step) => page.locator('[data-dlux-wizard-step-target]').nth(['sidebar', 'bottom_bar'].indexOf(step) + 6).click();
  await goTo('sidebar');
  await page.evaluate(() => {
    const input = document.querySelector('[name="sidebar_config"]');
    const config = { ...JSON.parse(input.value || '{}'), entries: [
      { kind: 'item', id: 'user_profile', url_name: 'user_profile' }, { kind: 'item', id: 'options_view', url_name: 'options_view' }] };
    input.value = JSON.stringify(config);
  });
  await goTo('bottom_bar');
  await page.waitForFunction((step) => document.querySelectorAll(`${step} [data-bottom-bar-sample] li`).length === 2, STEP);
  await flip();
  await pick('source', 'own');
  await page.locator(`${STEP} [data-bottom-bar-copy]`).click();
  assert.deepEqual(await listed(), ['user_profile', 'options_view']);
  await shoot(page, 'step-first-setup');
  assert.deepEqual(errors.filter((error) => !/status of 409/.test(error)), []);
});
