// The pill below a field with a main language: the text in it belongs on top, whichever was typed first. Which
// language stands there, the change of places by each way there is, and that nothing that somebody typed is lost.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/second_label_main.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const PAGE = `${BASE}/labels/`;
const CASES = JSON.parse(readFileSync(new URL('../dlux/tests/second_label_main_cases.json', import.meta.url), 'utf8'));
const SHOTS = process.env.E2E_SHOTS;
const shoot = async (on, name) => { if (SHOTS) { await on.waitForTimeout(400); await on.screenshot({ path: `${SHOTS}/${name}.png` }); } };

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ secondLabels: true, environment: { DLUX_E2E_SECOND_LABELS: '1' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const choose = (mode, more) => page.evaluate((address) => fetch(address).then((answer) => answer.status), `/labels/mode/${mode}/?${more}`);
async function open(mode = 'hand', more = 'main=ar') {
  await choose(mode, more);
  await page.goto(PAGE, { waitUntil: 'networkidle' });
}
const field = (row, on = page) => on.locator(`[name="form-${row}-title"]`);
const box = (row, on = page) => field(row, on).locator('xpath=following-sibling::*[contains(@class, "dlux-second")][1]');
const press = (row, kind, on = page) => box(row, on).locator(`.is-${kind}`);
const below = (row, on = page) => box(row, on).locator('.dlux-second__input');
const type = (row, text) => below(row).pressSequentially(text);
/** `[what stands on top, the state of the pill, its letter, its text]`, once typing has stopped. */
const state = (row, on = page) => field(row, on).evaluate(async (one) => {
  if (document.activeElement === one) await new Promise((done) => { setTimeout(done, 650); });
  const line = one.nextElementSibling;
  const pill = line.querySelector('.dlux-second__pill');
  return [one.value, pill ? [...pill.classList].at(-1).slice(3) : line.querySelector('.is-add') ? 'add' : '', pill?.querySelector('.dlux-second__code')?.textContent || '',
    pill ? pill.querySelector('.dlux-second__input')?.value ?? pill.querySelector('.dlux-second__text').textContent : ''];
});
const buttons = (row) => box(row).locator('.dlux-second__line button').evaluateAll((all) => all.filter((one) => one.offsetWidth).map((one) => one.title));
const sent = (row) => box(row).locator('input[type="hidden"]').evaluateAll((all) => Object.fromEntries(all.map((one) => [one.name.split('--second-')[1], one.value])));
const focused = () => page.evaluate(() => document.activeElement.name || document.activeElement.className);
const places = (on = page) => on.evaluate(() => [...document.querySelectorAll('#labels input:not([type="hidden"], .dlux-second__input), #labels label')]
  .map((one) => { const { left, top, width, height } = one.getBoundingClientRect(); return [left, top + window.DluxDom.scroller().scrollTop, width, height].map(Math.round); }));
async function save() {
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.locator('#labels [type="submit"]').click()]);
  const { stored, titles } = await (await page.request.get(`${BASE}/labels/stored/`)).json();
  return Object.entries(titles).map(([key, title]) => [title, Object.fromEntries(
    stored.filter((one) => one.key === key && one.text).map((one) => [one.language, one.outdated ? `(${one.text})` : one.text]))]);
}
const rowOf = (title) => page.evaluate((text) => [...document.querySelectorAll('[name$="-title"]')].findIndex((one) => one.value === text), title);

test('the script tells a text as the server does, and offers what the server takes', async () => {
  await open('hand', 'main=ar');
  const { languages, cases } = CASES.two;
  for (const [place, main] of [[1, 'ar'], [2, 'en']]) {
    assert.deepEqual(await page.evaluate(([texts, code, codes]) => texts.map((one) => window.DluxSecondLabels.told(one, code, codes).how),
      [cases.map(([text]) => text), main, languages]), cases.map((one) => one[place]), main);
  }
  assert.deepEqual(await page.evaluate((more) => more.map(([text, main, codes]) => window.DluxSecondLabels.told(text, main, codes)), CASES.more),
    CASES.more.map(([, , , how, its]) => ({ how, its })));
  for (const [place, main, other] of [[1, 'ar', 'en'], [2, 'en', 'ar']]) {
    await open('hand', `main=${main}`);
    for (const one of cases.filter(([text]) => /\p{L}/u.test(text))) {
      await field(5).fill(one[0]);
      const offered = [await below(5).getAttribute('lang')];
      if (await press(5, 'next').count()) offered.push(offered[0] === main ? other : main);
      assert.deepEqual(offered.sort(), { right: [other], turned: [main], unsure: [main, other].sort() }[one[place]], `${one[0]}, ${main}`);
    }
  }
});

