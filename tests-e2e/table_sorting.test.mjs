// "Default sorting" in the Tables and data step: the list in the popover of a table's name, the short choice in
// the popover of a column, and the list page afterwards. By mouse, keyboard and finger, in English and
// Arabic, on a phone, in every theme.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { centre, CLEAN, drag, finger, nothingLeft, phoneOf, prefer, said } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { listArrows } from './list_arrows.mjs';
import { THEMES } from './routes.mjs';

const KEY = 'document_files_app.volume';
const MODAL = '#universalDynamicModal';
const CARD = `${MODAL} [data-table-model="${KEY}"]`;
const SHOTS = process.env.E2E_SHOTS;
const shoot = (on, name) => (SHOTS ? on.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ volumes: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function openStep(on = page) {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.locator('[data-dlux-settings-step="tables"]').click();
  await on.waitForSelector(`${MODAL}.show [data-table-column-builder][data-table-columns-ready="1"]`);
  await on.locator(`${MODAL} [data-table-columns-system-toggle]`).check();
  await on.locator(CARD).scrollIntoViewIfNeeded();
  await on.waitForTimeout(400);
}

const part = (name, on = page) => on.locator(`${MODAL} [data-sorting-${name}]`);
const icon = (on = page) => on.locator(`${CARD} [data-table-sort]`);
const row = (name, on = page) => on.locator(`${MODAL} [data-sorting-key="${name}"]`);
const sorting = async (on = page) => JSON.parse(await on.locator(`${MODAL} [name="tables_config"]`).inputValue()).columns?.[KEY]?.sorting;
const drawn = (on = page) => on.$$eval(`${MODAL} [data-sorting-key]`, (all) => all.map((one) => one.dataset.sortingKey));
const action = (name, on = page) => on.locator(`${MODAL} [data-inspector-action="${name}"]`);
const column = (on = page) => on.locator(`${MODAL} [data-inspector-field="sorting"] > select`);
const status = (on = page) => on.locator(`${MODAL} [data-table-columns-status]`).textContent();
const focused = (on = page) => on.evaluate(() => {
  const at = document.activeElement;
  const kind = Object.keys(at.dataset).find((name) => name.startsWith('sorting')) || at.tagName;
  return `${at.closest('[data-sorting-key]')?.dataset.sortingKey || ''}:${kind}`;
});
const pick = (name, on = page) => part('add', on).selectOption(name);

async function openColumn(name, on = page) {
  // The popover of the table may lie over its headers.
  const clear = action('clear-selection', on);
  if (await clear.isVisible()) await clear.click();
  await on.locator(`${CARD} [data-column-handle][data-column-name="${name}"]`).click();
  await column(on).waitFor();
}

async function save(on = page) {
  const [response] = await Promise.all([
    on.waitForResponse((one) => one.request().method() === 'POST' && one.url().includes('/sys/settings/step/')),
    on.locator(`${MODAL}Footer button[type="submit"]`).click(),
  ]);
  assert.equal(response.status(), 200);
  await on.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
}

async function titles(on = page) {
  await on.goto(`${BASE}/e2e-volumes/`, { waitUntil: 'networkidle' });
  return on.$$eval('.dlux-table-body tr td[data-dlux-table-col="title"], .dlux-data-table tbody tr td:first-child',
    (all) => all.map((cell) => cell.textContent.trim()));
}

/** Back to what the project says, for the next test. */
async function forget(on = page) {
  await openStep(on);
  await icon(on).click();
  if (await action('reset-table', on).isEnabled()) {
    await action('reset-table', on).click();
    await save(on);
  } else await on.locator(`${MODAL} .modal-header .btn-close`).click();
}

test('one press on the suggested date sorts the list of a function view', async () => {
  assert.deepEqual(await titles(), ['Stones', 'Winds', 'Birds', 'Tides', 'Maps']);  // As it was typed.
  await openStep();
  assert.equal(await icon().evaluate((node) => node.classList.contains('btn-primary')), false);
  assert.equal(await icon().getAttribute('title'), 'Default sorting: Set by the project');
  await shoot(page, 'step-1-nothing-chosen');
  await page.locator(`${CARD} [data-table-select]`).click();
  assert.equal(await part('source').textContent(), 'Set by the project');
  assert.equal(await part('reset').isVisible(), false);
  assert.equal((await part('suggest').textContent()).trim(), 'Published, newest first');
  await shoot(page, 'step-2-popover');
  await part('suggest').click();
  assert.deepEqual(await sorting(), ['-published']);
  assert.equal(await focused(), 'published:sortingWay');
  assert.equal(await part('suggest').isVisible(), false);
  assert.equal(await part('note').textContent(), "This replaces the project's sorting.");
  assert.equal(await icon().evaluate((node) => node.classList.contains('btn-primary')), true);
  assert.ok((await status()).endsWith('Published, newest first'));
  await shoot(page, 'step-3-date-chosen');
  await save();
  assert.deepEqual(await titles(), ['Winds', 'Birds', 'Maps', 'Tides', 'Stones']);
  await openStep();
  await icon().click();
  assert.equal(await focused(), 'published:sortingWay');
  assert.equal(await part('note').isVisible(), false);  // Said once, when it replaced something.
  await action('clear-selection').click();
  assert.equal(await icon().evaluate((node) => node === document.activeElement), true);
  await icon().click();
  await part('reset').click();
  assert.equal(await sorting(), undefined);
  assert.equal(await focused(), ':sortingSuggest');
  await save();
  assert.deepEqual((await titles())[0], 'Stones');
  assert.deepEqual(errors, []);
});

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  test(`five fields, put in order by mouse and keyboard (${language}, ${theme})`, async () => {
    assert.equal(await prefer(page, { language, theme }), 200);
    await openStep();
    const before = await page.locator(`${MODAL} [name="tables_config"]`).inputValue();
    await icon().click();
    const groups = await part('add').locator('optgroup').evaluateAll((all) => all.map((group) => [...group.children].map((one) => one.value)));
    assert.deepEqual(groups, [['title', 'number', 'published', 'press', 'worth'], ['id', 'weight', 'created_at']]);
    for (const name of ['published', 'title', 'worth', 'press', 'weight']) await pick(name);
    assert.deepEqual(await sorting(), ['-published', 'title', 'worth', 'press', 'weight']);
    assert.equal(await part('add').isDisabled(), true);
    assert.match(await part('note').textContent(), /5/);
    assert.equal(await focused(), 'weight:sortingWay');  // The field to add with is full.
    await shoot(page, `step-five-${language}-${theme}`);
    assert.ok((await row('worth').locator('.dlux-table-sorting__row-note').textContent()).length > 20);

    // The mouse: the last one goes first. The popover stays open when it is let go outside.
    await page.waitForSelector(`${MODAL} .dlux-sortable-handle`);
    await drag(page, row('weight').locator('[data-sorting-grip]'), row('published').locator('[data-sorting-grip]'), [0.5, 0.1]);
    assert.deepEqual(await drawn(), ['weight', 'published', 'title', 'worth', 'press']);
    assert.deepEqual(await sorting(), ['weight', '-published', 'title', 'worth', 'press']);
    await drag(page, row('press').locator('[data-sorting-grip]'), row('weight'), [1.2, 0.2]);
    assert.equal((await drawn())[0], 'press');
    assert.deepEqual(await nothingLeft(page), CLEAN);

    // The keys, which keep the focus and say the place.
    await row('press').locator('[data-sorting-grip]').focus();
    await page.keyboard.press('End');
    await page.keyboard.press('ArrowUp');
    assert.deepEqual(await drawn(), ['weight', 'published', 'title', 'press', 'worth']);
    assert.equal(await focused(), 'press:sortingGrip');
    const name = await row('press').locator('bdi').textContent();
    await said(page, language === 'en' ? `${name}: position 4 of 5` : await page.evaluate((label) => window.DLUX_STRINGS.sortable_moved
      .replace('{name}', label).replace('{position}', '4').replace('{total}', '5'), name));

    // Directions, and taking one out leads to its neighbour.
    await row('weight').locator('select').selectOption('-weight');
    assert.equal(await focused(), 'press:sortingGrip');
    assert.equal((await sorting())[0], '-weight');
    await row('title').locator('[data-sorting-out]').click();
    assert.equal(await focused(), 'press:sortingOut');
    for (const gone of ['press', 'worth', 'published', 'weight']) await row(gone).locator('[data-sorting-out]').click();
    assert.deepEqual(await drawn(), []);
    assert.equal(await focused(), ':sortingAdd');
    // Everything is as it was found, so nothing asks to be saved.
    assert.equal(await page.locator(`${MODAL} [name="tables_config"]`).inputValue(), before);
    await page.locator(`${MODAL} .modal-header .btn-close`).click();
    await page.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
    assert.equal(await page.locator('#dluxUnsavedModal.show').count(), 0);
    assert.deepEqual(errors, []);
  });
}

