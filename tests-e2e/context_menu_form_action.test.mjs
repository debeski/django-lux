// What each type of row action does: "form" is a POST with the page's CSRF token,
// "url" and "link" navigate, "event" dispatches, and nothing is dropped in silence.
//
// executeAction() checked `action.type === 'url' || action.url` first. A form action
// carries its POST target in `url`, so it was opened as a GET link: every POST-only
// view behind one answered 405 (eservices' Unpublish, Delete, Approve; the sales
// CRM's Issue invoice). submitForm() also read the token from a cookie named
// `csrftoken`, which a project renames (CSRF_COOKIE_NAME = '<project>_csrftoken').
//
// Letting the type win then dropped every type the script did not list: a "link"
// action closed the menu and did nothing. A double click read `url` first still, so
// it sent a form action as a GET.
//
// Driven against the shipped helper with the markup a table row carries; the test
// server records the method and body of every request to the action URLs.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, beforeEach, describe } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from './server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STATIC = path.join(HERE, '..', 'dlux', 'static');
const PORT = 8734 + Number(process.env.E2E_PORT_SHIFT || 0);
const BASE = `http://localhost:${PORT}`;
const TOKEN = 'page-token-from-meta';

const ACTIONS = [
  { label: 'Unpublish', type: 'form', url: '/staff/services/54/publish/' },
  { label: 'Delete', type: 'form', url: '/staff/services/54/delete/', confirm: 'Delete it?', data: { reason: 'test' } },
  { label: 'Open', type: 'url', url: '/staff/services/54/' },
  { label: 'Legacy link', url: '/staff/services/54/legacy/' },
  { label: 'Download PDF', type: 'link', url: '/staff/services/54/pdf/' },
  { label: 'Odd address', type: 'navigate', url: '/staff/services/54/odd/' },
  { label: 'Odd event', type: 'signal', event: 'test:odd', data: { id: 54 } },
  { label: 'Known event', type: 'event', event: 'test:known', data: { id: 54 } },
  { label: 'Empty', icon: 'bi bi-x' },
  { label: 'Form nowhere', type: 'form' },
  { label: 'Event unnamed', type: 'event' },
];

// One row per double-click action.
const QUICK = {
  form: { label: 'Approve', type: 'form', url: '/staff/services/54/approve/', confirm: 'Approve it?', dblclick: true },
  link: { label: 'Read', type: 'link', url: '/staff/services/54/read/', dblclick: true },
  url: { label: 'Show', type: 'url', url: '/staff/services/54/show/', dblclick: true },
  event: { label: 'View', type: 'event', event: 'test:known', data: { id: 7 }, dblclick: true },
};
const quickRows = Object.entries(QUICK).map(([name, action]) => (
  `<tr id="quick-${name}" data-dlux-context data-dlux-actions='${JSON.stringify([action])}'><td>${name}</td></tr>`
)).join('');

const PAGE = `<!doctype html><html><head><meta charset="utf-8">
<meta name="csrf-token" content="${TOKEN}"></head><body>
<table><tbody>
  <tr id="row" data-dlux-context data-dlux-actions='${JSON.stringify(ACTIONS)}'>
    <td>Service 54</td>
    <td><button type="button" class="dlux-row-actions-trigger" id="trigger">⋮</button></td>
  </tr>
  ${quickRows}
</tbody></table>
<script>
  window.heard = [];
  ['test:known', 'test:odd', 'undefined'].forEach((name) => document.body.addEventListener(name, (event) => {
    window.heard.push({ name, id: event.detail.data?.id, row: event.detail.originalTarget.id });
  }));
</script>
<script src="/dlux/helpers/context_menu/js/main.js"></script>
</body></html>`;

let server;
let browser;
let page;
const requests = [];
const warnings = [];

before(async () => {
  server = http.createServer((req, res) => {
    const url = req.url.split('?')[0];
    if (url === '/' || url === '/page.html') {
      res.writeHead(200, { 'Content-Type': 'text/html' });
      return res.end(PAGE);
    }
    if (url.startsWith('/staff/')) {
      let body = '';
      req.on('data', (chunk) => { body += chunk; });
      req.on('end', () => {
        requests.push({ method: req.method, url, body: new URLSearchParams(body) });
        res.writeHead(200, { 'Content-Type': 'text/html' });
        res.end('<!doctype html><title>done</title>');
      });
      return undefined;
    }
    const file = path.join(STATIC, url);
    if (!file.startsWith(STATIC) || !fs.existsSync(file)) {
      res.writeHead(404);
      return res.end();
    }
    res.writeHead(200, { 'Content-Type': 'text/javascript' });
    return res.end(fs.readFileSync(file));
  });
  await new Promise((resolve) => server.listen(PORT, resolve));
  browser = await chromium.launch();
  page = await browser.newPage();
  page.on('console', (message) => {
    if (message.type() === 'warning') warnings.push(message.text());
  });
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await new Promise((resolve) => server.close(resolve));
});

beforeEach(async () => {
  requests.length = 0;
  warnings.length = 0;
  page.removeAllListeners('dialog');
  await page.goto(`${BASE}/page.html`);
});

