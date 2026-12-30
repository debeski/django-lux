// Options greyed out by their switch survive a save.
//
// A disabled control posts nothing, exactly like an unchecked box, so saving a
// System Settings step with its main switch off once cleared everything under
// it. Here every switch is on and no option under it is at its default. Each is
// switched off and saved, every step is saved as it stands, and each is switched
// back on: only the switches themselves may ever change. A first save of every
// step comes before all that, since it writes defaults that were never stored.

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, storedSettings, chromium, BASE, shownAgain } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const MODAL = '#universalDynamicModal';
const FORM = `${MODAL}.show .dlux-system-setup-form`;

// step, the control, its value while off (a choice) and what it may change in storage
const SWITCHES = [
  ['homepage', 'public_root', null, ['homepage_config.public.enabled', 'public_root_config.public_root']],
  ['notifications', 'notifications_enabled', null, ['notification_config.enabled']],
  ['sidebar', 'sidebar_enabled', null, ['sidebar_config.enabled']],
  // The seed leaves the toolbar no tool but the theme picker, so this one locks the toolbar's switch.
  ['appearance', 'allow_user_theme_override', null, ['theme_config.allow_user_theme_override']],
  ['navbar', 'navbar_enabled', null, ['navbar_config.enabled']],
  ['titlebar', 'titlebar_show_logo', null, ['titlebar_config.show_logo']],
  ['titlebar', 'titlebar_user_hub_style', ['titlebar_actions', 'dropdown'], ['titlebar_config.user_hub_style']],
  ['security', 'login_lockout_enabled', null, ['auth_config.login_lockout_enabled']],
  ['security', 'enforce_strong_passwords', null, ['auth_config.enforce_strong_passwords']],
  ['security', 'inactivity_timeout_enabled', null, ['auth_config.inactivity_timeout_enabled']],
  ['security', 'public_registration_enabled', null, ['registration_config.public_registration_enabled']],
  ['security', 'signin_google_enabled', null, ['extra_config.signin.google.enabled']],
  ['security', 'signin_apple_enabled', null, ['extra_config.signin.apple.enabled']],
  ['login_page', 'login_style', ['fullpage', 'split'], ['login_config.style']],
  ['login_page', 'login_logo_treatment', ['plate', 'none'], ['login_config.logo_treatment']],
  ['search', 'titlebar_global_search_mode', ['always', 'disabled'],
    ['search_config.enabled', 'search_config.display_mode', 'titlebar_config.global_search_mode']],
  ['extras', 'weather_enabled', null, ['extra_config.weather.enabled']],
  ['extras', 'ocr_enabled', null, ['extra_config.ocr.enabled']],
  ['email', 'email_config_enabled', null, ['email_config.enabled', 'email_config.switched_off']],
  ['backups', 'backup_scheduled_enabled', null, ['backup_config.scheduled_enabled']],
];

