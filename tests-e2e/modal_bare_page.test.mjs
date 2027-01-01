// The dynamic modal on a project's own public page that loads Bootstrap and
// dynamic_modal/js/main.js and nothing else of DjangoLux: no base_head.js, no
// base_runtime.js, no texts, no csrf-token meta tag, no clipboard script. Its windows open,
// save, refuse and lose an answer as anywhere else, in English where the page brings no texts.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/modal_bare_page.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from './server.mjs';

const STATIC = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'dlux', 'static');
const PORT = 8747 + Number(process.env.E2E_PORT_SHIFT || 0);
const BASE = `http://localhost:${PORT}`;

const PAGE = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<link rel="stylesheet" href="/bootstrap/bootstrap.min.css"></head><body>
<button type="button" id="open" data-dynamic-modal="/window/" data-modal-title="A request">Ask</button>
<button type="button" id="other">Other</button>
<div class="modal" id="universalDynamicModal" tabindex="-1">
  <div class="modal-dialog"><div class="modal-content">
    <div class="modal-header"><span id="dynamicModalTitleText"></span>
      <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div>
    <div class="modal-body" id="universalDynamicModalBody"></div>
    <div class="modal-footer" id="universalDynamicModalFooter"></div>
  </div></div>
</div>
<script src="/bootstrap/bootstrap.bundle.min.js"></script>
<script src="/dlux/helpers/dynamic_modal/js/main.js"></script>
</body></html>`;

const windowForm = (name = '', error = '') => `<form method="post" action="/window/">
  <input type="hidden" name="csrfmiddlewaretoken" value="token">
  <div id="div_id_name"><input name="name" id="id_name" value="${name}" class="form-control${error && ' is-invalid'}"></div>
  ${error && `<div class="alert alert-danger">${error}</div>`}
  <div class="dlux-form-actions"><button type="submit">Save</button></div>
