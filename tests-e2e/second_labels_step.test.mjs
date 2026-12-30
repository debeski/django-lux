// "Text in the other languages" in the Tables and data step: the list of all fields, what a tick and the bar change, the
// line for the whole site, the question before a main language changes, and what the records say. By mouse and keyboard,
// in English and Arabic, on a phone and in every theme.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/second_labels_step.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const VOLUME = 'document_files_app.volume.title';
const LENT = 'document_files_app.lentvolume.name';
const PRESS = 'document_files_app.press.name';
const PAPER = 'document_files_app.paper.title';
const MODAL = '#universalDynamicModal';
const SHOTS = process.env.E2E_SHOTS;
const shoot = async (on, name) => { if (SHOTS) { await on.waitForTimeout(400); await on.screenshot({ path: `${SHOTS}/${name}.png` }); } };

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ labelRecords: true, environment: { DLUX_E2E_CHILD_TABLE: '1', DLUX_E2E_WORD_LISTS: '1' } });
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
  await on.locator('[data-dlux-settings-step="tables"]')[press]();
  await on.waitForSelector(`${MODAL}.show [data-table-column-builder][data-table-columns-ready="1"]`);
  await on.waitForTimeout(400);
  await list(on).evaluate((node) => node.scrollIntoView({ block: 'start' }));
}

const list = (on = page) => on.locator('[data-label-fields]');
const row = (field, on = page) => list(on).locator(`[data-second-label="${field}"]`);
const box = (field, on = page) => row(field, on).locator('.dlux-label-fields__name input');
const state = (field, on = page) => row(field, on).locator('.dlux-label-fields__state').innerText();
const stateIs = (field, text) => page.waitForFunction(([one, wanted]) => document.querySelector(`[data-second-label="${one}"] .dlux-label-fields__state`).innerText === wanted, [field, text]);
const numbers = (field, on = page) => row(field, on).locator('.dlux-label-fields__numbers').innerText();
const bar = (name, on = page) => list(on).locator(`[data-bar="${name}"]`);
const many = (on = page) => list(on).locator('.dlux-label-fields__many').textContent();
const shown = (on = page) => list(on).locator('[data-second-label]').evaluateAll((all) => all.filter((one) => one.offsetParent).map((one) => one.dataset.secondLabel));
const show = (what, on = page) => list(on).locator('[data-label-fields-show]').selectOption(what);
const search = (on = page) => list(on).locator('[data-label-fields-find]');
const siteLine = (on = page) => list(on).locator('.dlux-label-fields__site');
const siteChoice = (what, on = page) => list(on).locator(`[data-site-choice="${what}"]`);
const question = (on = page) => list(on).locator('.dlux-label-fields__question');
const said = () => list().locator('[data-label-fields-status]').textContent();
const config = (on = page) => on.locator('[name="tables_config"]').inputValue().then(JSON.parse)
  .then(({ second_labels: fields, second_label_site: site }) => ({ fields, site }));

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

/** The server's answers to "look", with others for some fields: a look needs twenty records to say anything. */
async function answerLooks(found) {
  await page.route('**/label-records/', async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    if (new URLSearchParams(route.request().postData()).get('do') === 'look') {
      Object.keys(json.found).forEach((field) => { json.found[field] = found[field] || json.found[field]; });
    }
    await route.fulfill({ response, json });
  });
  return () => page.unroute('**/label-records/');
}

test('names and titles are on with two presses, follow the site, and come back after the save', async () => {
  await openStep();
  assert.equal(await list().locator('[data-label-fields-show]').inputValue(), 'names', 'nothing is on yet');
  const names = await shown();
  assert.ok([VOLUME, LENT, PRESS, PAPER].every((field) => names.includes(field)) && !names.some((field) => /user|tagline/.test(field)), names.join());
  assert.equal(await bar('turnOn').isVisible(), false);
  await shoot(page, 'list-off');
  await list().locator('[data-tick-names]').click();
  assert.equal(await many(), `${names.length} ticked`);
  assert.deepEqual((await config()).fields, {}, 'a tick changes nothing');
  await bar('turnOn').click();
  const { fields } = await config();
  assert.equal(Object.values(fields).flatMap(Object.values).length, names.length);
  assert.deepEqual(fields['document_files_app.volume'], { title: { mode: 'site' } });
  assert.equal(await state(VOLUME), 'As the site · Suggest · English');
  assert.match(await said(), /Title.*: As the site · Suggest · English$/);
  assert.equal(await box(VOLUME).isChecked(), true, 'they stay ticked');
  assert.match(await siteLine().innerText(), new RegExp(`follow this: ${names.length} · with their own choice: 0`));
  await shoot(page, 'list-on');
  await save();

  await openStep();
  assert.equal(await list().locator('[data-label-fields-show]').inputValue(), 'on');
  assert.deepEqual(await shown(), names);
  await box(LENT).check();
  await bar('turnOff').click();
  assert.equal(await state(LENT), 'Off');
  assert.deepEqual((await config()).fields['document_files_app.lentvolume'], { name: { mode: 'off' } }, 'one that was on is kept as off');
  assert.equal(await row(LENT).isVisible(), true, 'the row stays under the hand');
  await show('all');
  await show('on');
  assert.equal(await row(LENT).isVisible(), false);
  assert.equal(await many(), '1 ticked, 1 not shown');
  await leave();
  assert.deepEqual(errors, []);
});

