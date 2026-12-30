// The search-and-select field (lookup/js/lookup.js): a form that opens with a record keeps that record,
// whatever other records are called, and its list opens only for somebody who types or looks for one.
// The page is in lookup_fields.py; its entries are numbered 0 to 5.
//
// Run:  node --test --test-concurrency=1 tests-e2e/lookup_field.test.mjs

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server, browser, ctx, page;
before(async () => {
  server = await startServer({ environment: { DLUX_E2E_LOOKUP: '1' } });
  browser = await chromium.launch();
  ({ ctx, page } = await loggedInPage(browser));
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

const TEXT = '#id_party_text', MENU = '[data-lookup-name="party"] .lookup-suggestions';
const open = (key) => page.goto(`${BASE}/lookup-fields/${key === undefined ? '' : `?key=${key}`}`, { waitUntil: 'networkidle' });
const listed = () => page.locator(`${MENU}.show .dropdown-item`).allInnerTexts();
async function save() {
  await Promise.all([page.waitForNavigation(), page.click('[data-send]')]);
  return page.locator('body').innerText();
}

test('a form that is opened and saved keeps its record, also the second of one name', async () => {
  for (const key of [0, 1, 2, 3, 4, 5]) {
    await open(key);
    assert.deepEqual(await listed(), [], 'no list over the form');
    assert.equal(await save(), `saved ${key}`);
    await open(key);
    await page.focus(TEXT);
    assert.deepEqual(await listed(), [], 'nor on the way through the field');
    await page.click('#id_after');
    assert.equal(await save(), `saved ${key}`);
  }
});

test('an edit that comes back to the name comes back to the record', async () => {
  await open(1);
  await page.focus(TEXT);
  await page.keyboard.press('End');
  await page.keyboard.type('s');
  assert.equal(await page.inputValue('#id_party'), '');
  await page.keyboard.press('Backspace');
  assert.notEqual(await page.inputValue('#id_party'), '');
  await page.fill('#id_after', 'x');
  assert.equal(await save(), 'saved 1');
});

test('a name typed anew: spelled as one record, close to it, or that of two', async () => {
  for (const [name, found] of [['paper  mill', '4'], ['شركه النور', '3'], ['شركة النور', '2'], ['3', '5']]) {
    await open(1);
    await page.fill(TEXT, name);
    await page.fill('#id_after', 'x');
    assert.equal(await save(), `saved ${found}`, name);
  }
  await open();
  await page.locator(TEXT).pressSequentially('harbour office');
  assert.equal(await page.inputValue('#id_party'), '', 'the first is not taken for the one that is meant');
  const rows = await listed();
  assert.equal(rows.length, 2);
  assert.match(rows[0], /^Harbour Office\s*#\d+$/);
  assert.notEqual(rows[0], rows[1]);
  await page.fill('#id_after', 'x');
  assert.match(await save(), /Several entries are called harbour office/);
  await page.focus(TEXT);
  assert.equal((await listed()).length, 2, 'the choice is offered');
  await page.locator(`${MENU} .dropdown-item`).nth(1).click();
  assert.deepEqual([await page.inputValue(TEXT), await listed()], ['Harbour Office', []]);
  assert.equal(await save(), 'saved 1');
});

test('a number that is no name is not taken for a key, and an emptied field is empty', async () => {
  await open(4);
  await page.fill(TEXT, '1');
  await page.fill('#id_after', 'x');
  assert.equal(await save(), 'saved new');
  await open(4);
  await page.fill(TEXT, '');
  await page.fill('#id_after', 'x');
  assert.equal(await save(), 'saved nothing');
});

test('a script that fills the field opens no list, and the close entry of a refused name is taken once', async () => {
  await open();
  await page.$eval(TEXT, (input) => { input.value = 'Paper Mill'; input.dispatchEvent(new Event('input', { bubbles: true })); });
  assert.deepEqual(await listed(), []);
  assert.equal(await save(), 'saved 4');
  await open(0);
  await page.fill(TEXT, 'Paper Mil');
  await page.fill('#id_after', 'x');
  assert.match(await save(), /very similar entry/);
  await page.click('[data-lookup-pick]');
  assert.deepEqual([await page.inputValue(TEXT), await listed()], ['Paper Mill', []]);
  assert.equal(await save(), 'saved 4');
});

test('back in the browser shows and saves the same record', async () => {
  await open(1);
  await page.fill(TEXT, 'Paper Mill');
  await page.fill('#id_after', 'x');
  assert.equal(await save(), 'saved 4');
  await page.goBack({ waitUntil: 'networkidle' });
  const shown = await page.inputValue(TEXT);
  assert.equal(await save(), shown === 'Paper Mill' ? 'saved 4' : 'saved 1', shown);
});