test('the main text typed below goes on top when the field is left, and nothing stands in the input', async () => {
  await open();
  const at = await places();
  await field(5).click();
  await field(5).pressSequentially('Garden gate');
  assert.deepEqual(await state(5), ['Garden gate', 'missing', '', '']);
  assert.equal(await below(5).getAttribute('placeholder'), 'Arabic text is missing');
  assert.equal(await box(5).locator('[role="status"]').textContent(), 'Arabic text is missing');
  assert.equal(await press(5, 'same').innerText(), 'Same in Arabic', 'in words, as nothing else tells a finger');
  assert.deepEqual(await sent(5), {});
  assert.equal(await focused(), 'form-5-title', 'nothing takes the focus');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.type('بوابة الحديقة');
  assert.deepEqual(await sent(5), { ar: 'بوابة الحديقة' }, 'typed is given, whatever comes next');
  await field(6).click();
  assert.deepEqual(await state(5), ['بوابة الحديقة', 'kept', 'EN', 'Garden gate']);
  assert.deepEqual(await sent(5), { en: 'Garden gate' });
  assert.equal(await focused(), 'form-6-title');
  // The right one first: as without a main language.
  await field(6).fill('مصباح');
  assert.deepEqual(await state(6), ['مصباح', 'empty', '', '']);
  assert.equal(await below(6).getAttribute('placeholder'), 'English');
  await type(6, 'Lamp');
  await below(6).press('Enter');
  assert.deepEqual(await state(6), ['مصباح', 'kept', 'EN', 'Lamp']);
  assert.deepEqual(await buttons(6), ['Edit']);
  assert.deepEqual(await places(), at, 'nothing moved');
  const records = await save();
  assert.deepEqual(records.slice(-2), [['بوابة الحديقة', { en: 'Garden gate' }], ['مصباح', { en: 'Lamp' }]]);
  assert.deepEqual(records[0], ['Maps', { ar: 'خرائط' }], 'and who did nothing changed nothing');
  assert.deepEqual(errors, []);
});

test('Enter, and a press on Save without leaving the field first', async () => {
  await open();
  await page.evaluate(() => { window.heard = []; ['input', 'change'].forEach((name) => document.querySelector('#labels').addEventListener(name, (event) => window.heard.push(`${name} ${event.target.name}`))); });
  await field(5).fill('Garden gate');
  await type(5, 'بوابة');
  await page.evaluate(() => { window.heard = []; });
  await page.keyboard.press('Enter');
  assert.deepEqual(await state(5), ['بوابة', 'kept', 'EN', 'Garden gate']);
  assert.deepEqual(await page.evaluate(() => window.heard), ['input form-5-title', 'change form-5-title'], 'the page hears of the new top');
  assert.equal(await focused(), 'form-5-title');
  await field(6).fill('Red lamp');
  await type(6, 'مصباح أحمر');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.evaluate(() => document.querySelector('#labels').requestSubmit())]);
  assert.ok(await rowOf('مصباح أحمر') > 0);
  assert.deepEqual(await state(await rowOf('مصباح أحمر')), ['مصباح أحمر', 'kept', 'EN', 'Red lamp']);
});

