// The scripts of the settings steps: they start with a step's markup, wherever it is, and
// end with it.
//
// A settings window holds only its own step (dlux/forms/settings_steps/), so what a script
// reads from another one comes from its own step's markup (`_step_attrs()` in
// dlux/forms/settings_steps/base.py); where the other step is in the form, as in the first
// setup, its live controls count.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, openWizard, chromium, BASE, shownAgain, storedSettings } from './server.mjs';

const MODAL = '#universalDynamicModal';
const FORM = `${MODAL}.show .dlux-system-setup-form`;
const WIZARD = '.dlux-system-setup-form';
const TILE = '.dlux-system-settings-tile[data-dlux-settings-step]';

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

// The weather widget has no relay behind it here (503), and a page of a site that is not
// set up answers background requests with 409.
const unexpected = (errors) => errors.filter((error) => !/status of (503|409)/.test(error));

async function useLanguage(page, language) {
  assert.equal(await page.evaluate(async (value) => {
    const token = (document.querySelector('meta[name="csrf-token"]') || {}).content
      || document.querySelector('[name="csrfmiddlewaretoken"]').value;
    const answer = await fetch('/sys/api/preferences/update/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token },
      body: JSON.stringify({ language: value, theme: 'light' }),
    });
    return answer.status;
  }, language), 200);
}

/** Keep only the steps `keep` names of the markup the server sends; without names, the shown one. */
async function onlySteps(page, url, keep = []) {
  const parser = await page.context().newPage();
  await page.route(url, async (route) => {
    const response = await route.fetch();
    const type = response.headers()['content-type'] || '';
    const text = await response.text();
    const cut = (html) => parser.evaluate(({ markup, names }) => {
      const doc = new DOMParser().parseFromString(markup, 'text/html');
      doc.querySelectorAll('.wizard-step').forEach((step) => {
        const stays = names.length ? names.includes(step.dataset.dluxSetupStep) : !step.classList.contains('d-none');
        if (!stays) step.remove();
        else step.classList.remove('d-none');
      });
      return markup.trimStart().startsWith('<!') ? `<!DOCTYPE html>${doc.documentElement.outerHTML}` : doc.body.innerHTML;
    }, { markup: html, names: keep });
    if (type.includes('json')) {
      const answer = JSON.parse(text);
      if (answer.html) answer.html = await cut(answer.html);
      await route.fulfill({ response, json: answer });
    } else {
      await route.fulfill({ response, body: await cut(text) });
    }
  });
  return async () => { await page.unroute(url); await parser.close(); };
}

async function openStep(page, step) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
  await page.click(`${TILE.replace(']', `="${step}"]`)}`);
  await page.waitForSelector(FORM);
  await page.waitForFunction((form) => window.DluxAssets.missing(document.querySelector(form)).length === 0, FORM);
  // Bootstrap ignores a click on Close while the window still opens.
  await page.waitForFunction((modal) => !window.bootstrap.Modal.getInstance(modal)._isTransitioning, MODAL);
  await page.waitForTimeout(300);
}

async function save(page) {
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes('/sys/settings/step/'));
  await shownAgain(page, async () => {
    await page.click(`${MODAL} .dlux-btn-submit`);
    const response = await answer;
    assert.equal(response.status(), 200, await response.text());
  });
}

// It starts on where the server is set up to send.
const emailOn = async (page) => {
  if (!await page.locator(`${WIZARD} [name="email_config_enabled"]`).isChecked()) await flip(page, WIZARD, 'email_config_enabled');
};
const flip = (page, form, name) => page.locator(`${form} input[type="checkbox"][name="${name}"]`).click();
const isOpen = (page, form, name) => page.$eval(`${form} [name="${name}"]`, (control) => !control.disabled);
const isDirty = (page) => page.evaluate((form) => window.dluxUnsavedGuard.isDirty(document.querySelector(form)), FORM);

async function setSwitches(page, step, wanted) {
  await openStep(page, step);
  for (const [name, on] of Object.entries(wanted)) {
    if (await page.locator(`${FORM} [name="${name}"]`).isChecked() !== on) await flip(page, FORM, name);
  }
  await save(page);
}

async function pick(page, form, name, value) {
  await page.locator(`${form} label`).filter({ has: page.locator(`[name="${name}"][value="${value}"]`) }).first().click();
}

const changed = (a, b) => [...new Set([...Object.keys(a), ...Object.keys(b)])].filter((key) => a[key] !== b[key]).sort();

