// Buttons keep their side when a row wraps.
//
// On a desktop a row's buttons sit at the inline end: right in English, left in
// Arabic. On a phone the same row wraps, and `justify-content: space-between`
// or a column drops a lone group to the start. This opens every page, settings
// step and dialog wide, narrows it to a phone, and names each group that moved.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, openWizard, chromium, BASE } from './server.mjs';
import { movedButtons } from './button_sides.mjs';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const PAGES = [
  '/sys/options/', '/sys/users/', '/accounts/overview/', '/accounts/profile/', '/accounts/profile/?section=security', '/accounts/profile/?section=devices',
  '/sys/logs/', '/sys/reports/', '/sys/backup/', '/sys/registrations/',
];
// page, what to press, in order
const DIALOGS = [
  ['/sys/options/', '.dlux-admin-command-toggle', '[data-dynamic-modal="/sys/assets/"]'],
  ['/sys/options/', '[data-dynamic-modal^="/sys/options/app-settings/"]'],
  ['/sys/users/', '[data-dynamic-modal="/sys/modals/users/"]'],
  ['/sys/users/', '[data-dynamic-modal*="/tables/columns/"]'],
  ['/accounts/profile/', '[data-dynamic-modal$="/report/"]'],
  ['/accounts/profile/', '[data-dynamic-modal^="/accounts/profile/edit/"]'],
];
const DOCUMENT = { en: 'Contract 2026/114 with the supplier', ar: 'عقد التوريد رقم 114 لسنة 2026' };

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

async function useLanguage(page, language) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
  const status = await page.evaluate(async (value) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language: value, theme: 'light' }),
  })).status, language);
  assert.equal(status, 200);
}

async function open(page, url) {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${BASE}${url}`, { waitUntil: 'load' });
  await page.waitForTimeout(300);
}

function pdfHeaders(language) {
  const out = execFileSync(path.join(ROOT, '.venv', 'bin', 'python'), ['-c', `
import django, json; django.setup()
from types import SimpleNamespace
from django.template.loader import render_to_string
from django.utils.html import escape
from dlux.translations import get_strings
shared = {'document': '${DOCUMENT[language]}', 'DLUX_STRINGS': get_strings('${language}'), 'request': SimpleNamespace(csp_nonce='n'),
          'pdf_features': {'history_enabled': True, 'editing_enabled': True}, 'is_modal': True}
print(json.dumps([render_to_string('dlux/pdf/' + name, {**shared, 'download_url': '/x.pdf', 'history_url': '/x/', 'history_return_url': '/x/'})
                  for name in ('history.html', 'editor.html')]))
`], { cwd: ROOT, encoding: 'utf8', env: { ...process.env, DJANGO_SETTINGS_MODULE: 'dlux.tests.settings', PYTHONPATH: ROOT } });
  return JSON.parse(out.trim().split('\n').at(-1));
}

describe('Buttons stay at the inline end on a phone', { concurrency: 1 }, () => {
  let server;
  let session;

  before(async () => {
    server = await startServer({
      configured: true, projectSettings: true, weather: true, ocrEnabled: true, ocrModels: true,
      everySignIn: true, everyOption: true, scanlink: true,
    });
    session = await loggedInPage(browser);
    session.page.setDefaultTimeout(10000);
  }, { timeout: 120000 });

  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  for (const language of ['en', 'ar']) {
    test(`pages, ${language}`, async () => {
      const { page } = session;
      await useLanguage(page, language);
      const found = {};
      for (const url of PAGES) {
        await open(page, url);
        const { measured, moved } = await movedButtons(page);
        assert.ok(measured, `${url}: no buttons measured`);
        if (moved.length) found[url] = moved;
      }
      assert.deepEqual(found, {});
    });

    test(`settings steps, ${language}`, async () => {
      const { page } = session;
      await useLanguage(page, language);
      const tile = '.dlux-system-settings-tile[data-dlux-settings-step]';
      const steps = await page.$$eval(tile, (tiles) => tiles.map((el) => el.dataset.dluxSettingsStep));
      assert.equal(steps.length, 20, steps.join(' '));
      const found = {};
      for (const step of steps) {
        await open(page, '/sys/options/');
        await page.click(`${tile}[data-dlux-settings-step="${step}"]`);
        await page.waitForSelector('#universalDynamicModal.show .dlux-system-setup-form');
        await page.waitForTimeout(400);
        const { moved } = await movedButtons(page);
        if (moved.length) found[step] = moved;
      }
      assert.deepEqual(found, {});
    });

    test(`dialogs, ${language}`, async () => {
      const { page } = session;
      await useLanguage(page, language);
      const found = {};
      for (const [url, ...buttons] of DIALOGS) {
        await open(page, url);
        for (const button of buttons) await page.locator(`${button}:visible`).first().click();
        await page.waitForFunction(() => {
          const dialog = document.querySelector('.modal.show');
          return dialog && dialog.querySelectorAll('button').length > 1 && !dialog.querySelector('.spinner-border:not(.d-none)');
        });
        await page.waitForTimeout(400);
        const { moved } = await movedButtons(page);
        if (moved.length) found[buttons.at(-1)] = moved;
      }
      assert.deepEqual(found, {});
    });

    test(`PDF history and editor headers, ${language}`, async () => {
      const { page } = session;
      await useLanguage(page, language);
      await open(page, '/accounts/profile/');
      for (const html of pdfHeaders(language)) {
        await page.evaluate((markup) => {
          const main = document.querySelector('.dlux-profile-page, main, #content') || document.body;
          main.innerHTML = markup;
        }, html);
        const { measured, moved } = await movedButtons(page);
        assert.ok(measured);
        assert.deepEqual(moved, []);
      }
    });
  }
});

describe('Buttons stay at the inline end in the setup wizard', { concurrency: 1 }, () => {
  let server;
  let session;

  before(async () => {
    server = await startServer({ configured: false });
    session = await loggedInPage(browser);
  }, { timeout: 120000 });

  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  test('its first step', async () => {
    await openWizard(session.page);
    const { measured, moved } = await movedButtons(session.page);
    assert.ok(measured);
    assert.deepEqual(moved, []);
  });
});
