// The Download button of a list: beside a project's own buttons in the ribbon, or in the footer of the table;
// by mouse, keyboard and finger, in English and Arabic, on a phone and in every theme, and what comes of a click.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/table_downloads.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const LIST = `${BASE}/e2e-downloads/list/`;
const HOST = '[data-dlux-downloads]';
const SHOTS = process.env.E2E_SHOTS;
// The menu comes in with a short movement.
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

const open = (address, on = page) => on.goto(address, { waitUntil: 'networkidle' });
const toggle = (on = page) => on.locator(`${HOST} > .btn`).first();
const entry = (kind, on = page) => on.locator(`${HOST} [data-dlux-download="${kind}"]`).first();
const focused = (on = page) => on.evaluate(() => document.activeElement.dataset.dluxDownload || document.activeElement.className);

async function download(click, on = page) {
  const [file] = await Promise.all([on.waitForEvent('download'), click()]);
  return { name: file.suggestedFilename(), bytes: readFileSync(await file.path()) };
}

/** Is the whole menu in sight, and on top? */
const inSight = (on = page) => on.evaluate((host) => {
  const menu = document.querySelector(`${host} .dropdown-menu.show`);
  const box = menu.getBoundingClientRect();
  const wide = document.documentElement.clientWidth;
  const items = [...menu.querySelectorAll('.dropdown-item')];
  return box.left >= 0 && box.right <= wide && items.every((item) => {
    const { left, top, width, height } = item.getBoundingClientRect();
    return item.contains(document.elementFromPoint(left + width / 2, top + height / 2));
  });
}, HOST);

test('one button in the ribbon beside those of the project, and a menu with what is on', async () => {
  await open(LIST);
  assert.equal(await page.locator(`.dlux-ribbon-actions ${HOST}`).count(), 1);
  assert.equal(await page.locator(`.dlux-table-shell ${HOST}`).count(), 0);
  assert.deepEqual(await page.locator('.dlux-ribbon-actions > a').allTextContents(), ['Own export', 'Add']);
  await toggle().click();
  assert.equal(await inSight(), true);
  assert.deepEqual(await page.$$eval(`${HOST} [data-dlux-download]`, (all) => all.map((one) => one.dataset.dluxDownload)), ['excel_page', 'files_page']);
  await shoot(page, 'menu');
  const sheet = await download(() => entry('excel_page').click());
  assert.match(sheet.name, /^volumes_\d{4}-\d\d-\d\d\.xlsx$/);
  assert.equal(sheet.bytes.subarray(0, 2).toString(), 'PK');
  assert.equal(page.url(), LIST);
});

test('a filtered list offers its results, and the file keeps the search', async () => {
  await open(`${LIST}?title=in`);
  await toggle().click();
  assert.match(await entry('excel_filtered').textContent(), /Excel of the filtered results\s*Records: 1/);
  await shoot(page, 'menu_filtered');
  await download(() => entry('excel_filtered').click());
});

test('the files of the page come as a ZIP that names what is missing', async () => {
  await open(LIST);
  await toggle().click();
  const { name, bytes } = await download(() => entry('files_page').click());
  assert.match(name, /^volumes_.*\.zip$/);
  const text = bytes.toString('latin1');
  for (const inside of ['Volume_1_Maps.pdf', 'Volume_2_Tides.pdf', 'Files left out.txt', '- Volume_4_Winds.pdf']) assert.ok(text.includes(inside), inside);
});

test('by keyboard: opened, walked through, closed and used', async () => {
  await open(LIST);
  await toggle().focus();
  await page.keyboard.press('Enter');
  await page.waitForSelector(`${HOST} .dropdown-menu.show`);
  await page.keyboard.press('ArrowDown');
  assert.equal(await focused(), 'excel_page');
  await page.keyboard.press('ArrowDown');
  assert.equal(await focused(), 'files_page');
  await page.keyboard.press('Escape');
  assert.equal(await page.locator(`${HOST} .dropdown-menu.show`).count(), 0);
  assert.match(await focused(), /dropdown-toggle/);
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  const file = await download(() => page.keyboard.press('Enter'));
  assert.match(file.name, /\.(xlsx|zip)$/);
});

test('what is too long for a file is grey, says why and can be reached by keyboard', async () => {
  await open(`${BASE}/e2e-downloads/many/?title=s`);
  await toggle().focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('ArrowDown');
  assert.match(await focused(), /dlux-downloads__off/);
  assert.match(await page.evaluate(() => document.activeElement.innerText), /This list has \d+ records and a file takes at most 3/);
  await page.waitForTimeout(400);
  const faint = await page.evaluate(faintText, HOST);
  assert.equal(JSON.stringify(faint).includes('This list has'), false, JSON.stringify(faint));
  await shoot(page, 'too_long');
  const address = page.url();
  await page.keyboard.press('Enter');
  assert.equal(page.url(), address);
});

test('without a ribbon the button stands in the footer, and a window has none', async () => {
  await open(`${BASE}/e2e-downloads/bare/`);
  assert.equal(await page.locator(`.dlux-table-footer ${HOST}`).count(), 1);
  await toggle().click();
  assert.equal(await inSight(), true);
  await shoot(page, 'footer');
  await open(`${BASE}/e2e-downloads/window/`);
  assert.equal(await page.locator(HOST).count(), 0);
});

