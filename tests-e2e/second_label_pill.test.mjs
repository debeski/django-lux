// The pill below a field with a text in another language: every state of it, by mouse, keyboard and finger, in
// English and Arabic, in a page, a table, a group and a window, on a phone and in every theme. Nothing may move,
// wait or take the focus.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/second_label_pill.test.mjs'

import { test, before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const PAGE = `${BASE}/labels/`;
const MODAL = '#universalDynamicModal';
const WINDOW = '/sys/modals/manager/document_files_app/volume/new/';
const SHOTS = process.env.E2E_SHOTS;
const shoot = async (on, name) => { if (SHOTS) { await on.waitForTimeout(400); await on.screenshot({ path: `${SHOTS}/${name}.png` }); } };

let server;
let browser;
let ctx;
let page;
let errors;
let asked;

before(async () => {
  server = await startServer({ secondLabels: true, environment: { DLUX_E2E_SECOND_LABELS: '1' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
  page.on('request', (request) => { if (request.url().endsWith('/sys/api/second-label/')) asked.push(request.postDataJSON()); });
}, { timeout: 120000 });

beforeEach(() => { asked = []; });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const choose = (on, mode, more = '') => on.evaluate((address) => fetch(address).then((answer) => answer.status), `/labels/mode/${mode}/${more}`);
async function open(mode, { on = page, address = PAGE, more = '' } = {}) {
  await choose(on, mode, more);
  await on.goto(address, { waitUntil: 'networkidle' });
}
const field = (row, on = page) => on.locator(`[name="form-${row}-title"]`);
const box = (row, on = page) => field(row, on).locator('xpath=following-sibling::*[contains(@class, "dlux-second")][1]');
const pill = (row, on = page) => box(row, on).locator('.dlux-second__pill');
const press = (row, kind, on = page) => box(row, on).locator(`.is-${kind}`);
const text = (row, on = page) => pill(row, on).locator('.dlux-second__text');
const editor = (row, on = page) => box(row, on).locator('.dlux-second__input');
const offered = (row, on = page) => box(row, on).locator('.dlux-second__pill.is-offered').waitFor();
const hidden = (row, on = page) => box(row, on).locator('input[type="hidden"]').evaluateAll((all) => Object.fromEntries(all.map((one) => [one.name, one.value])));
const focused = (on = page) => on.evaluate(() => document.activeElement.name || document.activeElement.className);
const stored = async (on = page) => (await (await on.request.get(`${BASE}/labels/stored/`)).json());
const places = (on = page) => on.evaluate(() => [...document.querySelectorAll('#labels input:not([type="hidden"], .dlux-second__input), #labels label, #labels button[type="submit"]')]
  .map((one) => { const { left, top, width, height } = one.getBoundingClientRect(); return [left, top + window.DluxDom.scroller().scrollTop, width, height].map(Math.round); }));
async function send(on = page) {
  await Promise.all([on.waitForNavigation({ waitUntil: 'networkidle' }), on.locator('#labels [type="submit"]').click()]);
}

test('a suggestion is offered, accepted with one click and stored, and nothing moves or takes the focus', async () => {
  await open('suggest');
  assert.equal(await pill(4).count(), 0, 'an old record suggests nothing');
  const at = await places();
  await field(5).click();
  await field(5).pressSequentially('National Number');
  await offered(5);
  assert.deepEqual(asked, [{ model: 'document_files_app.volume', field: 'title', language: 'ar', text: 'National Number' }], 'asked once, after the last key');
  assert.equal(await text(5).innerText(), 'الرقم الوطني');
  assert.equal(await box(5).locator('[role="status"]').textContent(), 'Suggestion, Arabic: الرقم الوطني. Arrow Down to answer.');
  assert.deepEqual(await hidden(5), {}, 'unanswered it is no answer');
  assert.deepEqual(await places(), at);
  assert.equal(await focused(), 'form-5-title');
  await press(5, 'yes').click();
  assert.equal(await focused(), 'form-5-title');
  assert.ok(await pill(5).evaluate((one) => one.classList.contains('is-kept')));
  assert.equal(await press(5, 'edit').evaluate((one) => getComputedStyle(one).opacity), '1', 'the mouse is on it');
  await page.mouse.move(5, 5);
  assert.equal(await press(5, 'edit').evaluate((one) => getComputedStyle(one).opacity), '0');
  assert.deepEqual(await hidden(5), { 'form-5-title--second-ar': 'الرقم الوطني' });
  assert.deepEqual(await places(), at);
  await field(6).fill('Passport');
  await offered(6);
  await send();
  const { stored: texts } = await stored();
  assert.deepEqual(texts.at(-1), { ...texts.at(-1), language: 'ar', text: 'الرقم الوطني', by_person: true, outdated: false });
  assert.equal(texts.filter((one) => one.text.includes('جواز')).length, 0, 'a suggestion without an answer is not stored');
  assert.deepEqual(errors, []);
});

test('ten fields take as many keys as without it, and the pill works from the keyboard', async () => {
  const through = async () => {
    await field(0).focus();
    const way = [];
    for (let key = 0; key < 10; key += 1) { way.push(await focused()); await page.keyboard.press('Tab'); }
    return way;
  };
  await open('off');
  const without = await through();
  await open('hand');
  assert.deepEqual(await through(), without);
  await open('suggest');
  await field(7).focus();
  await page.keyboard.type('Contract');
  await offered(7);
  await page.keyboard.press('ArrowDown');
  assert.match(await focused(), /is-yes/);
  await page.keyboard.press('ArrowRight');
  assert.match(await focused(), /is-edit/);
  await page.keyboard.press('ArrowUp');
  assert.equal(await focused(), 'form-7-title');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  assert.equal(await editor(7).inputValue(), 'العقد');
  await page.keyboard.type('عقد');
  await page.keyboard.press('Enter');
  assert.equal(page.url(), PAGE, 'Enter accepts and does not send the form');
  assert.equal(await focused(), 'form-7-title');
  assert.equal(await text(7).innerText(), 'عقد');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.keyboard.type('خطأ');
  await page.keyboard.press('Escape');
  assert.equal(await text(7).innerText(), 'عقد', 'Escape brings back what was there');
  assert.deepEqual(await hidden(7), { 'form-7-title--second-ar': 'عقد' });
  await page.keyboard.press('Tab');
  assert.equal(await focused(), 'form-7-number');
  // Nothing is known: the button in the line opens the field for the text.
  await field(8).focus();
  await page.keyboard.type('My red folder');
  await page.waitForTimeout(900);
  assert.equal(await pill(8).count(), 0);
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.keyboard.type('ملفي الأحمر');
  await page.keyboard.press('Tab');
  assert.equal(await focused(), 'form-8-number');
  assert.equal(await text(8).innerText(), 'ملفي الأحمر', 'typed is given, also without the check');
  assert.deepEqual(errors, []);
});

test('dismissed is not offered again for this field, and the rest of the form hears of nothing', async () => {
  await open('suggest');
  await page.evaluate(() => { window.heard = []; document.querySelector('#labels').addEventListener('input', (event) => window.heard.push(event.target.name)); });
  await field(5).fill('Invoice');
  await offered(5);
  await press(5, 'no').click();
  assert.equal(await pill(5).count(), 0);
  await field(5).fill('Invoic');
  await field(5).fill('Invoice');
  await page.waitForTimeout(1000);
  assert.equal(await pill(5).count(), 0);
  await press(5, 'add').click();
  await editor(5).fill('فاتورة');
  assert.deepEqual(await page.evaluate(() => [...new Set(window.heard)]), ['form-5-title']);
  await page.locator('[type="reset"]').click();
  await page.waitForFunction(() => !document.querySelector('[name$="--second-ar"]'));
  assert.equal(await pill(5).count(), 0);
  assert.equal(await text(0).innerText(), 'خرائط');
});

test('the original changes: the text waits with an amber edge, and is kept for its original until somebody answers', async () => {
  await open('suggest');
  const key = Object.entries((await stored()).titles).find(([, title]) => title === 'Maps')[0];
  const its = async () => (await stored()).stored.find((one) => one.field === 'title' && one.key === key);
  await field(0).fill('Maps  ');
  assert.ok(await pill(0).evaluate((one) => one.classList.contains('is-kept')), 'spaces and case make no other original');
  await field(0).fill('Old maps');
  await page.waitForTimeout(900);
  assert.ok(await pill(0).evaluate((one) => one.classList.contains('is-old')));
  assert.equal(await text(0).innerText(), 'خرائط');
  assert.deepEqual(asked, [], 'a text that is there gets no suggestion');
  await field(1).fill('Low tides');
  await page.waitForTimeout(900);
  assert.equal(await pill(1).count(), 0, 'one that DjangoLux added itself goes with its original');
  await send();
  assert.deepEqual([(await its()).text, (await its()).outdated], ['خرائط', true]);
  assert.ok(await pill(0).evaluate((one) => one.classList.contains('is-old')), 'the saved record says so too');
  await press(0, 'yes').click();
  assert.deepEqual(await hidden(0), { 'form-0-title--second-ar': 'خرائط' });
  await send();
  assert.equal((await its()).outdated, false);
  // Given in this form, and the original was changed after it.
  await field(5).fill('Lamp');
  await press(5, 'add').click();
  await editor(5).fill('مصباح');
  await editor(5).press('Enter');
  await field(5).fill('Lamps');
  assert.deepEqual(await hidden(5), { 'form-5-title--second-ar': 'مصباح', 'form-5-title--second-ar-of': 'Lamp' });
  await field(0).fill('Maps');
  await press(0, 'no').click();
  assert.deepEqual(await hidden(0), { 'form-0-title--second-ar': '' });
  await send();
  assert.equal((await its()).text, '');
  assert.deepEqual((await stored()).stored.at(-1), { ...(await stored()).stored.at(-1), text: 'مصباح', outdated: true });
  assert.deepEqual(errors, []);
});

test('a refused field and the Back button: the text goes by what stands in the input', async () => {
  await open('suggest');
  const state = async (row) => (await pill(row).getAttribute('class')).match(/is-(\w+)/)[1];
  await field(0).fill('Globe');
  await field(5).fill('Lamp');
  await press(5, 'add').click();
  await editor(5).fill('مصباح');
  await editor(5).press('Enter');
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.goBack({ waitUntil: 'networkidle' });
  assert.equal(await field(0).inputValue(), 'Globe', 'the browser puts back what was typed');
  assert.equal(await state(0), 'old');
  // The same where the script starts after it.
  await field(0).evaluate((one) => { const late = one.cloneNode(); late.name = 'form-20-title'; one.form.append(late); });
  await pill(20).waitFor();
  assert.equal(await state(20), 'old');
  await field(0).fill('Maps');
  assert.equal(await state(0), 'kept');

  await open('suggest');
  const long = 'x'.repeat(51);
  // As a script writes it: the browser itself takes no more than fits.
  await field(0).evaluate((one, value) => { one.value = value; one.dispatchEvent(new Event('input', { bubbles: true })); }, long);
  await send();
  assert.equal(await field(0).inputValue(), long, 'it came back refused');
  assert.equal(await state(0), 'old');
  await field(0).fill('Maps');
  assert.equal(await state(0), 'kept', 'the original of the record again');
  await field(0).fill('Old maps');
  await press(0, 'edit').click();
  await editor(0).press('Enter');
  assert.deepEqual(await hidden(0), { 'form-0-title--second-ar': 'خرائط' }, 'a person says that it is still right');
  assert.equal(await state(0), 'kept');
  assert.deepEqual(errors, []);
});

test('by hand: the field for the text is there and nothing is asked', async () => {
  await open('hand');
  await field(5).fill('Lamp');
  assert.ok(await editor(5).isVisible());
  assert.equal(await editor(5).getAttribute('placeholder'), 'العربية');
  await page.waitForTimeout(900);
  await editor(5).click();
  await editor(5).pressSequentially('مصباح');
  assert.deepEqual(await hidden(5), { 'form-5-title--second-ar': 'مصباح' });
  await press(5, 'no').click();
  assert.deepEqual(await hidden(5), {});
  assert.equal(await focused(), 'form-5-title');
  assert.deepEqual(asked, []);
});

test('automatic: nothing at a new record, and the text of a saved one can be changed', async () => {
  await open('auto');
  assert.equal(await field(5).getAttribute('data-dlux-second-labels'), null);
  assert.equal(await box(5).count(), 0);
  assert.equal(await box(1).locator('.dlux-second__note').innerText(), 'added automatically');
  await field(2).fill('Contract');
  await page.waitForTimeout(900);
  assert.equal(await pill(2).count(), 0);
  assert.deepEqual(asked, []);
  await press(2, 'add').click();
  await editor(2).fill('عقد');
  await editor(2).press('Enter');
  assert.deepEqual(await hidden(2), { 'form-2-title--second-ar': 'عقد' });
});

test('what the server would refuse is never offered nor sent', async () => {
  await open('hand');
  await field(5).fill('4471');
  assert.equal(await box(5).locator('button, .dlux-second__pill').count(), 0);
  await field(5).fill('Lamp');
  await editor(5).fill('مصباح');
  await editor(5).press('Enter');
  await field(5).fill('مصباح');
  assert.deepEqual(await hidden(5), {}, 'the original is Arabic itself now');
  assert.equal(await editor(5).getAttribute('placeholder'), 'English');
  await field(5).fill('Lamp');
  assert.deepEqual(await hidden(5), { 'form-5-title--second-ar': 'مصباح' });
  await field(5).fill('طابعة HP LaserJet Pro');
  assert.equal(await box(5).locator('.is-next').innerText(), '+1', 'in two scripts it takes both');

  const samples = ['Lamp', 'مصباح', '4471', 'طابعة HP', 'Štefan', 'Müller 2', 'مدرسة ١٢', 'Лампа', '', 'ab ٣', 'پارک', '灯', 'x²', 'ªº'];
  const sites = [['en', 'ar'], ['en', 'ar', 'fr'], ['en', 'fr'], ['ar', 'fa', 'en'], ['ar', 'fr']];
  const code = `
import json, sys
from dlux import second_labels as s
samples, sites = json.loads(sys.argv[1])
same = [['Visa', 'VISA '], ['مكتبة', 'مكتبه'], ['أحمد  علي', 'احمد على'], ['Ab', 'Abc'], ['مُحَمَّد', 'محمد']]
print(json.dumps([[s.surely_in(one, site) for one in samples] for site in sites] + [[s.fits(s.digest(a), b) for a, b in same], same]))`;
  const python = JSON.parse(execFileSync('.venv/bin/python', ['-c', code, JSON.stringify([samples, sites])], {
    cwd: new URL('..', import.meta.url), encoding: 'utf8', env: { ...process.env, DJANGO_SETTINGS_MODULE: 'dlux.tests.settings' } }));
  const same = python.pop();
  assert.deepEqual(await page.evaluate(([texts, all, pairs]) => {
    const { surelyIn, fold } = window.DluxSecondLabels;
    return [...all.map((site) => texts.map((one) => surelyIn(one, site))), pairs.map(([a, b]) => fold(a) === fold(b))];
  }, [samples, sites, same]), python);
});

test('a slow, a wrong and a missing answer show nothing', async () => {
  await open('suggest');
  const answers = [];
  await page.route('**/sys/api/second-label/', (route) => { answers.push(route); });
  const waits = async (count) => { while (answers.length < count) await page.waitForTimeout(50); return answers[count - 1]; };
  const at = await places();
  await field(5).fill('Passport');
  const late = await waits(1);
  await field(5).fill('Passport 2');
  await late.fulfill({ json: { text: 'جواز' } }).catch(() => {});
  const wrong = await waits(2);
  await wrong.fulfill({ status: 200, contentType: 'text/html', body: '<p>Sign in</p>' });
  await page.waitForTimeout(300);
  assert.equal(await pill(5).count(), 0);
  await field(5).fill('Passport 3');
  await (await waits(3)).fulfill({ json: { text: 'ج'.repeat(1001) } });
  await page.waitForTimeout(300);
  assert.equal(await pill(5).count(), 0, 'longer than the server takes');
  await field(5).fill('Passport');
  await waits(4);
  assert.deepEqual(await places(), at);
  await send();  // Saving waits for nothing.
  assert.ok(Object.values((await stored()).titles).includes('Passport'));
  await page.unroute('**/sys/api/second-label/');
  assert.deepEqual(errors, []);
});

test('the personal switch in Options turns the suggestions off, and only them', async () => {
  await choose(page, 'suggest');
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  const own = page.locator('[data-assist-pref="second_label_suggestions"]');
  assert.equal(await own.isChecked(), true);
  await Promise.all([page.waitForResponse('**/preferences/update/'), own.uncheck()]);
  await page.goto(PAGE, { waitUntil: 'networkidle' });
  await field(5).fill('Passport');
  await page.waitForTimeout(900);
  assert.deepEqual(asked, []);
  await press(5, 'add').click();
  assert.ok(await editor(5).isVisible());
  await prefer(page, { second_label_suggestions: true });
  await choose(page, 'hand');
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  assert.equal(await own.count(), 0, 'nobody needs it where nothing is suggested');
});

test('a third language is one press away', async () => {
  await open('hand', { more: '?languages=fr' });
  await field(5).fill('Lamp');
  assert.equal(await editor(5).getAttribute('lang'), 'ar');
  await editor(5).fill('مصباح');
  await editor(5).press('Enter');
  await press(5, 'next').click();
  assert.equal(await editor(5).getAttribute('lang'), 'fr');
  await editor(5).fill('Lampe');
  await editor(5).press('Enter');
  assert.deepEqual(await hidden(5), { 'form-5-title--second-ar': 'مصباح', 'form-5-title--second-fr': 'Lampe' });
  await choose(page, 'hand');
});

test('in a group, a table cell and a copied row it stands below its field, and the input stays as it is without it', async () => {
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    await open('hand', { address: `${PAGE}shapes/` });
    await shoot(page, `shapes-${language}`);
    const shapes = await page.evaluate(() => [...document.querySelectorAll('[data-shape]')].map((shape) => {
      const input = shape.querySelector('.form-control');
      const own = shape.querySelector('.dlux-second') || shape.nextElementSibling;
      if (!own?.matches('.dlux-second')) return [shape.dataset.shape, null];
      return [shape.dataset.shape, Math.abs(own.querySelector('.dlux-second__line').getBoundingClientRect().top - input.getBoundingClientRect().bottom) < 2];
    }));
    assert.deepEqual(shapes, [['group', true], ['floating', true], ['flex', true], ['area', true], ['plain', true], ['off', null]], language);
    const drawn = (shape) => page.locator(`[data-shape="${shape}"] .form-control`).evaluate((one) => {
      const { paddingLeft, paddingRight, backgroundPositionX } = getComputedStyle(one);
      return [paddingLeft, paddingRight, backgroundPositionX];
    });
    assert.deepEqual(await drawn('plain'), await drawn('off'), 'nothing stands in the input');
  }
  await prefer(page, { language: 'en' });
  await page.goto(`${PAGE}table/`, { waitUntil: 'networkidle' });
  await shoot(page, 'table-en');
  await page.evaluate(() => {
    const body = document.querySelector('#labels tbody');
    const row = document.querySelector('#empty-row').content.cloneNode(true).firstElementChild;
    row.innerHTML = row.innerHTML.replaceAll('__prefix__', '10');
    body.append(row);
    body.append(body.rows[9].cloneNode(true));  // One that a script copies with the line below its field.
  });
  await page.waitForFunction(() => document.querySelectorAll('#labels .dlux-second').length === 12);
  await field(10).fill('Lamp');
  await editor(10).fill('مصباح');
  assert.deepEqual(await hidden(10), { 'form-10-title--second-ar': 'مصباح' });
  assert.deepEqual(errors, []);
});

test('in the window of a record: Escape stays in it, a refused save keeps the text, and what DjangoLux fills in counts as typed', async () => {
  await choose(page, 'suggest');
  const maps = Object.entries((await stored()).titles).find(([, one]) => one === 'Maps')[0];
  await page.goto(`${BASE}/e2e-volumes/`, { waitUntil: 'networkidle' });
  await page.evaluate((url) => document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url, title: 'New' } } })), WINDOW);
  const title = page.locator(`${MODAL}.show [name="title"]`);
  await title.waitFor();
  const own = page.locator(`${MODAL} .dlux-second`).first();
  await title.evaluate((one, key) => {
    const select = document.createElement('select');
    select.dataset.autofillSource = 'document_files_app.volume';
    select.append(new Option('Maps', key, true, true));
    one.form.append(select);
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }, maps);
  await own.locator('.is-offered').waitFor();
  assert.equal(await title.inputValue(), 'Maps');
  assert.equal(await own.locator('.dlux-second__text').innerText(), 'خرائط', 'as somebody wrote it for the same words');
  await title.fill('Passport');
  await own.locator('.is-offered').waitFor();
  await shoot(page, 'window-en');
  await own.locator('.is-edit').click();
  await own.locator('.dlux-second__input').fill('جواز سفر');
  await own.locator('.dlux-second__input').press('Escape');
  await page.waitForTimeout(400);
  assert.equal(await page.locator(`${MODAL}.show`).count(), 1);
  await own.locator('.is-yes').click();
  await page.locator(`${MODAL} [name="worth"]`).fill('');
  await title.evaluate((one) => { one.form.noValidate = true; one.form.requestSubmit(); });
  await page.waitForSelector(`${MODAL} .is-invalid, ${MODAL} .errorlist, ${MODAL} .invalid-feedback`);
  assert.equal(await page.locator(`${MODAL} [name="title--second-ar"]`).inputValue(), 'جواز السفر');
  await shoot(page, 'window-refused-en');
});