// One setting of each step, by a click: its control and where it is stored.
const STEPS = {
  branding: ['[name="footer_enabled"]', /^layout_config\.footer/],
  languages: ['[name="allow_user_language_override"]', /^language_config\.allow_user_language_override$/],
  email: ['[name="email_config_enabled"]', /^email_config\.(enabled|switched_off)$/],
  security: ['[name="prevent_multiple_active_sessions"]', /^(auth_config\.)?prevent_multiple_active_sessions$/],
  appearance: ['[name="allow_user_font_override"]', /^typography_config\.allow_user_font_override$/],
  titlebar: ['[name="titlebar_show_home_button"]', /^titlebar_config\.show_home_button$/],
  sidebar: ['[name="sidebar_accent_edge"]', /^sidebar_config\.accent_edge$/],
  bottom_bar: ['[name="bottom_bar_enabled"]', /^bottom_bar_config\./],
  navbar: ['[name="navbar_enabled"]', /^navbar_config\.enabled$/],
  ribbon: ['[name="ribbon_title"]', /ribbon/],
  tables: ['[name="zebra_striping"]', /zebra_striping$/],
  layout: [['default_modal_size', 'wide', 'compact'], /(modal_size|^options_style_rev)$/],
  homepage: ['[name="allow_user_home_url"]', /^(profile_config\.allow_user_home_url|homepage_config\.allow_user_override)$/],
  login_page: ['[name="login_show_logo"]', /^login_config\.show_logo$/],
  profile: ['[data-profile-key]', /^profile_config\./],
  search: ['[name="titlebar_global_search_include_data"]', /include_data$/],
  notifications: ['[name="notification_drawer_enabled"]', /^notification_config\.drawer\.enabled$/],
  logging: ['[data-log-default-action]', /^log_config\./],
  backups: ['[name="backup_auto_retry_enabled"]', /^backup_config\.auto_retry/],
  extras: ['[name="entry_clipboard_enabled"]', /^extra_config\.entry_clipboard\./],
};

