// Settings steps on a page of the test project instead of in the dialog: two at once, each with
// its own ids, unsaved changes, copy after a refusal and save (setup/js/step_page.js).
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE, storedSettings } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const form = (step) => `form[data-dlux-step-page="${step}"]`;
const PAIRS = [['branding', 'titlebar'], ['appearance', 'sidebar'], ['navbar', 'ribbon'], ['tables', 'layout'], ['homepage', 'login_page'],
  ['profile', 'search'], ['notifications', 'logging'], ['backups', 'extras'], ['email', 'security'], ['languages', 'branding']];
const unexpected = (errors) => errors.filter((error) => !/status of 503/.test(error));

let server;
let browser;
before(async () => {
  server = await startServer({ everyOption: true, weather: true, ocrModels: true, environment: { DLUX_E2E_SOCIAL: 'google,apple' } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

async function open(page, steps) {
  await page.goto(`${BASE}/e2e-settings-steps/${steps.join('+')}/`, { waitUntil: 'load' });
  await page.waitForFunction(() => window.DluxAssets.missing(document).length === 0);
  await page.waitForTimeout(400);
}

async function inPage(run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await run(page, errors);
    assert.deepEqual(unexpected(errors), []);
  } finally { await ctx.close(); }
}

const isDirty = (page, step) => page.evaluate((selector) => window.dluxUnsavedGuard.isDirty(document.querySelector(selector)), form(step));
const says = (page, step, text = '') => page.waitForFunction(([selector, wanted]) => {
  const said = document.querySelector(selector)?.textContent.trim();
  return wanted ? said === wanted : said;
}, [`[data-dlux-step-status="${step}"]`, text], { timeout: 8000 });
const flip = (page, step, name) => page.locator(`${form(step)} input[type="checkbox"][name="${name}"]`).click();
// A first save also fills in what was never stored.
const moved = (now, before) => Object.keys(now).filter((key) => now[key] !== before[key] && ![undefined, 'null'].includes(before[key]));
const save = async (page, step) => {
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes(`/sys/settings/step/${step}/`));
  await page.locator(`${form(step)} .dlux-btn-submit`).click();
  return (await answer).json();
};

test('two steps share no id, and opening them changes nothing', () => inPage(async (page) => {
  for (const pair of PAIRS) {
    await open(page, pair);
    const twice = await page.evaluate(() => {
      const ids = Array.from(document.querySelectorAll('form[data-dlux-step-page] [id]'), (element) => element.id);
      return ids.filter((id, index) => ids.indexOf(id) !== index || document.querySelectorAll(`#${CSS.escape(id)}`).length > 1);
    });
    assert.deepEqual(twice, [], pair.join(' and '));
    for (const step of pair) assert.equal(await isDirty(page, step), false, step);
  }
}));

test('each saves alone and the other keeps what was typed', () => inPage(async (page) => {
  await open(page, ['titlebar', 'sidebar']);
  const before = storedSettings();
  await flip(page, 'titlebar', 'titlebar_show_title');
  await flip(page, 'sidebar', 'sidebar_accent_edge');
  const typed = await page.isChecked(`${form('sidebar')} [name="sidebar_accent_edge"]`);
  assert.equal((await save(page, 'titlebar')).success, true);
  await says(page, 'titlebar', 'Saved.');
  let now = storedSettings();
  assert.deepEqual(moved(now, before), ['titlebar_config.show_title']);
  assert.deepEqual([await isDirty(page, 'titlebar'), await isDirty(page, 'sidebar')], [false, true]);
  assert.equal(await page.isChecked(`${form('sidebar')} [name="sidebar_accent_edge"]`), typed);
  // Drawn again, the first one works as before.
  await flip(page, 'titlebar', 'titlebar_show_title');
  assert.equal((await save(page, 'titlebar')).success, true);
  await says(page, 'titlebar', 'Saved.');
  assert.equal((await save(page, 'sidebar')).success, true);
  await says(page, 'sidebar', 'Saved.');
  now = storedSettings();
  assert.deepEqual(moved(now, before), ['sidebar_config.accent_edge']);
  assert.equal(await page.evaluate(() => Object.keys(sessionStorage).filter((key) => key.startsWith('dlux.systemSetupState')).length), 0);
}));

test('a refused step is drawn with its reason and the other stays', () => inPage(async (page) => {
  await open(page, ['backups', 'search']);
  await flip(page, 'search', 'titlebar_global_search_include_data');
  await page.evaluate((selector) => {
    const field = document.querySelector(`${selector} [name="backup_auto_export_target"]`);
    field.value = '../out';
    field.dispatchEvent(new Event('input', { bubbles: true }));
  }, form('backups'));
  const before = storedSettings();
  assert.equal((await save(page, 'backups')).success, false);
  await page.waitForSelector(`${form('backups')} [data-dlux-save-refusal]`);
  await page.waitForFunction((selector) => document.activeElement?.matches(`${selector} [name="backup_auto_export_target"]`), form('backups'));
  assert.equal(await page.inputValue(`${form('backups')} [name="backup_auto_export_target"]`), '../out');
  assert.deepEqual([await isDirty(page, 'backups'), await isDirty(page, 'search')], [true, true]);
  assert.deepEqual(storedSettings(), before);
  await page.fill(`${form('backups')} [name="backup_auto_export_target"]`, 'copies');
  assert.equal((await save(page, 'backups')).success, true);
  await says(page, 'backups', 'Saved.');
  assert.equal(JSON.parse(storedSettings()['backup_config.auto_export_target']), 'copies');
  assert.equal(await isDirty(page, 'search'), true);
}));

test('the password is asked for, and calling it off keeps the change', () => inPage(async (page) => {
  await open(page, ['email', 'layout']);
  await page.fill(`${form('email')} [name="email_config_default_from_email"]`, 'new@example.com');
  const before = storedSettings();
  await page.evaluate(() => fetch('/e2e/password-earlier/'));
  await page.locator(`${form('email')} .dlux-btn-submit`).click();
  const window = '[data-dlux-confirm-modal].show';
  await page.waitForSelector(`${window} [data-dlux-confirm-password]`);
  await page.waitForTimeout(400);
  await page.locator(`${window} [data-bs-dismiss="modal"]`).first().click();
  await page.waitForSelector(window, { state: 'hidden' });
  await page.waitForFunction((selector) => window.dluxUnsavedGuard.isDirty(document.querySelector(selector)), form('email'), { timeout: 5000 });
  assert.deepEqual(storedSettings(), before);
  await page.locator(`${form('email')} .dlux-btn-submit`).click();
  await page.waitForSelector(`${window} [data-dlux-confirm-password]`);
  await page.waitForTimeout(400);
  await page.fill(`${window} [data-dlux-confirm-password]`, CREDENTIALS.password);
  await page.click(`${window} [data-dlux-confirm-submit]`);
  await says(page, 'email', 'Saved.');
  assert.equal(JSON.parse(storedSettings()['email_config.default_from_email']), 'new@example.com');
}));

test('a save keeps the keyboard at Save and is read out', () => inPage(async (page) => {
  await open(page, ['titlebar', 'sidebar']);
  const atSave = (step) => page.waitForFunction((selector) => document.activeElement?.matches(`${selector} .dlux-btn-submit`), form(step), { timeout: 4000 });
  await page.evaluate(() => { window.statusLine = document.querySelector('[data-dlux-step-status="titlebar"]'); });
  assert.equal(await page.evaluate(() => window.statusLine.getAttribute('role')), 'status');
  for (const time of ['first', 'second']) {
    await flip(page, 'titlebar', 'titlebar_show_title');
    await page.locator(`${form('titlebar')} .dlux-btn-submit`).focus();
    await page.keyboard.press('Enter');
    await says(page, 'titlebar', 'Saved.');
    await atSave('titlebar').catch(() => assert.fail(`${time} save: the focus is lost`));
  }
  assert.equal(await page.evaluate(() => window.statusLine.isConnected), true, 'the same line speaks each time');
  // Somebody who went on to the other step meanwhile stays there.
  await page.route('**/sys/settings/step/titlebar/', async (route) => { await new Promise((r) => setTimeout(r, 600)); await route.continue(); });
  await page.locator(`${form('titlebar')} .dlux-btn-submit`).click();
  await page.locator(`${form('sidebar')} .dlux-btn-submit`).focus();
  await says(page, 'titlebar', 'Saved.');
  await atSave('sidebar');
}));

test('nothing can be typed into a step while it is saved', () => inPage(async (page) => {
  await open(page, ['branding', 'titlebar']);
  const field = page.locator(`${form('branding')} [name="footer_text"]`);
  await page.route('**/sys/settings/step/branding/', async (route) => { await new Promise((r) => setTimeout(r, 800)); await route.continue(); });
  await field.fill('One footer');
  await field.press('Enter');
  await page.waitForFunction((selector) => document.querySelector(selector).inert, form('branding'), { timeout: 700 });
  await page.keyboard.type('lost');
  await says(page, 'branding', 'Saved.');
  assert.equal(await page.inputValue(`${form('branding')} [name="footer_text"]`), 'One footer');
  assert.equal(JSON.parse(storedSettings()['layout_config.footer_text']), 'One footer');
  assert.equal(await page.evaluate((selector) => document.querySelector(selector).inert, form('branding')), false);
  // Without an answer it can be used again, as it was typed.
  await page.unroute('**/sys/settings/step/branding/');
  await page.route('**/sys/settings/step/branding/', (route) => route.fulfill({ status: 503, body: 'x' }));
  await field.fill('Two footers');
  await page.locator(`${form('branding')} .dlux-btn-submit`).focus();
  await page.keyboard.press('Enter');
  await says(page, 'branding');
  assert.equal(await page.evaluate((selector) => document.querySelector(selector).inert, form('branding')), false);
  assert.equal(await page.evaluate((selector) => document.activeElement.matches(`${selector} .dlux-btn-submit`), form('branding')), true);
  assert.equal(await field.inputValue(), 'Two footers');
  assert.equal(await isDirty(page, 'branding'), true);
}));

test('signed out meanwhile: the step says so, and is saved after signing in again', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const press = () => page.locator(`${form('branding')} .dlux-btn-submit`).click();
  try {
    await open(page, ['branding', 'titlebar']);
    await page.fill(`${form('branding')} [name="footer_text"]`, 'Kept footer');
    await ctx.clearCookies({ name: 'sessionid' });
    await press();
    await says(page, 'branding', 'You are signed out, so this was not saved. Sign in with your own account in another tab, then press Save here again.');
    assert.equal(await isDirty(page, 'branding'), true);
    const tab = await ctx.newPage();
    await tab.goto(`${BASE}/accounts/login/`, { waitUntil: 'load' });
    await tab.fill('input[name="username"]', CREDENTIALS.username);
    await tab.fill('input[name="password"]', CREDENTIALS.password);
    await Promise.all([tab.waitForURL((url) => !url.pathname.includes('/login/')), tab.click('button[type="submit"]')]);
    await press();
    await says(page, 'branding', 'Saved.');
    assert.equal(JSON.parse(storedSettings()['layout_config.footer_text']), 'Kept footer');
    await page.route('**/sys/settings/step/branding/', (route) => route.abort());
    await press();
    await says(page, 'branding', 'The server did not answer, so this may already be saved. Check before you save again.');
  } finally { await ctx.close(); }
});

test('leaving with something unsaved asks, by a link and by Back, one step after the other', () => inPage(async (page) => {
  const asked = '#dluxUnsavedModal';
  const answer = async (choice) => {
    await page.waitForSelector(`${asked}.show`);
    await page.waitForTimeout(400);
    await page.locator(`${asked} [data-dlux-unsaved-${choice}]`).last().click();
    await page.waitForFunction(() => !document.body.classList.contains('dlux-modal-stacked-open'));
  };
  const toUsers = () => page.evaluate(() => document.querySelector('[data-dlux-inplace-links] a[href="/sys/users/"]').click());
  const here = () => new URL(page.url()).pathname;
  const url = page.locator(`${form('homepage')} [name="home_url"]`);

  await page.goto(`${BASE}/sys/logs/`, { waitUntil: 'load' });
  await open(page, ['homepage', 'titlebar']);
  const own = here();
  await page.evaluate(() => { window.sameDocument = true; });
  const before = storedSettings();
  // Nothing changed, nothing asked; and the way back starts the steps again.
  await toUsers();
  await page.waitForURL('**/sys/users/');
  assert.equal(await page.evaluate(() => window.sameDocument), true, 'switched in place');
  await page.goBack();
  await page.waitForSelector(form('homepage'));
  await page.waitForTimeout(400);

  await url.fill('/typed/');
  await flip(page, 'titlebar', 'titlebar_show_title');
  await toUsers();
  await answer('stay');
  assert.deepEqual([here(), await url.inputValue()], [own, '/typed/']);
  await page.goForward();
  await answer('stay');
  assert.deepEqual([here(), await url.inputValue(), await isDirty(page, 'titlebar')], [own, '/typed/', true]);

  // Saved, and then the other one is asked for.
  await toUsers();
  await answer('save');
  await answer('discard');
  await page.waitForURL('**/sys/users/');
  assert.deepEqual(moved(storedSettings(), before), ['home_url', 'homepage_config.default_url']);

  // Refused: the page stays, with the reason.
  await open(page, ['backups']);
  await page.evaluate((selector) => {
    const field = document.querySelector(`${selector} [name="backup_auto_export_target"]`);
    field.value = '../out';
    field.dispatchEvent(new Event('input', { bubbles: true }));
  }, form('backups'));
  await toUsers();
  await answer('save');
  await page.waitForSelector(`${form('backups')} [data-dlux-save-refusal]`);
  assert.equal(await isDirty(page, 'backups'), true);
  assert.notEqual(here(), '/sys/users/');
  await toUsers();
  await answer('discard');
  await page.waitForURL('**/sys/users/');
}));
