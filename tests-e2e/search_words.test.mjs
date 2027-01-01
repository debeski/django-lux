// A search with several words in a list: the records with every word, then the heading "Missing one word" and
// which word each record misses; the switch "Words / Exact text"; and the marks over what was found.
// The same search at the top of the page. In both languages, on a phone, in every theme.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { prefer, phoneOf } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const LIST = `${BASE}/e2e-search/?keyword=harbour+press+maps`;
const SHOTS = process.env.E2E_SHOTS;
const shoot = (on, name) => (SHOTS ? on.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ volumes: true, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1100, height: 800 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const rows = (on = page) => on.$$eval('.dlux-table-body > tr', (all) => all.map((row) => (
  row.matches('.dlux-search-group-row') ? `[${row.innerText.trim()}]` : row.cells[0].innerText.replace(/\s+/g, ' ').trim())));

test('the group, its heading and the missing word', async () => {
  await page.goto(LIST, { waitUntil: 'networkidle' });
  assert.deepEqual(await rows(), ['Maps', '[Missing one word]', 'Birds without: maps', 'Stones without: maps']);
  await page.locator('thead a', { hasText: 'number' }).first().click();
  await page.waitForFunction(() => !document.querySelector('.dlux-search-group-row'));
  assert.equal((await rows()).length, 3);
  await page.goto(`${LIST}&dlux_match=exact`, { waitUntil: 'networkidle' });
  assert.equal(await page.locator('.dlux-table-empty-row').count(), 1);
});

test('a phone, both languages', async () => {
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    const phone = await browser.newContext({ viewport: { width: 320, height: 700 }, hasTouch: true, storageState: await ctx.storageState() });
    try {
      const on = await phone.newPage();
      await on.goto(LIST, { waitUntil: 'networkidle' });
      const scroller = on.locator('.dlux-table-scroll');
      const heading = on.locator('.dlux-search-group-row .dlux-search-group');
      await scroller.evaluate((element) => { element.scrollLeft = document.dir === 'rtl' ? -9999 : 9999; });
      const [box, around] = [await heading.boundingBox(), await scroller.boundingBox()];
      assert.ok(box.x >= around.x && box.x + box.width <= around.x + around.width, `${language}: the heading stays in sight`);
      assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), true);
      await heading.scrollIntoViewIfNeeded();
      await shoot(on, `phone_${language}`);
    } finally {
      await phone.close();
    }
  }
  await page.goto(LIST, { waitUntil: 'networkidle' });
  assert.deepEqual(await rows(), ['Maps', '[تنقصها كلمة واحدة]', 'Birds بدون: maps', 'Stones بدون: maps']);
  await shoot(page, 'list_ar');
  await prefer(page, { language: 'en' });
});

test('the heading stays in its place when a column is resized', async () => {
  // From the side where a line begins to the heading.
  const inset = () => page.evaluate(() => {
    const [box, row] = ['.dlux-search-group', '.dlux-search-group-row'].map((one) => document.querySelector(one).getBoundingClientRect());
    return Math.round(document.dir === 'rtl' ? row.right - box.right : box.left - row.left);
  });
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    await page.goto(LIST, { waitUntil: 'networkidle' });
    const before = await inset();
    // The next header covers the other half of the edge.
    const grip = async () => {
      const edge = await page.locator('[data-dlux-table-resize-handle]').first().boundingBox();
      return [language === 'ar' ? edge.x + edge.width - 2 : edge.x + 2, edge.y + 20];
    };
    const [x, y] = await grip();
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + (language === 'ar' ? -60 : 60), y, { steps: 5 });
    await page.mouse.up();
    for (const reload of [false, true]) {
      if (reload) await page.reload({ waitUntil: 'networkidle' });
      await page.locator('.is-dlux-column-resized').waitFor();
      assert.equal(await inset(), before, `${language}, ${reload ? 'after a reload' : 'after the drag'}`);
    }
    await shoot(page, `resized_${language}`);
    await page.mouse.dblclick(...await grip());
  }
  await prefer(page, { language: 'en' });
});

const mode = (on = page) => on.evaluate(() => {
  const button = document.querySelector('[data-dlux-match]');
  const sent = Array.from(document.querySelectorAll('form.dlux-ribbon [name="dlux_match"]'), (input) => input.value);
  return `${button.querySelector('[data-match]:not([hidden])').textContent.trim()} ${sent}`;
});
const inAddress = (on = page) => new URL(on.url()).searchParams.get('dlux_match');
/** What the page marks, in the order of the rows. */
const marked = (on = page) => on.evaluate(() => Array.from(CSS.highlights.get('dlux-search') || [])
  .map((range) => range.startContainer.data.slice(range.startOffset, range.endOffset)).sort());
const stored = (on = page) => on.evaluate(async () => JSON.parse(new DOMParser().parseFromString(
  await (await fetch(location.pathname)).text(), 'text/html').getElementById('user-prefs-data').textContent).search_match || '');