test('back in the top the text below waits, and what stands on top at the end goes below', async () => {
  await open();
  await field(5).fill('Garden gate');
  await type(5, 'بوابة');
  await field(5).click();
  assert.deepEqual(await state(5), ['Garden gate', 'turned', 'ع', 'بوابة']);
  await page.keyboard.press('End');
  await page.keyboard.type(' north');
  assert.deepEqual(await state(5), ['Garden gate north', 'turned', 'ع', 'بوابة']);
  await field(6).click();
  assert.deepEqual([await state(5), await sent(5)], [['بوابة', 'kept', 'EN', 'Garden gate north'], { en: 'Garden gate north' }]);
  // Right by itself in the end: it stays, and the other one is not sent.
  await field(6).fill('Red lamp');
  await type(6, 'مصباح');
  await field(6).fill('مصباح أحمر');
  await field(7).click();
  assert.deepEqual([(await state(6))[0], await sent(6)], ['مصباح أحمر', {}]);
  // Nobody can tell what it is: the text is given as it stands.
  await field(7).fill('Red lamp');
  await type(7, 'مصباح');
  await field(7).fill('HP');
  await field(8).click();
  assert.deepEqual([await state(7), await sent(7)], [['HP', 'kept', 'ع', 'مصباح'], { ar: 'مصباح' }]);
  assert.deepEqual(await buttons(7), ['Put on top', 'Edit', 'Text in English']);
  await press(7, 'swap').click();
  assert.deepEqual([await state(7), await sent(7)], [['مصباح', 'kept', 'EN', 'HP'], { en: 'HP' }]);
  // Escape while typing below.
  await field(8).fill('Red lamp');
  await type(8, 'مصباح');
  await page.keyboard.press('Escape');
  assert.deepEqual([await state(8), await sent(8), await focused()], [['Red lamp', 'missing', '', ''], {}, 'form-8-title']);
});

test('a change of places can be taken back until somebody types on', async () => {
  await open();
  await field(5).fill('Garden gate');
  await type(5, 'بوابة');
  await below(5).press('Enter');
  assert.deepEqual(await buttons(5), ['Put on top', 'Edit']);
  await press(5, 'swap').click();
  assert.deepEqual([await state(5), await sent(5)], [['Garden gate', 'turned', 'ع', 'بوابة'], { ar: 'بوابة' }]);
  await field(6).click();
  assert.deepEqual((await state(5))[0], 'Garden gate', 'it does not go up again by itself');
  await press(5, 'swap').click();
  assert.deepEqual((await state(5))[0], 'بوابة');
  await field(5).fill('بوابة الشمال');
  assert.deepEqual(await buttons(5), ['Still right', 'Edit', 'Remove'], 'typed on: as any changed original');
  await press(5, 'yes').click();
  assert.deepEqual([await state(5), await sent(5), await buttons(5)],
    [['بوابة الشمال', 'kept', 'EN', 'Garden gate'], { en: 'Garden gate' }, ['Edit']], 'no way back that would drop what was typed');
});

test('a reset brings back the main text that the form began with', async () => {
  await open();
  await field(5).fill('خزانة');
  await save();
  const row = await rowOf('خزانة');
  await field(row).click();
  await field(row).fill('صندوق');
  await field(row).blur();
  await field(row).click();  // Another one stands on top now.
  await field(row).fill('Shelf');
  assert.deepEqual(await state(row), ['Shelf', 'was', 'ع', 'صندوق']);
  await page.locator('[type="reset"]').click();
  await page.waitForTimeout(100);
  assert.equal(await field(row).inputValue(), 'خزانة');
  await field(row).evaluate((one) => { one.value = 'Shelf'; one.dispatchEvent(new Event('input', { bubbles: true })); });
  assert.deepEqual(await state(row), ['Shelf', 'was', 'ع', 'خزانة']);
});

test('while somebody types nothing flickers, and nothing turns amber before the end of the word', async () => {
  await open('suggest');
  /** What the line said, one after the other, while `text` was typed. */
  const seen = async (row, text) => {
    await field(row).click();
    await field(row).evaluate((one) => {
      window.said = [];
      const [line, status] = one.nextElementSibling.children;
      const note = () => {
        const pill = line.querySelector('.dlux-second__pill');
        const now = `${pill ? [...pill.classList].at(-1).slice(3) : line.innerText.trim().replace('\n', ' ')}${pill && line.querySelector('.is-next') ? ' +1' : ''}|${status.textContent.slice(0, 11)}`;
        if (window.said.at(-1) !== now) window.said.push(now);
      };
      note();
      new MutationObserver(note).observe(one.nextElementSibling, { childList: true, subtree: true });
    });
    await field(row).pressSequentially(text, { delay: 60 });
    await page.waitForTimeout(1300);
    return page.evaluate(() => window.said);
  };
  assert.deepEqual(await seen(5, 'مصباح أحمر'), ['|', '+ English|']);
  assert.deepEqual(await seen(6, 'Active'), ['|', 'offered|Suggestion,']);
  assert.deepEqual(await seen(7, 'Garden gate'), ['|', 'missing|Arabic text']);
  assert.deepEqual(await seen(7, 's'), ['missing|Arabic text'], 'and what stands there stays');
  assert.deepEqual(await seen(8, 'HP'), ['|', '+ English +1|']);
  // The keyboard need not wait.
  await field(9).click();
  await field(9).pressSequentially('Red lamp');
  await page.keyboard.press('ArrowDown');
  assert.match(await focused(), /dlux-second__input/);
});