test('the popover of a column and that of the table never disagree', async () => {
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await openStep();
  await openColumn('published');
  assert.deepEqual(await column().locator('option').allTextContents(), ['Set by the project', 'Newest first', 'Oldest first']);
  await column().selectOption('-published');
  assert.equal(await column().evaluate((node) => node === document.activeElement), true);
  await openColumn('title');
  assert.deepEqual(await column().locator('option').allTextContents(), ['Not used', 'A to Z', 'Z to A']);
  await column().selectOption('-title');
  assert.deepEqual(await sorting(), ['-title', '-published']);  // Sort by this, before the rest.
  await icon().click();
  assert.deepEqual(await drawn(), ['title', 'published']);
  assert.equal(await row('title').locator('select').inputValue(), '-title');
  await row('published').locator('select').selectOption('published');
  await openColumn('published');
  assert.equal(await column().inputValue(), 'published');
  await column().selectOption('-published');
  assert.deepEqual(await sorting(), ['-title', '-published']);  // Another direction, the same place.
  await shoot(page, 'step-column');
  // Restore is about the header; the sorting has a way back of its own.
  assert.equal(await action('reset-column').isDisabled(), true);
  await action('shown').locator('input').uncheck();
  assert.equal(await column().inputValue(), '-published');  // A hidden column still sorts.
  await action('reset-column').click();
  assert.deepEqual(await sorting(), ['-title', '-published']);
  await openColumn('title');
  await column().selectOption('');
  assert.deepEqual(await sorting(), ['-published']);
  // A header text of the administrator is the name in the list too.
  await openColumn('published');
  await page.locator(`${MODAL} [data-inspector-field="labels-en"] input`).fill('Printed on');
  await icon().click();
  assert.equal(await row('published').locator('bdi').textContent(), 'Printed on');
  assert.equal(await icon().getAttribute('title'), 'Default sorting: Printed on, newest first');
  for (const name of ['worth', 'number', 'press', 'weight']) await pick(name);
  await openColumn('title');
  assert.equal(await column().isDisabled(), true);
  assert.equal(await page.locator(`${MODAL} [data-inspector-field="sorting"] .form-text`).textContent(), 'At most 5 fields.');
  await save();
  assert.equal((await titles())[0], 'Winds');
  await forget();
  assert.deepEqual(errors, []);
});

