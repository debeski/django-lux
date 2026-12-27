// An image update's end, as the update modal sees it.
//
// Composer writes `ready` before the new web container's DjangoLux has marked the
// update completed and lowered the maintenance flag. The update modal used to
// reload on `ready` and land on the maintenance page. Here a stub server plays
// Composer: the deploy status reaches `ready` while the app still answers 503.
//
// The maintenance page itself left this repo for the Composer image in 1.13.0b1
// (stack schema 3), so its "first read of `ready`" case belongs to Composer now.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STATIC = path.join(HERE, '..', 'dlux', 'static');
const PORT = 8744 + Number(process.env.E2E_PORT_SHIFT || 0);
const BASE = `http://localhost:${PORT}`;

const UPDATER = `
<div class="dlux-updater" data-dlux-updater data-can-manage="true" data-state-url="/u/state" data-check-url="/u/check"
     data-image-url="/u/image" data-label-finish="Finish" data-label-last-check="Last check"
     data-label-running="عملية تحديث قيد التنفيذ" data-label-completed="اكتملت عملية التحديث" data-label-failed="فشلت عملية التحديث"
     data-image-stage-pulling="تنزيل الصورة الجديدة" data-label-image-local="Local build" data-label-baked-dlux="baked dlux" data-note-baked-dlux="baked">
  <div class="dlux-upd-row">
    <button type="button" data-dlux-update-check><i class="bi bi-arrow-clockwise" data-dlux-check-glyph></i></button>
    <button type="button" data-dlux-update-review hidden></button>
    <span data-dlux-update-active></span><span data-dlux-update-latest></span>
    <button type="button" data-dlux-update-rollback hidden></button><button type="button" data-dlux-release-notes hidden></button>
  </div>
  <div class="dlux-upd-row">
    <i class="bi bi-check-circle-fill" data-dlux-image-ok></i>
    <button type="button" data-dlux-update-image hidden>update image</button>
    <span data-dlux-image-name>Application</span><span data-dlux-app-version></span>
    <span data-dlux-image-target hidden></span><span data-dlux-image-digest></span>
  </div>
  <div data-dlux-update-run-status></div>
</div>
<div id="dluxUpdateReviewModal">
  <h5 data-dlux-update-modal-title></h5>
  <div data-dlux-update-review-panel>
    <span data-dlux-update-target></span><span data-dlux-update-baked hidden></span>
    <div data-dlux-update-summary></div><div data-dlux-update-compatibility></div><div data-dlux-update-maintenance></div>
    <input type="password" name="current_password">
  </div>
  <div data-dlux-update-progress-panel hidden>
    <strong data-dlux-update-progress-title>عملية تحديث قيد التنفيذ</strong>
    <span data-dlux-update-progress-status></span>
    <div data-dlux-update-progress><div class="progress-bar" data-dlux-update-progress-bar></div></div>
    <pre data-dlux-update-progress-log>log of the previous update</pre>
  </div>
  <div data-dlux-update-error hidden></div>
  <button type="button" class="btn btn-secondary" data-bs-dismiss="modal" data-dlux-update-dismiss>Cancel</button>
  <button type="button" data-dlux-update-submit></button>
</div>`;

const PAGE = `<!doctype html><html><head><meta charset="utf-8"><meta name="csrf-token" content="tok"></head>
<body>${UPDATER}<script src="/dlux/base/js/lazy.js"></script><script src="/dlux/helpers/loading_button/js/main.js"></script><script src="/dlux/system/js/updater.js"></script></body></html>`;

// The state answer always carries the last inline run, which is over and not this update.
const LAST_RUN = {
  token: 'run1', action: 'apply', status: 'completed', active: false, target_version: '1.11.0b2', error: '', progress_log: 'the last inline run',
};

const STATE = (over = {}) => ({
  active_version: '1.11.0b2', latest_version: '1.11.0b2', latest_compatible: false, last_checked_at: '2026-10-06T10:00:00Z',
  last_check_error: '', previous_version: '', skipped_versions: [], update_channel: 'beta', can_manage: true,
  image: { image: 'example/contracts', app_version: '2.1.20', running_digest: 'sha256:aaaa', checked_at: '', last_update: null },
  image_update_available: true, image_update_target: '2.1.21', ...over,
});

let server;
let browser;
let page;
let loads = {};
// What the status file says at its nth reading; by default a progress phase, then `ready`.
let deploy = null;