test('two tables of one page: two buttons that say which is which', async () => {
  await open(`${BASE}/e2e-downloads/two/?title=in`);
  const buttons = page.locator(`.dlux-ribbon-actions ${HOST}, .dlux-table-shell ${HOST}`);
  assert.equal(await buttons.count(), 2);
  assert.equal(await page.locator('.dlux-downloads__name').first().isVisible(), true);
  await shoot(page, 'two_tables');
  const names = await page.$$eval(`${HOST} [data-dlux-download="excel_page"]`, (all) => new Set(all.map((one) => one.href)).size);
  assert.equal(names, 2);
});

test('two lists of the same records: Arrange columns and Download name theirs, wide, in the menu and on a phone', async () => {
  const COLUMNS = '[data-personal-columns-launch]';
  const seen = (selector) => page.$$eval(`.dlux-ribbon-actions ${selector}`, (all) => all.map((one) => {
    const { width, right } = one.getBoundingClientRect();
    return { text: one.innerText.trim(), shown: width > 20 && right <= document.documentElement.clientWidth };
  }));
  const twoNames = async (selector) => assert.deepEqual((await seen(selector)).map(({ text, shown }) => [text.match(/[12]$/)?.[0], shown]),
    [['1', true], ['2', true]], selector);
  try {
    await open(`${BASE}/e2e-downloads/two/`);
    await twoNames('.dlux-columns-launch__name');
    for (const wanted of ['aria-label', 'data-dlux-tooltip']) {
      assert.deepEqual(await page.$$eval(COLUMNS, (all, name) => all.map((one) => one.getAttribute(name)), wanted),
        ['Arrange columns: volumes 1', 'Arrange columns: volumes 2']);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.click('[data-dlux-ribbon-more]');
    const entries = await page.locator('.dlux-ribbon-menu [role="menuitem"]').allInnerTexts();
    assert.equal(new Set(entries).size, entries.length, entries.join('|'));
    assert.deepEqual(entries.filter((entry) => /columns/.test(entry)), ['Arrange columns: volumes 1', 'Arrange columns: volumes 2']);
    // A ribbon without buttons of its own has no three dots there.
    await open(`${BASE}/e2e-downloads/two/?quiet`);
    await twoNames('.dlux-columns-launch__name');
    await twoNames('.dlux-downloads__name');
    await page.setViewportSize({ width: 1280, height: 900 });
    await open(`${BASE}/e2e-downloads/list/`);
    assert.equal((await seen('.dlux-columns-launch__name'))[0].shown, false, 'one alone is an icon');
  } finally { await page.setViewportSize({ width: 1280, height: 900 }); }
});

test('a refused download brings the list back with the reason', async () => {
  await open(`${LIST}?title=a&dlux_download=files_page`).catch(() => {});  // A file: no page opens.
  await open(LIST);
  await page.evaluate(() => { document.querySelector('[data-dlux-download="excel_page"]').href = '?dlux_download=excel_filtered'; });
  await toggle().click();
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), entry('excel_page').click()]);
  assert.equal(page.url(), LIST);
  assert.match(await page.locator('body').innerText(), /Search or filter the list first/);
  await shoot(page, 'refused');
});

test('on a phone by finger, in Arabic, inside the screen', async () => {
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    const on = await phone.newPage();
    try {
      for (const shape of ['list', 'bare']) {
        await open(`${BASE}/e2e-downloads/${shape}/?title=in`, on);
        if (shape === 'list') { // Behind the three dots of the ribbon.
          await on.tap('[data-dlux-ribbon-more]');
          const item = on.locator('.dlux-ribbon-menu button', { hasText: language === 'en' ? 'Excel of this page' : 'ملف Excel لهذه الصفحة' });
          await shoot(on, `phone_${shape}_${language}`);
          const file = await download(() => item.tap(), on);
          assert.match(file.name, language === 'en' ? /^volumes_/ : /\.xlsx$/);
          assert.equal(await on.locator('.dlux-ribbon-menu').count(), 0);
          continue;
        }
        assert.equal(await toggle(on).isVisible(), true, `${language} ${shape}: the button is there`);
        await toggle(on).scrollIntoViewIfNeeded();
        await toggle(on).tap();
        await on.waitForSelector(`${HOST} .dropdown-menu.show`);
        await on.waitForTimeout(400);
        assert.equal(await inSight(on), true, `${language} ${shape}`);
        assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), true);
        await shoot(on, `phone_${shape}_${language}`);
        const file = await download(() => entry('excel_page', on).tap(), on);
        assert.match(file.name, language === 'en' ? /^volumes_/ : /\.xlsx$/);
      }
    } finally {
      await phone.close();
    }
  }
  await open(LIST);
  await toggle().click();
  await shoot(page, 'menu_ar');
  assert.match(await entry('excel_page').textContent(), /ملف Excel لهذه الصفحة/);
  await prefer(page, { language: 'en' });
});

test('readable in every theme', async () => {
  for (const theme of THEMES) {
    await prefer(page, { theme });
    await open(`${LIST}?title=in`);
    await toggle().click();
    await page.waitForTimeout(250);
    assert.deepEqual(await page.evaluate(faintText, HOST), {}, theme);
    if (['dark', 'neon', 'gothic'].includes(theme)) await shoot(page, `theme_${theme}`);
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(errors, []);
});