test('a choice of its own, and back to that of the site', async () => {
  await openStep();
  await box(VOLUME).check();
  await box(PAPER).check();
  await bar('mode').selectOption('hand');
  assert.equal(await state(VOLUME), 'Own choice · By hand · English');
  assert.equal(await bar('mode').inputValue(), '', 'the list names itself again');
  await box(PAPER).uncheck();
  await bar('main').selectOption('typed');
  assert.deepEqual((await config()).fields['document_files_app.volume'], { title: { mode: 'hand', main: 'typed' } });
  assert.deepEqual((await config()).fields['document_files_app.paper'], { title: { mode: 'hand' } });
  assert.equal(await state(VOLUME), 'Own choice · By hand · As typed');
  assert.match(await siteLine().innerText(), /own choice: 2/);
  await show('own');
  assert.deepEqual((await shown()).sort(), [PAPER, VOLUME]);
  // Off keeps the rest for later.
  await bar('turnOff').click();
  assert.deepEqual((await config()).fields['document_files_app.volume'], { title: { mode: 'off', main: 'typed' } });
  assert.deepEqual([await bar('main').isDisabled(), await bar('asSite').isDisabled(), await bar('turnOff').isDisabled()], [true, true, true]);
  await bar('turnOn').click();
  assert.equal(await state(VOLUME), 'Own choice · Suggest · As typed');
  await bar('main').selectOption('site');
  await stateIs(VOLUME, 'As the site · Suggest · English');
  await bar('mode').selectOption('auto');
  await bar('asSite').click();
  assert.deepEqual((await config()).fields['document_files_app.volume'], { title: { mode: 'site' } });
  assert.equal(await bar('asProject').isVisible(), false, 'the code of the project says nothing of it');
  // A main language that the site has no more, as an import may bring it.
  await page.locator('[name="tables_config"]').evaluate((one) => {
    const value = JSON.parse(one.value);
    value.second_labels['document_files_app.volume'].title = { mode: 'site', main: 'fr' };
    one.value = JSON.stringify(value);
    one.dispatchEvent(new Event('change', { bubbles: true }));
  });
  assert.match(await state(VOLUME), /^Own choice · Suggest · French French is no language of the site any more/);
  await row(VOLUME).locator('[data-records]').click();
  assert.equal(await row(VOLUME).locator('[data-count]').isVisible(), false);
  await leave();
  assert.deepEqual(errors, []);
});

test('ticks stay while the search changes; a group is ticked as far as it shows', async () => {
  await openStep();
  await show('all');
  const group = (field) => row(field).locator('xpath=..').locator('.dlux-label-fields__head input');
  assert.match(await row(PRESS).locator('xpath=..').locator('.dlux-label-fields__head').innerText(), /Presss\s+also in: imprints/);
  assert.equal((await shown()).filter((field) => field === PRESS).length, 1);
  await box('auth.user.first_name').check();
  assert.equal(await group('auth.user.first_name').evaluate((one) => one.indeterminate), true);
  await group('auth.user.first_name').check();
  assert.equal(await many(), '3 ticked');
  await bar('mode').selectOption('auto');
  assert.equal(await state('auth.user.first_name'), 'Own choice · Suggest · English', 'no word list knows people');
  assert.deepEqual((await config()).fields['auth.user'], { first_name: { mode: 'suggest' }, last_name: { mode: 'suggest' } });
  assert.equal(await state('dlux.profile.tagline'), 'Own choice · Automatic · English');
  await bar('asSite').click();
  await siteChoice('mode').selectOption('auto');
  assert.deepEqual([await state('auth.user.first_name'), await state('dlux.profile.tagline')],
    ['As the site · Suggest · English', 'As the site · Automatic · English'], 'nor does the choice for the whole site');
  await search().fill('volu');
  assert.deepEqual((await shown()).sort(), [LENT, VOLUME]);
  assert.equal(await many(), '3 ticked, 3 not shown');
  await search().fill('imprints');
  assert.ok((await shown()).includes(PRESS), 'found by the records that have it too');
  await search().fill('nothing like it');
  assert.equal(await list().locator('.dlux-label-fields__nothing').isVisible(), true);
  await search().press('Escape');
  assert.equal(await page.locator(`${MODAL}.show`).count(), 1, 'it empties the box only');
  assert.equal(await many(), '3 ticked');
  await leave();
  assert.deepEqual(errors, []);
});