const PLAIN = `${BASE}/e2e-search/`;

test('the switch: mouse and keyboard, remembered for the person, a link says it itself', async () => {
  await page.goto(LIST, { waitUntil: 'networkidle' });
  await page.evaluate(() => { window.sameDocument = true; });
  assert.equal(await mode(), 'Words words');
  const button = page.locator('[data-dlux-match]');
  assert.equal(await page.getByRole('button', { name: 'Words. Press to search for the exact text.', exact: true }).count(), 1);
  assert.equal(await page.locator('.dlux-search-line').innerText(), '1 with all the words, 2 missing one word.');

  await button.click();
  await page.waitForURL(/dlux_match=exact/);
  await page.locator('.dlux-table-empty-row').waitFor();
  assert.equal(await mode(), 'Exact text exact');
  assert.equal(await page.getByRole('button', { name: 'Exact text. Press to search for each word by itself.', exact: true }).count(), 1);
  assert.equal(await page.locator('.dlux-search-line').innerText(), 'Searched for the exact text.');
  await page.waitForFunction(() => document.activeElement.matches('[data-dlux-match]'));

  // Enter in the search box searches, and changes nothing.
  await page.fill('#id_keyword', 'harbour press');
  await page.press('#id_keyword', 'Enter');
  await page.waitForURL(/harbour\+press&/);
  assert.equal(inAddress(), 'exact');
  await page.waitForFunction(() => document.querySelectorAll('.dlux-table-body > tr').length === 3);

  // A page without the word in its address goes by the last choice; a link that has it counts for that page only.
  await page.goto(`${PLAIN}?keyword=harbour+press+maps`, { waitUntil: 'networkidle' });
  assert.equal(await mode(), 'Exact text exact');
  await page.goto(`${LIST}&dlux_match=words`, { waitUntil: 'networkidle' });
  assert.equal(await mode(), 'Words words');
  assert.equal(await stored(), 'exact');

  // Nothing typed: nothing is asked again, and the next search is of the new kind.
  await page.goto(PLAIN, { waitUntil: 'networkidle' });
  await button.focus();
  await page.keyboard.press('Space');
  await page.waitForTimeout(300);
  assert.equal(page.url(), PLAIN);
  assert.equal(await mode(), 'Words words');
  assert.equal(await stored(), 'words');
  await page.fill('#id_keyword', 'maps harbour');
  await page.press('#id_keyword', 'Enter');
  await page.waitForURL(/dlux_match=words/);
  await page.waitForFunction(() => document.querySelectorAll('.dlux-table-body > tr').length === 1);
  // The links of this page carry the old choice. They get the new one, and nothing is asked again.
  await page.goto(`${PLAIN}?dlux_match=words`, { waitUntil: 'networkidle' });
  const asked = [];
  const note = (request) => asked.push(request.url());
  page.on('request', note);
  await button.click();
  await page.waitForURL(/dlux_match=exact/);
  assert.equal(await page.locator('a[href*="dlux_match=words"]').count(), 0);
  assert.ok(await page.locator('.dlux-table-shell a[href*="dlux_match=exact"]').count() > 0);
  await page.waitForTimeout(200);
  page.off('request', note);
  assert.deepEqual(asked.filter((url) => url.includes('/e2e-search/')), []);
  assert.equal(await page.locator('.dlux-filter-clear').count(), 0);
  await prefer(page, { search_match: 'words' });
  assert.deepEqual(errors, []);
});

