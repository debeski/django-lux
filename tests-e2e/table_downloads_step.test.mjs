// "Downloads" in the Tables and data step: the switches, the numbered tiles for the Excel columns and the file
// names, the file fields that a download holds, the prefix and the example, and the list afterwards. By mouse, keyboard and finger, in English and
// Arabic, on a phone, in a low window, in every theme and in the first setup.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/table_downloads_step.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, openWizard, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const KEY = 'document_files_app.volume';
const SEVERAL = 'document_files_app.portrait';  // Its records have three file fields.
const MODAL = '#universalDynamicModal';
const LIST = `${BASE}/e2e-downloads/list/`;
const SHOTS = process.env.E2E_SHOTS;
const shoot = async (on, name) => { await on.waitForTimeout(400); if (SHOTS) await on.screenshot({ path: `${SHOTS}/${name}.png` }); };

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ downloads: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function openStep(on = page, { key = KEY, press = 'click' } = {}) {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.locator('[data-dlux-settings-step="tables"]').click();
  await on.waitForSelector(`${MODAL}.show [data-table-column-builder][data-table-columns-ready="1"]`);
  await on.locator(`${MODAL} [data-table-columns-system-toggle]`).check();
  const title = on.locator(`${MODAL} [data-table-model="${key}"] [data-table-select]`);
  await title.scrollIntoViewIfNeeded();
  await on.waitForTimeout(400);
  await title[press]();
  await part('table-downloads', on).waitFor();
}

const part = (name, on = page) => on.locator(`[data-${name}]`);
const fold = (name, on = page) => on.locator(`[data-downloads-fold="${name}"]`);
const tile = (name, field, on = page) => fold(name, on).locator(`[data-tile="${field}"]`);
const kind = (name, on = page) => on.locator(`[data-downloads-kind="${name}"]`);
const now = (name, on = page) => fold(name, on).locator('[data-downloads-now]').textContent();
const pressed = (name, on = page) => fold(name, on).locator('[data-tile][aria-pressed="true"]').evaluateAll((all) => all
  .sort((one, other) => one.firstChild.textContent - other.firstChild.textContent)
  .map((one) => `${one.firstChild.textContent} ${one.dataset.tile}`));
const config = (on = page) => on.locator('[name="tables_config"]').inputValue().then(JSON.parse);
const stored = async (section, on = page, key = KEY) => (await config(on))[section]?.[key];
const given = (field, on = page) => part('downloads-files', on).locator(`[data-tile="${field}"]`);
const givenNow = (on = page) => part('downloads-files', on).locator('[data-tile][aria-pressed="true"]').evaluateAll((all) => all
  .filter((one) => one.querySelector('.bi-check-lg')).map((one) => one.dataset.tile));
const named = async (text, on = page) => on.waitForFunction((wanted) => [...document.querySelectorAll('[data-downloads-name]')]
  .map((one) => one.textContent).join('|') === wanted, text, { timeout: 5000 });
const focused = (on = page) => on.evaluate(() => document.activeElement.dataset.tile || Object.keys(document.activeElement.dataset)[0]);
const status = (on = page) => on.locator('[data-table-columns-status]').textContent();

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

/** The kinds in the Download menu of the list. */
async function menu(on = page) {
  await on.goto(LIST, { waitUntil: 'networkidle' });
  return on.$$eval('[data-dlux-downloads] [data-dlux-download]', (all) => all.map((one) => one.dataset.dluxDownload));
}

