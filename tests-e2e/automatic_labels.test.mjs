// Automatic texts in the Tables and data step: filling the records that are there, taking the texts away again, and the
// site's own words with what no list knows. In English and Arabic, on a phone and in every theme.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/automatic_labels.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const KEY = 'document_files_app.volume';
const MODAL = '#universalDynamicModal';
const SHOTS = process.env.E2E_SHOTS;
const shoot = async (on, name, node) => { await on.waitForTimeout(400); if (SHOTS) await (node || on).screenshot({ path: `${SHOTS}/${name}.png` }); };

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ labelRecords: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function openStep(on = page, press = 'click') {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.locator('[data-dlux-settings-step="tables"]').click();
  await on.waitForSelector(`${MODAL}.show [data-table-column-builder][data-table-columns-ready="1"]`);
  await on.waitForTimeout(400);  // A window that still opens does not close.
}

/** The one field, ticked, with what is about its records open below it. */
async function select(on = page, press = 'click') {
  await on.locator('[data-label-fields-show]').selectOption('all');
  await row(on).locator('.dlux-label-fields__name input').check();
  if (await row(on).locator('[data-records]').isVisible()) await row(on).locator('[data-records]')[press]();
}

const row = (on = page) => on.locator(`[data-second-label="${KEY}.title"]`);
const mode = (on = page) => on.locator('[data-bar="mode"]');
const records = (on = page) => row(on).locator('[data-records]');
const status = (on = page) => row(on).locator('.dlux-automatic-labels > [role="status"]');
const words = (on = page) => on.locator('[data-label-words]');
const stored = (on = page) => on.locator('[name="tables_config"]').inputValue().then((text) => JSON.parse(text).label_words || '');

async function save(on = page) {
  const [response] = await Promise.all([
    on.waitForResponse((one) => one.request().method() === 'POST' && one.url().includes('/sys/settings/step/')),
    on.locator(`${MODAL}Footer button[type="submit"]`).click(),
  ]);
  assert.equal(response.status(), 200);
  await on.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
}

async function leave(on = page) {
  await on.locator(`${MODAL} .modal-header .btn-close`).click();
  await on.waitForTimeout(300);
  if (await on.locator('#dluxUnsavedModal.show').count()) await on.locator('[data-dlux-unsaved-discard]').click();
  await on.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
}

test('Automatic has to be saved before it fills, and the other choices offer nothing', async () => {
  await openStep();
  assert.equal(await words().isVisible(), false, 'no field asks for words');
  await select();
  assert.equal(await records().isVisible(), false, 'nor has one that is off anything to do');
  for (const one of ['hand', 'suggest']) {
    await mode().selectOption(one);
    if (one === 'hand') await records().click();
    assert.equal(await row().locator('[data-labels-fill], [data-labels-take]').filter({ visible: true }).count(), 0);
  }
  assert.equal(await words().isVisible(), true, 'a suggestion asks for them too');
  await mode().selectOption('auto');
  assert.equal(await row().locator('[data-labels-fill]').isDisabled(), true);
  assert.match(await status().textContent(), /Save the settings first/);
  await save();
  assert.deepEqual(errors, []);
});

test('the preview says what would come, and an unknown text goes to the words of the site', async () => {
  await openStep();
  await select();
  await row().locator('[data-labels-fill]').click();
  const about = row().locator('.dlux-automatic-labels__about');
  await about.locator('[data-labels-now]').waitFor();
  assert.match(await about.locator('p').first().textContent(), /records: 3 would get a text, 0 have one by a person/);
  await about.locator('[data-labels-examples] summary').click();
  assert.deepEqual(await about.locator('li').allTextContents(), ['Active – نشط', 'active – نشط', 'Address – العنوان']);
  await about.locator('[data-labels-unknown] summary').click();
  await shoot(page, 'fill-en');
  const field = about.getByLabel('Harbour office, العربية');
  await field.fill('مكتب الميناء');
  await field.press('Tab');
  assert.equal(await stored(), 'en\tar\nHarbour office\tمكتب الميناء');
  assert.equal(await about.locator('[data-labels-now]').isDisabled(), true, 'what is not saved is not filled');
  assert.match(await status().textContent(), /Save the settings first/);
  await save();
  assert.deepEqual(errors, []);
});

test('with a main language the preview says how many are without a text in it', async () => {
  const main = async (language) => {
    await openStep();
    await page.locator('[name="tables_config"]').evaluate((one, code) => {
      one.value = JSON.stringify({ ...JSON.parse(one.value), second_label_site: { main: code } });
      one.dispatchEvent(new Event('change', { bubbles: true }));
    }, language);
    await save();
  };
  await main('ar');
  await openStep();
  await select();
  await row().locator('[data-labels-fill]').click();
  const about = row().locator('.dlux-automatic-labels__about');
  await about.locator('[data-labels-now]').waitFor();
  assert.equal(await about.locator('p').nth(1).textContent(), '10 of them are not in Arabic: 5 would get the missing text, 5 stay without it.');
  await shoot(page, 'fill-main-en');
  await leave();
  await main('en');
  assert.deepEqual(errors, []);
});

