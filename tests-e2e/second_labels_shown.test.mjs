// A field with a text in the other language: the list, the window of a record and the save of its form, in both languages.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/second_labels_shown.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const LIST = `${BASE}/e2e-volumes/`;
const MODAL = '#universalDynamicModal';
const WINDOW = '/sys/modals/manager/document_files_app/volume/';
const SHOTS = process.env.E2E_SHOTS;
const shoot = async (on, name) => { await on.waitForTimeout(400); if (SHOTS) await on.screenshot({ path: `${SHOTS}/${name}.png` }); };

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ secondLabels: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const list = async (on, language, theme = 'light') => {
  await on.goto(LIST, { waitUntil: 'networkidle' });
  await prefer(on, { language, theme });
  await on.goto(LIST, { waitUntil: 'networkidle' });
};
const rowOf = (on, number) => on.locator('table.dlux-data-table tbody tr').filter({ has: on.locator('td', { hasText: new RegExp(`^\\s*${number}\\s*$`) }) });
const cells = (on, number) => rowOf(on, number).locator('td').allInnerTexts().then((texts) => texts.map((text) => text.trim()));

/** What the row says to its menu about its record. */
const recordOf = (on, number) => rowOf(on, number).getAttribute('data-dlux-actions')
  .then((actions) => JSON.parse(actions).map((one) => one.data).find((data) => data && data.id));

/** The window of the record, under the name that its row gives it. */
async function open(on, number) {
  const { id, name } = await recordOf(on, number);
  await on.evaluate(([url, title]) => document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url, title } } })),
    [`${WINDOW}${id}/?action=view`, name]);
  await on.waitForSelector(`${MODAL}.show .info-value`);
  await on.waitForTimeout(300);
}
const close = async (on) => {
  await on.locator(`${MODAL} .modal-header .btn-close`).click();
  await on.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
};

test('the list shows the language of the page, and the original where there is no text', async () => {
  await list(page, 'ar');
  await shoot(page, 'list-ar');
  assert.deepEqual((await cells(page, 1)).filter((text) => /[^\d\s-]/.test(text)).slice(0, 1), ['خرائط']);
  assert.ok((await cells(page, 2)).includes('مطبعة الشمال'));
  assert.ok((await cells(page, 3)).includes('Birds'));
  await list(page, 'en');
  assert.ok((await cells(page, 1)).includes('Maps'));
  assert.ok((await cells(page, 2)).includes('North Press'));
  assert.deepEqual(errors, []);
});

test('the window has the language of the page first and the other one below it', async () => {
  await list(page, 'ar');
  await open(page, 2);
  await shoot(page, 'window-ar');
  const body = page.locator(`${MODAL} .modal-body`);
  assert.match(await page.locator(`${MODAL} .modal-title`).innerText(), /المد والجزر/);
  assert.match(await body.innerText(), /المد والجزر \(أضيف تلقائياً\)\s+[^\n]*: Tides/);
  assert.equal(await body.locator('bdi[lang="en"]').first().innerText(), 'Tides');
  await close(page);
  await list(page, 'en');
  await open(page, 2);
  await shoot(page, 'window-en');
  assert.match(await body.innerText(), /Tides\s+العربية: المد والجزر \(added automatically\)/);
  await close(page);
  assert.deepEqual(errors, []);
});

test('a text that comes with the form of the window is stored, shown and in the log', async () => {
  await list(page, 'en');
  const { id, name } = await recordOf(page, 3);
  assert.equal(name, 'Birds');
  const said = await page.evaluate(async (address) => {
    const token = document.querySelector('meta[name="csrf-token"]').content;
    const { html } = await (await fetch(address)).json();
    const form = new DOMParser().parseFromString(html, 'text/html').querySelector('form');
    const mark = JSON.parse(form.querySelector('[name="title"]').getAttribute('data-dlux-second-labels'));
    const data = new FormData(form);
    data.set('title--second-ar', 'طيور');
    data.set('press', form.querySelector('[name="press"] option:last-child').value);
    const answer = await fetch(address, { method: 'POST', headers: { 'X-CSRFToken': token }, body: data });
    return { mark, status: answer.status, text: await answer.text() };
  }, `${WINDOW}${id}/`);
  assert.deepEqual([said.mark.mode, said.mark.field, said.mark.texts], ['hand', 'title', {}]);
  assert.equal(said.status, 200, said.text);
  await list(page, 'ar');
  assert.ok((await cells(page, 3)).includes('طيور'), said.text);
  await prefer(page, { language: 'en' });
  await page.goto(`${BASE}/sys/logs/`, { waitUntil: 'networkidle' });
  await page.locator('table.dlux-data-table tbody tr').filter({ hasText: /volume/i }).first().locator('td').nth(1).dblclick();
  await page.waitForSelector('.modal.show .dlux-log-detail-item');
  await shoot(page, 'log-en');
  assert.ok((await page.locator('.modal.show .dlux-log-detail-field').allInnerTexts()).some((text) => /^title \(العربية\)$/i.test(text.trim())));
  assert.match(await page.locator('.modal.show .dlux-log-details').innerText(), /طيور/);
  assert.deepEqual(errors, []);
});

test('a small letter stands behind a text without one in the main language, and only on the screen', async () => {
  await prefer(page, { language: 'en' });
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.locator('[data-dlux-settings-step="tables"]').click();
  await page.locator('[data-site-choice="main"]').selectOption('ar');
  await page.locator('[data-main-now]').click();
  await page.locator(`${MODAL}Footer button[type="submit"]`).click();
  await page.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
  await list(page, 'en');
  const sign = (number) => rowOf(page, number).locator('.dlux-label-missing');
  assert.deepEqual([await sign(1).count(), await sign(4).count()], [0, 1]);
  assert.equal(await sign(4).getAttribute('title'), 'Arabic text is missing');
  assert.equal(await sign(4).evaluate((node) => getComputedStyle(node, '::after').content), '"ع"');
  assert.ok((await cells(page, 4)).includes('Winds'), 'nobody copies it with the text');
  await shoot(page, 'letter-en');
  await page.emulateMedia({ media: 'print' });
  assert.equal(await sign(4).isVisible(), false);
  await page.emulateMedia({ media: 'screen' });
  await list(page, 'ar');
  assert.equal(await sign(4).getAttribute('title'), 'النص بالعربية ناقص');
  await shoot(page, 'letter-ar');
  assert.deepEqual(errors, []);
});

test('readable in every theme, and nothing cut off on a phone', async () => {
  for (const theme of THEMES) {
    await list(page, 'en', theme);
    await open(page, 2);
    assert.deepEqual(await page.evaluate(faintText, `${MODAL} .modal-body`), {}, theme);
    if (SHOTS && theme === 'dark') await shoot(page, 'window-dark');
    await close(page);
  }
  await list(page, 'ar');
  const phone = await phoneOf(browser, ctx);
  const on = await phone.newPage();
  await on.goto(LIST, { waitUntil: 'networkidle' });
  await open(on, 2);
  await shoot(on, 'window-phone-ar');
  const wide = await on.locator(`${MODAL} .modal-body`).evaluate((body) => body.scrollWidth - body.clientWidth);
  assert.ok(wide <= 1, `${wide}`);
  await phone.close();
  await prefer(page, { language: 'en', theme: 'light' });
  assert.deepEqual(errors, []);
});