test('the Back button brings the texts below back with what stands on top', async () => {
  await open();
  await field(5).fill('Garden gate');
  await type(5, 'بوابة');
  await field(6).click();
  await field(6).fill('مصباح');
  await type(6, 'Lamp');
  await field(7).fill('Red lamp');
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.goBack({ waitUntil: 'networkidle' });
  assert.deepEqual([await state(5), await sent(5)], [['بوابة', 'kept', 'EN', 'Garden gate'], { en: 'Garden gate' }]);
  assert.deepEqual([await state(6), await sent(6)], [['مصباح', 'kept', 'EN', 'Lamp'], { en: 'Lamp' }]);
  await page.goto(PAGE, { waitUntil: 'networkidle' });
  assert.deepEqual((await state(5))[0], '', 'a new visit begins empty');
  assert.deepEqual(errors, []);
});

test('a text in another language than its field is taken, and says so', async () => {
  await open();
  const note = (row) => box(row).locator('.dlux-second__note').innerText();
  await field(5).fill('HP 400');
  assert.equal((await state(5))[1], 'empty');
  await type(5, 'طابعة');
  await below(5).press('Enter');
  assert.deepEqual([await state(5), await note(5), await sent(5)], [['HP 400', 'kept', '', 'طابعة'], 'This is not English', { en: 'طابعة' }]);
  await field(6).fill('Toyota');
  await state(6);
  await press(6, 'same').click();
  assert.deepEqual([await state(6), await note(6)], [['Toyota', 'kept', '', 'Toyota'], 'Same in Arabic']);
  assert.equal(await box(6).locator('.dlux-second__pill').getAttribute('aria-label'), 'Text in Arabic', 'as the page calls it');
});

test('a second text in the same wrong language does not go up, and one name may stand for both', async () => {
  await open();
  await field(5).fill('Head Office');
  await type(5, 'Main building');
  assert.deepEqual(await sent(5), {});
  await below(5).press('Enter');
  assert.deepEqual(await state(5), ['Head Office', 'missing', '', 'Main building']);
  assert.equal(await box(5).locator('.dlux-second__note').innerText(), 'This is not Arabic');
  assert.equal(await box(5).locator('[role="status"]').textContent(), 'This is not Arabic');
  assert.match(await focused(), /dlux-second__input/);
  await below(5).fill('المقر الرئيسي');
  await below(5).press('Enter');
  assert.deepEqual(await state(5), ['المقر الرئيسي', 'kept', 'EN', 'Head Office']);
  // The wrong layout of the keyboard, and left.
  await field(6).fill('Toyota Corolla');
  await type(6, 'hgfv;');
  await field(7).click();
  assert.deepEqual([await state(6), await sent(6)], [['Toyota Corolla', 'missing', '', 'hgfv;'], {}]);
  await press(6, 'same').click();
  assert.deepEqual([await state(6), await sent(6)], [['Toyota Corolla', 'kept', '', 'Toyota Corolla'], { ar: 'Toyota Corolla' }]);
  assert.deepEqual(await buttons(6), ['Edit']);
  const records = await save();
  assert.deepEqual(records.at(-1), ['Toyota Corolla', { ar: 'Toyota Corolla' }]);
  assert.equal((await state(await rowOf('Toyota Corolla')))[1], 'kept', 'nothing is missing');
});