test('the switch on a phone: an icon for a finger', async () => {
  for (const [language, exact, name] of [['en', 'Exact text', 'Words. Press'], ['ar', 'نص مطابق', 'كلمات. اضغط']]) {
    await prefer(page, { language, search_match: 'words' });
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      const button = on.locator('[data-dlux-match]');
      for (const width of [320, 390]) {
        await on.setViewportSize({ width, height: 700 });
        await on.goto(LIST, { waitUntil: 'networkidle' });
        // Beside Clear, in its place while the field has the focus.
        const inSight = () => on.evaluate(() => [getComputedStyle(document.querySelector('[data-dlux-match]')).opacity === '1', document.querySelector('.dlux-filter-clear').checkVisibility({ visibilityProperty: true })]);
        assert.deepEqual(await inSight(), [false, true]);
        await on.locator('#id_keyword').focus();
        assert.deepEqual(await inSight(), [true, false]);
        const [box, field] = [await button.boundingBox(), await on.locator('#id_keyword').boundingBox()];
        const answers = await button.evaluate((one) => {
          const { x, y, width: wide, height } = one.getBoundingClientRect();
          return Array.from({ length: 80 }, (_, at) => y + height / 2 - 40 + at).filter((line) => one.contains(document.elementFromPoint(x + wide / 2, line))).length;
        });
        assert.ok(box.width >= 30 && answers >= 43, `${width}: ${box.width} wide, answers on ${answers}`);
        const text = await on.locator('#id_keyword').evaluate((one) => one.clientWidth - parseFloat(getComputedStyle(one).paddingLeft) - parseFloat(getComputedStyle(one).paddingRight));
        assert.ok(text >= 55, `${width}: the field keeps ${text} for its text`);
        assert.ok(Math.abs(box.y - field.y) < 4 && (language === 'ar' ? box.x + box.width <= field.x + field.width - text : box.x >= field.x + text), `${width}: after the text`);
        // Nothing to choose while nothing is searched for: the empty field keeps its room.
        await on.locator('#id_keyword').fill('');
        await on.evaluate(() => document.activeElement.blur());
        assert.equal(await button.isVisible(), false);
        await on.locator('#id_keyword').focus();
        assert.equal(await button.isVisible(), true);
        await on.locator('#id_keyword').fill('harbour press maps');
        assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), true);
        assert.equal(await on.getByRole('button', { name }).count(), 1);
      }
      await shoot(on, `switch_phone_${language}`);
      // The keyboard finds it where it is not drawn, and draws it.
      await on.evaluate(() => document.activeElement.blur());
      await on.locator('.dlux-filter-clear').focus();
      await on.keyboard.press('Shift+Tab');
      assert.equal(await on.evaluate(() => document.activeElement.matches('.dlux-filter-submit')), true);
      await on.keyboard.press('Shift+Tab');
      assert.deepEqual(await button.evaluate((one) => [one === document.activeElement, getComputedStyle(one).opacity]), [true, '1']);
      await button.tap();
      await on.waitForURL(/dlux_match=exact/);
      await on.locator('.dlux-table-empty-row').waitFor();
    } finally {
      await phone.close();
    }
  }
  await prefer(page, { language: 'en', search_match: 'words' });
});

test('on a phone the search has the line to itself while somebody types, and gives it back', async () => {
  for (const [language, label] of [['en', 'Register letter'], ['ar', 'مستند جديد']]) {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      const field = on.locator('#id_keyword');
      const room = () => field.evaluate((one) => one.clientWidth - parseFloat(getComputedStyle(one).paddingLeft) - parseFloat(getComputedStyle(one).paddingRight));
      const height = () => on.locator('.dlux-ribbon-header').evaluate((one) => one.offsetHeight);
      const beside = () => on.locator('.dlux-ribbon-filters, .dlux-ribbon-main').evaluateAll((all) => all.filter((one) => one.checkVisibility()).length);
      const grown = () => on.locator('.dlux-ribbon-header.is-searching').count();
      for (const width of [320, 390]) {
        await on.setViewportSize({ width, height: 700 });
        await on.goto(`${BASE}/e2e-search/?action=${encodeURIComponent(label)}`, { waitUntil: 'networkidle' });
        const rest = [await height(), await beside()];
        await field.tap();
        await on.keyboard.type('harbour');
        await on.waitForTimeout(200);
        const typing = await room();
        assert.ok(typing >= width - 140, `${language} ${width}: ${typing} for the text`);
        assert.deepEqual([await height(), await beside(), await on.locator('[data-dlux-match]').isVisible()], [rest[0], 0, true]);
        assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
        // The keyboard: the switch belongs to the field, after it the other buttons are there again and can be reached.
        await on.keyboard.press('Tab');
        assert.deepEqual([await grown(), await on.evaluate(() => document.activeElement.matches('[data-dlux-match]'))], [1, true]);
        await on.keyboard.press('Tab');
        await on.locator('.dlux-ribbon-header:not(.is-searching)').waitFor();
        await on.keyboard.press('Tab');
        assert.equal(await on.evaluate(() => document.activeElement.matches('.dlux-ribbon-filters, .dlux-ribbon-main, [data-dlux-ribbon-more]')), true);
        assert.deepEqual([await height(), await beside()], rest);
        // A press beside it ends it too.
        await field.tap();
        assert.equal(await grown(), 1);
        await on.locator('.dlux-table-body td').first().tap();
        await on.locator('.dlux-ribbon-header:not(.is-searching)').waitFor();
        // Search answers although its press takes the focus from the field.
        await field.tap();
        await on.evaluate(() => document.querySelector('.dlux-filter-submit').addEventListener('pointerdown', () => document.activeElement.blur()));
        await Promise.all([on.waitForURL(/keyword=harbour/), on.locator('.dlux-filter-submit').tap()]);
        await on.locator('.dlux-filter-clear').waitFor();
        await on.waitForTimeout(100);
        const found = await height();
        // Only Clear stands in the field then, so the main button is where it was; the search is back with the focus.
        assert.deepEqual([found, await beside(), await on.locator('.dlux-filter-submit').isVisible()], [...rest, false], `${language} ${width}`);
        assert.ok(await room() >= 25, `${language} ${width}: ${await room()} at rest`);
        await field.tap();
        assert.equal(await on.locator('.dlux-filter-submit').isVisible(), true);
        await on.waitForTimeout(200);
        assert.ok(await room() >= width - 150 && await height() === found, `${language} ${width}: ${await room()} after the search`);
        await on.evaluate(() => document.activeElement.blur());
        await on.locator('.dlux-ribbon-header:not(.is-searching)').waitFor();
        // Enter sends it, the keyboard of the phone goes and the buttons are there again.
        await field.tap();
        await field.fill('maps');
        await Promise.all([on.waitForURL(/keyword=maps/), on.keyboard.press('Enter')]);
        await on.locator('.dlux-ribbon-header:not(.is-searching) .dlux-filter-clear').waitFor();
        assert.deepEqual([await on.evaluate(() => document.activeElement.matches('input')), await beside(), await height()], [false, rest[1], rest[0]]);
        await Promise.all([on.waitForURL((address) => !/keyword=maps/.test(address.href)), on.locator('.dlux-filter-clear').tap()]);
      }
      // A field that is wide enough stays as it is, and so does one that is no longer on a phone.
      await on.setViewportSize({ width: 700, height: 700 });
      await on.reload({ waitUntil: 'networkidle' });
      await field.focus();
      assert.equal(await grown(), 0);
      await on.setViewportSize({ width: 320, height: 700 });
      await on.reload({ waitUntil: 'networkidle' });
      await field.focus();
      assert.equal(await grown(), 1);
      await on.setViewportSize({ width: 1000, height: 700 });
      await on.locator('.dlux-ribbon-header:not(.is-searching)').waitFor();
      assert.equal(await on.locator('[data-dlux-steps-aside]').count(), 0);
    } finally {
      await phone.close();
    }
  }
  await prefer(page, { language: 'en' });
});

