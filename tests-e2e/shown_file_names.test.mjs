// The name of a record's file in its window, on the file card and in what the browser saves:
// the naming rule of Tables and data, while the address and the stored file stay as they are.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/shown_file_names.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';

const SHOTS = process.env.E2E_SHOTS;
const MODAL = '#universalDynamicModal.show';
const WINDOW = '/sys/modals/manager/document_files_app/';

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  process.env.DLUX_E2E_DOCUMENT_FILE = '1';
  server = await startServer({ downloads: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function openWindow(url, on = page) {
  await on.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  await on.evaluate((address) => document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
    detail: { data: { url: address, title: 'Volume' } },
  })), url);
  await on.waitForSelector(`${MODAL} form, ${MODAL} [download]`);
}

const shoot = async (name, on = page) => { await on.waitForTimeout(400); if (SHOTS) await on.screenshot({ path: `${SHOTS}/${name}.png` }); };

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  test(`the record window saves the file under its name and opens it beside that, ${language}`, async () => {
    await prefer(page, { language, theme });
    await openWindow(`${WINDOW}volume/1/?action=view`);
    const save = page.locator(`${MODAL} a[download]`);
    const show = page.locator(`${MODAL} a[download] + a[target="_blank"]`);
    await shoot(`record-window-${language}`);
    const stored = await save.getAttribute('href');
    assert.match(stored, /^\/media\/volumes\/Maps/);
    const [file] = await Promise.all([page.waitForEvent('download'), save.click()]);
    assert.equal(file.suggestedFilename(), 'Volume_1_Maps.pdf');
    assert.equal(await show.getAttribute('href'), stored);
    assert.ok(await show.getAttribute('aria-label'));
    const [opened] = await Promise.all([ctx.waitForEvent('request', (request) => request.url().endsWith(stored)), show.press('Enter')]);
    assert.equal(opened.method(), 'GET');
    assert.deepEqual(errors, []);
  });

  test(`a form shows the name on the file card and beside a plain file field, ${language}`, async () => {
    await prefer(page, { language, theme });
    await openWindow(`${WINDOW}volume/1/`);
    assert.equal(await page.locator(`${MODAL} form a[href^="/media/volumes/Maps"]`).innerText(), 'Volume_1_Maps.pdf');
    await openWindow(`${WINDOW}portrait/1/`);
    const card = page.locator(`${MODAL} [data-dlux-file-widget]`).first();
    const name = await card.locator('[data-dlux-file-name]').innerText();
    assert.match(name, /_1_\d{4}-\d\d-\d\d(_[^/]+)?\.pdf$/);
    assert.match(await card.locator('[data-dlux-file-link]').getAttribute('href'), /^\/media\/portraits\/Ann/);
    // The address of the document file saves it under the same name.
    const [file] = await Promise.all([page.waitForEvent('download'), page.evaluate(() => {
      location.href = '/sys/files/document_files_app/portrait/1/paper/download/';
    })]);
    assert.equal(file.suggestedFilename(), name.trim());
    await openWindow(`${WINDOW}portrait/1/`);
    await shoot(`file-card-${language}`);
    assert.deepEqual(errors, []);
  });
}

test('a long name stays inside the form on a phone, in both directions', async () => {
  const here = fileURLToPath(new URL('.', import.meta.url));
  execFileSync(`${here}../.venv/bin/python`, ['-c', [
    'import django; django.setup()',
    'from dlux.tests.document_files_app.models import Volume',
    "Volume.objects.filter(pk=1).update(title='عقد_توريد_أجهزة_المختبر_المركزي_الملحق_الثاني')",
  ].join('\n')], { cwd: here, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
  for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
    await prefer(page, { language, theme });
    const phone = await phoneOf(browser, ctx);
    const small = await phone.newPage();
    await openWindow(`${WINDOW}volume/1/`, small);
    await small.locator(`${MODAL} .dlux-file-current`).scrollIntoViewIfNeeded();
    await shoot(`form-phone-${language}`, small);
    assert.match(await small.locator(`${MODAL} form a[href^="/media/volumes/Maps"]`).innerText(), /^Volume_1_عقد_.*\.pdf$/);
    const seen = await small.evaluate((modal) => {
      const body = document.querySelector(`${modal} .modal-body`);
      const parts = body.querySelectorAll('.dlux-file-current a, input[name="scan-clear"]');
      return { wider: body.scrollWidth - body.clientWidth, edges: [...parts].map((part) => {
        const { left, right } = part.getBoundingClientRect();
        return left >= 0 && right <= window.innerWidth;
      }) };
    }, MODAL);
    assert.deepEqual(seen, { wider: 0, edges: [true, true] }, language);
    await phone.close();
  }
  assert.deepEqual(errors, []);
});

test('the buttons of a record window are large enough for a finger, with room between them', async () => {
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    const small = await phone.newPage();
    await openWindow(`${WINDOW}volume/1/?action=view`, small);
    await small.waitForTimeout(400);
    const [close, save, show] = await small.evaluate((modal) => [`${modal} .btn-close`, `${modal} a[download]`, `${modal} a[download] + a`]
      .map((selector) => { const { left, right, width, height } = document.querySelector(selector).getBoundingClientRect(); return { left, right, width, height }; }), MODAL);
    for (const button of [close, save, show]) assert.ok(button.width >= 44 && button.height >= 44, `${language}: ${JSON.stringify(button)}`);
    assert.ok(close.left >= 0 && close.right <= 390, language);
    const between = language === 'ar' ? save.left - show.right : show.left - save.right;
    assert.ok(between >= 8, `${language}: ${between}px between`);
    await phone.close();
  }
  await prefer(page, { language: 'en' });
  assert.deepEqual(errors, []);
});

test('a word marked with text-break stays inside its box, in both directions', async () => {
  for (const [language, direction] of [['en', 'ltr'], ['ar', 'rtl']]) {
    await prefer(page, { language });
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    const seen = await page.evaluate(() => {
      const box = document.createElement('div');
      box.className = 'd-flex';
      box.style.width = '200px';
      const word = document.createElement('div');
      word.className = 'text-break';
      word.textContent = 'a.very.long.address.of.a.person.without.any.space@a-long-host-name.example.com';
      box.append(word);
      document.querySelector('#mainContent').append(box);
      return { direction: getComputedStyle(word).direction, wider: box.scrollWidth - box.clientWidth };
    });
    assert.deepEqual(seen, { direction, wider: 0 }, language);
  }
});