describe('every step from its window', { concurrency: 1 }, () => {
  let server;
  before(async () => {
    server = await startServer({
      everyOption: true, weather: true, ocrModels: true, environment: { DLUX_E2E_SOCIAL: 'google,apple' },
    });
  }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  for (const language of ['en', 'ar']) {
    test(`opened, changed and saved: ${language}`, async () => {
      const { ctx, page, errors } = await loggedInPage(browser);
      try {
        await useLanguage(page, language);
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
        assert.deepEqual(await page.$$eval(TILE, (all) => all.map((tile) => tile.dataset.dluxSettingsStep)), Object.keys(STEPS));
        const wrong = {};
        let last = storedSettings();
        for (const [step, [control, stored]] of Object.entries(STEPS)) {
          await openStep(page, step);
          const steps = await page.$$eval(`${FORM} .wizard-step`, (all) => all.map((one) => one.dataset.dluxSetupStep));
          assert.deepEqual(steps, [step]);
          assert.equal(await isDirty(page), false, `opening ${step} is a change`);
          assert.equal(await page.$eval(`${MODAL} [data-dlux-system-settings-preview]`, (button) => button.dataset.previewStep), step);
          if (Array.isArray(control)) {
            const [name, ...values] = control;
            const now = await page.$eval(`${FORM} [name="${name}"]:checked`, (input) => input.value);
            const next = values.find((value) => value !== now);
            await page.locator(`${FORM} label`).filter({ has: page.locator(`[name="${name}"][value="${next}"]`) }).first().click();
          } else await page.locator(`${FORM} ${control}`).first().click();
          await page.waitForTimeout(100);
          assert.equal(await isDirty(page), true, `${step} was changed`);
          await save(page);
          const now = storedSettings();
          const all = changed(last, now);
          // A first save also fills in what was never stored.
          const others = all.filter((key) => !stored.test(key) && !['undefined', 'null'].includes(String(last[key])))
            .map((key) => `${key}: ${last[key]} -> ${now[key]}`);
          if (!all.some((key) => stored.test(key)) || others.length) wrong[step] = { changed: all, others };
          last = now;
        }
        assert.deepEqual(wrong, {});
        assert.deepEqual(unexpected(errors), []);
      } finally { await ctx.close(); }
    });
  }
});

describe('what a step reads from another one, without it in the form', { concurrency: 1 }, () => {
  let server;
  before(async () => { server = await startServer({ everyOption: true }); }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  const withPage = (run) => async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await run(page);
      assert.deepEqual(unexpected(errors), []);
    } finally { await ctx.close(); }
  };

  const placeThemePicker = async (page, place) => {
    await openStep(page, 'appearance');
    await pick(page, FORM, 'theme_picker_location', place);
    await save(page);
    assert.equal(storedSettings()['theme_config.theme_picker_location'], JSON.stringify(place));
  };

  test('the sidebar toolbar follows the theme choice of the Appearance step', withPage(async (page) => {
    await placeThemePicker(page, 'sidebar_toolbar');
    // Every other tool of the toolbar is off here, so the theme picker alone decides.
    await openStep(page, 'sidebar');
    assert.equal(await page.locator(`${FORM} [name="allow_user_theme_override"], ${FORM} [data-setup-theme-allowed]`).count(), 0);
    assert.equal(await page.locator(`${FORM} [name="sidebar_enable_reorder"], ${FORM} [name="sidebar_allow_user_density"]`)
      .evaluateAll((all) => all.some((box) => box.checked)), false);
    assert.equal(await isOpen(page, FORM, 'sidebar_enable_toolbar'), true);

    await setSwitches(page, 'appearance', { allow_user_theme_override: false });
    await openStep(page, 'sidebar');
    assert.equal(await isOpen(page, FORM, 'sidebar_enable_toolbar'), false);
    await setSwitches(page, 'appearance', { allow_user_theme_override: true });
  }));

  test('the sidebar toolbar has the theme picker only where that is placed there', withPage(async (page) => {
    const toolbar = () => page.$eval(`${FORM} [name="sidebar_enable_toolbar"]`, (box) => ({ open: !box.disabled, on: box.checked }));
    for (const place of ['titlebar', 'disabled']) {
      await placeThemePicker(page, place);
      await openStep(page, 'sidebar');
      assert.deepEqual(await toolbar(), { open: false, on: true }, place);
    }
    await placeThemePicker(page, 'sidebar_toolbar');
    await openStep(page, 'sidebar');
    assert.deepEqual(await toolbar(), { open: true, on: true });

    // Without the toolbar the picker is in the titlebar, and the toolbar can come back.
    await flip(page, FORM, 'sidebar_enable_toolbar');
    await save(page);
    await openStep(page, 'sidebar');
    assert.deepEqual(await toolbar(), { open: true, on: false });
    await flip(page, FORM, 'sidebar_enable_toolbar');
    assert.deepEqual(await toolbar(), { open: true, on: true });
    await save(page);
    await openStep(page, 'sidebar');
    assert.deepEqual(await toolbar(), { open: true, on: true });
  }));

  test('the place of the theme picker follows the switches of the Sidebar step', withPage(async (page) => {
    const place = () => page.$eval(`${FORM} [name="theme_picker_location"][value="sidebar_toolbar"]`, (input) => !input.disabled);
    await openStep(page, 'appearance');
    assert.equal(await page.locator(`${FORM} [name="sidebar_enabled"]`).count(), 0);
    assert.equal(await place(), true);
    await setSwitches(page, 'sidebar', { sidebar_enabled: false });
    await openStep(page, 'appearance');
    assert.equal(await place(), false);
    await setSwitches(page, 'sidebar', { sidebar_enabled: true });
    await openStep(page, 'appearance');
    assert.equal(await place(), true);
  }));

  test('the mail password is asked for while a setting of the Security step needs mail and none is saved', withPage(async (page) => {
    const saysMissing = () => page.$eval(`${FORM} [name="email_config_password"]`, (input) => input.validity.customError);
    // One is saved here, so the empty box is in order.
    const asked = async () => {
      assert.equal(await saysMissing(), false);
      await page.$eval(`${FORM} [data-dlux-setup-step="email"]`, (step) => { step.dataset.dluxMailPasswordStored = 'false'; });
      await page.locator(`${FORM} [name="email_config_username"]`).dispatchEvent('change');
      await page.waitForTimeout(100);
      return saysMissing();
    };
    const store = async (switches) => {
      await setSwitches(page, 'security', switches);
      await openStep(page, 'email');
      if (await page.$eval(`${FORM} [name="email_config_secret_storage"]:checked`, (input) => input.value) !== 'encrypted_db') {
        await pick(page, FORM, 'email_config_secret_storage', 'encrypted_db');
      }
      await page.fill(`${FORM} [name="email_config_username"]`, 'sender@example.com');
      await page.waitForTimeout(100);
    };
    await store({ public_registration_enabled: true, email_2fa: false });
    assert.equal(await page.locator(`${FORM} [name="public_registration_enabled"], ${FORM} [name="email_2fa"]`).count(), 0);
    assert.equal(await asked(), true);
    await store({ public_registration_enabled: false, email_2fa: true });
    assert.equal(await asked(), true);
    await store({ public_registration_enabled: false, email_2fa: false });
    assert.equal(await asked(), false);
  }));

  test('a language is added without the names of the Branding step, and named there', withPage(async (page) => {
    await openStep(page, 'languages');
    const names = JSON.parse(storedSettings()['system_names.en'] || '""');
    await page.fill(`${FORM} [data-language-code-input]`, 'fr');
    await page.fill(`${FORM} [data-language-name-input]`, 'Français');
    await page.click(`${FORM} [data-language-add]`);
    assert.equal(await page.locator(`${FORM} [data-language-row][data-language-code="fr"]`).count(), 1);
    assert.equal(await page.locator(`${FORM} [data-system-name-row]`).count(), 0);
    await save(page);
    assert.equal(JSON.parse(storedSettings()['system_names.en'] || '""'), names);

    await openStep(page, 'branding');
    await page.fill(`${FORM} [data-system-name-row][data-language-code="fr"] [data-system-name-input]`, 'Système');
    await save(page);
    const stored = storedSettings();
    assert.equal(stored['system_names.fr'], '"Système"');
    assert.equal(stored['language_config.languages.fr.name'], '"Français"');
  }));

  test('a window keeps its own font where the form has no fonts to choose', withPage(async (page) => {
    const font = () => page.$eval(MODAL, (modal) => modal.style.fontFamily);
    await openStep(page, 'titlebar');
    await flip(page, FORM, 'titlebar_show_title');
    await page.waitForFunction(() => document.querySelector('.dlux-preview-backdrop:not([hidden])'), null, { timeout: 20000 });
    assert.equal(await font(), '');
    await openStep(page, 'appearance');
    await page.$$eval(`${FORM} .dlux-lang-font-select`, (all) => all.forEach((select) => {
      select.value = Array.from(select.options).find((option) => !option.disabled && option.value !== select.value).value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    }));
    await page.waitForFunction((modal) => document.querySelector(modal).style.fontFamily !== '', MODAL, { timeout: 20000 });
  }));
});