</form><button type="button" class="dynamic-delete-btn" data-pk="7">Delete</button>`;

const json = (res, data, status = 200) => {
  res.writeHead(status, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify(data));
};
const html = (res, text, status = 200) => {
  res.writeHead(status, { 'Content-Type': 'text/html' });
  res.end(text);
};
const SAVED = { success: true, refresh_parent: true, saved_model: 'app.request' };

let server;
let browser;
let respond; // What the address of the window answers to a POST.
let posted;
let loads;

before(async () => {
  server = http.createServer((req, res) => {
    const url = req.url.split('?')[0];
    if (url === '/') { loads += 1; return html(res, PAGE); }
    if (url === '/gone/') return req.socket.destroy();
    if (url.startsWith('/window/')) {
      if (req.method === 'GET') return json(res, { html: windowForm() });
      let body = '';
      req.on('data', (part) => { body += part; });
      return req.on('end', () => { posted.push({ url, body }); respond(res, req); });
    }
    const file = path.join(STATIC, url);
    if (!file.startsWith(STATIC) || !fs.existsSync(file)) { res.writeHead(404); return res.end(); }
    res.writeHead(200, { 'Content-Type': url.endsWith('.css') ? 'text/css' : 'text/javascript' });
    return res.end(fs.readFileSync(file));
  });
  await new Promise((resolve) => server.listen(PORT, resolve));
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  await browser?.close();
  server?.closeAllConnections();
  server?.close();
});

/** `run` on the bare page with its window open and a name typed. `dialogs` collects what the browser asks or tells. */
async function onPage(run) {
  const page = await browser.newPage();
  page.setDefaultTimeout(8000);
  const thrown = [];
  const dialogs = [];
  page.on('pageerror', (error) => thrown.push(error.message));
  page.on('dialog', (dialog) => { dialogs.push(dialog.message()); dialog.accept(); });
  [posted, loads] = [[], 0];
  try {
    await page.goto(`${BASE}/`);
    await page.click('#open');
    await page.waitForSelector('#universalDynamicModal.show #id_name');
    await page.fill('#id_name', 'Amal');
    await run(page, dialogs);
    assert.deepEqual(thrown, []);
  } finally { await page.close(); }
}

async function until(done) {
  for (let tries = 0; !done(); tries += 1) {
    assert.ok(tries < 200, `waited in vain for ${done}`);
    await new Promise((resolve) => { setTimeout(resolve, 40); });
  }
}
const save = (page) => page.click('#universalDynamicModalFooter [type="submit"]');
const reason = async (page) => (await page.textContent('#universalDynamicModalBody [data-dlux-not-saved]')).trim();
const focused = (page) => page.evaluate(() => document.activeElement.id);
const closed = (page) => page.waitForFunction(() => !document.querySelector('.modal.show, .modal-backdrop'));

test('a window opens, saves and gives the focus back', () => onPage(async (page) => {
  respond = (res) => json(res, SAVED);
  await save(page);
  await page.waitForFunction(() => performance.getEntriesByType('navigation')[0].type === 'reload' && document.readyState === 'complete');
  assert.match(posted[0].body, /Amal/);
  assert.equal(loads, 2);
  await page.waitForFunction(() => document.activeElement.id === 'open');
}));

test('a window closed unsaved gives the focus back', () => onPage(async (page) => {
  await page.click('#universalDynamicModal .btn-close');
  await closed(page);
  assert.equal(await focused(page), 'open');
}));

test('a refused form is drawn with its reason and can be saved', () => onPage(async (page) => {
  respond = (res) => json(res, { success: false, html: windowForm('Amal', 'Too short') });
  await save(page);
  await page.waitForSelector('#id_name.is-invalid');
  await page.waitForFunction(() => document.activeElement.id === 'id_name');
  respond = (res) => json(res, SAVED);
  await save(page);
  await page.waitForFunction(() => performance.getEntriesByType('navigation')[0].type === 'reload');
  assert.equal(posted.length, 2);
}));

for (const [name, answer, text] of [
  ['an error without a form', (res) => json(res, { success: false, error: 'Closed today.' }, 409), 'Closed today.'],
  ['a page for its form token', (res) => html(res, '<p>CSRF</p>', 403), 'Not saved (HTTP 403)'],
  ['a server error', (res) => html(res, '<p>Error</p>', 500), 'Not saved (HTTP 500)'],
  // This page does not say who is signed in, so nothing is said about a person.
  ['a page of somebody', (res) => html(res, '<meta name="csrf-token" content="x"><script data-clipboard-user="5"></script>'), 'Not saved'],
  ['no answer', (_res, req) => req.socket.destroy(), 'The server did not answer, so this may already be saved. Check before you save again.'],
]) {
  test(`what was typed stays after ${name}`, () => onPage(async (page) => {
    respond = answer;
    await save(page);
    assert.equal(await reason(page), text);
    assert.equal(await page.inputValue('#id_name'), 'Amal');
    respond = (res) => json(res, { success: false, error: 'Again.' });
    await save(page);
    await page.waitForFunction(() => document.querySelector('[data-dlux-not-saved]')?.textContent === 'Again.');
    assert.match(posted.at(-1).body, /Amal/);
  }));
}

test('a window closed while it saves tells of the save or the loss, and the page stays', async () => {
  let release;
  // The browser sends once more what a broken connection took along.
  const held = (answer) => (res) => {
    if (release) answer(res);
    else release = () => answer(res);
  };
  const closeWhileSaving = async (page) => {
    release = null;
    await save(page);
    await until(() => release);
    await page.click('#universalDynamicModal .btn-close');
    await closed(page);
    release();
  };
  await onPage(async (page, dialogs) => {
    respond = held((res) => json(res, SAVED));
    await closeWhileSaving(page);
    await until(() => dialogs.length);
    await page.waitForTimeout(300);
    assert.deepEqual(dialogs, ['Saved. Reload the page to see the change.']);
    assert.equal(loads, 1);
  });
  for (const [answer, end] of [
    [(res) => json(res, { success: false, error: 'Closed today.' }), 'enter it once more. Closed today.'],
    [(res) => res.destroy(), 'Check before you save again.'],
  ]) {
    await onPage(async (page, dialogs) => {
      respond = held(answer);
      await closeWhileSaving(page);
      await until(() => dialogs.length);
      assert.ok(dialogs[0].endsWith(end), dialogs[0]);
    });
  }
});

test('a window closed while it saves leaves the page alone when the person went on', () => onPage(async (page) => {
  let release;
  respond = (res) => { release = () => json(res, SAVED); };
  await save(page);
  await until(() => release);
  await page.click('#universalDynamicModal .btn-close');
  await closed(page);
  await page.click('#other');
  const answered = page.waitForResponse('**/window/');
  release();
  await answered;
  await page.waitForTimeout(800);
  assert.equal(loads, 1);
  assert.equal(await focused(page), 'other');
}));

test('a window closed after a lost answer leaves the page as it is', () => onPage(async (page, dialogs) => {
  respond = (_res, req) => req.socket.destroy();
  await save(page);
  assert.match(await reason(page), /may already be saved/);
  await page.click('#universalDynamicModal .btn-close');
  await closed(page);
  await until(() => dialogs.length);
  await page.waitForTimeout(300);
  assert.deepEqual(dialogs, ['This page may be out of date. Reload it to check.']);
  assert.equal(loads, 1);
  assert.equal(await focused(page), 'open');
}));

test('deleting asks, and a window that cannot be loaded says so', () => onPage(async (page, dialogs) => {
  respond = (res) => json(res, { success: false });
  await page.click('.dynamic-delete-btn');
  await until(() => dialogs.length === 2);
  assert.deepEqual(dialogs, ['Are you sure you want to delete this record?', 'This cannot be deleted.']);
  await page.evaluate(() => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url: '/gone/' } } })));
  await page.waitForFunction(() => document.querySelector('#universalDynamicModalBody p')?.textContent === 'The server could not be reached. Try again.');
}));