test('what is typed while the answer is on its way stays', async () => {
  const slow = async (route) => {
    await new Promise((go) => { setTimeout(go, 700); });
    await route.continue();
  };
  await page.goto(LIST, { waitUntil: 'networkidle' });
  await page.route('**/e2e-search/?*', slow);
  await page.locator('[data-dlux-match]').click();
  await page.locator('#id_keyword').click();
  await page.keyboard.press('End');
  await page.keyboard.type(' tides');
  await page.waitForURL(/dlux_match=exact/);
  await page.locator('.dlux-table-empty-row').waitFor();
  assert.equal(await page.inputValue('#id_keyword'), 'harbour press maps tides');
  assert.equal(await mode(), 'Exact text exact');
  // The same for a list that is chosen from.
  await page.selectOption('#id_year', '2026');
  await page.fill('#id_keyword', 'winds');
  await page.waitForURL(/year=2026/);
  await page.waitForFunction(() => document.querySelector('#id_year').value === '2026');
  assert.equal(await page.inputValue('#id_keyword'), 'winds');
  await page.unroute('**/e2e-search/?*', slow);
  await prefer(page, { search_match: 'words' });
  assert.deepEqual(errors, []);
});

test('somebody who stays on the page with unsaved work sees again what the page shows', async () => {
  // As a script with unsaved work does it (docs/developer-guide.md), once it was answered with "Go back".
  const stays = () => document.addEventListener('dlux:page-leave', (event) => {
    if (!window.e2eStay) return;
    const { stay } = event.detail.hold();
    window.setTimeout(stay, 50);
  });
  const phone = await phoneOf(browser, ctx);
  await page.goto(LIST, { waitUntil: 'networkidle' });
  try {
    for (const [on, address] of [[page, LIST], [await phone.newPage(), LIST]]) {
      await on.goto(address, { waitUntil: 'networkidle' });
      if (on !== page) await on.locator('[data-dlux-ribbon-filters]').tap();
      await on.evaluate(stays);
      await on.evaluate(() => { window.e2eStay = true; });
      const before = on.url();
      await on.selectOption('#id_year', '2026');
      await on.waitForFunction(() => document.querySelector('#id_year').value === '');
      if (on !== page) await on.locator('#id_keyword').focus(); // Clear stands in its place otherwise.
      await on.locator('[data-dlux-match]').click();
      await on.waitForFunction(() => document.querySelector('[data-dlux-match]').dataset.dluxMatch === 'words');
      await on.waitForTimeout(200);
      assert.equal(on.url(), before);
      assert.equal(await on.locator('input[name="dlux_match"]').first().inputValue(), 'words');
      // The same choice can be made again, and goes through now.
      await on.evaluate(() => { window.e2eStay = false; });
      await on.selectOption('#id_year', '2026');
      await on.waitForURL(/year=2026/);
      await on.waitForFunction(() => document.querySelector('#id_year').value === '2026');
    }
    // A filter form without a ribbon (forms/js/filter_form.js).
    await page.goto(`${BASE}/e2e-own-filter/?keyword=maps`, { waitUntil: 'networkidle' });
    await page.evaluate(stays);
    await page.evaluate(() => { window.e2eStay = true; });
    await page.fill('#id_keyword', 'maps and');
    await page.selectOption('#id_year', '2026');
    await page.waitForFunction(() => document.querySelector('#id_year').value === '');
    assert.deepEqual([new URL(page.url()).search, await page.inputValue('#id_keyword')], ['?keyword=maps', 'maps and']);
    await page.evaluate(() => { window.e2eStay = false; });
    await page.selectOption('#id_year', '2026');
    await page.waitForURL(/year=2026/);
    await page.evaluate(() => { window.e2eStay = true; });
    await page.selectOption('#id_year', '');
    await page.waitForFunction(() => document.querySelector('#id_year').value === '2026');
  } finally {
    await phone.close();
    await prefer(page, { search_match: 'words' });
  }
  assert.deepEqual(errors, []);
});