describe('one allowed theme', { concurrency: 1 }, () => {
  let server;
  before(async () => { server = await startServer({}); }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  test('is no choice for the sidebar toolbar', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await setSwitches(page, 'sidebar', { sidebar_enable_reorder: false, sidebar_allow_user_density: false });
      await openStep(page, 'sidebar');
      assert.equal(await isOpen(page, FORM, 'sidebar_enable_toolbar'), true);
      await openStep(page, 'appearance');
      await page.$$eval(`${FORM} [data-setup-theme-allowed]`, (all) => all.slice(1).forEach((box) => { if (box.checked) box.click(); }));
      await save(page);
      await openStep(page, 'sidebar');
      assert.equal(await page.$eval(`${FORM} .wizard-step`, (step) => step.dataset.dluxAllowedThemeCount), '1');
      assert.equal(await isOpen(page, FORM, 'sidebar_enable_toolbar'), false);
      assert.deepEqual(unexpected(errors), []);
    } finally { await ctx.close(); }
  });
});

describe('what a step reads from another one, live in the first setup', { concurrency: 1 }, () => {
  let server;
  let session;
  before(async () => {
    server = await startServer({ configured: false, sidebarFolder: true });
    session = await loggedInPage(browser);
  }, { timeout: 120000 });
  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  const inSetup = (run) => async () => {
    const { page, errors } = session;
    errors.length = 0;
    await openWizard(page);
    await run(page);
    assert.deepEqual(unexpected(errors), []);
    await page.evaluate(() => sessionStorage.clear());
  };
  const goTo = (page, slug) => page.evaluate((name) => {
    const steps = Array.from(document.querySelectorAll('.wizard-step'));
    const index = steps.findIndex((step) => step.dataset.dluxSetupStep === name);
    document.querySelector(`[data-dlux-wizard-step-target="${index}"]`).click();
  }, slug);
  // What the server wrote on the step is the opposite, so only the live control can answer.
  const misleadStep = (page, slug, data) => page.$eval(`[data-dlux-setup-step="${slug}"]`, (step, attributes) => {
    Object.entries(attributes).forEach(([name, value]) => {
      if (!step.hasAttribute(name)) throw new Error(`${name} is not on the step`);
      step.setAttribute(name, value);
    });
  }, data);

  test('the sidebar toolbar follows the theme choice', inSetup(async (page) => {
    await misleadStep(page, 'sidebar', { 'data-allow-user-theme-override': 'false', 'data-dlux-allowed-theme-count': '0' });
    await goTo(page, 'sidebar');
    for (const name of ['sidebar_enable_reorder', 'sidebar_allow_user_density']) {
      if (await page.locator(`${WIZARD} [name="${name}"]`).isChecked()) await flip(page, WIZARD, name);
    }
    assert.equal(await isOpen(page, WIZARD, 'sidebar_enable_toolbar'), true);
    await goTo(page, 'appearance');
    await flip(page, WIZARD, 'allow_user_theme_override');
    assert.equal(await isOpen(page, WIZARD, 'sidebar_enable_toolbar'), false);
    await flip(page, WIZARD, 'allow_user_theme_override');
    assert.equal(await isOpen(page, WIZARD, 'sidebar_enable_toolbar'), true);
    await page.$$eval(`${WIZARD} [data-setup-theme-allowed]`, (all) => all.slice(1).forEach((box) => { if (box.checked) box.click(); }));
    assert.equal(await isOpen(page, WIZARD, 'sidebar_enable_toolbar'), false);
  }));

  test('the sidebar toolbar follows the place of the theme picker', inSetup(async (page) => {
    await misleadStep(page, 'sidebar', { 'data-dlux-theme-picker-location': 'titlebar' });
    await goTo(page, 'sidebar');
    for (const name of ['sidebar_enable_reorder', 'sidebar_allow_user_density']) {
      if (await page.locator(`${WIZARD} [name="${name}"]`).isChecked()) await flip(page, WIZARD, name);
    }
    for (const [place, open] of [['titlebar', false], ['disabled', false], ['sidebar_toolbar', true]]) {
      await goTo(page, 'appearance');
      await pick(page, WIZARD, 'theme_picker_location', place);
      await goTo(page, 'sidebar');
      assert.equal(await isOpen(page, WIZARD, 'sidebar_enable_toolbar'), open, place);
    }
    // Switched off, it moves the picker to the titlebar; it must still switch on again.
    await flip(page, WIZARD, 'sidebar_enable_toolbar');
    assert.equal(await page.$eval(`${WIZARD} [name="theme_picker_location"]:checked`, (input) => input.value), 'titlebar');
    assert.equal(await isOpen(page, WIZARD, 'sidebar_enable_toolbar'), true);
    await flip(page, WIZARD, 'sidebar_enable_toolbar');
    assert.equal(await page.locator(`${WIZARD} [name="sidebar_enable_toolbar"]`).isChecked(), true);
  }));

  test('the place of the theme picker follows the sidebar', inSetup(async (page) => {
    await misleadStep(page, 'appearance', { 'data-sidebar-enabled': 'false', 'data-sidebar-enable-toolbar': 'false' });
    const place = () => page.$eval(`${WIZARD} [name="theme_picker_location"][value="sidebar_toolbar"]`, (input) => [!input.disabled, input.checked]);
    await goTo(page, 'sidebar');
    await flip(page, WIZARD, 'sidebar_enable_toolbar');
    assert.deepEqual(await place(), [false, false]);
    assert.equal(await page.$eval(`${WIZARD} [name="theme_picker_location"]:checked`, (input) => input.value), 'titlebar');
    await flip(page, WIZARD, 'sidebar_enable_toolbar');
    assert.deepEqual(await place(), [true, false]);
    await flip(page, WIZARD, 'sidebar_enabled');
    assert.deepEqual(await place(), [false, false]);
  }));

  test('the navbar starts from the sidebar as it stands', inSetup(async (page) => {
    await page.$eval('.dlux-navbar-sidebar-data', (given) => { given.value = '{"entries":[]}'; });
    await goTo(page, 'sidebar');
    await page.locator(`${WIZARD} [data-sidebar-builder] [data-tree-list] > .dlux-tree__item > .dlux-tree__row .dlux-tree__name`).last().click();
    await page.locator(`${WIZARD} [data-sidebar-builder] [data-tree-inspector] .bi-trash3`).click();
    const entries = await page.$eval(`${WIZARD} [name="sidebar_config"]`, (field) => JSON.parse(field.value).entries);
    assert.ok(entries.length, 'the seed gives the sidebar something');
    await goTo(page, 'navbar');
    await flip(page, WIZARD, 'navbar_enabled');
    const nodes = await page.$eval(`${WIZARD} [name="navbar_config"]`, (field) => JSON.parse(field.value).hierarchy.nodes);
    assert.equal(nodes.length, entries.length);
    assert.equal(await page.locator(`${WIZARD} [data-navbar-builder] [data-tree-list] > .dlux-tree__item`).count(), entries.length);
    // A tree somebody emptied stays empty while the switch does not move.
    for (let left = nodes.length; left; left -= 1) {
      await page.locator(`${WIZARD} [data-navbar-builder] .dlux-tree__name`).first().click();
      await page.locator(`${WIZARD} [data-navbar-builder] [data-tree-inspector] .bi-trash3`).click();
    }
    assert.equal(await page.locator(`${WIZARD} [data-navbar-builder] .dlux-tree__item`).count(), 0);
  }));

  test('the mail password is asked for as the security switches move', inSetup(async (page) => {
    await goTo(page, 'email');
    await emailOn(page);
    await page.locator(`${WIZARD} label`).filter({ has: page.locator('[name="email_config_secret_storage"][value="encrypted_db"]') }).first().click();
    await page.fill(`${WIZARD} [name="email_config_username"]`, 'sender@example.com');
    await misleadStep(page, 'email', { 'data-public-registration-enabled': 'true', 'data-email-2fa': 'true' });
    const asked = async () => {
      await page.waitForTimeout(100);
      return page.$eval(`${WIZARD} [name="email_config_password"]`, (input) => input.validity.customError);
    };
    const mail = (on) => page.$eval(`${WIZARD} [name="email_2fa"]`, (box, value) => {
      box.checked = value;
      box.dispatchEvent(new Event('change', { bubbles: true }));
    }, on);
    await mail(false);
    assert.equal(await asked(), false);
    await mail(true);
    assert.equal(await asked(), true);
    await page.fill(`${WIZARD} [name="email_config_password"]`, 'typed');
    assert.equal(await asked(), false);
    await page.fill(`${WIZARD} [name="email_config_password"]`, '');
    await mail(false);
    assert.equal(await asked(), false);
  }));

  test('a refused setup opens at the refused setting', inSetup(async (page) => {
    await goTo(page, 'email');
    await emailOn(page);
    await page.fill(`${WIZARD} [name="email_config_default_from_email"]`, 'one@example.com, two@example.com');
    await goTo(page, 'extras');
    await Promise.all([page.waitForEvent('load'), page.locator(`${WIZARD} .dlux-btn-submit`).click()]);
    await page.waitForFunction(() => document.activeElement?.name === 'email_config_default_from_email', null, { timeout: 8000 });
    await page.waitForTimeout(600);
    const at = await page.evaluate(() => {
      const box = document.activeElement.getBoundingClientRect();
      return [document.activeElement.name, document.activeElement.closest('.wizard-step').dataset.dluxSetupStep, box.top >= 0 && box.bottom <= innerHeight];
    });
    assert.deepEqual(at, ['email_config_default_from_email', 'email', true]);
  }));

  test('a new language gets a name row, and leaves with it', inSetup(async (page) => {
    await goTo(page, 'languages');
    await page.fill(`${WIZARD} [data-language-code-input]`, 'fr');
    await page.click(`${WIZARD} [data-language-add]`);
    await goTo(page, 'branding');
    await page.fill(`${WIZARD} [data-system-name-row][data-language-code="fr"] [data-system-name-input]`, 'Système');
    const names = () => page.$eval(`${WIZARD} [name="system_names"]`, (field) => JSON.parse(field.value));
    assert.equal((await names()).fr, 'Système');
    await goTo(page, 'languages');
    await page.click(`${WIZARD} [data-language-row][data-language-code="fr"] [data-language-remove]`);
    assert.equal(await page.locator(`${WIZARD} [data-system-name-row][data-language-code="fr"]`).count(), 0);
    assert.equal((await names()).fr, undefined);
  }));

  test('a navbar without the Sidebar and Languages steps starts from what the server gave it', async () => {
    const { page, errors } = session;
    await openWizard(page);
    const given = await page.$eval('.dlux-navbar-sidebar-data', (field) => JSON.parse(field.value).entries.length);
    assert.ok(given);
    errors.length = 0;
    const givesBack = await onlySteps(page, '**/sys/setup/', ['navbar']);
    await page.goto(`${BASE}/sys/setup/`, { waitUntil: 'networkidle' });
    await page.waitForFunction(() => window.DluxAssets.missing(document).length === 0);
    assert.equal(await page.locator(`${WIZARD} .wizard-step`).count(), 1);
    await flip(page, WIZARD, 'navbar_enabled');
    assert.equal(await page.locator(`${WIZARD} [data-navbar-builder] [data-tree-list] > .dlux-tree__item`).count(), given);
    assert.deepEqual(unexpected(errors), []);
    await givesBack();
    await page.evaluate(() => sessionStorage.clear());
  });
});

