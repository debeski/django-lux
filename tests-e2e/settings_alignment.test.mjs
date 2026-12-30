// System Settings forms: every step, drawn and measured.
//
// The Python tests prove which fields a step holds and in which order. Only a
// browser shows whether they line up: a port that no longer fits beside its
// host, a switch 20px higher than the one next to it, an editor touching the
// row above. settings_layout_audit.mjs measures that; this file opens every
// step in both directions and at three widths, and clicks through the choices
// that show, hide or lock fields.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, openWizard, chromium, BASE } from './server.mjs';
import { auditSettings } from './settings_layout_audit.mjs';
import { faintText } from './faint_text.mjs';
import { whiteBoxes } from './white_boxes.mjs';
import { THEMES } from './routes.mjs';

const MODAL = '#universalDynamicModal';
const FORM = `${MODAL}.show .dlux-system-setup-form`;

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

async function useLanguage(page, language) {
  const status = await page.evaluate(async (value) => {
    const token = document.querySelector('meta[name="csrf-token"]').content;
    const answer = await fetch('/sys/api/preferences/update/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token },
      body: JSON.stringify({ language: value, theme: 'light' }),
    });
    return answer.status;
  }, language);
  assert.equal(status, 200);
}

async function openTile(page, selector, form) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
  await page.click(selector);
  await page.waitForSelector(form);
  await page.waitForTimeout(400);
}

const openStep = (page, step) => openTile(page, `.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`, FORM);

/** A choice as a person makes it: on the pill or tile, not on its hidden input. */
async function pick(page, name, value) {
  await page.locator(`${FORM} label`).filter({ has: page.locator(`[name="${name}"][value="${value}"]`) }).first().click();
  await page.waitForTimeout(250);
}

async function flip(page, name) {
  await page.click(`${FORM} input[type="checkbox"][name="${name}"]`);
  await page.waitForTimeout(250);
}

async function sideways(page, selector) {
  return page.$eval(selector, (el) => el.scrollWidth - el.clientWidth);
}