test('an exact search that finds nothing says so, with a way to the words', async () => {
  for (const [language, line, none, way] of [
    ['en', 'Searched for the exact text.', 'Nothing was found for this exact text.', 'Search for the words'],
    ['ar', 'جرى البحث عن النص المطابق.', 'لم يُعثر على شيء لهذا النص المطابق.', 'البحث عن الكلمات']]) {
    await prefer(page, { language, search_match: 'exact' });
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      await on.goto(LIST, { waitUntil: 'networkidle' });
      assert.match(await on.locator('.dlux-table-empty-state').innerText(), new RegExp(`${none}\\s+${way}`));
      await shoot(on, `none_${language}`);
      assert.equal(await on.locator('.dlux-search-line').innerText(), line);
      await on.getByRole('link', { name: way }).tap();
      await on.waitForURL(/dlux_match=words/);
      await on.locator('.dlux-search-group-row').waitFor();
      assert.equal(await stored(on), 'words', 'for the next search too');
    } finally {
      await phone.close();
    }
  }
  await prefer(page, { language: 'en', search_match: 'words' });
});

test('a page that loads anew gives the focus back to the switch, for the keyboard', async () => {
  const loaded = `${PLAIN}loaded/?keyword=harbour+press`;
  await page.goto(loaded, { waitUntil: 'networkidle' });
  await page.locator('[data-dlux-match]').focus();
  await Promise.all([page.waitForURL(/dlux_match=exact/, { waitUntil: 'load' }), page.keyboard.press('Enter')]);
  await page.waitForFunction(() => document.activeElement.matches('[data-dlux-match]'));
  await page.reload({ waitUntil: 'networkidle' });
  assert.equal(await page.evaluate(() => document.activeElement === document.body), true, 'once');
  await prefer(page, { search_match: 'words' });
  assert.deepEqual(errors, []);
});

test('the search keeps room for its text beside other filters, with large text too', async () => {
  const large = await browser.newContext({ storageState: await ctx.storageState() });
  await large.addInitScript(() => localStorage.setItem('accessibilityMode', JSON.stringify(['large-text'])));
  const normal = await browser.newContext({ storageState: await ctx.storageState() });
  try {
    for (const language of ['en', 'ar']) {
      await prefer(page, { language });
      for (const [context, size, addresses] of [[large, 'large', [LIST, `${LIST}&ribbon_layout=compact`, `${BASE}/sys/logs/`]],
        [normal, 'normal', [LIST, `${LIST}&ribbon_layout=compact`]]]) {
        const on = await context.newPage();
        for (const width of [768, 800, 1100, 1400]) {
          await on.setViewportSize({ width, height: 800 });
          for (const address of addresses) {
            await on.goto(address, { waitUntil: 'networkidle' });
            const seen = await on.evaluate(() => {
              const [button] = document.querySelectorAll('[data-dlux-match]');
              const field = button.closest('.dlux-search-field').querySelector('input:not([type="hidden"])');
              const box = field.getBoundingClientRect();
              const row = Array.from(button.closest('.row').children, (one) => one.getBoundingClientRect());
              const line = button.closest('.row').getBoundingClientRect();
              const own = button.getBoundingClientRect();
              const zoom = document.documentElement.classList.contains('accessibility-large-text') ? 1.5 : 1;
              return {
                large: zoom > 1,
                width: box.width / zoom,
                hit: document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2) === field,
                apart: Array.from(button.closest('.row').querySelectorAll('input:not([type="hidden"]), select, a, .btn'))
                  .every((other) => {
                    const its = other.getBoundingClientRect();
                    return !its.width || its.right <= own.left + 1 || its.left >= own.right - 1 || its.bottom <= own.top + 1 || its.top >= own.bottom - 1;
                  }),
                // What went to the next line stands at its end, as buttons do everywhere.
                atEnd: document.dir === 'rtl' ? Math.min(...row.filter((one) => one.bottom === row.at(-1).bottom).map((one) => one.left)) - line.left < 12 * zoom
                  : line.right - Math.max(...row.filter((one) => one.bottom === row.at(-1).bottom).map((one) => one.right)) < 12 * zoom,
                inside: row.every((one) => one.left >= -1 && one.right <= window.innerWidth + 1),
              };
            });
            const where = `${size} ${language} ${width} ${address.replace(BASE, '')}`;
            assert.equal(seen.large, size === 'large', where);
            assert.ok(seen.width >= 120, `${where}: ${seen.width}`);
            assert.ok(seen.hit && seen.apart && seen.inside && seen.atEnd, `${where}: ${JSON.stringify(seen)}`);
          }
          await shoot(on, `room_${size}_${language}_${width}`);
        }
        await on.close();
      }
    }
  } finally {
    await large.close();
    await normal.close();
  }
  await prefer(page, { language: 'en' });
});