test('a key that is gone stays in sight, and one that decides makes the next useless', async () => {
  await openStep();
  await page.locator(`${MODAL} [name="tables_config"]`).evaluate((field, key) => {
    const config = JSON.parse(field.value);
    config.columns = { ...config.columns, [key]: { sorting: ['old_name', 'title', 'created_at', 'number', 'weight'] } };
    field.value = JSON.stringify(config);
    field.dispatchEvent(new Event('change', { bubbles: true }));
  }, KEY);
  await icon().click();
  const notes = () => page.$$eval(`${MODAL} [data-sorting-key]`, (all) => Object.fromEntries(all.map((one) => [
    one.dataset.sortingKey, one.querySelector('.dlux-table-sorting__row-note')?.textContent || ''])));
  assert.deepEqual(await notes(), {
    old_name: 'Not available. It is skipped.', title: '', created_at: '',
    number: 'No effect: “Created At” above it already decides.', weight: '' });
  assert.equal(await row('old_name').locator('select').count(), 0);
  await shoot(page, 'step-notes');
  await row('old_name').locator('[data-sorting-out]').click();
  await row('created_at').locator('[data-sorting-out]').click();
  assert.deepEqual(Object.values(await notes()), ['', '', '']);
  await page.locator(`${MODAL} .modal-header .btn-close`).click();
  await page.locator('[data-dlux-unsaved-discard]').click();
  await page.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
  assert.deepEqual(errors, []);
});

test('a key on the closed field waits until the choice is made', async () => {
  await openStep();
  await icon().click();
  const change = (key) => part('add').evaluate((field, pressed) => {
    field.focus();
    if (pressed) field.dispatchEvent(new KeyboardEvent('keydown', { key: pressed, bubbles: true }));
    field.value = 'number';
    field.dispatchEvent(new Event('change', { bubbles: true }));
  }, key);
  await change('ArrowDown');
  assert.equal(await sorting(), undefined);
  await page.keyboard.press('Enter');
  assert.deepEqual(await sorting(), ['number']);
  assert.equal(await page.locator(`${MODAL}.show`).count(), 1, 'Enter must not save the window');
  await row('number').waitFor();
  await part('reset').click();
  await row('number').waitFor({ state: 'detached' });
  await change('ArrowDown');
  await page.keyboard.press('Tab');
  assert.deepEqual(await sorting(), ['number']);
  await row('number').waitFor();
  await page.waitForTimeout(100);  // The list is drawn after the key, and the popover moves with it.
  await part('reset').click();
  await row('number').waitFor({ state: 'detached' });
  await page.waitForTimeout(150);  // Long after a key it is a choice from the open list.
  await change('');
  assert.deepEqual(await sorting(), ['number']);
  await row('number').waitFor();
  await part('reset').click();
  await page.locator(`${MODAL} .modal-header .btn-close`).click();
  await page.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
  assert.deepEqual(errors, []);
});