test('file names: tiles numbered as pressed, a prefix, and the name of a real record', async () => {
  await openStep();
  assert.equal(await page.locator(`${MODAL} .modal-title`).textContent().then((text) => text.trim()), 'Tables and data');
  await named('Volume_4_Winds.pdf');
  assert.equal(await now('names'), 'Volume_4_Winds.pdf');
  await fold('names').locator('summary').click();
  assert.deepEqual(await pressed('names'), ['1 number', '2 title']);
  await tile('names', 'published').click();
  assert.deepEqual(await pressed('names'), ['1 number', '2 title', '3 published']);
  assert.equal(await tile('names', 'published').getAttribute('aria-label'), 'Published, number 3');
  assert.equal(await status(), 'Published, number 3');
  await named('Volume_4_Winds_2026-03-25.pdf');
  // Taking the first away moves the others up, and the tile that was pressed keeps the focus.
  await tile('names', 'number').click();
  assert.deepEqual(await pressed('names'), ['1 title', '2 published']);
  assert.equal(await focused(), 'number');
  assert.equal(await status(), 'Number taken out. 1 Title · 2 Published');
  await named('Volume_Winds_2026-03-25.pdf');

  await part('downloads-before').selectOption('both');
  await named('Volume_Scan_Winds_2026-03-25.pdf');
  await part('downloads-before').selectOption('custom');
  assert.equal(await focused(), 'downloadsText');
  await page.keyboard.type('Old maps');
  await named('Old_maps_Winds_2026-03-25.pdf');
  await page.keyboard.press('Enter');
  assert.equal(await page.locator(`${MODAL}.show`).count(), 1, 'Enter must not save the window');
  await part('downloads-prefix').uncheck();
  await named('Winds_2026-03-25.pdf');
  assert.equal(await part('downloads-before').isVisible(), false);
  await part('downloads-prefix').check();
  await named('Old_maps_Winds_2026-03-25.pdf');
  assert.deepEqual(await stored('file_names'), { prefix: 'custom', text: 'Old maps', fields: ['title', 'published'] });
  await save();

  await page.goto(LIST, { waitUntil: 'networkidle' });
  await page.locator('[data-dlux-downloads] > .btn').click();
  const [file] = await Promise.all([page.waitForEvent('download'), page.locator('[data-dlux-download="files_page"]').click()]);
  const { readFileSync } = await import('node:fs');
  assert.ok(readFileSync(await file.path()).toString('latin1').includes('Old_maps_Maps_2026-03-09.pdf'));
  assert.deepEqual(errors, []);
});

test('the standard name shows as pressed tiles, and everything can be taken out first', async () => {
  await openStep();
  await fold('names').locator('summary').click();
  await part('downloads-standard').click();
  assert.equal(await stored('file_names'), undefined);
  assert.deepEqual(await pressed('names'), ['1 number', '2 published']);
  await named('Volume_Scan_4_2026-03-25.pdf');
  assert.equal(await part('downloads-standard').isDisabled(), true);
  await part('downloads-prefix').uncheck();
  for (const name of ['number', 'published']) await tile('names', name).click();
  assert.deepEqual(await pressed('names'), []);
  await named('Volume_Scan_4_2026-03-25.pdf');  // Nothing chosen is the standard name.
  await part('downloads-standard').click();
  await tile('names', 'title').click();
  await named('Volume_Scan_4_2026-03-25_Winds.pdf');  // The first press adds to the name and turns nothing around.
  await tile('names', 'title').click();
  await named('Volume_Scan_4_2026-03-25.pdf');
  for (const name of ['number', 'published']) await tile('names', name).click();
  for (const name of ['title', 'press', 'weight', 'id', 'number', 'created_at']) await tile('names', name).click();
  assert.equal(await tile('names', 'published').isDisabled(), true);
  assert.equal(await fold('names').locator('[data-tiles-note]').textContent(), 'At most 6 fields.');
  await tile('names', 'id').click();
  await tile('names', 'worth').click();
  assert.match(await fold('names').locator('[data-tiles-note]').textContent(), /Not everyone may see this: Worth\. It is left out for them\./);
  await part('downloads-standard').click();
  await save();
  await openStep();
  assert.equal(await stored('file_names'), undefined);
  await leave();
  assert.deepEqual(errors, []);
});

/** The step as the server gives it for a project with two tables for the same records: `change(text)` writes the catalog. */
const twoTables = (change) => page.route('**/sys/**', async (route) => {
  if (route.request().resourceType() !== 'fetch' && route.request().resourceType() !== 'xhr') return route.continue();
  const response = await route.fetch();
  const text = await response.text();
  return route.fulfill({ response, body: text.includes('data-catalog') ? change(text) : text });
});

