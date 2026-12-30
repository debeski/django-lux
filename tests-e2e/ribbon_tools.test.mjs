// Arrange columns and Download stand in the ribbon from the first frame on (dlux/utils/ribbon_tools.py):
// no button of a ribbon moves while the page loads or after it is switched in place. And what the buttons do
// when a table or a part of the page is drawn again.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/ribbon_tools.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { startServer, loggedInPage, shownAgain, chromium, BASE } from './server.mjs';
import { prefer } from './drag.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PY = path.join(HERE, '..', '.venv', 'bin', 'python');
const SHOTS = process.env.E2E_SHOTS;
const TOOLS = '.dlux-ribbon-actions :is([data-dlux-downloads], [data-personal-columns-launch])';
const MODEL = 'document_files_app.volume';
const SIZES = [[1440, 900], [1000, 800], [390, 844]];

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ downloads: true, manyLogs: 30, environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await ctx.addInitScript(watch);
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

/** Note where the buttons of each ribbon are in every frame, from the first one that has the whole ribbon. */
function watch() {
  const seen = new Map();
  window.e2eFrames = () => Array.from(seen.values(), (frames) => Array.from(frames));
  const look = () => {
    document.querySelectorAll('.dlux-ribbon-header').forEach((ribbon) => {
      if (document.readyState === 'loading' && !ribbon.nextElementSibling) return;
      if (!seen.has(ribbon)) seen.set(ribbon, new Set());
      const buttons = Array.from(ribbon.querySelectorAll('.btn, .nav-link')).filter((button) => !button.closest('.datepicker'));
      seen.get(ribbon).add(buttons.map((button) => {
        const { left, top, width } = button.getBoundingClientRect();
        return `${button.textContent.trim().replace(/\s+/g, ' ') || button.className} ${[left, top, width].map(Math.round)}`;
      }).join('\n'));
    });
    requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
}

/** One set of places for each ribbon that was shown. */
async function nothingMoved(where, ribbons = 1) {
  await page.waitForTimeout(400);
  const frames = await page.evaluate(() => window.e2eFrames());
  assert.equal(frames.length, ribbons, `${where}: ribbons`);
  frames.forEach((places) => assert.equal(places.length, 1, `${where}: a button moved\n${places.join('\n--\n')}`));
}

/** What the lists of volumes offer, as the administrator saves it. */
function offer(...kinds) {
  execFileSync(PY, ['-c', `
import json, sys, django; django.setup()
from dlux.models import SystemSettings
s = SystemSettings.load()
s.tables_config = {**s.tables_config, 'downloads': {'${MODEL}': {'offer': sys.argv[1:]}}}
s.save()`, ...kinds], { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
}

const tools = (on = page) => on.$$eval(TOOLS, (all) => all.map((tool) => ('dluxDownloads' in tool.dataset ? 'download' : 'columns')));
const open = (address) => page.goto(BASE + address, { waitUntil: 'networkidle' });
const shoot = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

for (const downloads of [true, false]) {
  for (const language of ['en', 'ar']) {
    test(`no button moves: ${language}, downloads ${downloads ? 'on' : 'off'}`, { timeout: 120000 }, async () => {
      offer(...(downloads ? ['excel_page', 'excel_filtered', 'files_page'] : []));
      await prefer(page, { language });
      const slow = await ctx.newCDPSession(page);
      await slow.send('Emulation.setCPUThrottlingRate', { rate: 6 });
      try {
        for (const [width, height] of SIZES) {
          await page.setViewportSize({ width, height });
          for (const layout of ['default', 'stacked', 'compact']) {
            await open(`/e2e-search/?ribbon_layout=${layout}`);
            await nothingMoved(`${layout} ${width}`);
            assert.deepEqual(await tools(), downloads ? ['download', 'columns'] : ['columns']);
          }
          await open('/e2e-downloads/list/?title=in');
          await nothingMoved(`list ${width}`);
          await shoot(`list_${width}_${language}_${downloads ? 'on' : 'off'}`);
          await open('/sys/logs/');
          await nothingMoved(`logs ${width}`);
          await page.evaluate(() => { window.e2eKept = true; });
          await shownAgain(page, () => page.click('.dlux-table-sort-link'));
          await nothingMoved(`logs ${width}, sorted in place`, 2);
          assert.equal(await page.evaluate(() => window.e2eKept), true, 'the page was loaded');
        }
      } finally {
        await slow.detach();
        await prefer(page, { language: 'en' });
        await page.setViewportSize({ width: 1440, height: 900 });
        offer('excel_page', 'excel_filtered', 'files_page');
      }
    });
  }
}

test('the page comes with them, so they are there without JavaScript too', async () => {
  const plain = await browser.newContext({ javaScriptEnabled: false, storageState: await ctx.storageState() });
  try {
    const on = await plain.newPage();
    await on.goto(`${BASE}/e2e-downloads/list/`);
    assert.deepEqual(await tools(on), ['download', 'columns']);
    assert.equal(await on.locator('.dlux-table-shell :is([data-dlux-downloads], [data-personal-columns-launch])').count(), 0);
  } finally {
    await plain.close();
  }
});

test('the keyboard comes to them after the buttons of the project', async () => {
  await open('/e2e-downloads/list/');
  await page.locator('.dlux-ribbon-actions > a').first().focus();
  const order = [];
  for (let step = 0; step < 4; step += 1) {
    order.push(await page.evaluate(() => (document.activeElement.matches('[data-personal-columns-launch]') ? 'columns' : document.activeElement.innerText.trim())));
    await page.keyboard.press('Tab');
  }
  assert.deepEqual([order[0], order[1], order[3]], ['Own export', 'Add', 'columns']);
  assert.match(order[2], /Download/);
});

test('a table drawn again after a save renews what the ribbon has of it, and adds and removes a button', async () => {
  await open('/e2e-downloads/list/?title=in');
  const href = () => page.locator(`${TOOLS} [data-dlux-download="excel_page"], ${TOOLS}[data-dlux-downloads] [data-dlux-download="excel_page"]`).first().getAttribute('href');
  const address = await href();
  const refresh = () => page.evaluate((model) => window.DluxTables.refresh(model), MODEL);
  await page.evaluate(() => { document.querySelector('[data-personal-columns-launch]').dataset.dynamicModal = 'old'; });
  assert.equal(await refresh(), true);
  assert.deepEqual(await tools(), ['download', 'columns']);
  assert.equal(await href(), address);
  assert.notEqual(await page.locator('[data-personal-columns-launch]').getAttribute('data-dynamic-modal'), 'old');
  offer();
  assert.equal(await refresh(), true);
  assert.deepEqual(await tools(), ['columns']);
  offer('excel_page', 'files_page');
  assert.equal(await refresh(), true);
  assert.deepEqual(await tools(), ['download', 'columns']);
  offer('excel_page', 'excel_filtered', 'files_page');
});

/** Ribbons, their tools and tables, in the order of the page. */
const drawn = () => page.$$eval('#mainContent :is(.dlux-ribbon-header, [data-dlux-downloads], [data-personal-columns-launch], .dlux-table-shell)',
  (all) => all.map((one) => (one.matches('.dlux-ribbon-header') ? 'RIBBON' : one.matches('.dlux-table-shell') ? 'TABLE'
    : 'dluxDownloads' in one.dataset ? 'download' : 'columns')).join(' '));

/** A list with its ribbon that a script of the page fetches and puts into it. */
const add = (address, atTheTop) => page.evaluate(async ([from, first]) => {
  const next = new DOMParser().parseFromString(await (await fetch(from)).text(), 'text/html');
  const box = document.createElement('section');
  box.append(...Array.from(next.querySelectorAll('#mainContent :is(.dlux-ribbon-header, .dlux-table-shell)'), (part) => document.importNode(part, true)));
  document.getElementById('mainContent')[first ? 'prepend' : 'append'](box);
  await new Promise((resolve) => { setTimeout(resolve, 100); });
}, [address, atTheTop]);

test('a list that a script fetched with its ribbon keeps its buttons when another is drawn again', { timeout: 60000 }, async () => {
  const refresh = (model) => page.evaluate((name) => window.DluxTables.refresh(name), model);
  const volumes = 'RIBBON download columns TABLE';
  const logs = 'RIBBON columns TABLE';
  for (const first of [false, true]) {
    const both = (list, added) => (first ? `${added} ${list}` : `${list} ${added}`);
    await open('/e2e-downloads/list/');
    await add('/sys/logs/', first);
    assert.equal(await drawn(), both(volumes, logs));
    assert.equal(await refresh(MODEL), true);
    assert.equal(await drawn(), both(volumes, logs), `added ${first ? 'above' : 'below'}`);
    offer();
    assert.equal(await refresh(MODEL), true);
    assert.equal(await drawn(), both(logs, logs), 'the download is no longer offered');
    offer('excel_page', 'excel_filtered', 'files_page');
    assert.equal(await refresh(MODEL), true);
    assert.equal(await drawn(), both(volumes, logs), 'and offered again');

    // The same after a switch in place, when the page has new ribbons.
    await open('/sys/logs/');
    await page.evaluate(() => { window.e2eKept = true; });
    await shownAgain(page, () => page.click('.dlux-table-sort-link'));
    await add('/e2e-downloads/list/', first);
    await page.$$eval(TOOLS, (all, above) => { (above ? all.at(-1) : all[0]).remove(); }, first);
    assert.equal(await page.evaluate(() => window.DluxInplace.refresh('.dlux-table-shell[data-dlux-table-model="dlux.activitylog"]')), true);
    assert.equal(await drawn(), both(logs, volumes), 'after a switch in place');
    assert.equal(await page.evaluate(() => window.e2eKept), true, 'the page was loaded');
  }
});

test('a part of the page that is replaced alone keeps them, once', async () => {
  await open('/e2e-search/');
  for (const part of ['.dlux-ribbon-header', '.dlux-table-shell', '.dlux-ribbon-actions']) {
    assert.equal(await page.evaluate((selector) => window.DluxInplace.refresh(selector), part), true, part);
    await page.waitForTimeout(100);
    assert.deepEqual(await tools(), ['download', 'columns'], part);
    assert.equal(await page.locator('[data-dlux-downloads], [data-personal-columns-launch]').count(), 2, part);
  }
});

test('no error on the way', () => assert.deepEqual(errors, []));