describe('System Settings steps are aligned', { concurrency: 1 }, () => {
  let server;
  let session;

  before(async () => {
    server = await startServer({
      configured: true, projectSettings: true, weather: true, ocrEnabled: true, ocrModels: true,
      everySignIn: true, displayNameEmail: true, storedSecrets: true,
    });
    session = await loggedInPage(browser);
    session.page.setDefaultTimeout(10000);
  }, { timeout: 120000 });

  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  for (const [language, width] of [['en', 1280], ['ar', 1280], ['ar', 1024], ['en', 390], ['ar', 390]]) {
    test(`every step, ${language} at ${width}px`, async () => {
      const { page } = session;
      await page.setViewportSize({ width, height: 1600 });
      await useLanguage(page, language);
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
      const steps = await page.$$eval('.dlux-system-settings-tile[data-dlux-settings-step]',
        (tiles) => tiles.map((tile) => tile.dataset.dluxSettingsStep));
      assert.equal(steps.length, 20, steps.join(' '));
      const found = {};
      for (const step of steps) {
        await openStep(page, step);
        const problems = await auditSettings(page, MODAL);
        const extra = await sideways(page, `${MODAL} .modal-body`);
        if (extra > 1) problems.push(`the form scrolls sideways by ${extra}px`);
        if (problems.length) found[step] = problems;
      }
      assert.deepEqual(found, {});
    });
  }

  // Each entry is one step and the clicks that change which fields it shows.
  const STATES = {
    email: [
      ['relay, entered here', async () => {}],
      ['relay, from the environment', (page) => pick(page, 'email_config_secret_storage', 'env')],
      ['direct, from the environment', (page) => pick(page, 'email_config_transport', 'direct')],
      ['direct, entered here', (page) => pick(page, 'email_config_secret_storage', 'encrypted_db')],
      ['STARTTLS', (page) => flip(page, 'email_config_use_tls')],
      ['off', (page) => flip(page, 'email_config_enabled')],
    ],
    security: [
      ['strong passwords and inactivity on', async (page) => {
        await flip(page, 'enforce_strong_passwords');
        await flip(page, 'inactivity_timeout_enabled');
      }],
      ['lockout off', (page) => flip(page, 'login_lockout_enabled')],
      ['proxy chain', (page) => pick(page, 'client_ip_mode', 'x_forwarded_for')],
      ['custom header', (page) => pick(page, 'client_ip_mode', 'custom')],
      ['direct connection', (page) => pick(page, 'client_ip_mode', 'remote_addr')],
    ],
    appearance: [['no theme override', (page) => flip(page, 'allow_user_theme_override')]],
    titlebar: [
      ['logo plate', (page) => pick(page, 'titlebar_logo_treatment', 'plate')],
      ['titlebar actions', (page) => pick(page, 'titlebar_user_hub_style', 'titlebar_actions')],
      ['no logo', (page) => flip(page, 'titlebar_show_logo')],
    ],
    sidebar: [
      ['no toolbar', (page) => flip(page, 'sidebar_enable_toolbar')],
      ['off', (page) => flip(page, 'sidebar_enabled')],
    ],
    bottom_bar: [
      ['on', (page) => flip(page, 'bottom_bar_enabled')],
      ['a list of its own', (page) => pick(page, 'bottom_bar_source', 'own')],
    ],
    navbar: [['switched', (page) => flip(page, 'navbar_enabled')]],
    homepage: [
      ['public page', (page) => flip(page, 'public_root')],
      ['separate public page', (page) => flip(page, 'public_root_split_enabled')],
    ],
    login_page: [
      ['logo plate', (page) => pick(page, 'login_logo_treatment', 'plate')],
      ['full page with a hero message', (page) => pick(page, 'login_style', 'fullpage')],
    ],
    search: [['disabled', (page) => pick(page, 'titlebar_global_search_mode', 'disabled')]],
    notifications: [['off', (page) => flip(page, 'notifications_enabled')]],
    backups: [['switched', async (page) => {
      await flip(page, 'backup_scheduled_enabled');
      await flip(page, 'backup_incremental_enabled');
    }]],
    extras: [
      ['weather in the titlebar', (page) => pick(page, 'weather_placement', 'titlebar')],
      ['weather off', (page) => flip(page, 'weather_enabled')],
      ['OCR off', (page) => flip(page, 'ocr_enabled')],
    ],
  };

  for (const [language, width] of [['en', 1280], ['ar', 1280], ['ar', 390]]) {
    test(`every state, ${language} at ${width}px`, async () => {
      const { page } = session;
      await page.setViewportSize({ width, height: 1600 });
      await useLanguage(page, language);
      const found = {};
      for (const [step, states] of Object.entries(STATES)) {
        await openStep(page, step);
        for (const [name, change] of states) {
          await change(page);
          const problems = await auditSettings(page, MODAL);
          if (problems.length) found[`${step}: ${name}`] = problems;
        }
      }
      assert.deepEqual(found, {});
    });
  }

  test('a server and its port, and a user and its password, share a line', async () => {
    const { page } = session;
    await page.setViewportSize({ width: 1280, height: 1600 });
    await useLanguage(page, 'en');
    await openStep(page, 'email');
    const box = (name) => page.locator(`${FORM} [name="${name}"]`).boundingBox();
    for (const pair of [['host', 'port'], ['username', 'password'], ['default_from_email', 'failure_recipients']]) {
      const [first, second] = await Promise.all(pair.map((name) => box(`email_config_${name}`)));
      assert.ok(Math.abs(first.y - second.y) < 1.5, `${pair.join(' and ')}: ${first.y} and ${second.y}`);
      assert.ok(Math.abs(first.width - second.width) < 1.5, `${pair.join(' and ')} are as wide as each other`);
      assert.ok(Math.abs(first.height - second.height) < 1.5, `${pair.join(' and ')} are as tall as each other`);
    }
  });

  // Small settings that share a line at 1280px. Pills are as wide as their words, so a pair
  // may fit in one language only.
  const PAIRS = {
    titlebar: [['titlebar_title_align', 'titlebar_title_size'], ['titlebar_home_shape', 'titlebar_height'],
      ['titlebar_surface', 'titlebar_logo_treatment']],
    sidebar: [['sidebar_audience', 'sidebar_density']],
    ribbon: [['ribbon_style', 'ribbon_layout'], ['ribbon_advanced_trigger', 'ribbon_nesting']],
    tables: [['default_table_density', 'row_actions_style', 'en']],
    layout: [['default_form_density', 'default_modal_size']],
    appearance: [['table_edges', 'card_edges']],
    notifications: [['notification_flash_size', 'notification_flash_text_size']],
    email: [['email_config_transport', 'email_config_secret_storage']],
    security: [['enforce_strong_passwords', 'strong_password_min_length'], ['inactivity_timeout_enabled', 'inactivity_timeout_minutes'],
      ['login_lockout_enabled', 'login_lockout_threshold'], ['login_lockout_window_minutes', 'login_lockout_duration_minutes']],
    backups: [['backup_scheduled_enabled', 'backup_schedule_interval_hours'], ['backup_auto_retry_enabled', 'backup_stall_timeout_minutes']],
  };

  for (const language of ['en', 'ar']) {
    test(`small settings share a line, ${language}`, async () => {
      const { page } = session;
      await page.setViewportSize({ width: 1280, height: 1600 });
      await useLanguage(page, language);
      const apart = [];
      for (const [step, pairs] of Object.entries(PAIRS)) {
        await openStep(page, step);
        const cell = (name) => page.locator(`${FORM} .dlux-settings-rows > :has([name="${name}"])`).first().boundingBox();
        for (const [first, second, only = language] of pairs) {
          if (only !== language) continue;
          const [a, b] = await Promise.all([cell(first), cell(second)]);
          if (Math.abs(a.y - b.y) > 1.5 || Math.abs(a.width - b.width) > 1.5) apart.push(`${first} | ${second}`);
        }
      }
      assert.deepEqual(apart, []);
    });
  }

  test('a choice too wide for half a line takes the whole line', async () => {
    const { page } = session;
    await page.setViewportSize({ width: 1280, height: 1600 });
    await useLanguage(page, 'en');
    await openStep(page, 'sidebar');
    const filled = await page.locator(`${FORM} .dlux-settings-rows > :has([name="sidebar_collapse_mode"])`).first()
      .evaluate((cell) => cell.parentElement.getBoundingClientRect().width - cell.getBoundingClientRect().width);
    assert.ok(Math.abs(filled) < 1.5, `${filled}px free`);
  });

  test('a list that opens from the first line shows above the lines under it', async () => {
    const { page } = session;
    await page.setViewportSize({ width: 1280, height: 1600 });
    await useLanguage(page, 'en');
    await openStep(page, 'titlebar');
    // The first line is cut along its top, which opens a stacking context.
    const onTop = await page.locator(`${FORM} .dlux-settings-rows:visible`).first().evaluate((row) => {
      const list = document.createElement('div');
      list.style.cssText = 'position:absolute;top:1rem;left:2rem;width:20rem;height:20rem;z-index:1000;background:#fff';
      row.append(list);
      const box = list.getBoundingClientRect();
      const hit = document.elementFromPoint(box.left + 40, box.bottom - 10);
      const cut = getComputedStyle(row).clipPath !== 'none';
      list.remove();
      return { cut, hit: hit === list };
    });
    assert.deepEqual(onTop, { cut: true, hit: true });
  });

  test('in every theme each step is aligned, readable and draws a switch as a plain row', async () => {
    const { page } = session;
    await page.setViewportSize({ width: 1280, height: 1600 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await useLanguage(page, 'ar');
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
    const steps = await page.$$eval('.dlux-system-settings-tile[data-dlux-settings-step]',
      (tiles) => tiles.map((tile) => tile.dataset.dluxSettingsStep));
    const found = {};
    for (const step of steps) {
      await openStep(page, step);
      // The editors list only the project's own pages until asked; this project has none.
      const systemItems = page.locator(`${FORM} .form-check-input[id*="SystemItemsToggle"]:visible`);
      if (await systemItems.count() && await systemItems.isEnabled()) {
        await systemItems.click();
        // A button that rises under the resting pointer leaves it, falls back and rises again, without an end.
        await page.mouse.move(2, 2);
        await page.waitForTimeout(250);
      }
      if (['ribbon', 'tables'].includes(step)) {
        assert.ok(await page.locator(`${FORM} .dlux-ribbon-builder__model:visible`).count(), `${step} lists pages`);
      }
      for (const theme of THEMES) {
        await page.evaluate(async (name) => {
          await window.dluxLoadThemeStylesheet(name);
          const root = document.documentElement;
          for (const cls of [...root.classList]) if (cls.startsWith('theme-')) root.classList.remove(cls);
          root.classList.add(`theme-${name}`);
          await new Promise((drawn) => { requestAnimationFrame(() => requestAnimationFrame(drawn)); });
          const changing = () => document.getAnimations().filter((move) => move instanceof CSSTransition);
          while (changing().length) await Promise.allSettled(changing().map((move) => move.finished));
        }, theme);
        const problems = await auditSettings(page, MODAL);
        for (const [element, faint] of Object.entries(await page.evaluate(faintText, MODAL))) {
          problems.push(`faint: ${element} "${faint.text}" (${faint.ratio})`);
        }
        problems.push(...await page.evaluate(whiteBoxes, MODAL));
        problems.push(...await page.$$eval(
          // Logging's section headers are bars on purpose.
          `${MODAL} .dlux-settings-section :is(.dlux-settings-toggle-field, .dlux-email-toggle-field):not(.dlux-log-section__toggle)`,
          (rows) => rows.filter((row) => {
            const style = getComputedStyle(row);
            // The stitched line along its top is the only thing a switch draws.
            const line = style.backgroundRepeat.includes('round');
            return (style.backgroundImage !== 'none' && !line) || style.backgroundColor !== 'rgba(0, 0, 0, 0)' || style.borderTopWidth !== '0px';
          }).map((row) => `boxed switch: ${row.textContent.trim().slice(0, 30)}`),
        ));
        if (problems.length) found[`${theme} ${step}`] = problems;
      }
    }
    await page.emulateMedia({ reducedMotion: null });
    assert.deepEqual(found, {});
  });

  test('a sender with a name keeps its brackets in Arabic', async () => {
    const { page } = session;
    await page.setViewportSize({ width: 1280, height: 1600 });
    await useLanguage(page, 'ar');
    await openStep(page, 'email');
    const sender = page.locator(`${FORM} [name="email_config_default_from_email"]`);
    const direction = () => sender.evaluate((field) => getComputedStyle(field).direction);
    assert.match(await sender.inputValue(), /^\w.* <.+>$/);
    assert.equal(await direction(), 'ltr');
    await sender.fill('\u0627\u0644\u0623\u0631\u0634\u064a\u0641 <archive@example.com>');
    assert.equal(await direction(), 'rtl');
  });

  test('an English model name keeps its distance from its key in Arabic', async () => {
    const { page } = session;
    await page.setViewportSize({ width: 1280, height: 1600 });
    await useLanguage(page, 'ar');
    await openStep(page, 'logging');
    const gaps = await page.$$eval(`${FORM} .dlux-log-model-key`, (keys) => keys.map((key) => {
      const text = key.closest('label').textContent.trim().replace(/\s+/g, ' ');
      const range = document.createRange();
      range.setStart(key.closest('label'), 0);
      range.setEndBefore(key);
      const name = [...range.getClientRects()].filter((box) => box.width > 1);
      const box = key.getClientRects()[0];
      return { text, gap: Math.min(...name.map((one) => Math.max(one.left - box.right, box.left - one.right))) };
    }));
    assert.ok(gaps.some(({ text }) => !/[\u0600-\u06ff]/.test(text)), 'no model with an English name on the page');
    assert.deepEqual(gaps.filter(({ gap }) => gap < 4), []);
  });

  test('a rejected value keeps the form aligned', async () => {
    const { page } = session;
    await page.setViewportSize({ width: 1280, height: 1600 });
    await useLanguage(page, 'en');
    await openStep(page, 'extras');
    await page.fill(`${FORM} [name="scanlink_sites"]`, 'not an address');
    await page.click(`${MODAL} .dlux-btn-submit`);
    await page.waitForSelector(`${FORM} .invalid-feedback:visible`);
    await page.waitForTimeout(400);
    assert.deepEqual(await auditSettings(page, MODAL), []);
  });

  for (const [name, url] of [['project', '/app-settings/e2e.project/'], ['grouped project', '/app-settings-group/e2e.group/']]) {
    test(`a ${name} settings tile is aligned`, async () => {
      const { page } = session;
      await useLanguage(page, 'ar');
      for (const width of [1280, 390]) {
        await page.setViewportSize({ width, height: 1600 });
        await openTile(page, `[data-dynamic-modal$="${url}"]`, '.modal.show .dlux-settings-section');
        assert.deepEqual(await auditSettings(page, '.modal.show'), [], `${width}px`);
      }
    });
  }
});

describe('Setup wizard steps are aligned', { concurrency: 1 }, () => {
  let server;
  let session;

  before(async () => {
    server = await startServer({ configured: false, projectSettings: true });
    session = await loggedInPage(browser);
  }, { timeout: 120000 });

  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  for (const width of [1280, 390]) {
    test(`every step at ${width}px`, async () => {
      const { page } = session;
      await page.setViewportSize({ width, height: 1600 });
      await openWizard(page);
      const count = await page.locator('.wizard-step').count();
      assert.equal(count, 21, 'the twenty steps and the project settings step');
      const found = {};
      for (let index = 0; index < count; index += 1) {
        await page.click(`[data-dlux-wizard-step-target="${index}"]`);
        await page.waitForFunction(
          (n) => [...document.querySelectorAll('.wizard-step')].findIndex((step) => !step.classList.contains('d-none')) === n,
          index,
        );
        await page.waitForTimeout(250);
        const problems = await auditSettings(page, '.dlux-system-setup-form');
        if (problems.length) found[`step ${index + 1}`] = problems;
      }
      assert.deepEqual(found, {});
    });
  }
});