test('a chosen field that only some tables show is named', async () => {
  await twoTables((text) => text.replaceAll(/(&quot;|\\?&#x27;|\\?")name\1: \1weight\1/g, (found, quote) => `${found}, ${quote}partly${quote}: true`));
  await openStep();
  await fold('columns').locator('summary').click();
  await tile('columns', 'title').click();
  const note = fold('columns').locator('[data-tiles-note]');
  assert.equal(await note.isVisible(), false);
  await tile('columns', 'weight').click();
  assert.equal(await note.textContent(), 'Not every table shows this: Weight. It is left out of the lists that do not.');
  await page.unroute('**/sys/**');
  await leave();
  assert.deepEqual(errors, []);
});

test('Excel columns in the order pressed, and the switches, reach the list', async () => {
  await openStep();
  assert.equal(await now('columns'), 'The columns on screen');
  await fold('columns').locator('summary').click();
  assert.equal(await fold('names').evaluate((node) => node.open), false);
  assert.deepEqual(await pressed('columns'), []);
  for (const name of ['press', 'title', 'number']) await tile('columns', name).click();
  await tile('columns', 'press').click();
  assert.deepEqual(await pressed('columns'), ['1 title', '2 number']);
  await fold('columns').locator('summary').click();
  assert.equal(await now('columns'), 'Title · Number');
  await kind('files_page').uncheck();
  await kind('excel_page').uncheck();
  assert.equal(await fold('columns').isVisible(), true);  // For the filtered results.
  await kind('excel_filtered').uncheck();
  assert.equal(await fold('columns').isVisible(), false);
  assert.equal(await fold('names').isVisible(), true);  // The project's own downloads go by it too.
  await kind('excel_page').check();
  await save();
  assert.deepEqual(await menu(), ['excel_page']);
  await openStep();
  assert.deepEqual(await stored('downloads'), { offer: ['excel_page'], columns: ['title', 'number'] });
  // Fields that the table does not show wait behind a button.
  await fold('columns').locator('summary').click();
  await fold('columns').locator('[data-downloads-shown]').click();
  assert.deepEqual(await pressed('columns'), []);
  assert.equal(await focused(), 'title');
  await kind('files_page').check();
  await kind('excel_filtered').check();
  await save();
  assert.deepEqual(await menu(), ['excel_page', 'files_page']);
  assert.deepEqual(errors, []);
});

test('file fields: all pressed at first, without numbers, and one always stays', async () => {
  await openStep(page, { key: SEVERAL });
  const files = part('downloads-files');
  assert.equal(await files.isVisible(), false);
  await kind('files_page').check();
  assert.equal(await files.isVisible(), true);
  assert.deepEqual(await givenNow(), ['photo', 'public_copy', 'paper']);  // Not the kept original of the photo.
  assert.equal(await files.locator('[data-tile]').count(), 3);
  assert.equal((await files.locator('.dlux-table-tile__place').allTextContents()).join(''), '');
  assert.deepEqual(await stored('downloads', page, SEVERAL), { offer: ['files_page'] });
  await given('public_copy').click();
  assert.deepEqual(await givenNow(), ['photo', 'paper']);
  assert.equal(await given('public_copy').getAttribute('aria-pressed'), 'false');
  assert.equal(await given('public_copy').getAttribute('aria-label'), 'Public copy');
  assert.equal(await focused(), 'public_copy');
  assert.deepEqual((await stored('downloads', page, SEVERAL)).files, ['photo', 'paper']);
  // Back in its place: everything is chosen, which is how it began, so nothing is stored.
  await given('public_copy').click();
  assert.deepEqual(await stored('downloads', page, SEVERAL), { offer: ['files_page'] });
  // By keyboard, down to the last one, which stays and says why.
  await given('photo').focus();
  await page.keyboard.press('Space');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Enter');
  assert.deepEqual(await givenNow(), ['paper']);
  assert.equal(await given('paper').getAttribute('aria-disabled'), 'true');
  await given('paper').click({ force: true });  // Playwright waits for aria-disabled to go.
  assert.deepEqual(await givenNow(), ['paper']);
  assert.equal(await focused(), 'paper');
  assert.match(await status(), /At least one stays: to give no files, switch “Files of this page” off\./);
  await kind('files_page').uncheck();
  assert.equal(await files.isVisible(), false);
  await kind('files_page').check();
  assert.deepEqual(await givenNow(), ['paper']);
  await save();
  await page.goto(`${BASE}/e2e-downloads/portraits/`, { waitUntil: 'networkidle' });
  const [file] = await Promise.all([page.waitForEvent('download'), page.locator('[data-dlux-download="files_page"]').click()]);
  const { readFileSync } = await import('node:fs');
  const zip = readFileSync(await file.path()).toString('latin1');
  assert.ok(zip.includes('Ann paper') && zip.includes('Ben paper'));
  assert.doesNotMatch(zip, /photo|public_copy/);
  await openStep(page, { key: SEVERAL });
  assert.deepEqual(await givenNow(), ['paper']);
  await leave();
  // One file field is no choice.
  await openStep();
  await kind('files_page').check();
  assert.equal(await files.isVisible(), false);
  await leave();
  assert.deepEqual(errors, []);
});

test('two tables that differ: what they share stays, and what they do not is named', async () => {
  await twoTables((text) => text.replaceAll(/(&quot;|\\?&#x27;|\\?")differs\1: \[\]/g, (_, quote) => `${quote}differs${quote}: [${quote}files${quote}, ${quote}columns${quote}]`));
  await openStep(page, { key: SEVERAL });
  const differs = 'The project sets this for each of its lists by itself. What you choose here counts for all of them.';
  const note = part('downloads-files').locator('[data-tiles-note]');
  await kind('files_page').check();
  if (await part('downloads-reset').isVisible()) await part('downloads-reset').click();
  await kind('files_page').check();
  await kind('excel_page').check();
  assert.deepEqual(await stored('downloads', page, SEVERAL), { offer: ['excel_page', 'files_page'] });
  // Each list gives its own file fields: no tile says otherwise.
  assert.deepEqual(await givenNow(), []);
  assert.equal(await note.textContent(), differs);
  assert.equal(await now('columns'), 'Set by the project');
  await shoot(page, 'differs_desktop_en_light');
  await given('photo').click();
  assert.deepEqual(await givenNow(), ['photo']);
  assert.equal(await note.isVisible(), false);
  for (const name of ['public_copy', 'paper']) await given(name).click();
  // All pressed is stored here: without it each list would go on with its own.
  assert.deepEqual((await stored('downloads', page, SEVERAL)).files, ['photo', 'public_copy', 'paper']);
  await fold('columns').locator('summary').click();
  await fold('columns').locator('[data-downloads-shown]').click();
  assert.deepEqual((await stored('downloads', page, SEVERAL)).columns, []);
  assert.equal(await now('columns'), 'The columns on screen');
  await page.unroute('**/sys/**');
  await leave();
  assert.deepEqual(errors, []);
});

test('a chosen file field that is gone stays in sight, and gives nothing', async () => {
  await openStep();
  const put = (files) => page.locator('[name="tables_config"]').evaluate((field, [key, names]) => {
    const all = JSON.parse(field.value);
    all.downloads = { ...all.downloads, [key]: { offer: ['files_page'], files: names } };
    field.value = JSON.stringify(all);
    field.dispatchEvent(new Event('change', { bubbles: true }));
  }, [KEY, files]);
  await put(['old_scan']);
  // With one field too: it says why the list gives no files.
  assert.match(await part('downloads-files').locator('[data-tiles-note]').textContent(), /old_scan: Not available/);
  assert.equal(await given('scan').getAttribute('aria-pressed'), 'false');
  await given('old_scan').click({ force: true });  // Playwright waits for aria-disabled to go.
  assert.equal(await given('old_scan').count(), 1);  // The last one, so another comes first.
  await given('scan').click();
  await given('old_scan').click();
  assert.equal(await given('old_scan').count(), 0);
  assert.equal(await focused(), 'scan');
  assert.equal((await stored('downloads')).files, undefined);
  await leave();
  assert.deepEqual(errors, []);
});

test('many fields: those of the table first, the others behind a button', async () => {
  await openStep(page, { key: 'auth.user' });
  assert.equal(await kind('files_page').isVisible(), false);  // No file field, so no file part.
  assert.equal(await fold('names').isVisible(), false);
  assert.equal(await fold('columns').isVisible(), false);
  await kind('excel_page').check();
  await fold('columns').locator('summary').click();
  const more = fold('columns').locator('[data-tiles-more]');
  const count = () => fold('columns').locator('[data-tile]').count();
  const few = await count();
  assert.equal(await more.getAttribute('aria-expanded'), 'false');
  await more.click();
  assert.equal(await more.getAttribute('aria-expanded'), 'true');
  assert.ok(await count() > few);
  assert.equal(await fold('columns').locator('[data-tile="password"]').count(), 0);
  await tile('columns', 'id').click();
  await more.click();
  assert.equal(await count(), few + 1);  // What was pressed stays in sight.
  await tile('columns', 'id').click();
  assert.equal(await focused(), 'id');
  await kind('excel_page').uncheck();
  assert.equal(await config().then((all) => JSON.stringify([all.downloads['auth.user']?.offer])), '[null]');
  await leave();
  assert.deepEqual(errors, []);
});

test('what the project names holds until something is chosen, "nothing" included', async () => {
  await openStep();
  await page.locator(`${MODAL} [data-inspector-action="reset-table"]`).click();
  assert.equal(await stored('downloads'), undefined);
  await save();
  assert.deepEqual(await menu(), []);
  await page.goto(`${BASE}/e2e-downloads/declare/`, { waitUntil: 'networkidle' });
  try {
    await openStep();
    const before = await page.locator('[name="tables_config"]').inputValue();
    assert.equal(await part('downloads-source').textContent(), 'Set by the project');
    assert.equal(await kind('excel_page').isChecked(), true);
    assert.equal(await now('columns'), 'Number · Press · Rank');
    await kind('files_page').check();
    assert.deepEqual(await stored('downloads'), { offer: ['excel_page', 'files_page'] });
    await kind('files_page').uncheck();
    assert.equal(await page.locator('[name="tables_config"]').inputValue(), before);  // As it was found: nothing to save.
    await fold('columns').locator('summary').click();
    assert.deepEqual(await pressed('columns'), ['1 number', '2 press__rank']);
    await fold('columns').locator('[data-downloads-shown]').click();
    assert.deepEqual(await stored('downloads'), { columns: [] });
    await kind('excel_page').uncheck();
    await save();
    assert.deepEqual(await menu(), []);
    await openStep();
    assert.deepEqual(await stored('downloads'), { offer: [], columns: [] });
    await part('downloads-reset').click();
    assert.equal(await kind('excel_page').isChecked(), true);
    await save();
    assert.deepEqual(await menu(), ['excel_page']);
  } finally {
    await page.goto(`${BASE}/e2e-downloads/forget/`, { waitUntil: 'networkidle' });
  }
  assert.deepEqual(errors, []);
});

test('a field that is gone stays in sight until it is taken out', async () => {
  await openStep();
  await page.locator('[name="tables_config"]').evaluate((field, key) => {
    const all = JSON.parse(field.value);
    all.file_names = { [key]: { prefix: 'none', text: '', fields: ['old_name', 'title'] } };
    field.value = JSON.stringify(all);
    field.dispatchEvent(new Event('change', { bubbles: true }));
  }, KEY);
  await fold('names').locator('summary').click();
  assert.match(await fold('names').locator('[data-tiles-note]').textContent(), /old_name: Not available/);
  await tile('names', 'old_name').click();
  assert.equal(await tile('names', 'old_name').count(), 0);
  assert.equal(await focused(), 'title');
  assert.deepEqual(await pressed('names'), ['1 title']);
  await leave();
  assert.deepEqual(errors, []);
});

test('by keyboard alone', async () => {
  await openStep();
  await kind('excel_page').focus();
  await page.keyboard.press('Space');
  assert.equal(await kind('excel_page').isChecked(), true);
  await fold('names').locator('summary').focus();
  await page.keyboard.press('Enter');
  await part('downloads-prefix').waitFor();
  await page.keyboard.press('Tab');
  assert.equal(await focused(), 'downloadsPrefix');
  await page.keyboard.press('Space');
  assert.equal(await part('downloads-prefix').isChecked(), false);
  await page.keyboard.press('Tab');
  assert.equal(await focused(), 'title');
  await page.keyboard.press('Enter');
  assert.deepEqual(await pressed('names'), ['1 number', '2 published', '3 title']);
  await page.keyboard.press('Space');
  await page.keyboard.press('Tab');
  assert.equal(await focused(), 'number');
  await page.keyboard.press('Space');
  assert.deepEqual(await pressed('names'), ['1 published']);
  await leave();
  assert.deepEqual(errors, []);
});

/** What of the popover sticks out of the window at the side, and whether each tile can be reached and pressed. */
const cutOff = (on) => on.evaluate(async (modal) => {
  const panel = document.querySelector(`${modal} .dlux-inspector-shell__panel`);
  const wide = document.documentElement.clientWidth;
  const wrong = [];
  for (const node of panel.querySelectorAll('.dlux-table-downloads button, .dlux-table-downloads input, .dlux-table-downloads select, .dlux-table-downloads summary, [data-downloads-name]')) {
    if (!node.checkVisibility()) continue;
    node.scrollIntoView({ block: 'nearest', behavior: 'instant' });
    await new Promise((done) => { requestAnimationFrame(() => requestAnimationFrame(done)); });
    const box = node.getBoundingClientRect();
    const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    if (box.left < 0 || box.right > wide || !(node.contains(at) || at?.contains(node))) wrong.push(node.outerHTML.slice(0, 80));
  }
  return wrong;
}, MODAL);

for (const [language, theme] of [['en', 'light'], ['ar', 'dark'], ['en', 'dark'], ['ar', 'light']]) {
  test(`whole and readable at every size (${language}, ${theme})`, async () => {
    await prefer(page, { language, theme });
    for (const [width, height, name] of [[1280, 900, 'desktop'], [1024, 560, 'low']]) {
      await page.setViewportSize({ width, height });
      await openStep();
      await page.waitForFunction(() => document.querySelector('[data-downloads-name]'));
      await kind('excel_page').check();
      await shoot(page, `step_${name}_closed_${language}_${theme}`);
      for (const one of ['columns', 'names']) {
        await fold(one).locator('summary').click();
        await page.waitForTimeout(300);
        assert.ok(await fold(one).evaluate((node) => {
          const box = node.getBoundingClientRect();
          const around = node.closest('.modal-body').getBoundingClientRect();
          return box.top >= around.top - 1 && box.bottom <= around.bottom + 1;
        }), `${one} is not whole in sight at ${name}`);
        if (one === 'columns') for (const field of ['published', 'title']) await tile('columns', field).click();
        await shoot(page, `step_${name}_${one}_${language}_${theme}`);
        assert.deepEqual(await cutOff(page), []);
      }
      await leave();
    }
    await page.setViewportSize({ width: 1280, height: 900 });

    const phone = await phoneOf(browser, ctx);
    const on = await phone.newPage();
    try {
      await openStep(on, { press: 'tap' });
      await on.waitForFunction(() => document.querySelector('[data-downloads-name]'));
      await kind('excel_page', on).tap();
      // Closed, the popover begins in sight and is hardly longer than the window: only its last line is below the edge.
      assert.ok(await on.evaluate((modal) => {
        const box = document.querySelector(`${modal} .dlux-inspector-shell__panel`).getBoundingClientRect();
        const around = document.querySelector(`${modal} .modal-body`).getBoundingClientRect();
        const last = document.querySelector('[data-table-second-labels]').getBoundingClientRect();
        return box.top >= around.top - 1 && box.height - last.height <= around.height + 16;
      }, MODAL));
      await shoot(on, `step_phone_closed_${language}_${theme}`);
      await fold('columns', on).locator('summary').tap();
      for (const field of ['published', 'title']) await tile('columns', field, on).tap();
      assert.deepEqual(await pressed('columns', on), ['1 published', '2 title']);
      await shoot(on, `step_phone_columns_${language}_${theme}`);
      await fold('names', on).locator('summary').tap();
      await tile('names', 'weight', on).tap();
      assert.equal((await pressed('names', on)).pop(), '3 weight');
      await shoot(on, `step_phone_names_${language}_${theme}`);
      assert.deepEqual(await cutOff(on), []);
      assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), true);
      const small = await part('table-downloads', on).locator('[data-tile], summary, .form-check, .btn').evaluateAll((all) => all
        .filter((one) => one.checkVisibility() && one.offsetHeight < 44).map((one) => one.textContent));
      assert.deepEqual(small, []);
    } finally {
      await phone.close();
    }
    assert.deepEqual(errors, []);
  });
}

test('three file fields, whole and readable on a desktop and a phone', async () => {
  for (const [language, theme] of [['en', 'light'], ['ar', 'light'], ['en', 'dark']]) {
    await prefer(page, { language, theme });
    const phone = await phoneOf(browser, ctx);
    const small = await phone.newPage();
    try {
      for (const [on, name, press] of [[page, 'desktop', 'click'], [small, 'phone', 'tap']]) {
        await openStep(on, { key: SEVERAL, press });
        if (!await kind('files_page', on).isChecked()) await kind('files_page', on).check();
        for (const field of ['photo', 'public_copy', 'paper']) {
          if (await given(field, on).getAttribute('aria-pressed') !== String(field !== 'public_copy')) await given(field, on)[press]();
        }
        assert.deepEqual(await givenNow(on), ['photo', 'paper']);
        await on.waitForFunction(() => document.querySelector('[data-downloads-name]'));
        await on.evaluate(() => document.activeElement.blur());
        await part('downloads-files', on).evaluate((node) => node.scrollIntoView({ block: 'center', behavior: 'instant' }));
        await shoot(on, `fields_${name}_${language}_${theme}`);
        assert.deepEqual(await cutOff(on), []);
        assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), true);
        assert.deepEqual(await on.evaluate(faintText, '[data-table-downloads]'), {});
      }
      const low = await given('paper', small).evaluate((one) => one.offsetHeight);
      assert.ok(low >= 44, `${low}`);
      await leave(page);
    } finally {
      await phone.close();
    }
  }
  assert.deepEqual(errors, []);
});

test('readable in every theme', async () => {
  for (const theme of THEMES) {
    await prefer(page, { language: 'en', theme });
    await openStep();
    await kind('excel_page').check();
    await fold('names').locator('summary').click();
    await page.waitForFunction(() => document.querySelector('[data-downloads-name]'));
    await page.waitForTimeout(300);
    assert.deepEqual(await page.evaluate(faintText, '[data-table-downloads]'), {}, theme);
    if (['neon', 'gothic', 'mono', 'prism'].includes(theme)) await shoot(page, `step_theme_${theme}`);
    await leave();
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(errors, []);
});

test('it works in the first setup, where no record can be the example', async () => {
  await ctx.close();
  await server.stop();
  server = await startServer({ configured: false });
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
  await openWizard(page);
  await page.locator('[data-dlux-wizard-step-target]', { hasText: 'Tables and data' }).click();
  await page.locator('[data-table-columns-system-toggle]').check();
  const title = page.locator(`[data-table-model="${KEY}"] [data-table-select]`);
  await title.click();
  await kind('files_page').check();
  await fold('names').locator('summary').click();
  await tile('names', 'title').click();
  await named('Volume_Scan_[Number]_[Published]_[Title]');
  assert.match(await part('downloads-example').textContent(), /No record here has a file yet/);
  await shoot(page, 'step_first_setup');
  assert.deepEqual(await stored('downloads'), { offer: ['files_page'] });
  assert.deepEqual(await stored('file_names'), { prefix: 'both', text: '', fields: ['number', 'published', 'title'] });
  assert.deepEqual(errors, []);
});