test('going on after a key keeps the control that is reached or pressed', async () => {
  await openStep();
  await icon().click();
  const key = (name) => part('add').evaluate((field, value) => {
    field.focus();
    field.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    field.value = value;
    field.dispatchEvent(new Event('change', { bubbles: true }));
  }, name);
  const count = (names) => page.waitForFunction(([modal, wanted]) => document.querySelectorAll(`${modal} [data-sorting-key]`).length === wanted,
    [MODAL, names]);

  // Backwards: from an empty list the suggestion goes away, later the neighbour stays.
  await key('number');
  await page.keyboard.press('Shift+Tab');
  await count(1);
  assert.equal(await focused(), 'number:sortingOut');
  await key('title');
  await page.keyboard.press('Shift+Tab');
  await count(2);
  assert.equal(await focused(), 'number:sortingOut');
  assert.deepEqual(await sorting(), ['number', 'title']);
  assert.equal(await part('add').locator('option[value="title"]').count(), 0);

  // A press right after the key does what it says.
  await key('worth');
  await row('number').locator('[data-sorting-out]').click();
  assert.deepEqual(await sorting(), ['title', 'worth']);
  assert.deepEqual(await drawn(), ['title', 'worth']);
  assert.equal(await focused(), 'title:sortingOut');
  await key('weight');
  await drag(page, row('worth').locator('[data-sorting-grip]'), row('title').locator('[data-sorting-grip]'), [0.5, 0.1]);
  await count(3);
  assert.deepEqual(await sorting(), ['worth', 'title', 'weight']);
  assert.deepEqual(await drawn(), ['worth', 'title', 'weight']);
  await part('reset').click();
  await key('number');
  await part('suggest').click();
  assert.deepEqual(await sorting(), ['-published', 'number']);
  assert.deepEqual(await drawn(), ['published', 'number']);
  await part('reset').click();
  await page.locator(`${MODAL} .modal-header .btn-close`).click();
  await page.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
  assert.deepEqual(errors, []);
});

for (const [language, theme, width, height, isMobile] of [['en', 'light', 390, 840, true], ['ar', 'dark', 1024, 560, false]]) {
  test(`taking fields out never hides the popover (${language}, ${width} x ${height})`, async () => {
    assert.equal(await prefer(page, { language, theme }), 200);
    const low = await browser.newContext({
      viewport: { width, height }, hasTouch: isMobile, isMobile, storageState: await ctx.storageState() });
    const screen = await low.newPage();
    const press = (locator) => (isMobile ? locator.tap() : locator.click());
    const inSight = async (what) => {
      await screen.waitForTimeout(150);
      assert.deepEqual(await screen.evaluate((modal) => {
        const list = document.querySelector(`${modal} [data-table-sorting]`);
        const at = document.activeElement;
        const [inner, outer] = [at.getBoundingClientRect(), document.querySelector(`${modal} .modal-body`).getBoundingClientRect()];
        return [getComputedStyle(list).visibility, list.contains(at), inner.top >= outer.top - 2 && inner.bottom <= outer.bottom + 2];  // Under the pointer a button rises by one.
      }, MODAL), ['visible', true, true], what);
    };
    try {
      const names = ['published', 'title', 'worth', 'press', 'weight'];
      for (const all of [false, true]) {
        await openStep(screen);
        await press(icon(screen));
        for (const name of names) await pick(name, screen);
        for (const name of all ? [] : [...names].reverse()) {
          await row(name, screen).locator('[data-sorting-out]').evaluate((node) => node.scrollIntoView({ block: 'start' }));
          await screen.waitForTimeout(150);
          await press(row(name, screen).locator('[data-sorting-out]'));
          await inSight(name);
        }
        if (all) {
          await part('reset', screen).evaluate((node) => node.scrollIntoView({ block: 'start' }));
          await screen.waitForTimeout(150);
          await press(part('reset', screen));
          await inSight('reset');
        }
        assert.deepEqual(await drawn(screen), []);
      }
    } finally { await low.close(); }
    assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  });
}