test('typed over in the other language: what was there comes back with one press, at once or after a save', async () => {
  await open();
  await field(5).fill('مصباح');
  await type(5, 'Lamp');
  await below(5).press('Enter');
  await save();
  let row = await rowOf('مصباح');
  await field(row).click();
  await field(row).fill('Table lamp');
  assert.deepEqual(await state(row), ['Table lamp', 'was', 'ع', 'مصباح']);
  assert.equal(await box(row).locator('.dlux-second__note').innerText(), 'was here before');
  assert.deepEqual(await buttons(row), ['Put on top', 'Edit', 'Same in Arabic']);
  assert.deepEqual((await save()).at(-1), ['Table lamp', { ar: '(مصباح)', en: '(Lamp)' }], 'nobody pressed');
  row = await rowOf('Table lamp');
  assert.deepEqual(await state(row), ['Table lamp', 'was', 'ع', 'مصباح']);
  await press(row, 'swap').click();
  assert.deepEqual([await state(row), await sent(row)], [['مصباح', 'kept', 'EN', 'Table lamp'], { en: 'Table lamp' }]);
  assert.deepEqual((await save()).at(-1), ['مصباح', { ar: '(مصباح)', en: 'Table lamp' }]);
  row = await rowOf('مصباح');
  await field(row).click();
  await field(row).fill('Desk lamp');
  await press(row, 'swap').click();
  assert.deepEqual((await save()).at(-1), ['مصباح', { ar: '(مصباح)', en: 'Desk lamp' }]);
  assert.deepEqual(errors, []);
});

test('a form that comes back with an error has the places as they were left', async () => {
  await open();
  await field(5).fill('طيور');
  await save();
  const birds = await rowOf('طيور');
  await field(7).fill('Garden gate');
  await type(7, 'بوابة');
  const maps = await rowOf('Maps');
  await field(maps).fill('Atlas');
  await field(birds).fill('Red birds');
  // As a script writes it: the browser itself takes no more than fits.
  await field(6).evaluate((one) => { one.value = 'x'.repeat(51); one.dispatchEvent(new Event('input', { bubbles: true })); });
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.locator('#labels [type="submit"]').click()]);
  assert.deepEqual([await state(7), await sent(7)], [['بوابة', 'kept', 'EN', 'Garden gate'], { en: 'Garden gate' }]);
  assert.deepEqual(await state(maps), ['Atlas', 'was', 'ع', 'خرائط'], 'the text of the earlier original');
  assert.deepEqual(await state(birds), ['Red birds', 'was', 'ع', 'طيور'], 'the earlier original itself');
  await page.locator('[type="reset"]').click();
  await page.waitForTimeout(100);
  assert.deepEqual(await state(7), ['بوابة', 'kept', 'EN', 'Garden gate']);
});

test('a suggestion is accepted and goes up with one press, and one that nobody pressed does nothing', async () => {
  await open('suggest');
  await field(5).click();
  await field(5).pressSequentially('National Number');
  await press(5, 'offered').waitFor();
  assert.deepEqual([await state(5), await sent(5)], [['National Number', 'offered', 'ع', 'الرقم الوطني'], {}]);
  await field(6).click();
  assert.equal((await state(5))[0], 'National Number');
  await press(5, 'yes').click();
  assert.deepEqual([await state(5), await sent(5)], [['الرقم الوطني', 'kept', 'EN', 'National Number'], { en: 'National Number' }]);
  assert.equal(await focused(), 'form-6-title', 'the focus stays where it is');
  await save();
  // The other way round, from the record that is there now.
  await field(6).fill('national number');
  await press(6, 'offered').waitFor();
  assert.equal((await state(6))[3], 'الرقم الوطني');
  await press(6, 'no').click();
  assert.deepEqual(await state(6), ['national number', 'missing', '', '']);
  // A text that DjangoLux added for the earlier original is no answer for this one.
  const tides = await rowOf('Tides');
  await field(tides).fill('Active');
  await press(tides, 'offered').waitFor();
  assert.equal((await state(tides))[3], 'نشط');
});

test('automatic: nothing at a new record while the top is right, and the pill where it is not', async () => {
  await open('auto');
  await field(5).fill('مصباح');
  await page.waitForTimeout(900);
  assert.deepEqual([await state(5), await box(5).locator('.dlux-second__line').innerText()], [['مصباح', '', '', ''], '']);
  await field(5).fill('Contract');
  await press(5, 'offered').waitFor();
  assert.deepEqual(await state(5), ['Contract', 'offered', 'ع', 'العقد']);
  await field(6).fill('Garden gate');
  assert.deepEqual(await state(6), ['Garden gate', 'missing', '', '']);
  const records = await save();
  assert.deepEqual(records.slice(-2), [['Contract', { ar: 'العقد' }], ['Garden gate', {}]], 'saved as typed, and the text of the lists beside it');
  assert.deepEqual(await state(await rowOf('Contract')), ['Contract', 'turned', 'ع', 'العقد']);
});