describe('scripts start and end with their markup', { concurrency: 1 }, () => {
  let server;
  before(async () => { server = await startServer({ everyOption: true }); }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  /** How many listeners the page itself, its window and the settings window have, by type.
   *  The picture picker of the Branding and Login steps is another module and keeps its own. */
  async function outerListeners(page) {
    const cdp = await page.context().newCDPSession(page);
    const files = {};
    cdp.on('Debugger.scriptParsed', ({ scriptId, url }) => { files[scriptId] = url; });
    await cdp.send('Debugger.enable');
    const count = {};
    for (const [name, expression] of [['document', 'document'], ['window', 'window'], ['modal', `document.querySelector('${MODAL}')`]]) {
      const { result } = await cdp.send('Runtime.evaluate', { expression });
      const { listeners } = await cdp.send('DOMDebugger.getEventListeners', { objectId: result.objectId });
      listeners.filter(({ scriptId }) => !(files[scriptId] || '').includes('/asset_picker/')).forEach(({ type }) => { count[`${name} ${type}`] = (count[`${name} ${type}`] || 0) + 1; });
    }
    await cdp.detach();
    return count;
  }

  async function openAndClose(page, step) {
    await page.click(TILE.replace(']', `="${step}"]`));
    await page.waitForSelector(`${FORM} .wizard-step[data-dlux-setup-step="${step}"]:not(.d-none)`);
    await page.waitForFunction((form) => window.DluxAssets.missing(document.querySelector(form)).length === 0, FORM);
    await page.waitForTimeout(500);
    assert.equal(await isDirty(page), false, `opening ${step} is a change`);
    await page.click(`${MODAL} [data-bs-dismiss="modal"]`);
    await page.waitForSelector(MODAL, { state: 'hidden' });
    await page.waitForTimeout(100);
  }

  test('opening the steps again and again leaves nothing behind', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
      await openAndClose(page, 'sidebar');
      const first = await outerListeners(page);
      for (const step of ['navbar', 'appearance', 'languages', 'titlebar', 'email', 'sidebar', 'sidebar']) await openAndClose(page, step);
      const last = await outerListeners(page);
      assert.deepEqual(last, first);
      assert.deepEqual(unexpected(errors), []);
    } finally { await ctx.close(); }
  });

  test('two settings forms on one page do not touch each other', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await openStep(page, 'sidebar');
      await page.click(`${MODAL} [data-bs-dismiss="modal"]`);
      await page.waitForSelector(MODAL, { state: 'hidden' });
      await page.evaluate(async (tile) => {
        const place = document.createElement('div');
        place.id = 'two-forms';
        document.getElementById('mainContent').append(place);
        for (const step of ['appearance', 'sidebar', 'appearance']) {
          const button = document.querySelector(tile.replace(']', `="${step}"]`));
          const answer = await (await fetch(button.dataset.dynamicModal, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })).json();
          const box = document.createElement('section');
          box.innerHTML = answer.html;
          place.append(box);
        }
      }, TILE);
      await page.waitForTimeout(300);
      const answers = await page.evaluate(() => {
        const [first, sidebar, second] = document.querySelectorAll('#two-forms form.dlux-system-setup-form');
        const named = (form, name) => form.querySelector(`[name="${name}"]`);
        const theme = (form) => named(form, 'default_theme').value;
        const fonts = (form) => named(form, 'default_fonts').value;
        const before = { theme: theme(first), fonts: fonts(first) };
        const picked = Array.from(second.querySelectorAll('[data-setup-theme-choice]'))
          .find((choice) => choice.dataset.setupThemeChoice !== before.theme);
        picked.click();
        const select = second.querySelector('.dlux-lang-font-select');
        select.value = Array.from(select.options).find((option) => !option.disabled && option.value !== select.value).value;
        select.dispatchEvent(new Event('change', { bubbles: true }));
        named(sidebar, 'sidebar_enabled').click();
        return {
          before,
          first: { theme: theme(first), fonts: fonts(first) },
          second: { theme: theme(second), fonts: fonts(second), wanted: [picked.dataset.setupThemeChoice, select.value] },
          open: !named(sidebar, 'sidebar_audience').matches(':disabled'),
          stored: JSON.parse(named(sidebar, 'sidebar_config').value).enabled,
          previews: [first, sidebar, second].map((form) => form.querySelector('[data-dlux-system-settings-preview]').dataset.previewStep),
        };
      });
      assert.deepEqual(answers.first, answers.before);
      assert.equal(answers.second.theme, answers.second.wanted[0]);
      assert.equal(Object.values(JSON.parse(answers.second.fonts))[0], answers.second.wanted[1]);
      assert.deepEqual([answers.open, answers.stored], [false, false]);
      assert.deepEqual(answers.previews, ['appearance', 'sidebar', 'appearance']);

      const listeners = await outerListeners(page);
      await page.evaluate(() => { document.querySelector('#two-forms').remove(); });
      await page.waitForTimeout(100);
      const left = await outerListeners(page);
      assert.ok((left['window scroll'] || 0) < listeners['window scroll'], 'the editors of the removed forms let go of the page');
      assert.deepEqual(unexpected(errors), []);
    } finally { await ctx.close(); }
  });
});