for (const language of ['en', 'ar']) {
  test(`with Large Display at 320 px no text of a list lies under its arrow (${language})`, async () => {
    assert.equal(await prefer(page, { language }), 200);
    const phone = await phoneOf(browser, ctx);
    await phone.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
    try {
      const screen = await phone.newPage();
      await screen.setViewportSize({ width: 320, height: 780 });
      await openStep(screen);
      await icon(screen).tap();
      await pick('published', screen);
      await row('published', screen).waitFor();
      const lists = await listArrows(screen, `${MODAL} [data-table-sorting]`);
      assert.equal(lists.length, 2);
      assert.deepEqual(lists.filter((list) => !list.clear || !list.whole), []);
    } finally { await phone.close(); }
    assert.equal(await prefer(page, { language: 'en' }), 200);
  });
}

for (const language of ['en', 'ar']) {
  test(`by finger at 360 px (${language})`, async () => {
    assert.equal(await prefer(page, { language, theme: 'light' }), 200);
    const phone = await browser.newContext({
      viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
    const screen = await phone.newPage();
    const thrown = [];
    screen.on('pageerror', (error) => thrown.push(String(error)));
    try {
      await openStep(screen);
      await icon(screen).tap();
      await part('suggest', screen).tap();
      for (const name of ['title', 'worth']) await pick(name, screen);
      await screen.waitForSelector(`${MODAL} .dlux-sortable-handle`);
      // Longer than the window now: it is scrolled, and what was pressed stays in sight.
      await pick('press', screen);
      await screen.waitForTimeout(200);
      const seen = async (locator) => {
        const [inner, outer] = [await locator.boundingBox(), await screen.locator(`${MODAL} .modal-body`).boundingBox()];
        return inner.y >= outer.y - 1 && inner.y + inner.height <= outer.y + outer.height + 1;
      };
      assert.equal(await seen(part('add', screen)), true);
      await row('press', screen).locator('[data-sorting-out]').tap();
      assert.equal(await seen(row('worth', screen).locator('[data-sorting-out]')), true);
      const box = await screen.locator(`${MODAL} .modal-body`).evaluate((node) => [node.scrollWidth, node.clientWidth]);
      assert.ok(box[0] <= box[1] + 1, `${box} wide`);
      const cut = await screen.$$eval(`${MODAL} [data-sorting-key]`, (rows) => rows.map((one) => {
        const outer = one.getBoundingClientRect();
        return [...one.children].filter((child) => {
          const inner = child.getBoundingClientRect();
          return inner.left < outer.left - 1 || inner.right > outer.right + 1;
        }).length;
      }));
      assert.deepEqual(cut, [0, 0, 0]);
      for (const name of ['grip', 'out']) {
        const size = await row('title', screen).locator(`[data-sorting-${name}]`).boundingBox();
        assert.ok(size.width >= 43 && size.height >= 43, `${name}: ${JSON.stringify(size)}`);
      }
      await row('worth', screen).scrollIntoViewIfNeeded();
      await screen.waitForTimeout(200);
      await shoot(screen, `step-phone-${language}`);
      const touch = await finger(screen);
      const from = await centre(row('worth', screen).locator('[data-sorting-grip]'));
      const to = await centre(row('published', screen).locator('[data-sorting-grip]'), 0.1);
      await touch.slide(from, to);
      assert.deepEqual(await drawn(screen), ['worth', 'published', 'title']);
      assert.deepEqual(await sorting(screen), ['worth', '-published', 'title']);
      await screen.waitForTimeout(500);  // A press right after a drag belongs to the drag.
      await save(screen);
      assert.equal((await titles(screen))[0], 'Stones');
      await forget(screen);
      assert.deepEqual(thrown, []);
    } finally { await phone.close(); }
  });
}

test('readable in every theme', async () => {
  const faint = {};
  for (const language of ['en', 'ar']) {
    for (const theme of THEMES) {
      assert.equal(await prefer(page, { language, theme }), 200);
      await openStep();
      await icon().click();
      await part('suggest').click();
      for (const name of ['worth', 'created_at', 'title']) await pick(name);
      await page.waitForTimeout(250);
      const found = (await page.evaluate(faintText, `${MODAL} [data-table-column-inspector]`));
      if (found.length) faint[`${language} ${theme}`] = found;
      await shoot(page, `step-theme-${theme}-${language}`);
    }
  }
  assert.deepEqual(faint, {});
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  assert.deepEqual(errors, []);
});