test('on a phone: 28 pixels high, 44 for a finger, and whole at 320', async () => {
  await choose(page, 'suggest');
  for (const [language, width] of [['en', 390], ['ar', 390], ['en', 320], ['ar', 320]]) {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    const on = await phone.newPage();
    await on.setViewportSize({ width, height: 780 });
    await on.goto(PAGE, { waitUntil: 'networkidle' });
    const at = await places(on);
    await field(5, on).fill('Family Status Certificate');
    await offered(5, on);
    await on.evaluate(() => document.activeElement.blur());
    const sizes = await pill(5, on).evaluate((one) => ({
      height: one.getBoundingClientRect().height, line: one.closest('.dlux-second').clientHeight, inside: [one, ...one.querySelectorAll('button')].every((part) => {
        const { left, right } = part.getBoundingClientRect();
        return left >= 0 && right <= window.innerWidth;
      }),
      fingers: [...one.querySelectorAll('button')].map((part) => {
        const { width: wide, height } = part.getBoundingClientRect();
        const more = getComputedStyle(part, '::after');
        return [Math.round(wide), Math.round(height - parseFloat(more.top) - parseFloat(more.bottom))];
      }),
      readable: one.querySelector('.dlux-second__text').clientWidth >= 60,
      wide: document.documentElement.scrollWidth <= window.innerWidth,
    }));
    assert.deepEqual(sizes, { height: 28, line: 44, inside: true, fingers: [[44, 44], [44, 44], [44, 44]], readable: true, wide: true }, `${language} ${width}`);
    assert.deepEqual(await places(on), at);
    await pill(5, on).scrollIntoViewIfNeeded();
    await shoot(on, `phone-${language}-${width}`);
    await press(5, 'yes', on).tap();
    assert.notEqual(await focused(on), 'form-5-title', 'the keyboard stays away');
    assert.equal(await press(5, 'edit', on).evaluate((one) => getComputedStyle(one).opacity), '1');
    await phone.close();
  }
  await prefer(page, { language: 'en' });
});

test('readable in every theme, in each state', async () => {
  await choose(page, 'suggest');
  for (const theme of THEMES) {
    for (const language of ['en', 'ar']) {
      if (language === 'ar' && !['light', 'dark'].includes(theme)) continue;
      await prefer(page, { theme, language });
      await page.goto(PAGE, { waitUntil: 'networkidle' });
      await field(1).fill('Low tides');
      await press(1, 'add').click();
      await editor(1).fill('الجزر');
      await editor(1).press('Enter');
      await field(1).fill('Very low tides');
      await field(3).fill('National Number');
      await offered(3);
      await press(3, 'yes').click();
      await field(5).fill('National Number');
      await offered(5);
      await field(6).fill('Bank Account');
      await offered(6);
      await press(6, 'edit').click();
      await page.waitForTimeout(250);
      const faint = Object.entries(await page.evaluate(faintText, '#labels')).filter(([name]) => name.includes('dlux-second'));
      assert.deepEqual(faint, [], theme);
      if (['light', 'dark'].includes(theme)) await shoot(page, `states-${language}-${theme}`);
    }
  }
  await prefer(page, { theme: 'light', language: 'en' });
  assert.deepEqual(errors, []);
});