const pick = async (label, { rightClick = false } = {}) => {
  if (rightClick) {
    await page.click('#row td', { button: 'right' });
  } else {
    await page.click('#trigger');
  }
  await page.waitForSelector('#dluxContextMenu.show');
  await page.click(`#dluxContextMenu .context-menu-item:has-text("${label}")`);
};

const nextRequest = async () => {
  for (let i = 0; i < 50 && requests.length === 0; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  // The answer has to arrive, or it interrupts the next test's page load.
  if (requests.length) await page.waitForFunction(() => document.title === 'done');
  return requests[0];
};

const settle = () => new Promise((resolve) => setTimeout(resolve, 500));

describe('context menu row actions', () => {
  test('a form action from the three-dot trigger is a POST with the page token', async () => {
    await pick('Unpublish');
    const sent = await nextRequest();
    assert.ok(sent, 'the action sent nothing');
    assert.equal(sent.method, 'POST');
    assert.equal(sent.url, '/staff/services/54/publish/');
    assert.equal(sent.body.get('csrfmiddlewaretoken'), TOKEN);
  });

  test('a form action from a right-click is a POST too', async () => {
    await pick('Unpublish', { rightClick: true });
    const sent = await nextRequest();
    assert.equal(sent.method, 'POST');
    assert.equal(sent.body.get('csrfmiddlewaretoken'), TOKEN);
  });

  test('a confirmed form action posts its data', async () => {
    page.once('dialog', (dialog) => dialog.accept());
    await pick('Delete');
    const sent = await nextRequest();
    assert.equal(sent.method, 'POST');
    assert.equal(sent.url, '/staff/services/54/delete/');
    assert.equal(sent.body.get('reason'), 'test');
    assert.equal(sent.body.get('csrfmiddlewaretoken'), TOKEN);
  });

  test('a refused confirm sends nothing', async () => {
    page.once('dialog', (dialog) => dialog.dismiss());
    await pick('Delete');
    await new Promise((resolve) => setTimeout(resolve, 800));
    assert.deepEqual(requests, []);
    assert.ok(page.url().endsWith('/page.html'));
  });

  test('a url action still navigates with GET', async () => {
    await pick('Open');
    const sent = await nextRequest();
    assert.equal(sent.method, 'GET');
    assert.equal(sent.url, '/staff/services/54/');
  });

  test('an action with a url and no type still navigates with GET', async () => {
    await pick('Legacy link');
    const sent = await nextRequest();
    assert.equal(sent.method, 'GET');
    assert.equal(sent.url, '/staff/services/54/legacy/');
  });

  test('a link action navigates like a url action', async () => {
    await pick('Download PDF');
    const sent = await nextRequest();
    assert.ok(sent, 'the action did nothing');
    assert.equal(sent.method, 'GET');
    assert.equal(sent.url, '/staff/services/54/pdf/');
    assert.deepEqual(warnings, []);
  });

  test('an unknown type falls back to its url and says so', async () => {
    await pick('Odd address');
    const sent = await nextRequest();
    assert.ok(sent, 'the action did nothing');
    assert.equal(sent.method, 'GET');
    assert.equal(sent.url, '/staff/services/54/odd/');
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /navigate.*Odd address/);
  });

  test('an unknown type falls back to its event and says so', async () => {
    await pick('Odd event');
    await settle();
    assert.deepEqual(await page.evaluate(() => window.heard), [{ name: 'test:odd', id: 54, row: 'row' }]);
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /signal.*Odd event/);
  });

  test('a known event action is dispatched without a warning', async () => {
    await pick('Known event');
    await settle();
    assert.deepEqual(await page.evaluate(() => window.heard), [{ name: 'test:known', id: 54, row: 'row' }]);
    assert.deepEqual(warnings, []);
  });

  for (const label of ['Empty', 'Form nowhere', 'Event unnamed']) {
    test(`an action that can do nothing warns: ${label}`, async () => {
      await pick(label);
      await settle();
      assert.deepEqual(requests, []);
      assert.deepEqual(await page.evaluate(() => window.heard), []);
      assert.equal(warnings.length, 1);
      assert.match(warnings[0], new RegExp(label));
    });
  }
});

describe('double click runs the same action as the menu', () => {
  test('a form action is confirmed and posted, never opened as a link', async () => {
    const asked = [];
    page.once('dialog', (dialog) => { asked.push(dialog.message()); dialog.accept(); });
    await page.dblclick('#quick-form td');
    const sent = await nextRequest();
    assert.ok(sent, 'the double click sent nothing');
    assert.equal(sent.method, 'POST');
    assert.equal(sent.url, '/staff/services/54/approve/');
    assert.equal(sent.body.get('csrfmiddlewaretoken'), TOKEN);
    assert.deepEqual(asked, ['Approve it?']);
  });

  for (const name of ['link', 'url']) {
    test(`a ${name} action navigates`, async () => {
      await page.dblclick(`#quick-${name} td`);
      const sent = await nextRequest();
      assert.equal(sent.method, 'GET');
      assert.equal(sent.url, QUICK[name].url);
    });
  }

  test('an event action reaches a listener on the body with its row', async () => {
    await page.dblclick('#quick-event td');
    await settle();
    assert.deepEqual(await page.evaluate(() => window.heard), [{ name: 'test:known', id: 7, row: 'quick-event' }]);
  });
});