test('by keyboard alone, and Escape clears the ticks without closing the window', async () => {
  await openStep();
  await box(VOLUME).focus();
  await page.keyboard.press('Space');
  assert.equal(await many(), '1 ticked');
  await bar('mode').focus();
  await page.keyboard.press('b');
  assert.equal(await state(VOLUME), 'Own choice · By hand · English');
  assert.equal(await said(), 'Title: Own choice · By hand · English');
  await page.keyboard.press('Escape');
  assert.equal(await bar('clear').isVisible(), false);
  assert.equal(await page.locator(`${MODAL}.show`).count(), 1);
  await row(VOLUME).locator('[data-records]').press('Enter');
  assert.equal(await row(VOLUME).locator('[data-count]').isVisible(), true);
  // A button that can be pressed no more hands the keyboard on, so that Escape is heard.
  for (const [pressed, next] of [['turnOff', 'turnOn'], ['turnOn', 'turnOff']]) {
    await box(VOLUME).focus();
    await page.keyboard.press('Space');
    await bar(pressed).focus();
    await page.keyboard.press('Enter');
    await page.waitForTimeout(100);
    assert.equal(await page.evaluate(() => document.activeElement.dataset.bar), next);
    await page.keyboard.press('Escape');
    assert.equal(await bar('clear').isVisible(), false);
    assert.equal(await box(VOLUME).evaluate((one) => one === document.activeElement), true, 'back at the field');
  }
  await leave();
});

test('clearing the ticks leaves the list where it is', async () => {
  await openStep();
  await page.evaluate(() => {  // A long list, in which the fields below stand far down.
    const first = document.querySelector('.dlux-label-fields__list .dlux-label-fields__group');
    for (let number = 0; number < 40; number += 1) first.before(Object.assign(document.createElement('div'), { className: 'dlux-label-fields__row', textContent: number }));
  });
  await show('all');
  const place = () => row(PAPER).evaluate((node) => Math.round(node.getBoundingClientRect().top));
  await box(PAPER).check();
  const at = await place();
  await bar('clear').click();
  assert.equal(await bar('clear').isVisible(), false);
  assert.equal(await place(), at);
  assert.equal(await box(PAPER).evaluate((one) => one === document.activeElement), true);
  // One that is not shown any more: the search box, where the page stands.
  await box(PAPER).check();
  await search().fill('volu');
  await bar('clear').click();
  assert.equal(await search().evaluate((one) => one === document.activeElement), true);
  await leave();
});

test('an open question about the main language is not lost with the save, nor by ticking another field', async () => {
  await openStep();
  const before = (await config()).site;
  const other = before?.main === 'ar' ? 'en' : 'ar';
  await page.route('**/label-records/', async (route) => {
    const asked = new URLSearchParams(route.request().postData()).getAll('field');
    await page.waitForTimeout(700);
    await route.fulfill({ json: { success: true, found: Object.fromEntries(asked.map((field) => [field, { turned: 5, missing: 5, more: false }])) } });
  });
  const press = () => page.locator(`${MODAL}Footer button[type="submit"]`).click();
  let saves = 0;
  page.on('request', (request) => { if (request.method() === 'POST' && request.url().includes('/sys/settings/step/')) saves += 1; });
  await siteChoice('main').selectOption(other);
  assert.equal(await siteChoice('main').inputValue(), other, 'the menu says what was chosen');
  assert.ok((await siteLine().innerText()).includes(`text in ${other === 'ar' ? 'Arabic' : 'English'} stands on top`), 'and so does the sentence');
  await press();  // While it is counting.
  assert.equal(await question().locator('p').textContent(), 'Counting…');
  await question().locator('text=/would be marked/').waitFor();
  await box(VOLUME).check();
  assert.equal(await siteChoice('main').inputValue(), other);
  await search().focus();
  await press();
  await page.waitForTimeout(300);
  assert.equal(saves, 0);
  assert.equal(await page.locator(`${MODAL}.show`).count(), 1);
  assert.equal(await question().locator('[data-main-now]').evaluate((one) => one === document.activeElement), true);
  assert.match(await said(), /would be marked/);
  assert.deepEqual((await config()).site, before);
  // For ticked fields the question goes with the ticks it is about.
  await question().getByRole('button', { name: 'Cancel' }).click();
  await bar('main').selectOption(other);
  await question().locator('text=/would be marked/').waitFor();
  assert.equal(await bar('main').inputValue(), other);
  await box(PRESS).check();
  assert.deepEqual([await question().count(), await bar('main').inputValue()], [0, '']);
  // Answered, it is saved.
  await siteChoice('main').selectOption(other);
  await question().locator('[data-main-now]').click();
  await save();
  assert.equal(saves, 1);
  await openStep();
  assert.equal(await siteChoice('main').inputValue(), other);
  await siteChoice('main').selectOption('en');
  await question().locator('[data-main-now]').click();
  await page.unroute('**/label-records/');
  await save();
  assert.deepEqual(errors, []);
});