describe('the navbar that starts from the sidebar', { concurrency: 1 }, () => {
  const NAMES = { en: 'Reports', ar: 'التقارير' };

  for (const [shown, standard] of [['ar', 'en'], ['en', 'ar']]) {
    test(`names its pages in the language of the reader: setup in ${shown}, ${standard} as the default`, async () => {
      const server = await startServer({ configured: false });
      const { ctx, page, errors } = await loggedInPage(browser);
      try {
        await page.goto(`${BASE}/sys/setup/`, { waitUntil: 'networkidle' });
        await page.click(`[data-setup-language-start="${shown}"]`);
        await openWizard(page);
        const goTo = (slug) => page.evaluate((name) => {
          const { dluxSetupStepIndex } = document.querySelector(`[data-dlux-setup-step="${name}"]`).dataset;
          document.querySelector(`[data-dlux-wizard-step-target="${dluxSetupStepIndex}"]`).click();
        }, slug);
        await goTo('languages');
        await page.click(`${WIZARD} [data-language-row][data-language-code="${standard}"] [data-language-default]`);

        await goTo('sidebar');
        await page.locator(`${WIZARD} [data-sidebar-builder] [data-tree-switch="system"]`).check();
        const add = (name) => page.locator(`${WIZARD} [data-sidebar-builder] .dlux-tree-catalog__add`).filter({ hasText: name }).last().click();
        await add('reports_overview');
        await add('manage_users');
        // The second page gets names of its own.
        const inspector = `${WIZARD} [data-sidebar-builder] [data-tree-inspector]`;
        const typed = { en: 'People', ar: 'الأشخاص' };
        await page.locator(`${WIZARD} [data-sidebar-builder] [data-tree-list] > .dlux-tree__item > .dlux-tree__row .dlux-tree__name`).last().click();
        for (const [code, name] of Object.entries(typed)) await page.locator(inspector).getByLabel(`(${code})`).fill(name);

        await goTo('navbar');
        await flip(page, WIZARD, 'navbar_enabled');
        const { nodes } = await page.$eval(`${WIZARD} [name="navbar_config"]`, (field) => JSON.parse(field.value).hierarchy);
        assert.deepEqual(nodes.map(({ url_name: page_, labels }) => [page_, labels]), [
          ['reports_overview', undefined], ['manage_users', typed],
        ]);
        await goTo('extras');
        await Promise.all([
          page.waitForURL((url) => !url.pathname.startsWith('/sys/setup/')),
          page.click('.dlux-btn-submit'),
        ]);
        assert.equal(storedSettings().default_language, JSON.stringify(standard));

        for (const language of ['en', 'ar']) {
          await useLanguage(page, language);
          for (const [address, name] of [['/sys/reports/', NAMES[language]], ['/sys/users/', typed[language]]]) {
            await page.goto(BASE + address, { waitUntil: 'load' });
            assert.equal(await page.evaluate(() => document.documentElement.lang), language);
            assert.equal((await page.locator('[data-navbar-crumb]').last().innerText()).trim(), name, `${address} in ${language}`);
          }
        }
        assert.deepEqual(unexpected(errors), []);
      } finally {
        await ctx.close();
        await server.stop();
      }
    });
  }

  test('keeps the name of a folder in the language it was given in', async () => {
    const server = await startServer({ configured: false, sidebarFolder: true });
    const { ctx, page } = await loggedInPage(browser);
    try {
      await page.goto(`${BASE}/sys/setup/`, { waitUntil: 'networkidle' });
      await page.click('[data-setup-language-start="ar"]');
      await openWizard(page);
      const entries = await page.$eval(`${WIZARD} [name="sidebar_config"]`, (field) => JSON.parse(field.value).entries);
      await page.$eval(`${WIZARD} [name="navbar_enabled"]`, (box) => box.click());
      const { nodes } = await page.$eval(`${WIZARD} [name="navbar_config"]`, (field) => JSON.parse(field.value).hierarchy);
      const folder = entries.findIndex(({ kind }) => kind === 'group');
      assert.ok(folder >= 0);
      assert.deepEqual(nodes[folder].labels, { ar: entries[folder].label });
      assert.ok(nodes[folder].children.length);
      assert.ok(nodes[folder].children.every(({ labels }) => !labels));
    } finally {
      await ctx.close();
      await server.stop();
    }
  });
});