test('English or French on top: only somebody can say which, and the page does where it is one of them', async () => {
  await prefer(page, { language: 'ar' });
  await open('hand', 'main=ar&languages=fr');
  await field(5).fill('École');
  await type(5, 'مدرسة');
  await below(5).press('Enter');
  assert.deepEqual(await state(5), ['École', 'ask', 'ع', 'مدرسة']);
  assert.deepEqual(await buttons(5), ['English', 'Français']);
  await press(5, 'choice').nth(1).click();
  assert.deepEqual([await state(5), await sent(5)], [['مدرسة', 'kept', 'FR', 'École'], { fr: 'École' }]);
  await field(6).fill('Porte');
  await type(6, 'باب');
  await field(7).click();
  assert.deepEqual([await state(6), await sent(6)], [['Porte', 'turned', 'ع', 'باب'], { ar: 'باب' }], 'left without an answer both stay as they are');
  // A third language stays right.
  await field(8).fill('مصباح');
  await type(8, 'Lamp');
  await below(8).press('Enter');
  await press(8, 'next').click();
  await type(8, 'Lampe');
  await below(8).press('Enter');
  assert.deepEqual(await sent(8), { en: 'Lamp', fr: 'Lampe' });
  await prefer(page, { language: 'en' });
  await open('hand', 'main=ar&languages=fr');
  await field(5).fill('Porte');
  await type(5, 'باب');
  await below(5).press('Enter');
  assert.deepEqual(await sent(5), { en: 'Porte' });
  await open('hand', 'main=en&languages=fr');
  await field(5).fill('مصباح');
  await press(5, 'next').click();
  await type(5, 'Lampe');
  await below(5).press('Enter');
  await press(5, 'next').click();
  await type(5, 'Lamp');
  await below(5).press('Enter');
  assert.deepEqual([(await state(5))[0], await sent(5)], ['Lamp', { ar: 'مصباح', fr: 'Lampe' }], 'only the places changed');
});

test('the text for the top may be as long as the top allows', async () => {
  await open();
  await field(5).fill('Garden gate');
  assert.deepEqual([await field(5).getAttribute('maxlength'), await below(5).getAttribute('maxlength')], ['50', '50']);
  await field(5).fill('بوابة');
  assert.equal(await below(5).getAttribute('maxlength'), '1000');
});

test('in a narrow cell and on a small phone the pill says whole why it takes no text, and what is missing', async () => {
  await choose('hand', 'main=ar');
  /** Hints and notes that are cut off or not there, among the pills of these rows. */
  const cut = (on, rows) => on.evaluate((all) => all.flatMap((row) => {
    const line = document.querySelector(`[name="form-${row}-title"]`).nextElementSibling;
    const note = line.querySelector('.dlux-second__note');
    if (note) return note.checkVisibility() && note.offsetWidth && note.scrollWidth <= note.clientWidth ? [] : [`note ${row}: ${note.offsetWidth} of ${note.scrollWidth}`];
    const input = line.querySelector('.dlux-second__input');
    const ruler = Object.assign(document.createElement('span'), { textContent: input.placeholder });
    Object.assign(ruler.style, { position: 'absolute', whiteSpace: 'nowrap', font: getComputedStyle(input).font });
    input.parentElement.append(ruler);
    const wide = ruler.offsetWidth;
    ruler.remove();
    return wide <= input.clientWidth ? [] : [`hint ${row}: ${input.clientWidth} of ${wide}`];
  }), rows);
  for (const [address, language, width] of [['table/', 'ar', 320], ['table/', 'en', 320], ['', 'ar', 320], ['', 'en', 320], ['', 'ar', 390]]) {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    const on = await phone.newPage();
    await on.setViewportSize({ width, height: 780 });
    await on.goto(PAGE + address, { waitUntil: 'networkidle' });
    await field(5, on).fill('Garden gate');
    await field(6, on).fill('Toyota');
    await below(6, on).fill('Toyota Motor');
    await field(7, on).click();
    assert.deepEqual(await cut(on, [5, 6]), [], `${address} ${language} ${width}`);
    assert.equal(await below(6, on).evaluate((one) => getComputedStyle(one).textAlign), language === 'ar' ? 'right' : 'left', 'at the start of the line');
    await field(6, on).scrollIntoViewIfNeeded();
    await shoot(on, `narrow-${address ? 'cell' : 'form'}-${language}-${width}`);
    // A finger on the reason goes on in the text.
    assert.equal(await box(6, on).locator('.dlux-second__note').evaluate((one) => {
      const { left, top, width, height } = one.getBoundingClientRect();
      const under = document.elementFromPoint(left + width / 2, top + height / 2);
      one.click();
      return under === one ? '' : under.className;
    }), '');
    assert.match(await on.evaluate(() => document.activeElement.className), /dlux-second__input/);
    assert.equal(await below(6, on).inputValue(), 'Toyota Motor');
    assert.ok(await below(6, on).evaluate((one) => one.offsetWidth > 40));
    await phone.close();
  }
  await prefer(page, { language: 'en' });
});