test('the marks show in high contrast and on a badge', async () => {
  const strong = await browser.newContext({ storageState: await ctx.storageState(), viewport: { width: 1100, height: 800 } });
  await strong.addInitScript(() => localStorage.setItem('accessibilityMode', JSON.stringify(['high-contrast'])));
  try {
    const on = await strong.newPage();
    for (const theme of THEMES) {
      await prefer(page, { theme });
      await on.goto(`${LIST}&badges=1`, { waitUntil: 'networkidle' });
      await on.waitForFunction(() => CSS.highlights.get('dlux-search')?.size && CSS.highlights.get('dlux-search-filled')?.size);
      const drawn = await on.evaluate(() => ['dlux-search', 'dlux-search-filled'].map((name) => {
        const { startContainer } = Array.from(CSS.highlights.get(name))[0];
        const style = getComputedStyle(startContainer.parentElement, `::highlight(${name})`);
        return [style.color, style.backgroundColor].sort().join();
      }));
      assert.deepEqual(drawn, Array(2).fill('rgb(0, 0, 0),rgb(255, 255, 255)'), theme);
      await shoot(on, `contrast_${theme}`);
    }
    await prefer(page, { theme: 'light' });
    await page.goto(`${LIST}&badges=1`, { waitUntil: 'networkidle' });
    await page.waitForFunction(() => CSS.highlights.get('dlux-search-filled')?.size);
    assert.equal(await page.evaluate(() => Array.from(CSS.highlights.get('dlux-search-filled'))
      .every((range) => range.startContainer.parentElement.matches('.badge'))), true);
    assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.dlux-table-body .badge'),
      '::highlight(dlux-search-filled)').textDecorationLine), 'underline');
    await shoot(page, 'badge');
  } finally {
    await strong.close();
  }
  assert.deepEqual(errors, []);
});

test('what was found is marked, and nothing else', async () => {
  await page.goto(LIST, { waitUntil: 'networkidle' });
  await page.waitForFunction(() => CSS.highlights.get('dlux-search')?.size);
  // Three presses, the title once; not the word after "without:".
  assert.deepEqual(await marked(), ['Harbour', 'Harbour', 'Harbour', 'Maps', 'Press', 'Press', 'Press']);
  assert.equal(await page.locator('.dlux-table-body mark').count(), 0);

  // The search does not read the column with the number, so that is no place where the missing 1 stands.
  await page.goto(`${PLAIN}?keyword=harbour+press+1`, { waitUntil: 'networkidle' });
  await page.waitForFunction(() => CSS.highlights.get('dlux-search')?.size);
  assert.equal((await rows())[1], 'Maps without: 1');
  assert.deepEqual([...new Set(await marked())], ['Harbour', 'Press']);

  // Another answer in the same document has its own marks.
  await page.evaluate(() => { window.sameDocument = true; });
  await page.fill('#id_keyword', 'TIDES');
  await page.press('#id_keyword', 'Enter');
  await page.waitForURL(/TIDES/);
  await page.waitForFunction(() => CSS.highlights.get('dlux-search').size === 1);
  assert.deepEqual(await marked(), ['Tides']);
  assert.equal(await page.evaluate(() => window.sameDocument), true);
  await page.goto(`${PLAIN}?keyword=harbour+press&dlux_match=exact`, { waitUntil: 'networkidle' });
  await page.waitForFunction(() => CSS.highlights.get('dlux-search')?.size);
  assert.deepEqual(await marked(), ['Harbour Press', 'Harbour Press', 'Harbour Press']);

  // Rows that a script draws again.
  await page.evaluate(() => { document.querySelector('.dlux-table-body td').textContent = 'A harbour (press) and harbour press'; });
  await page.waitForFunction(() => CSS.highlights.get('dlux-search').size === 4);
  await page.goto(PLAIN, { waitUntil: 'networkidle' });
  assert.deepEqual(await marked(), []);
  assert.deepEqual(errors, []);
});

// The search at the top of the page
const PLAIN_PAGE = `${BASE}/accounts/profile/`;
const box = (on = page) => on.locator('[data-global-search-input]');
const topSwitch = (on = page) => on.locator('[data-global-search-match]');
const answerOf = (on = page) => on.$$eval('[data-global-search-list] > *', (all) => all.map((one) => (
  one.matches('.dlux-global-search__group') ? `[${one.textContent}]` : one.innerText.replace(/\s+/g, ' ').trim())));