let server, browser;
before(async () => {
  server = await startServer({
    everyOption: true, weather: true, ocrModels: true, environment: { DLUX_E2E_SOCIAL: 'google,apple' },
  });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function openStep(page, step) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
  await page.click(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`);
  await page.waitForSelector(FORM);
  await page.waitForTimeout(400);
}

async function save(page, what) {
  await shownAgain(page, () => send(page, what));
}

async function send(page, what) {
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes('/sys/settings/step/'));
  await page.click(`${MODAL} .dlux-btn-submit`);
  const confirm = page.locator('[data-dlux-confirm-modal].show');
  if (what === 'ocr_enabled') {
    await confirm.waitFor();
    // Asked for only once ten minutes have passed since the sign-in.
    const password = confirm.locator('[data-dlux-confirm-password]');
    if (await password.isVisible()) await password.fill(CREDENTIALS.password);
    await confirm.locator('[data-dlux-confirm-submit]').click();
  }
  const status = (await answer).status();
  // A page that loads again has no modal at all for a moment.
  await page.waitForFunction((modal) => document.querySelector(modal)?.classList.contains('show') === false, MODAL, { timeout: 30000 })
    .catch(async () => {
      const said = await page.$$eval(`${FORM} .invalid-feedback, ${FORM} .alert-danger`, (all) => all.map((e) => e.innerText.trim()).filter(Boolean));
      assert.fail(`${what}: the window stayed open after a ${status} answer: ${said.join(' / ')}`);
    });
}

async function set(page, name, choice, on) {
  if (choice) {
    const value = choice[on ? 0 : 1];
    await page.locator(`${FORM} label`).filter({ has: page.locator(`[name="${name}"][value="${value}"]`) }).first().click();
  } else {
    const box = page.locator(`${FORM} input[type="checkbox"][name="${name}"]`).first();
    assert.equal(await box.isChecked(), !on, `${name} starts ${on ? 'off' : 'on'}`);
    await box.click();
  }
  await page.waitForTimeout(250);
}

// The weather widget has no relay behind it here and answers 503.
const unexpected = (errors) => errors.filter((error) => !error.includes('status of 503'));
const changed = (a, b) => [...new Set([...Object.keys(a), ...Object.keys(b)])].filter((key) => a[key] !== b[key]).sort();

async function saveEveryStep(page) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
  const steps = await page.$$eval('.dlux-system-settings-tile[data-dlux-settings-step]', (all) => all.map((tile) => tile.dataset.dluxSettingsStep));
  assert.ok(steps.length > 15);
  const lost = {};
  let last = storedSettings();
  for (const step of steps) {
    await openStep(page, step);
    await save(page, step);
    const now = storedSettings();
    const extra = changed(last, now).map((key) => `${key}: ${last[key]} -> ${now[key]}`);
    if (extra.length) lost[step] = extra;
    last = now;
  }
  return lost;
}

describe('greyed settings keep their values', { concurrency: 1 }, () => {
  let start;

  test('a first save only fills in what was never stored', async () => {
    const { page, ctx, errors } = await loggedInPage(browser);
    const lost = Object.values(await saveEveryStep(page)).flat();
    // The first save of Components settles the style of the Options page.
    assert.deepEqual(lost.filter((line) => !/: (undefined|null) -> /.test(line)), ['options_style_rev: 0 -> 1']);
    assert.deepEqual(unexpected(errors), []);
    await ctx.close();
  });

  test('switching each one off and saving changes only the switch', async () => {
    const { page, ctx, errors } = await loggedInPage(browser);
    start = storedSettings();
    const lost = {};
    let last = start;
    for (const [step, name, choice, allowed] of SWITCHES) {
      await openStep(page, step);
      await set(page, name, choice, false);
      await save(page, name);
      const now = storedSettings();
      const extra = changed(last, now).filter((key) => !allowed.includes(key)).map((key) => `${key}: ${last[key]} -> ${now[key]}`);
      if (extra.length) lost[name] = extra;
      assert.ok(changed(last, now).length, `${name} was saved`);
      last = now;
    }
    assert.deepEqual(lost, {});
    assert.deepEqual(unexpected(errors), []);
    await ctx.close();
  });

  test('saving every step as it stands changes nothing', async () => {
    const { page, ctx, errors } = await loggedInPage(browser);
    assert.deepEqual(await saveEveryStep(page), {});
    assert.deepEqual(unexpected(errors), []);
    await ctx.close();
  });

  test('switching each one back on restores everything', async () => {
    const { page, ctx, errors } = await loggedInPage(browser);
    for (const [step, name, choice] of [...SWITCHES].reverse()) {
      await openStep(page, step);
      await set(page, name, choice, true);
      await save(page, name);
    }
    const end = storedSettings();
    assert.deepEqual(changed(start, end).map((key) => `${key}: ${start[key]} -> ${end[key]}`), []);
    assert.deepEqual(unexpected(errors), []);
    await ctx.close();
  });
});
