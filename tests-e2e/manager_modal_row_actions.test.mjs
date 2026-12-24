// View, Edit and a double click on a row of a stacked manager modal.
//
// The manager is one route: a record is `?id=<pk>` on it. The rows of a DluxTable or
// an auto-built table asked for `<manager>/<pk>/` instead, so View and Edit showed
// an error inside the modal.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, beforeEach, describe } from 'node:test';
import assert from 'node:assert/strict';
import { BASE, chromium, loggedInPage, startServer } from './server.mjs';

const MANAGER = '/e2e-records/manage/';
const ROW = '#universalDynamicModal tbody tr[data-dlux-context]';

let server;
let browser;
let page;
let errors;
const asked = [];

before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  ({ page, errors } = await loggedInPage(browser));
  page.on('response', (response) => {
    const url = new URL(response.url());
    if (url.pathname.startsWith(MANAGER)) asked.push(`${response.status()} ${url.pathname}${url.search}`);
  });
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

beforeEach(async () => {
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  await page.evaluate((url) => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
    bubbles: true, detail: { data: { url, title: 'Records' } },
  })), MANAGER);
  await page.waitForSelector(ROW);
  await page.waitForFunction(() => document.querySelector('#universalDynamicModal').classList.contains('show'));
  asked.length = 0;
  errors.length = 0;
});

const firstId = () => page.evaluate((row) => {
  const actions = JSON.parse(document.querySelector(row).dataset.dluxActions);
  return Number(new URL(actions.find((action) => action.dblclick).data.url, location.href).searchParams.get('id'));
}, ROW);

const settled = async () => {
  await page.waitForFunction((row) => !document.querySelector(row), ROW);
  await page.waitForLoadState('networkidle');
};

const pick = async (icon) => {
  await page.click(`${ROW} td`, { button: 'right' });
  await page.click(`#dluxContextMenu.show .context-menu-item:has(.${icon})`);
};

describe('rows of a stacked manager modal', () => {
  test('View opens the record in the modal', async () => {
    const id = await firstId();
    await pick('bi-eye');
    await settled();
    assert.deepEqual(asked, [`200 ${MANAGER}?id=${id}&action=view`]);
    assert.equal(await page.locator('#universalDynamicModal .dynamic-back-btn').count(), 1);
    assert.equal(await page.locator('#universalDynamicModal form').count(), 0);
    assert.equal(new URL(page.url()).pathname, '/accounts/profile/');
    assert.deepEqual(errors, []);
  });

  test('Edit opens its form in the modal, and Back returns to the list', async () => {
    const id = await firstId();
    await pick('bi-pencil');
    await settled();
    assert.deepEqual(asked, [`200 ${MANAGER}?id=${id}`]);
    assert.equal(await page.locator('#universalDynamicModal form').count(), 1);
    await page.click('#universalDynamicModal .dynamic-back-btn');
    await page.waitForSelector(ROW);
    assert.deepEqual(errors, []);
  });

  test('a double click does what View does', async () => {
    const id = await firstId();
    await page.dblclick(`${ROW} td`);
    await settled();
    assert.deepEqual(asked, [`200 ${MANAGER}?id=${id}&action=view`]);
    assert.equal(new URL(page.url()).pathname, '/accounts/profile/');
    assert.deepEqual(errors, []);
  });
});