/** Type a text and wait for its own answer. */
async function look(text, on = page) {
  const [answer] = await Promise.all([
    on.waitForResponse((response) => new URL(response.url()).searchParams.get('q') === text),
    box(on).fill(text),
  ]);
  await answer.finished();
  await on.locator('[data-global-search-list] > *').first().waitFor();
  return answer.json();
}

/** Press the switch at the top and wait until the choice is stored. */
const pressTop = (on = page) => Promise.all([
  on.waitForResponse((response) => response.url().includes('/preferences/update/')),
  topSwitch(on).click(),
]);

test('at the top: words, the group behind, and the same switch', async () => {
  await page.goto(PLAIN_PAGE, { waitUntil: 'networkidle' });
  await page.keyboard.press('Control+k');
  assert.equal((await look('press north')).match, 'words');
  // The press, and the volumes that are linked to it.
  assert.deepEqual((await answerOf()).sort(), ['North Press Press', 'Tides Volume', 'Winds Volume', '[Data]']);
  await look('tides north press');
  assert.deepEqual((await answerOf()).slice(0, 3), ['[Data]', 'Tides Volume', '[Missing one word]']);
  assert.deepEqual((await answerOf()).slice(3).sort(), ['North Press Press without: tides', 'Winds Volume without: tides']);
  await shoot(page, 'top_linked');
  await look('north zebra press');
  assert.deepEqual((await answerOf()).sort(), ['North Press Press without: zebra', 'Tides Volume without: zebra', 'Winds Volume without: zebra', '[Missing one word]']);
  await look('log activity');
  assert.ok((await answerOf()).some((one) => one.startsWith('Activity')), String(await answerOf()));

  // The list box holds nothing but its options, and arrows go through both groups.
  assert.equal(await page.locator('[role="listbox"] button').count(), 0);
  await look('north zebra press');
  await box().press('ArrowDown');
  assert.equal(await box().getAttribute('aria-activedescendant'), 'dlux-search-item-0');

  // The switch asks again at once, keeps the focus, and is stored.
  assert.equal(await page.getByRole('button', { name: 'Words. Press to search for the exact text.', exact: true }).count(), 1);
  await pressTop();
  await page.locator('.dlux-global-search__empty').waitFor();
  assert.equal(await topSwitch().innerText(), 'Exact text');
  assert.equal(await topSwitch().getAttribute('aria-label'), 'Exact text. Press to search for each word by itself.');
  assert.equal(await page.evaluate(() => document.activeElement.matches('[data-global-search-match]')), true);
  assert.equal(await stored(), 'exact');
  assert.equal((await look('press north')).match, 'exact');
  await page.goto(PLAIN, { waitUntil: 'networkidle' });
  assert.equal(await mode(), 'Exact text exact', 'the lists know it too');
  await page.keyboard.press('Control+k');
  await look('press north');
  await topSwitch().focus();
  await page.keyboard.press('Space');
  await page.waitForFunction(() => document.querySelector('[data-search-item]'));
  assert.equal(await stored(), 'words');
  assert.equal(await mode(), 'Words words', 'a list without a search follows at once');
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('[data-global-search-results]').isVisible(), false);
  assert.equal(await page.evaluate(() => document.activeElement.matches('[data-global-search-input]')), true);

  // The other way round, and the list of a link keeps what the link says.
  const kept = page.waitForResponse(/preferences/);
  await page.locator('[data-dlux-match]').click();
  await kept;
  assert.equal(await topSwitch().getAttribute('data-global-search-match'), 'exact');
  await page.goto(`${LIST}&dlux_match=words`, { waitUntil: 'networkidle' });
  assert.equal(await topSwitch().getAttribute('data-global-search-match'), 'exact');
  await page.keyboard.press('Control+k');
  await look('press north');
  await pressTop();
  assert.equal(await mode(), 'Words words');
  await pressTop();
  assert.equal(await mode(), 'Words words');
  await prefer(page, { search_match: 'words' });
  assert.deepEqual(errors, []);
});