test('the search box starts where the page does', async () => {
  await prefer(page, { language: 'ar' });
  await openStep();
  const way = () => search().evaluate((one) => getComputedStyle(one).direction);
  assert.equal(await way(), 'rtl');
  await search().fill('volu');
  assert.equal(await way(), 'ltr');
  await search().fill('');
  assert.equal(await way(), 'rtl');
  await leave();
  await prefer(page, { language: 'en' });
});

test('the line for the whole site: how at once, and a question with numbers before the main language', async () => {
  await openStep();
  await siteChoice('mode').selectOption('auto');
  assert.equal(await state(VOLUME), 'As the site · Automatic · English');
  assert.match(await siteLine().innerText(), /In every form the text in English stands on top, and the others below it\. Known texts are added when saving/);
  await siteChoice('mode').selectOption('suggest');
  await siteChoice('main').selectOption('ar');
  assert.equal(await state(VOLUME), 'As the site · Suggest · English', 'nothing is changed yet');
  await question().locator('text=/would be marked/').waitFor();
  // The ten titles and the two presses of the site.
  assert.equal(await question().locator('p').textContent(),
    '12 records are not in Arabic. They stay as they are, but 12 of them would be marked as without a text in Arabic.');
  await shoot(page, 'question');
  await question().getByRole('button', { name: 'Cancel' }).click();
  assert.equal(await siteChoice('main').inputValue(), 'en');
  assert.equal(await question().count(), 0);
  await siteChoice('main').selectOption('ar');
  await question().locator('[data-main-now]').click();
  assert.deepEqual((await config()).site, { mode: 'suggest', main: 'ar' });
  assert.equal(await state(VOLUME), 'As the site · Suggest · Arabic');
  await siteChoice('main').selectOption('typed');
  assert.equal(await question().count(), 0, 'as typed marks nothing');
  assert.match(await siteLine().innerText(), /Whatever somebody types stands on top/);
  assert.equal(await state(VOLUME), 'As the site · Suggest · As typed');
  await siteChoice('main').selectOption('en');
  await stateIs(VOLUME, 'As the site · Suggest · English');
  assert.equal(await question().count(), 0, 'every record is in English, so there is nothing to ask');
  // Records in another language that all have their text would not be marked.
  await page.route('**/label-records/', async (route) => {
    const asked = new URLSearchParams(route.request().postData()).getAll('field');
    await route.fulfill({ json: { success: true, found: Object.fromEntries(asked.map((field) => [field, { turned: 5, missing: 0, more: false }])) } });
  });
  await siteChoice('main').selectOption('ar');
  await stateIs(VOLUME, 'As the site · Suggest · Arabic');
  await page.unroute('**/label-records/');
  await siteChoice('main').selectOption('en');
  await stateIs(VOLUME, 'As the site · Suggest · English');
  // The same for ticked fields.
  await box(VOLUME).check();
  await bar('main').selectOption('ar');
  await question().locator('text=/10 records are not in Arabic/').waitFor();
  await shoot(page, 'question-bar');
  await question().locator('[data-main-now]').click();
  assert.deepEqual((await config()).fields['document_files_app.volume'], { title: { mode: 'site', main: 'ar' } });
  await leave();
  assert.deepEqual(errors, []);
});