describe('the whole first setup', { concurrency: 1 }, () => {
  for (const language of ['en', 'ar']) {
    test(`every step visited and changed, then finished: ${language}`, async () => {
      const server = await startServer({ configured: false, sidebarFolder: true });
      const { ctx, page, errors } = await loggedInPage(browser);
      try {
        await page.goto(`${BASE}/sys/setup/`, { waitUntil: 'networkidle' });
        await page.click(`[data-setup-language-start="${language}"]`);
        await openWizard(page);
        assert.equal(await page.evaluate(() => document.documentElement.lang), language);
        assert.equal(await page.evaluate(() => document.documentElement.dir), language === 'ar' ? 'rtl' : 'ltr');
        const visited = [];
        for (;;) {
          const step = await page.$eval(`${WIZARD} .wizard-step:not(.d-none)`, (shown) => shown.dataset.dluxSetupStep);
          visited.push(step);
          const [control] = STEPS[step];
          if (Array.isArray(control)) {
            await page.locator(`${WIZARD} label`).filter({ has: page.locator(`[name="${control[0]}"][value="${control[1]}"]`) }).first().click();
          } else if (step !== 'email') {
            const box = page.locator(`${WIZARD} ${control}`).first();
            if (await box.isEnabled()) await box.click();
          }
          if (step === 'languages') {
            await page.click(`${WIZARD} [data-language-row][data-language-code="${language}"] [data-language-default]`);
          }
          const next = page.locator('.dlux-btn-next');
          if (!await next.isVisible()) break;
          await next.click();
        }
        assert.deepEqual(visited, Object.keys(STEPS));
        assert.equal(await page.locator('.dlux-setup-step-has-error').count(), 0);
        await Promise.all([
          page.waitForURL((url) => !url.pathname.startsWith('/sys/setup/')),
          page.click('.dlux-btn-submit'),
        ]);
        const stored = storedSettings();
        assert.equal(stored.is_configured, 'true');
        assert.equal(stored.default_language, JSON.stringify(language));
        assert.equal(stored['sidebar_config.accent_edge'], 'true');
        assert.equal(stored['navbar_config.enabled'], 'true');
        const { nodes } = JSON.parse(`{"nodes":${stored['navbar_config.hierarchy.nodes']}}`);
        const entries = JSON.parse(stored['sidebar_config.entries']);
        assert.equal(nodes.length, entries.length);
        assert.ok(nodes.length);
        assert.deepEqual(unexpected(errors), []);
      } finally {
        await ctx.close();
        await server.stop();
      }
    });
  }
});