test('at the top on a phone, both languages, and what a limit says', async () => {
  for (const [language, near, note] of [['en', 'without: zebra', 'Only the first 10 words count.'], ['ar', 'بدون: zebra', 'تُحتسب أول 10 كلمات فقط.']]) {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    try {
      const on = await phone.newPage();
      for (const width of [320, 390]) {
        await on.setViewportSize({ width, height: 700 });
        await on.goto(PLAIN_PAGE, { waitUntil: 'networkidle' });
        await on.locator('[data-dlux-titlebar-rail-toggle]').tap();
        await on.locator('[data-global-search-toggle]').tap();
        await look('north zebra press', on);
        assert.match((await answerOf(on))[1], new RegExp(`${near}$`));
        const [drawn, around] = [await topSwitch(on).boundingBox(), await on.locator('[data-global-search-results]').boundingBox()];
        assert.ok(drawn.height >= 44 && drawn.width >= 44, `${width}: ${drawn.width} x ${drawn.height}`);
        assert.ok(around.x >= 0 && around.x + around.width <= width && around.y + around.height <= 700, `${width}: inside the screen`);
        assert.ok(drawn.y > (await on.locator('[data-search-item]').last().boundingBox()).y, `${width}: the last line`);
        await shoot(on, `top_phone_${language}_${width}`);
        await look(Array.from({ length: 11 }, (_, at) => `press${at}`).join(' '), on);
        assert.equal(await on.locator('[data-global-search-note]').innerText(), note);
        await look('user', on);
        // A long answer scrolls above the last line.
        const [last, answers] = [await topSwitch(on).boundingBox(), await on.locator('[data-global-search-list]').boundingBox()];
        assert.ok(last.y >= answers.y + answers.height - 1 && last.y + last.height <= 700, `${width}: the switch stays in sight`);
        await on.setViewportSize({ width, height: 480 });
        await on.waitForFunction(() => document.querySelector('[data-global-search-match]').getBoundingClientRect().bottom <= 480);
        await on.setViewportSize({ width, height: 700 });
        const asked = on.waitForResponse((response) => new URL(response.url()).searchParams.get('match') === 'exact');
        await pressTop(on);
        await asked;
        await pressTop(on);
      }
    } finally {
      await phone.close();
    }
  }
  await prefer(page, { language: 'en', search_match: 'words' });
});

test('at the top with large text: a long answer ends inside the screen, and all of it can be reached', async () => {
  // The second is so low that not even one result has room above the last line.
  for (const [width, height, phone] of [[390, 780, true], [640, 360, true], [1280, 420, false]]) {
    const large = await browser.newContext({
      viewport: { width, height }, hasTouch: phone, isMobile: phone, storageState: await ctx.storageState(),
    });
    await large.addInitScript(() => localStorage.setItem('accessibilityMode', JSON.stringify(['large-text'])));
    try {
      const on = await large.newPage();
      await on.goto(PLAIN_PAGE, { waitUntil: 'networkidle' });
      if (phone) await on.locator('[data-dlux-titlebar-rail-toggle]').tap();
      await on.locator('[data-global-search-toggle]').click();
      await look('user', on);
      await on.locator('[data-search-item]').last().waitFor();
      await shoot(on, `top_large_${width}`);
      const [zoomed, end] = await on.locator('[data-global-search-results]').evaluate((box) => {
        const drawn = box.getBoundingClientRect();
        return [drawn.width / box.offsetWidth, drawn.bottom];
      });
      assert.equal(Math.round(zoomed * 10), 15, `${width}: large text is on`);
      assert.ok(end <= height - 7, `${width}: ends at ${end} of ${height}`);
      // The list scrolls first, then the box around it where it has to.
      await on.locator('[data-global-search-list]').hover({ position: { x: 200, y: 10 } });
      const lastTwo = () => on.$$eval('[data-search-item], [data-global-search-match]', (all) => (
        Math.max(...all.slice(-2).map((one) => one.getBoundingClientRect().bottom))));
      for (let turns = 0; turns < 6 && await lastTwo() > end; turns += 1) {
        await on.mouse.wheel(0, 5000);
        await on.waitForTimeout(300);
      }
      assert.ok(await lastTwo() <= end, `${width}: the last result and the last line can be scrolled to`);
    } finally {
      await large.close();
    }
  }
});

test('readable in every theme', async () => {
  const faint = {};
  for (const theme of THEMES) {
    await prefer(page, { theme });
    await page.goto(LIST, { waitUntil: 'networkidle' });
    const found = await page.evaluate(faintText, '.dlux-table-body');
    Object.assign(found, await page.evaluate(faintText, '.dlux-ribbon-filter'));
    // The marks are painted, not in the markup: judge the same colour under the same text.
    await page.evaluate(() => {
      const range = Array.from(CSS.highlights.get('dlux-search'))[0];
      const colour = getComputedStyle(range.startContainer.parentElement, '::highlight(dlux-search)').backgroundColor;
      document.querySelectorAll('.dlux-table-body > tr:not(.dlux-search-group-row) > td').forEach((cell) => {
        const mark = document.createElement('span');
        mark.className = 'e2e-mark';
        mark.style.backgroundColor = colour;
        mark.append(...cell.childNodes);
        cell.append(mark);
      });
    });
    assert.notEqual(await page.evaluate(() => getComputedStyle(document.querySelector('.e2e-mark')).backgroundColor), 'rgba(0, 0, 0, 0)');
    Object.assign(found, await page.evaluate(faintText, '.dlux-table-body'));
    await shoot(page, `theme_${theme}`);
    await page.keyboard.press('Control+k');
    await look('north zebra press');
    Object.assign(found, await page.evaluate(faintText, '[data-global-search-results]'));
    await shoot(page, `top_${theme}`);
    if (Object.keys(found).length) faint[theme] = found;
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(faint, {});
  assert.deepEqual(errors, []);
});