test('in the window of a record', async () => {
  await choose('hand', 'main=ar');
  await page.goto(`${BASE}/e2e-volumes/`, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
    detail: { data: { url: '/sys/modals/manager/document_files_app/volume/new/', title: 'New' } } })));
  const modal = page.locator('#universalDynamicModal.show');
  const title = modal.locator('[name="title"]');
  await title.waitFor();
  await title.fill('Garden gate');
  await modal.locator('.dlux-second__input').first().fill('بوابة');
  await modal.locator('[name="worth"]').click();
  assert.equal(await title.inputValue(), 'بوابة');
  assert.equal(await modal.locator('[name="title--second-en"]').inputValue(), 'Garden gate');
  assert.deepEqual(errors, []);
});

test('readable in every theme and both directions, whole on a phone, and nothing moves', async () => {
  const fillIn = async (on) => {
    await field(0, on).fill('Atlas');
    await field(5, on).fill('Garden gate');
    await field(6, on).fill('Head Office');
    await below(6, on).fill('Main building');
    await below(6, on).press('Enter');
    await field(7, on).fill('Red lamp');
    await below(7, on).fill('مصباح أحمر');
    await field(7, on).click();
    await on.waitForTimeout(250);
  };
  await choose('hand', 'main=ar');
  for (const theme of THEMES) {
    for (const language of ['en', 'ar']) {
      if (language === 'ar' && !['light', 'dark'].includes(theme)) continue;
      await prefer(page, { theme, language });
      await page.goto(PAGE, { waitUntil: 'networkidle' });
      const at = await places();
      await fillIn(page);
      assert.deepEqual(await places(), at, theme);
      assert.deepEqual([(await state(0))[1], (await state(5))[1], (await state(6))[1], (await state(7))[1]], ['was', 'missing', 'missing', 'turned']);
      const faint = Object.entries(await page.evaluate(faintText, '#labels')).filter(([name]) => name.includes('dlux-second'));
      assert.deepEqual(faint, [], theme);
      if (['light', 'dark'].includes(theme)) await shoot(page, `main-${language}-${theme}`);
    }
  }
  for (const [language, width] of [['ar', 390], ['ar', 320], ['en', 320]]) {
    await prefer(page, { theme: 'light', language });
    const phone = await phoneOf(browser, ctx);
    const on = await phone.newPage();
    await on.setViewportSize({ width, height: 780 });
    await on.goto(PAGE, { waitUntil: 'networkidle' });
    const at = await places(on);
    await fillIn(on);
    assert.deepEqual(await places(on), at);
    const faults = await on.evaluate(() => [...document.querySelectorAll('#labels .dlux-second__pill')].flatMap((pill) => {
      const outside = [pill, ...pill.children].filter((one) => one.offsetWidth).some((one) => {
        const { left, right } = one.getBoundingClientRect();
        return left < 0 || right > window.innerWidth + 0.5;
      });
      const text = pill.querySelector('.dlux-second__text, .dlux-second__input');
      return outside || (text.clientWidth < 60 && text.scrollWidth > text.clientWidth) || pill.getBoundingClientRect().height !== 28 ? [`${pill.className} ${text.clientWidth}`] : [];
    }));
    assert.deepEqual(faults, [], `${language} ${width}`);
    await field(5, on).scrollIntoViewIfNeeded();
    await shoot(on, `main-phone-${language}-${width}`);
    await phone.close();
  }
  await prefer(page, { theme: 'light', language: 'en' });
  assert.deepEqual(errors, []);
});