test('a look at the records proposes another main language, and only then', async () => {
  const end = await answerLooks({
    [VOLUME]: { verdict: 'clear', shares: [[['ar'], 97], [['en'], 3]] }, [PAPER]: { verdict: 'mixed', shares: [[['ar'], 60], [['en'], 40]] },
    [LENT]: { verdict: 'codes', shares: [] }, [PRESS]: { verdict: 'clear', shares: [[['en'], 100]] },
  });
  await openStep();
  await list().locator('[data-tick-names]').click();
  await bar('turnOff').click();
  assert.equal(await numbers(VOLUME), '');
  await bar('turnOn').click();
  await row(VOLUME).locator('[data-use-main]').waitFor();
  assert.match(await numbers(VOLUME), /97% of the records are in Arabic\s+Use Arabic/);
  assert.equal(await numbers(PAPER), '60% Arabic · 40% English');
  assert.equal(await numbers(LENT), 'Mostly codes or mixed names');
  assert.equal(await numbers(PRESS), '', 'what is right is not said by itself');
  await shoot(page, 'proposals');
  await bar('clear').click();
  await show('proposals');
  assert.deepEqual(await shown(), [VOLUME]);
  await row(VOLUME).locator('[data-use-main]').click();
  assert.deepEqual((await config()).fields['document_files_app.volume'], { title: { mode: 'site', main: 'ar' } });
  assert.equal(await row(VOLUME).locator('[data-use-main]').count(), 0);
  await show('all');
  await list().locator('[data-look]').click();
  await page.waitForFunction((one) => document.querySelector(`[data-second-label="${one}"]`).innerText.includes('100%'), PRESS);
  assert.equal(await numbers(PRESS), '100% of the records are in English');
  assert.equal(await numbers('document_files_app.ware.name'), 'Too few records to tell');
  await end();
  // A server that does not answer.
  await page.route('**/label-records/', async (route) => { await page.waitForTimeout(500); await route.abort(); });
  await list().locator('[data-look]').click();
  assert.equal(await numbers(PRESS), 'Looking at the records…');
  await page.waitForFunction(() => document.querySelector('[data-label-fields-status]').textContent.startsWith('This did not work'));
  assert.equal(await numbers(PRESS), '');
  await page.unroute('**/label-records/');
  await leave();
  errors.length = 0;  // The request that was broken off.
});

test('the records without a text in the main language are counted and shown', async () => {
  await openStep();
  await box(VOLUME).check();
  await bar('main').selectOption('ar');
  await question().locator('[data-main-now]').click();
  await row(VOLUME).locator('[data-records]').click();
  assert.equal(await row(VOLUME).locator('[data-count]').textContent(), 'Count the records without a text in Arabic');
  await row(VOLUME).locator('[data-count]').click();
  await row(VOLUME).locator('[data-show-missing]').click();
  await row(VOLUME).locator('.dlux-label-fields__missing li').first().waitFor();
  assert.equal(await row(VOLUME).locator('.dlux-label-fields__line [role="status"]').textContent(), '10 without a text in Arabic');
  assert.deepEqual((await row(VOLUME).locator('.dlux-label-fields__missing li').allTextContents()).slice(0, 3), ['The newest 10', 'Harbour office', 'Harbour office']);
  await shoot(page, 'missing');
  await bar('main').selectOption('en');
  await page.waitForFunction((one) => !document.querySelector(`[data-second-label="${one}"]`).innerText.includes('without a text in Arabic'), VOLUME);
  assert.equal(await row(VOLUME).locator('.dlux-label-fields__missing li').count(), 0, 'of another language it says nothing');
  await leave();
  assert.deepEqual(errors, []);
});

test('word lists are ticked for all ticked fields', async () => {
  await openStep();
  await box(VOLUME).check();
  await box(PAPER).check();
  await bar('lists').locator('summary').click();
  const one = (name) => bar('lists').getByLabel(name);
  assert.deepEqual([await one('General').isChecked(), await one('Towns').isChecked()], [true, false]);
  await one('Towns').check();
  await shoot(page, 'lists');
  assert.deepEqual((await config()).fields['document_files_app.volume'], { title: { mode: 'site', lists: ['general', 'towns'] } });
  assert.equal(await state(VOLUME), 'As the site · Suggest · English · General, Towns');
  await box(PAPER).uncheck();
  await bar('lists').locator('summary').click();
  await one('General').uncheck();
  await box(PAPER).check();
  assert.equal(await one('General').evaluate((input) => input.indeterminate), true);
  await bar('lists').locator('summary').click();
  await page.keyboard.press('Escape');
  assert.equal(await bar('lists').evaluate((node) => node.open), false);
  assert.equal(await many(), '2 ticked');
  await leave();
  assert.deepEqual(errors, []);
});