before(async () => {
  server = http.createServer((req, res) => {
    const url = req.url.split('?')[0];
    loads[url] = (loads[url] || 0) + 1;
    if (url === '/updater') { res.writeHead(200, { 'Content-Type': 'text/html' }); res.end(PAGE); return; }
    if (url === '/_update/status.json') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(deploy ? deploy(loads[url]) : { status: loads[url] <= 2 ? 'pulling' : 'ready', updated_at: '2026-10-06T10:00:00Z' }));
      return;
    }
    if (url === '/_update/log.txt') { res.writeHead(200, { 'Content-Type': 'text/plain' }); res.end('pulled; recreated'); return; }
    const file = path.join(STATIC, url);
    if (!file.startsWith(STATIC) || !fs.existsSync(file)) { res.writeHead(404); res.end('not found'); return; }
    res.writeHead(200, { 'Content-Type': 'application/javascript' });
    res.end(fs.readFileSync(file));
  });
  await new Promise((resolve) => server.listen(PORT, resolve));
  browser = await chromium.launch();
});

after(async () => {
  await browser?.close();
  await new Promise((resolve) => server.close(resolve));
});

// The app API is stubbed in the page so a reply can be a 503 (web recreating or
// still behind maintenance); /_update/* and the page itself come from the server.
async function openUpdater(outcome, statusFile = null, activeFor = 0, midway = false, run = LAST_RUN, over = {}) {
  loads = {};
  deploy = statusFile;
  page = await browser.newPage();
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.addInitScript(({ state, outcome, activeFor, midway, run }) => {
    window.bootstrap = { Modal: class {
      constructor(e) {
        this.e = e;
        document.addEventListener('click', (event) => {
          if (event.target.closest('[data-bs-dismiss="modal"]') && !event.target.disabled) this.hide();
        });
      }
      show() { this.e.dataset.open = 'true'; window.__s.shown = (window.__s.shown || 0) + 1; }
      hide() {
        const veto = new Event('hide.bs.modal', { cancelable: true });
        this.e.dispatchEvent(veto);
        if (veto.defaultPrevented) return;
        this.e.dataset.open = 'false';
        this.e.dispatchEvent(new Event('hidden.bs.modal'));
      }
    } };
    const s = { state, started: midway, polls: midway ? 3 : 0, toasts: [] };
    window.showToast = (text) => s.toasts.push(text);
    const clock = Date.now.bind(Date);
    Date.now = () => clock() + (s.ahead || 0);
    window.__s = s;
    const realFetch = window.fetch.bind(window);
    const reply = (status, payload) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(payload) });
    window.fetch = (url, options = {}) => {
      const key = String(url);
      if (key.startsWith('/_update/')) return realFetch(url, options);
      if (key === '/u/image') {
        if (state.refuseOnce) { state.refuseOnce = false; return reply(400, { status: 'error', message: 'Wrong password.' }); }
        s.started = true;
        s.tries = (s.tries || 0) + 1;
        return reply(200, { ok: true, image_update: { token: `img${s.tries}`, status: 'backing_up', active: true, progress_log: 'Creating pre-update backup.' } });
      }
      if (key === '/u/state') {
        if (!s.started) return reply(200, { ok: true, state: s.state, run, image_update: null });
        s.polls += 1;
        if (s.polls <= 3) return reply(503, {});
        if (outcome === 'signed out') return reply(200, {});
        if (s.polls <= 3 + activeFor) return reply(200, { ok: true, state: s.state, run, image_update: { token: 'img1', status: 'pending', active: true } });
        const last = { token: 'img1', status: outcome, target: '2.1.21', error: outcome === 'failed' ? 'Pull failed.' : '' };
        return reply(200, { ok: true, state: { ...s.state, image: { ...s.state.image, last_update: last } }, run, image_update: null });
      }
      return reply(200, { ok: true });
    };
  }, { state: STATE(over), outcome, activeFor, midway, run });
  await page.goto(`${BASE}/updater`, { waitUntil: midway ? 'load' : 'networkidle' });
  if (midway) return errors;
  await page.locator('[data-dlux-update-image]').click();
  await page.locator('input[name="current_password"]').fill('pw');
  await page.locator('[data-dlux-update-submit]').click();
  return errors;
}

const dismiss = () => page.locator('[data-dlux-update-dismiss]');