test('filling, the numbers after it, and taking away', async () => {
  await openStep();
  await select();
  await row().locator('[data-labels-fill]').click();
  await row().locator('[data-labels-now="fill"]').click();
  await page.waitForFunction((node) => node.textContent.includes('got a text'), await status().elementHandle());
  assert.equal(await status().textContent(), '5 records got a text.');
  assert.match(await row().locator('.dlux-label-fields__numbers').textContent(), /5 automatic/);
  await shoot(page, 'filled-en');
  await row().locator('[data-labels-take]').click();
  assert.match(await row().locator('.dlux-automatic-labels__about p').textContent(), /Take 5 automatic texts away\? Texts by people stay\./);
  await shoot(page, 'take-en');
  await row().getByRole('button', { name: 'Cancel' }).click();
  assert.equal(await page.evaluate(() => document.activeElement.hasAttribute('data-labels-fill')), true);
  await row().locator('[data-labels-take]').click();
  await row().locator('[data-labels-now="take"]').click();
  await page.waitForFunction((node) => node.textContent.includes('taken away'), await status().elementHandle());
  assert.equal(await row().locator('[data-labels-take]').isVisible(), false);
  await leave();
  assert.deepEqual(errors, []);
});

test('a worker is waited for, and a fault is said', async () => {
  await openStep();
  await select();
  await row().locator('[data-labels-fill]').click();
  let asked = 0;
  await page.route('**/automatic-labels/', (route) => route.fulfill({ status: 202, json: { success: true, async: true, status_url: '/sys/api/jobs/x/' } }));
  await page.route('**/sys/api/jobs/x/', (route) => {
    asked += 1;
    return route.fulfill({ json: asked < 2 ? { status: 'running', progress_percent: 40 } : { status: 'completed', result: { count: 5, numbers: { automatic: 5 } } } });
  });
  await row().locator('[data-labels-now]').click();
  await page.waitForFunction((node) => node.textContent === 'Filling… 40%', await status().elementHandle());
  assert.equal(await row().locator('[data-labels-fill]').isDisabled(), true);
  await page.waitForFunction((node) => node.textContent === '5 records got a text.', await status().elementHandle());
  await page.unroute('**/automatic-labels/');
  await page.route('**/automatic-labels/', (route) => route.abort());
  await row().locator('[data-labels-fill]').click();
  await page.waitForFunction((node) => node.textContent.startsWith('This did not work'), await status().elementHandle());
  assert.equal(await row().locator('[data-labels-fill]').isEnabled(), true);
  await page.unroute('**/automatic-labels/');
  await leave();
  errors.length = 0;  // The request that was broken off.
});

test('the words of the site: by keyboard, pasted from a spreadsheet, searched and removed', async () => {
  await openStep();
  await words().scrollIntoViewIfNeeded();
  assert.equal(await words().locator('.dlux-label-words__line').count(), 1);
  await words().locator('[data-words-add]').press('Enter');
  await page.keyboard.type('Lamp');
  assert.match(await words().locator('[role="status"]').textContent(), /only one text/);
  await page.keyboard.press('Enter');
  await page.keyboard.type('مصباح');
  assert.equal(await stored(), 'en\tar\nLamp\tمصباح\nHarbour office\tمكتب الميناء');
  assert.equal(await words().locator('[role="status"]').textContent(), '');
  await page.keyboard.press('Enter');
  await page.evaluate(() => {
    const data = new DataTransfer();
    data.setData('text/plain', Array.from({ length: 30 }, (_one, at) => `Word ${at}\tكلمة ${at}`).join('\r\n'));
    document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  });
  assert.equal((await stored()).split('\n').length, 33);
  assert.equal(await words().locator('.dlux-label-words__line').count(), 20);
  await shoot(page, 'words-en');
  await words().locator('[data-words-more]').click();
  assert.equal(await words().locator('.dlux-label-words__line').count(), 32);
  await words().locator('[data-words-find]').fill('lam');
  assert.equal(await words().locator('.dlux-label-words__line').count(), 1);
  await words().getByRole('button', { name: 'Remove the line: Lamp, مصباح' }).click();
  assert.equal((await stored()).includes('Lamp'), false);
  await save();
  await openStep();
  assert.equal((await stored()).split('\n').length, 32);
  await leave();
  assert.deepEqual(errors, []);
});

test('in Arabic, on a phone: whole, and large enough for a finger', async () => {
  const phone = await phoneOf(browser, ctx);
  const on = await phone.newPage();
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await prefer(on, { language: 'ar' });
  await openStep(on);
  await words(on).scrollIntoViewIfNeeded();
  await shoot(on, 'words-ar-phone');
  await select(on, 'tap');
  await row(on).locator('[data-labels-fill]').tap();
  await row(on).locator('[data-labels-now]').waitFor();
  await row(on).locator('[data-labels-unknown] summary').tap();
  await row(on).locator('[data-labels-now]').scrollIntoViewIfNeeded();
  await shoot(on, 'fill-ar-phone');
  const small = await on.evaluate(() => [...document.querySelectorAll('[data-label-fields] button, [data-label-fields] summary, [data-label-words] button, [data-label-words] input')]
    .filter((node) => node.checkVisibility()).map((node) => [node.textContent, node.getBoundingClientRect()])
    .filter(([, box]) => box.height < 43.5 || box.left < 0 || box.right > 390.5).map(([text, box]) => [text, box.height, box.left, box.right]));
  assert.deepEqual(small, []);
  await prefer(on, { language: 'en' });
  await phone.close();
});

test('readable in every theme', async () => {
  for (const theme of THEMES) {
    await prefer(page, { theme });
    await openStep();
    await page.waitForTimeout(500);  // Half shown it is faint.
    assert.deepEqual(await page.evaluate(faintText, '[data-label-words]'), {}, theme);
    await select();
    await row().locator('[data-labels-fill]').click();
    await row().locator('[data-labels-now]').waitFor();
    await row().locator('[data-labels-unknown] summary').click();
    await page.waitForTimeout(300);
    assert.deepEqual(await page.evaluate(faintText, '[data-label-fields]'), {}, theme);
    if (SHOTS && theme === 'dark') await shoot(page, 'fill-dark');
    await leave();
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(errors, []);
});