test('the window of a table has one line that leads here, and its defaults leave the choices alone', async () => {
  await openStep();
  await page.locator('[data-table-columns-system-toggle]').check();
  await page.locator('[data-table-model="document_files_app.volume"] [data-table-select]').click();
  const line = page.locator('[data-table-second-labels]');
  assert.equal(await line.locator('p').textContent(), 'Text in the other languages: Title');
  await shoot(page, 'popover');
  assert.equal(await page.locator('[data-inspector-action="reset-table"]').isEnabled(), false, 'nothing of the table itself is set');
  await line.getByRole('button', { name: 'Change' }).click();
  assert.equal(await line.count(), 0);
  assert.equal(await search().inputValue(), 'volumes');
  assert.equal(await page.evaluate(() => document.activeElement.hasAttribute('data-label-fields-find')), true);
  assert.deepEqual((await shown()).sort(), [LENT, VOLUME]);
  await leave();
  assert.deepEqual(errors, []);
});

for (const [language, width, large] of [['ar', 390, false], ['ar', 320, false], ['en', 320, true]]) {
  test(`on a phone nothing is cut off, and all of it is large enough (${language}, ${width} pixels${large ? ', Large Display' : ''})`, async () => {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    if (large) await phone.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
    const on = await phone.newPage();
    await on.setViewportSize({ width, height: 780 });
    await openStep(on, 'tap');
    await shoot(on, `phone-${language}-${width}`);
    await box(VOLUME, on).tap();
    if (await bar('turnOn', on).isEnabled()) await bar('turnOn', on).tap();
    await row(VOLUME, on).locator('[data-records]').tap();
    /** How much of the list the bar covers. */
    const share = () => list(on).locator('.dlux-label-fields__bar').evaluate((node) => {
      const seen = node.closest('.modal-body').clientHeight;
      return Math.round((100 * node.offsetHeight) / seen);
    });
    const least = large ? 34 : 20;
    await shoot(on, `phone-bar-${language}-${width}`);
    assert.ok(await share() <= least, `the bar covers ${await share()}%`);
    assert.equal(await bar('main', on).isVisible(), false);
    await bar('more', on).tap();
    await shoot(on, `phone-menus-${language}-${width}`);
    const other = await siteChoice('main', on).inputValue() === 'ar' ? 'en' : 'ar';
    await faultless(on);
    await bar('main', on).selectOption(other);
    await question(on).locator('text=/10/').first().waitFor();
    await shoot(on, `phone-question-${language}-${width}`);
    assert.ok(await share() <= (large ? 60 : 34), `the question covers ${await share()}%`);
    await faultless(on);
    await prefer(on, { language: 'en' });
    await phone.close();
  });
}

async function faultless(on) {
    const faults = await list(on).evaluate((node) => {
      const zoom = window.DluxDom.zoom();
      return [...node.querySelectorAll('button, select, summary, input[type="search"], .form-check, span, p')].filter((one) => one.checkVisibility() && !one.closest('.visually-hidden')).flatMap((one) => {
        const { left, right, height } = one.getBoundingClientRect();
        const name = `${one.localName}.${one.className} ${one.textContent.trim().slice(0, 20)}`;
        return [
          ...(!one.matches('span, p') && height / zoom < 43.5 ? [`${Math.round(height / zoom)}px high: ${name}`] : []),
          ...(left < -0.5 || right > window.innerWidth + 0.5 ? [`outside: ${name}`] : []),
          ...(one.matches('button, summary') && one.scrollWidth > one.clientWidth + 1 ? [`cut off: ${name}`] : []),
        ];
      });
    });
    assert.deepEqual(faults, []);
}

test('readable in every theme', async () => {
  for (const theme of THEMES) {
    await prefer(page, { theme });
    await openStep();
    await show('all');
    await box(VOLUME).check();
    await row(VOLUME).locator('[data-records]').click();
    await siteChoice('main').selectOption('ar');
    await question().locator('text=/would be marked/').waitFor();
    await page.waitForTimeout(300);
    assert.deepEqual(await page.evaluate(faintText, '[data-label-fields]'), {}, theme);
    if (SHOTS && ['dark', 'light'].includes(theme)) await shoot(page, `theme-${theme}`);
    await leave();
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(errors, []);
});