describe('the update modal at the end of an image update', () => {
  test('waits for DjangoLux to report completion, then offers Finish, which reloads', async () => {
    const errors = await openUpdater('completed');
    assert.notEqual(await page.locator('[data-dlux-update-progress-log]').textContent(), 'log of the previous update',
      'the previous update\'s log is cleared when the modal opens');
    assert.equal(await dismiss().isDisabled(), true, 'the modal is locked while the update runs');

    await page.waitForFunction(() => window.__s.polls >= 3, null, { timeout: 20000 });
    assert.equal(loads['/updater'], 1, 'no reload on Composer\'s `ready` while web still answers 503');

    await page.waitForFunction(() => document.querySelector('[data-dlux-update-dismiss]').textContent === 'Finish', null, { timeout: 20000 });
    assert.equal(await dismiss().isDisabled(), false);
    assert.match(await dismiss().getAttribute('class'), /btn-success/);
    assert.equal(loads['/updater'], 1, 'Finish waits for the operator');
    // The heading and status are both in the page's language once it is over.
    assert.equal(await page.locator('[data-dlux-update-progress-title]').textContent(), 'اكتملت عملية التحديث');
    assert.equal(await page.locator('[data-dlux-update-progress-status]').textContent(), 'اكتملت عملية التحديث');
    assert.equal(await page.locator('[data-dlux-update-progress-log]').textContent(), 'pulled; recreated', 'the last inline run is not this update');

    await dismiss().click();
    await page.waitForFunction(() => document.readyState === 'complete' && !window.__s.started, null, { timeout: 10000 });
    assert.equal(loads['/updater'], 2, 'closing after success reloads the page onto the new image');
    assert.deepEqual(errors, []);
    await page.close();
  });

  const FIRST_TRY = { status: 'failed', error: 'Reason of the first try.', updated_at: '2026-10-05T10:00:00Z' };
  const says = () => page.locator('[data-dlux-update-progress-status]').textContent();
  const unlocked = () => page.waitForFunction(() => !document.querySelector('[data-dlux-update-dismiss]').disabled, null, { timeout: 25000 });

  for (const [title, first] of [['without a token', FIRST_TRY], ['with its token', { ...FIRST_TRY, request_token: 'img0' }]]) {
    test(`the reason of an earlier update is not shown for this one (${title})`, async () => {
      const errors = await openUpdater('completed', (n) => (n <= 2 ? first : { status: n <= 4 ? 'pulling' : 'ready', updated_at: `2026-10-06T10:00:0${Math.min(n, 5)}Z` }));
      const seen = [];
      for (let look = 0; look < 40; look += 1) {
        seen.push(await says());
        assert.doesNotMatch(await page.locator('[data-dlux-update-progress-bar]').getAttribute('class'), /bg-danger/);
        await page.waitForTimeout(100);
      }
      assert.deepEqual(seen.filter((text) => text.includes('first try')), []);
      assert.equal(await dismiss().isDisabled(), true, 'the modal stays locked');
      await page.waitForFunction(() => document.querySelector('[data-dlux-update-dismiss]').textContent === 'Finish', null, { timeout: 25000 });
      assert.deepEqual(errors, []);
      await page.close();
    });
  }

  test('the steps are named in the language of the page', async () => {
    const errors = await openUpdater('completed', () => ({ status: 'pulling', request_token: 'img1', updated_at: '2026-10-06T10:00:01Z' }));
    await page.waitForFunction(() => document.querySelector('[data-dlux-update-progress-status]').textContent === 'تنزيل الصورة الجديدة', null, { timeout: 15000 });
    assert.deepEqual(errors, []);
  });

  test('a failure of this update is shown at once', async () => {
    const errors = await openUpdater('failed', () => ({ status: 'failed', error: 'Refused by the version gate.', request_token: 'img1', updated_at: '2026-10-06T10:00:01Z' }));
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-dismiss]').disabled, null, { timeout: 6000 });
    assert.equal(await says(), 'Refused by the version gate.');
    assert.deepEqual(errors, []);
    await page.close();
  });

  test('the failure of a service restart is not taken for this update', async () => {
    const restart = { status: 'failed', error: 'worker is unhealthy', operation_id: 'op-1', updated_at: '2026-10-06T10:00:01Z' };
    const errors = await openUpdater('completed', (n) => (n <= 1 ? { status: 'preparing', updated_at: '2026-10-06T10:00:00Z' } : n <= 3 ? restart
      : { status: n <= 4 ? 'pulling' : 'ready', request_token: 'img1', updated_at: `2026-10-06T10:01:0${Math.min(n, 5)}Z` }));
    const seen = [];
    while (!/Finish/.test(await dismiss().textContent()) && seen.length < 250) {
      seen.push([await says(), await dismiss().isDisabled()]);
      await page.waitForTimeout(100);
    }
    assert.deepEqual(seen.filter(([text]) => /unhealthy/.test(text)), []);
    assert.ok(seen.length > 60 && seen.slice(5, 60).every(([, locked]) => locked), 'the modal stays locked');
    assert.deepEqual(errors, []);
    await page.close();
  });

  test('a session that ended during the update leads to the sign-in page', async () => {
    const errors = await openUpdater('signed out');
    await page.waitForFunction(() => window.__s.polls >= 3, null, { timeout: 20000 });
    assert.equal(loads['/updater'], 1, 'a 503 is only the site restarting');
    await page.waitForFunction(() => document.readyState === 'complete' && !window.__s.started, null, { timeout: 10000 });
    assert.equal(loads['/updater'], 2);
    assert.deepEqual(errors, []);
    await page.close();
  });

  test('a page opened during an update shows that it failed', async () => {
    const errors = await openUpdater('failed', () => ({ status: 'failed', error: 'Pull failed.', request_token: 'img1', updated_at: '2026-10-06T10:00:01Z' }), 2, true);
    const running = () => page.evaluate(() => document.querySelector('[data-dlux-updater]').classList.contains('is-running'));
    assert.equal(await running(), true);
    await page.waitForFunction(() => !document.querySelector('[data-dlux-updater]').classList.contains('is-running'), null, { timeout: 15000 });
    assert.deepEqual(await page.evaluate(() => window.__s.toasts), ['Pull failed.']);
    assert.equal(await page.locator('[data-dlux-update-image]').isEnabled(), true);
    assert.deepEqual(errors, []);
    await page.close();
  });

  test('the log of the last inline update is not shown for this one', async () => {
    let own = false;
    const errors = await openUpdater('completed', () => (own ? { status: 'pulling', request_token: 'img1', updated_at: '2026-10-06T10:00:01Z' }
      : { kind: 'inline', status: 'completed', updated_at: '2026-10-05T10:00:00Z' }));
    const log = () => page.locator('[data-dlux-update-progress-log]').textContent();
    await page.waitForTimeout(4500);
    assert.doesNotMatch(await log(), /pulled/);
    own = true;
    await page.waitForFunction(() => /pulled/.test(document.querySelector('[data-dlux-update-progress-log]').textContent), null, { timeout: 6000 });
    assert.deepEqual(errors, []);
    await page.close();
  });

  for (const [title, run] of [['that worked', LAST_RUN], ['that failed', { ...LAST_RUN, status: 'failed', error: 'the old inline reason' }]]) {
    test(`a closed window stays closed, and the last inline update ${title} stays out of it`, async () => {
      const errors = await openUpdater('failed', () => ({ status: 'failed', error: 'Refused by the version gate.', request_token: 'img1', updated_at: '2026-10-06T10:00:01Z' }), 1, false, run);
      await page.waitForFunction(() => !document.querySelector('[data-dlux-update-dismiss]').disabled, null, { timeout: 6000 });
      const shown = await page.evaluate(() => window.__s.shown);
      await dismiss().click();
      await page.waitForFunction(() => window.__s.toasts.length > 0, null, { timeout: 20000 });
      await page.waitForTimeout(300);
      const now = await page.evaluate(() => ({
        shown: window.__s.shown, open: document.querySelector('#dluxUpdateReviewModal').dataset.open, toasts: window.__s.toasts,
        log: document.querySelector('[data-dlux-update-progress-log]').textContent, error: document.querySelector('[data-dlux-update-error]').textContent,
        red: document.querySelector('[data-dlux-update-progress-bar]').classList.contains('bg-danger'),
      }));
      assert.deepEqual(now, { shown, open: 'false', toasts: ['Pull failed.'], log: 'pulled; recreated', error: '', red: true });
      assert.deepEqual(errors, []);
      await page.close();
    });
  }

  test('neither a refused password nor the last inline reason stays in the window', async () => {
    const run = { ...LAST_RUN, status: 'failed', error: 'the old inline reason' };
    const errors = await openUpdater('completed', () => ({ status: 'pulling', request_token: 'img1', updated_at: '2026-10-06T10:00:01Z' }), 0, false, run, { refuseOnce: true });
    const error = page.locator('[data-dlux-update-error]');
    await page.waitForFunction(() => document.querySelector('[data-dlux-update-error]').textContent === 'Wrong password.');
    // News of the page arrives while the dialog is open.
    await page.evaluate(() => { window.__s.ahead = 120000; document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForTimeout(400);
    assert.equal(await error.textContent(), 'Wrong password.');
    await page.locator('input[name="current_password"]').fill('pw');
    await page.locator('input[name="current_password"]').press('Enter');
    await page.waitForFunction(() => document.querySelector('[data-dlux-update-progress-bar]').style.width === '38%', null, { timeout: 6000 });
    assert.equal(await error.textContent(), '');
    assert.equal(await error.isVisible(), false);
    assert.deepEqual(errors, []);
    await page.close();
  });

  test('a second try in the same window starts clean', async () => {
    const refused = { status: 'failed', error: 'Refused by the version gate.', request_token: 'img1', updated_at: '2026-10-06T10:00:01Z' };
    let second = false;
    const errors = await openUpdater('completed', () => (second ? { status: 'pulling', request_token: 'img2', updated_at: '2026-10-06T10:02:00Z' } : refused));
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-dismiss]').disabled, null, { timeout: 6000 });
    await dismiss().click();
    await page.locator('[data-dlux-update-image]').click();
    await page.locator('input[name="current_password"]').fill('pw');
    await page.locator('[data-dlux-update-submit]').click();
    await page.waitForFunction(() => window.__s.tries === 2 && document.querySelector('[data-dlux-update-dismiss]').disabled);
    const look = () => page.evaluate(() => [
      document.querySelector('[data-dlux-update-progress-title]').textContent,
      document.querySelector('[data-dlux-update-progress-bar]').classList.contains('bg-danger'),
      document.querySelector('[data-dlux-update-progress-bar]').style.width,
      document.querySelector('[data-dlux-update-progress-status]').textContent.includes('version gate'),
    ]);
    assert.deepEqual(await look(), ['عملية تحديث قيد التنفيذ', false, '4%', false]);
    await page.waitForTimeout(2500);
    assert.deepEqual(await look(), ['عملية تحديث قيد التنفيذ', false, '4%', false], 'the first try is still in the file');
    second = true;
    await page.waitForFunction(() => document.querySelector('[data-dlux-update-progress-bar]').style.width === '38%', null, { timeout: 6000 });
    assert.equal(await dismiss().isDisabled(), true);
    assert.deepEqual(errors, []);
    await page.close();
  });

  for (const [title, statusFile] of [
    ['before the file is touched', () => ({ ...FIRST_TRY, request_token: 'img0' })],
    ['during the backup before it', () => ({ status: 'preparing', updated_at: '2026-10-06T10:00:00Z' })],
  ]) {
    test(`an update that ends ${title} says its own reason`, async () => {
      const errors = await openUpdater('failed', statusFile, 2);
      await page.waitForTimeout(4500);
      assert.equal(await dismiss().isDisabled(), true, 'nobody knows yet');
      await page.evaluate(() => { window.__s.ahead = 21000; });
      await unlocked();
      assert.equal(await says(), 'Pull failed.');
      assert.equal(await page.evaluate(() => window.__s.polls), 6, 'a running update keeps the page waiting');
      assert.deepEqual(errors, []);
      await page.close();
    });
  }

  test('a failed update unlocks the modal without offering Finish or reloading', async () => {
    const errors = await openUpdater('failed');
    await page.waitForFunction(() => window.__s.polls >= 4 && !document.querySelector('[data-dlux-update-dismiss]').disabled, null, { timeout: 25000 });
    assert.equal(await dismiss().textContent(), 'Cancel');
    assert.match(await page.locator('[data-dlux-update-progress-bar]').getAttribute('class'), /bg-danger/);
    assert.equal(await page.locator('[data-dlux-update-progress-title]').textContent(), 'فشلت عملية التحديث');
    await dismiss().click();
    await page.waitForTimeout(500);
    assert.equal(loads['/updater'], 1);
    assert.deepEqual(errors, []);
    await page.close();
  });
});
