// The Updates card through its whole click -> spinner -> poll -> re-render cycle.
//
// ops_rows.test.mjs renders fixed states, so it never meets the shared loading
// button, which REPLACES a button's icon with a spinner while it works and rebuilds
// the button from an HTML snapshot when it stops. A script that kept hold of the
// icon element it found at page load then updates a detached node: the row never
// turns green after a check until the page is reloaded. Here the real scripts run
// with the real helper against a stateful stub of the server.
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
const PORT = 8743 + Number(process.env.E2E_PORT_SHIFT || 0);
const BASE = `http://localhost:${PORT}`;

const UPDATER = `
<div class="dlux-updater" data-dlux-updater data-can-manage="true" data-state-url="/u/state" data-check-url="/u/check"
     data-label-running="Update in progress" data-label-completed="Update completed" data-label-failed="Update failed"
     data-label-undone="The update failed and was undone" data-stage-backing-up="Taking a backup" data-stage-applying="Handing over"
     data-label-worker-stopped="The worker is down. Run ./start.sh." data-stage-staging="Preparing" data-stage-restarting="Restarting" data-stage-verifying-health="Waiting for the site"
     data-stage-rolling-back="Going back" data-stage-finishing="Finishing"
     data-apply-url="/u/apply" data-label-finish="Finish" data-label-generic-changes="Bug fixes and improvements"
     data-label-check-no-answer="Composer has not finished the update check yet."
     data-label-check-no-report="Composer has not reported yet." data-label-held-no-reason="no reason"
     data-label-held="DjangoLux {version} is held back ({reason}). Run update --version {version}."
     data-label-last-check="Last check" data-label-image-local="Local build: not compared with the registry"
     data-label-rollback-key-revert="revert the key first" data-label-rollback-schema-warning="code only"
     data-label-policy-inline="inline only" data-label-policy-none="all off" data-label-policy-partial="some only."
     data-label-policy-with-image="dlux with image." data-label-policy-no-inline="dlux from server."
     data-label-policy-no-image="image from server." data-label-policy-no-composer="composer from server."
     data-label-policy-mismatch="app {web}, pair {resident}." data-label-policy-invalid="unknown value."
     data-label-wheel-available="DjangoLux {version} is available." data-label-image-available="Application update available" data-label-image-unchecked="Not checked yet"
     data-label-image-unreadable="Registry unreadable" data-label-image-stack-schema="needs {required}, has {deployed}."
     data-label-baked-dlux="baked dlux" data-note-baked-dlux="DjangoLux version baked into this image">
  <div class="dlux-upd-row">
    <button type="button" class="dlux-upd-ic" title="Check for updates" aria-label="Check for updates" data-dlux-update-check><i class="bi bi-arrow-clockwise" data-dlux-check-glyph></i></button>
    <button type="button" class="dlux-upd-ic dlux-upd-ic--avail" data-dlux-update-review hidden><i class="bi bi-arrow-down-circle-fill"></i></button>
    <span data-dlux-update-active></span><span data-dlux-update-latest></span>
    <span data-dlux-wheel-target hidden></span><button type="button" data-dlux-update-rollback hidden></button><button type="button" data-dlux-release-notes hidden></button>
  </div>
  <div class="dlux-upd-row">
    <button type="button" class="dlux-upd-ic" title="Check for an application update" aria-label="Check for an application update" data-dlux-image-check><i class="bi bi-arrow-clockwise" data-dlux-check-glyph></i></button>
    <i class="bi bi-box-seam dlux-upd-ic dlux-upd-ic--static" data-dlux-image-ok role="img" aria-label="Not checked yet" data-title-base="The application image is up to date"></i>
    <button type="button" class="dlux-upd-ic dlux-upd-ic--avail" data-dlux-update-image title="Application update available" hidden><i class="bi bi-arrow-down-circle-fill"></i></button>
    <span data-dlux-image-name>Application</span><span data-dlux-app-version></span>
    <span data-dlux-image-target hidden></span><span data-dlux-image-digest></span>
  </div>
  <div class="text-warning" data-dlux-update-degraded role="status" hidden>
    <span class="fw-semibold">DjangoLux is degraded.</span> <span dir="auto" data-dlux-update-degraded-reason></span>
  </div>
  <div data-dlux-update-held hidden></div>
  <div data-dlux-update-policy-note hidden></div>
  <div data-dlux-update-run-status></div>
</div>
<div id="dluxUpdateReviewModal">
  <h5 data-dlux-update-modal-title></h5>
  <div data-dlux-update-review-panel>
    <span data-dlux-update-target></span><span data-dlux-update-baked hidden></span>
    <div data-dlux-update-summary></div><div data-dlux-update-compatibility></div><div data-dlux-update-schema-note class="d-none"></div><div data-dlux-update-maintenance></div>
    <div data-dlux-update-password-wrap><input type="password" name="current_password" required></div>
  </div>
  <div data-dlux-update-progress-panel hidden>
    <strong data-dlux-update-progress-title></strong><span data-dlux-update-progress-status></span>
    <div data-dlux-update-progress><div class="progress-bar" data-dlux-update-progress-bar></div></div>
    <pre data-dlux-update-progress-log></pre>
  </div>
  <div data-dlux-update-error hidden></div>
  <details data-dlux-update-failure hidden><summary>What the services reported</summary><pre data-dlux-update-failure-text></pre></details>
  <button type="button" class="d-none" data-dlux-update-recheck>Re-check</button>
  <button type="button" class="btn btn-secondary" data-bs-dismiss="modal" data-dlux-update-dismiss>Cancel</button>
  <button type="button" data-dlux-update-submit></button>
</div>
<div id="dluxReleaseNotesModal">
  <h5 data-dlux-notes-title>Release notes for the installed version</h5>
  <p data-dlux-notes-summary></p><div data-dlux-notes-highlights></div>
  <a data-dlux-notes-link hidden>Full release page</a>
</div>`;

const OPS_ROW = (name, check, action, extra = '') => `
<div class="dlux-upd-row">
  <button type="button" class="dlux-upd-ic" data-dlux-ops-check="${check}" title="check ${name}"><i class="bi bi-arrow-clockwise" data-dlux-ops-glyph="${check}"></i></button>
  <button type="button" class="dlux-upd-ic dlux-upd-ic--avail" data-dlux-ops-open="${action}" hidden><i class="bi bi-arrow-down-circle-fill"></i></button>
  <span class="dlux-upd-name">${name}</span>${extra}
</div>`;

const OPS = `
<div class="dlux-ops" data-dlux-ops data-state-url="/o/state" data-run-url="/o/run" data-can-manage="true"
     data-label-never="Not checked yet" data-label-clean="No problems found"
     data-label-summary="{fail} problem(s), {warn} warning(s)" data-label-apply="Apply" data-label-last-check="Last check"
     data-label-composer-unknown="Could not check for a Composer update: {reason}"
     data-label-no-repair="No automatic repair is available for these findings.">
  ${OPS_ROW('Deployment', 'check', 'check-fix-apply', '<span data-dlux-ops-summary></span>')}
  <button type="button" data-dlux-ops-results hidden><i class="bi bi-list-check"></i></button>
  ${OPS_ROW('Resident Composer', 'agent-check', 'agent-update', '<span data-dlux-ops-composer-version></span><span data-dlux-ops-composer-target hidden></span>')}
  <div data-dlux-ops-composer-notice hidden></div>
  <div data-dlux-ops-status hidden></div>
</div>
<div id="dluxOpsResultModal">
  <h5 data-dlux-ops-modal-title>Deployment check</h5><p data-dlux-ops-modal-intro>intro</p>
  <ul data-dlux-ops-findings></ul>
  <div data-dlux-ops-norepair hidden></div>
  <div data-dlux-ops-repairs hidden><div data-dlux-ops-diffs></div></div>
  <div data-dlux-ops-confirm hidden><input type="password" data-dlux-ops-password></div>
  <div data-dlux-ops-confirm-note></div><div data-dlux-ops-error hidden></div>
  <button type="button" data-dlux-ops-offer hidden>Apply repairs</button>
  <button type="button" data-dlux-ops-submit hidden></button>
</div>`;

const page_html = (body, scripts) => `<!doctype html><html><head><meta charset="utf-8"><meta name="csrf-token" content="tok"></head>
<body>${body}${scripts.map((s) => `<script src="${s}"></script>`).join('')}</body></html>`;

const PAGES = {
  '/updater': page_html(UPDATER, ['/dlux/base/js/lazy.js', '/dlux/helpers/loading_button/js/main.js', '/dlux/system/js/release_notes.js', '/dlux/system/js/updater.js']),
  // The state address as the site writes it: the page makes a run's own address from it.
  '/updater-running': page_html(UPDATER.replace('/u/state', '/u/state/'), ['/dlux/base/js/lazy.js', '/dlux/helpers/loading_button/js/main.js', '/dlux/system/js/release_notes.js', '/dlux/system/js/updater.js']),
  '/ops': page_html(OPS, ['/dlux/base/js/lazy.js', '/dlux/helpers/loading_button/js/main.js', '/dlux/system/js/ops.js']),
};

const OPERATIONS = [
  { name: 'check', label: 'Run deployment check', changes_deployment: false, needs_preview: false, available: true, unavailable_reason: '' },
  { name: 'agent-check', label: 'Check the resident Composer', changes_deployment: false, needs_preview: false, available: true, unavailable_reason: '' },
  { name: 'agent-update', label: 'Update resident Composer', changes_deployment: true, needs_preview: false, available: true, unavailable_reason: '' },
  { name: 'check-fix-apply', label: 'Apply repairs', changes_deployment: true, needs_preview: true, available: true, unavailable_reason: '' },
];

let server;
let browser;
let page;
let loads = {};

before(async () => {
  server = http.createServer((req, res) => {
    const url = req.url.split('?')[0];
    loads[url] = (loads[url] || 0) + 1;
    if (PAGES[url]) {
      res.writeHead(200, { 'Content-Type': 'text/html' });
      res.end(PAGES[url]);
      return;
    }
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

/** A stateful stand-in for the server: `script` decides how each request is answered
 *  (a reply of `{ __status: 503 }` fails with that status). `setup` runs first. */
async function open(route, script, initial, setup = '') {
  loads = {};
  page = await browser.newPage();
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  if (setup) await page.addInitScript(setup);
  await page.addInitScript(({ body, init }) => {
    window.bootstrap = { Modal: class {
      constructor(e) {
        this.e = e;
        document.addEventListener('click', (event) => {
          const dismiss = event.target.closest('[data-bs-dismiss="modal"]');
          if (dismiss && this.e.contains(dismiss) && !dismiss.disabled) this.hide();
        });
      }
      show() { this.e.dataset.open = 'true'; }
      hide() {
        const veto = new Event('hide.bs.modal', { cancelable: true });
        this.e.dispatchEvent(veto);
        if (veto.defaultPrevented) return;
        this.e.dataset.open = 'false';
        this.e.dispatchEvent(new Event('hidden.bs.modal'));
      }
    } };
    window.__server = init;
    window.__posted = [];
    window.__calls = {};
    const reply = (payload) => {
      const status = (payload && payload.__status) || 200;
      return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(payload) });
    };
    window.fetch = (url, options = {}) => {
      const key = String(url);
      window.__calls[key] = (window.__calls[key] || 0) + 1;
      if (options.method === 'POST') {
        const body = {};
        (options.body || new FormData()).forEach((v, k) => { body[k] = v; });
        window.__posted.push({ url: key, body });
      }
      return reply(window.__respond(key, options, window.__calls[key]));
    };
    window.__respond = new Function('url', 'options', 'n', body);
  }, { body: script, init: initial });
  await page.goto(`${BASE}${route}`, { waitUntil: 'networkidle' });
  return errors;
}

const closePage = async () => { await page?.close(); };

const UPDATER_STATE = (over = {}) => ({
  active_version: '1.10.0', latest_version: '1.10.0', latest_compatible: false, last_checked_at: null,
  last_check_error: '', previous_version: '', skipped_versions: [], update_channel: 'stable', can_manage: true,
  image: { image: 'example/shop:latest', app_version: '0.9.0', running_digest: 'sha256:aaaaaaaaaaaaaaaa', checked_at: '' },
  image_update_available: false, image_update_target: '', ...over,
});

const UPDATER_SCRIPT = `
  const s = window.__server;
  if (url === '/u/state') return { ok: true, state: s.state, run: null, image_update: null };
  if (url === '/u/check') return { ok: true, run: { token: 't1', action: 'check', status: 'checking', active: true }, run_url: '/u/runs/t1/', state: s.state };
  if (url === '/u/runs/t1/') {
    if (n < 2) return { ok: true, run: { token: 't1', action: 'check', status: 'checking', active: true } };
    s.state = { ...s.state, last_checked_at: new Date().toISOString() };
    return { ok: true, run: { token: 't1', action: 'check', status: 'completed', active: false } };
  }
  return { ok: true };`;

describe('the DjangoLux row', () => {
  test('a check that finds nothing newer turns the row green without a reload', async () => {
    const errors = await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE() });
    const icon = () => page.locator('[data-dlux-update-check] i').getAttribute('class');
    assert.match(await icon(), /bi-arrow-clockwise/, 'never checked yet: the arrow');

    await page.locator('[data-dlux-update-check]').click();
    await page.waitForFunction(() => window.__calls['/u/runs/t1/'] >= 2
      && !document.querySelector('[data-dlux-update-check]').classList.contains('dlux-btn--loading'), null, { timeout: 12000 });

    assert.match(await icon(), /bi-check-circle-fill/, 'the tick replaces the arrow once the check is done');
    assert.equal(await page.locator('[data-dlux-update-check]').evaluate((el) => el.classList.contains('is-ok')), true);
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('a row that was already checked is green from the start, and stays green after a re-check', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({ last_checked_at: '2026-09-30T10:00:00Z' }) });
    const icon = () => page.locator('[data-dlux-update-check] i').getAttribute('class');
    assert.match(await icon(), /bi-check-circle-fill/);
    await page.locator('[data-dlux-update-check]').click();
    await page.waitForFunction(() => window.__calls['/u/runs/t1/'] >= 2
      && !document.querySelector('[data-dlux-update-check]').classList.contains('dlux-btn--loading'), null, { timeout: 12000 });
    assert.match(await icon(), /bi-check-circle-fill/);
    await closePage();
  });
});

describe('an update while the site restarts under the page', () => {
  // The page asks the site; while that does not answer it reads the file the proxy serves.
  // `turns` holds both answers for each time it asks.
  const SCRIPT = `
    const s = window.__server;
    s.at = s.at || 0;
    const run = (over) => ({ token: 'r1', action: s.action || 'apply', status: 'applying', active: true, report: {}, error: '', progress_log: 'Handed over.', ...over });
    if (url === '/u/state/') return { ok: true, state: s.state, run: run(s.at < s.turns.length ? { status: 'backing_up' } : s.turns.at(-1).site), image_update: null };
    if (url === '/u/runs/r1/') {
      const turn = s.turns[Math.min(s.at, s.turns.length - 1)];
      s.at += 1;
      return turn.site ? { ok: true, run: run(turn.site) } : { __status: 503 };
    }
    if (url === '/_update/status.json') return s.turns[s.at - 1].file;
    return { ok: true };`;
  const WATCH = `
    const real = window.setTimeout;
    window.setTimeout = (run, wait, ...rest) => real(run, (wait || 0) / 10, ...rest);
    window.showToast = (text, kind) => (window.__toasts = window.__toasts || []).push([text, kind || '']);
    window.__seen = [];
    document.addEventListener('DOMContentLoaded', () => {
      const status = document.querySelector('[data-dlux-update-progress-status]');
      new MutationObserver(() => { const last = status.textContent; if (last && window.__seen.at(-1) !== last) window.__seen.push(last); })
        .observe(status, { childList: true, characterData: true, subtree: true });
    });`;
  const mine = (over) => ({ kind: 'package', request_token: 'r1', mode: 'apply', log: ['Staging it', 'Restarting it'], ...over });
  const STALE = { kind: 'inline', run_token: 'r1', action: 'apply', status: 'backing_up' };
  const START = [{ site: { status: 'backing_up' } }, { site: { stage: '' } }, { site: { stage: 'staging' } }];
  const look = () => page.evaluate(() => {
    const text = (name) => document.querySelector(`[data-dlux-update-${name}]`);
    return {
      title: text('progress-title').textContent, status: text('progress-status').textContent, bar: text('progress-bar').className,
      dismiss: text('dismiss').textContent, error: text('error').hidden ? '' : text('error').textContent,
      detail: text('failure').hidden ? '' : text('failure-text').textContent, toasts: window.__toasts || [],
    };
  });
  const until = (name) => page.waitForFunction((wanted) => document.querySelector('[data-dlux-update-progress-title]').textContent === wanted, name, { timeout: 10000 });

  test('every step is shown, and neither the bar nor its words go back', async () => {
    const errors = await open('/updater-running', SCRIPT, { state: UPDATER_STATE(), turns: [...START,
      { file: mine({ status: 'restarting' }) },
      { file: mine({ status: 'verifying_health' }) },
      { site: { stage: 'restarting' } }, // the site is back and read the file a moment earlier
      { file: STALE }, // a Composer that reports nothing leaves DjangoLux's own last word there
      { file: mine({ status: 'verifying_health', request_token: 'another' }) },
      { file: mine({ status: 'completed' }) },
      { site: { status: 'completed', active: false } },
    ] }, WATCH);
    await until('Update completed');
    const seen = await page.evaluate(() => window.__seen);
    assert.deepEqual(seen.map((text) => text.replace(/[\u2068\u2069]/g, '').split(' · ')[0]),
      ['Taking a backup', 'Handing over', 'Preparing', 'Restarting', 'Waiting for the site', 'Finishing', '100%']);
    const percents = seen.map((text) => Number(/(\d+)%/.exec(text)[1]));
    assert.deepEqual(percents, [...percents].sort((a, b) => a - b));
    assert.equal(percents.at(-1), 100);
    const end = await look();
    assert.deepEqual([end.dismiss, end.error, end.detail, end.toasts], ['Finish', '', '', [['Update completed', 'success']]]);
    assert.match(end.bar, /bg-success/);
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('an update that was undone says so, with the reason', async () => {
    const error = 'worker did not start: dlux.W201: no. Rolled back to 1.10.0.';
    const errors = await open('/updater-running', SCRIPT, { state: UPDATER_STATE(), turns: [...START,
      { file: mine({ status: 'restarting' }) },
      { file: mine({ status: 'rolling_back' }) },
      { site: { status: 'rolled_back', active: false, error, report: { composer_detail: 'worker logs:\nW201' } } },
    ] }, WATCH);
    await until('The update failed and was undone');
    assert.ok((await page.evaluate(() => window.__seen)).some((text) => text.startsWith('\u2068Going back\u2069 · ')));
    await page.waitForFunction(() => window.__calls['/u/state/'] >= 2);
    const end = await look();
    assert.deepEqual([end.status, end.error, end.detail], ['', error, 'worker logs:\nW201']);
    assert.notEqual(end.dismiss, 'Finish');
    assert.match(end.bar, /bg-warning/);
    assert.doesNotMatch(end.bar, /bg-success/);
    assert.deepEqual(end.toasts, [[error, 'error']]);
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('an update that could not be undone never reads as undone, and its log does not stay for the next dialog', async () => {
    const error = 'web did not start. The previous release was restored but did not become healthy either.';
    await open('/updater-running', SCRIPT, { state: UPDATER_STATE({ latest_version: '1.10.1', latest_compatible: true, last_checked_at: '2026-09-30T10:00:00Z' }), turns: [...START,
      { site: { status: 'failed', active: false, error, report: { composer_detail: 'web logs:\nW201' } } },
    ] }, WATCH);
    await until('Update failed');
    await page.waitForFunction(() => window.__calls['/u/state/'] >= 2);
    assert.deepEqual([(await look()).error, (await look()).detail], [error, 'web logs:\nW201']);
    await page.locator('[data-dlux-update-dismiss]').click();
    await page.locator('[data-dlux-update-review]').click();
    assert.equal((await look()).detail, '');
    await closePage();
  });

  test('the first lines of the log stay while the site restarts', async () => {
    await open('/updater-running', SCRIPT, { state: UPDATER_STATE(), turns: [
      { site: { stage: 'staging', progress_log: 'Backed up.\nHanded over.', stage_log: ['Staging it'] } },
      { file: mine({ status: 'restarting' }) }, { file: mine({ status: 'restarting' }) }, { file: mine({ status: 'restarting' }) },
      { site: { stage: 'verifying_health', progress_log: 'Backed up.\nHanded over.', stage_log: ['Staging it', 'Restarting it', 'Waiting'] } },
      { site: { status: 'completed', active: false } },
    ] }, WATCH);
    const log = () => page.locator('[data-dlux-update-progress-log]').evaluate((el) => Array.from(el.children, (row) => row.textContent));
    await page.waitForFunction(() => /Restarting/.test(document.querySelector('[data-dlux-update-progress-status]').textContent));
    assert.deepEqual(await log(), ['Backed up.', 'Handed over.', 'Staging it', 'Restarting it']);
    await until('Update completed');
    await closePage();
  });

  const button = () => page.evaluate(() => {
    const dismiss = document.querySelector('[data-dlux-update-dismiss]');
    return [dismiss.textContent, dismiss.disabled];
  });
  const isOpen = () => page.evaluate(() => document.getElementById('dluxUpdateReviewModal').dataset.open);
  const asked = async (more) => {
    const from = await page.evaluate(() => window.__calls['/u/runs/r1/'] || 0);
    await page.waitForFunction((wanted) => window.__calls['/u/runs/r1/'] >= wanted, from + more, { timeout: 10000 });
  };

  test('without a worker the window says what to do and can be closed, until the worker is back', async () => {
    const SAYS = SCRIPT.replace("{ ok: true, run: run(turn.site) }", "{ ok: true, run: run(turn.site), worker_stopped: Boolean(s.stopped) }");
    const errors = await open('/updater-running', SAYS, { state: UPDATER_STATE(), turns: [{ site: { status: 'backing_up' } }] }, WATCH);
    await asked(1);
    assert.deepEqual([await button(), (await look()).error], [['Cancel', true], '']);
    // It stops while the page is open.
    await page.evaluate(() => { window.__server.stopped = true; });
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-dismiss]').disabled);
    assert.deepEqual([await button(), (await look()).error], [['Close', false], 'The worker is down. Run ./start.sh.']);
    assert.deepEqual((await look()).toasts, []);
    await page.locator('[data-dlux-update-dismiss]').click();
    await asked(3);
    assert.equal(await isOpen(), 'false', 'it stays closed');
    assert.equal(await page.locator('[data-dlux-update-run-status]').textContent(), 'The worker is down. Run ./start.sh.');
    await page.evaluate(() => { window.__server.stopped = false; });
    await page.waitForFunction(() => document.getElementById('dluxUpdateReviewModal').dataset.open === 'true', null, { timeout: 5000 });
    assert.deepEqual([await button(), (await look()).error], [['Cancel', true], '']);
    assert.equal(await page.locator('[data-dlux-update-run-status]').textContent(), '');
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('a page opened when the worker is long gone, and the end of that update', async () => {
    const SAYS = SCRIPT.replace("{ ok: true, run: run(turn.site) }", "{ ok: true, run: run(turn.site), worker_stopped: s.at < 4 }");
    await open('/updater-running', SAYS, { state: UPDATER_STATE({ worker_stopped: true }), turns: [
      ...Array(3).fill({ site: { status: 'backing_up' } }), { site: { status: 'completed', active: false } },
    ] }, WATCH);
    assert.deepEqual([await button(), (await look()).error], [['Close', false], 'The worker is down. Run ./start.sh.']);
    await until('Update completed');
    assert.deepEqual([await button(), (await look()).error], [['Finish', false], '']);
    await closePage();
  });

  test('a request refused beside another update leaves no error under that one', async () => {
    const REFUSED = `
      const s = window.__server;
      const run = { token: 'r2', action: 'apply', status: s.done ? 'completed' : 'backing_up', active: !s.done, report: {}, error: '', progress_log: '' };
      if (url === '/u/apply') { s.taken = true; return { __status: 409, ok: false, error: 'Another update is running.' }; }
      if (url === '/u/state/') return { ok: true, state: s.state, run: s.taken ? run : null, image_update: null };
      if (url === '/u/runs/r2/') return { ok: true, run };
      return { ok: true };`;
    await open('/updater-running', REFUSED, { state: UPDATER_STATE({ latest_version: '1.10.1', latest_compatible: true, last_checked_at: '2026-09-30T10:00:00Z' }) }, WATCH);
    await page.locator('[data-dlux-update-review]').click();
    await page.locator('input[name="current_password"]').fill('pw');
    await page.locator('[data-dlux-update-submit]').click();
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-error]').hidden);
    assert.equal((await look()).error, 'Another update is running.');
    await page.evaluate(() => {
      const now = Date.now.bind(Date);
      Date.now = () => now() + 120000;
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await until('Update in progress');
    assert.equal((await look()).error, '');
    await page.evaluate(() => { window.__server.done = true; });
    await until('Update completed');
    assert.deepEqual([(await look()).error, (await look()).dismiss], ['', 'Finish']);
    await closePage();
  });

  test('a rollback somebody asked for is a success', async () => {
    await open('/updater-running', SCRIPT, { state: UPDATER_STATE(), action: 'rollback', turns: [
      { site: { status: 'backing_up' } }, { file: mine({ mode: 'rollback', status: 'switching' }) },
      { site: { status: 'rolled_back', active: false } },
    ] }, WATCH);
    await until('Update completed');
    const end = await look();
    assert.deepEqual([end.dismiss, end.error], ['Finish', '']);
    assert.match(end.bar, /bg-success/);
    await closePage();
  });
});

describe('what Composer holds back or has not told', () => {
  test('a release held back after a failed update is named with its reason', async () => {
    const errors = await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      last_checked_at: '2026-09-30T10:00:00Z',
      held_releases: [{ version: '1.12.0', reason: '<b>stopped</b>' }, { version: '1.11.0', reason: '' }],
    }) });
    const note = page.locator('[data-dlux-update-held]');
    assert.equal(await note.isVisible(), true);
    assert.equal((await note.textContent()).replace(/[\u2068\u2069]/g, ''),
      'DjangoLux 1.12.0 is held back (<b>stopped</b>). Run update --version 1.12.0. '
      + 'DjangoLux 1.11.0 is held back (no reason). Run update --version 1.11.0.');
    assert.deepEqual(errors, []);
    await closePage();
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE() });
    assert.equal(await page.locator('[data-dlux-update-held]').isVisible(), false);
    await closePage();
  });

  test('a missing report is worded in the language of the page', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      last_checked_at: '2026-09-30T10:00:00Z', last_check_error: 'English text', last_check_error_code: 'no_report',
    }) });
    assert.equal(await page.locator('[data-dlux-update-run-status]').textContent(), 'Composer has not reported yet.');
    await closePage();
  });
});

describe('a check Composer does not finish in time', () => {
  const look = () => page.evaluate(() => ({
    status: document.querySelector('[data-dlux-update-run-status]').textContent,
    glyph: document.querySelector('[data-dlux-update-check] i').className,
    ok: document.querySelector('[data-dlux-update-check]').classList.contains('is-ok'),
  }));

  test('says so instead of showing the tick, and the late answer replaces it', async () => {
    const errors = await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      last_checked_at: '2026-09-30T10:00:00Z', last_check_error: 'Composer has not finished.', last_check_error_code: 'no_answer',
    }) });
    assert.deepEqual(await look(), {
      status: 'Composer has not finished the update check yet.', glyph: 'bi bi-arrow-clockwise', ok: false,
    });
    await page.evaluate(() => {
      window.__server.state = { ...window.__server.state, last_check_error: '', last_check_error_code: '' };
      const now = Date.now; // the card looks again at most every half minute
      Date.now = () => now() + 31000;
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await page.waitForFunction(() => document.querySelector('[data-dlux-update-check]').classList.contains('is-ok'), null, { timeout: 5000 });
    assert.deepEqual(await look(), { status: '', glyph: 'bi bi-check-circle-fill', ok: true });
    assert.deepEqual(errors, []);
    await closePage();
  });
});

describe('the deployment update policy', () => {
  const policyState = (paths, over = {}) => {
    const value = paths.length === 3 ? 'all' : (paths.join(',') || 'none');
    return UPDATER_STATE({
      latest_version: '1.10.1', latest_compatible: true, last_checked_at: '2026-09-30T10:00:00Z',
      image_update_available: true, image_update_target: '0.9.1',
      update_policy: {
        policy: value, configured: value, configured_valid: true, resident: value, mismatch: false, resident_unenforced: false,
        allows_inline: paths.includes('inline'), allows_image: paths.includes('image'), allows_composer: paths.includes('composer'),
        ...over,
      },
    });
  };
  const look = () => page.evaluate(() => ({
    note: document.querySelector('[data-dlux-update-policy-note]').textContent,
    inline: !document.querySelector('[data-dlux-update-review]').hidden,
    image: !document.querySelector('[data-dlux-update-image]').hidden,
  }));
  const CASES = [
    [['inline', 'image', 'composer'], '', true, true],
    [['image', 'composer'], 'some only. dlux with image.', false, true],
    [['image'], 'some only. dlux with image. composer from server.', false, true],
    [['composer'], 'some only. dlux from server. image from server.', false, false],
    [['inline', 'image'], 'some only. composer from server.', true, true],
    [['inline'], 'inline only', true, false],
    [[], 'all off', false, false],
  ];
  for (const [paths, note, inline, image] of CASES) {
    test(`${paths.join(',') || 'none'}: offers only what it allows and says where the rest comes from`, async () => {
      const errors = await open('/updater', UPDATER_SCRIPT, { state: policyState(paths) });
      assert.deepEqual(await look(), { note, inline, image });
      assert.deepEqual(errors, []);
      await closePage();
    });
  }

  test('two different values: only what both allow, and both are named', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: policyState(['image'], { configured: 'image,composer', resident: 'inline,image', mismatch: true }) });
    assert.deepEqual(await look(), {
      note: 'some only. dlux with image. composer from server. app image,composer, pair inline,image.', inline: false, image: true,
    });
    await closePage();
  });
});

describe('a degraded runtime', () => {
  const REASON = 'Image below the release floor: DjangoLux 1.17.99 needs a project image with DjangoLux 1.17.99 or later.';
  const look = () => page.evaluate(() => ({
    hidden: document.querySelector('[data-dlux-update-degraded]').hidden,
    reason: document.querySelector('[data-dlux-update-degraded-reason]').textContent,
    glyph: document.querySelector('[data-dlux-update-check] i').className,
    warn: document.querySelector('[data-dlux-update-check]').classList.contains('dlux-upd-ic--warn'),
    ok: document.querySelector('[data-dlux-update-check]').classList.contains('is-ok'),
  }));

  test('is marked on the card with its reason, never as a tick', async () => {
    const errors = await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      last_checked_at: '2026-09-30T10:00:00Z', degraded: true, degraded_reason: REASON,
    }) });
    assert.deepEqual(await look(), {
      hidden: false, reason: REASON, glyph: 'bi bi-exclamation-triangle-fill', warn: true, ok: false,
    });
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('clears once the state does', async () => {
    const errors = await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      last_checked_at: '2026-09-30T10:00:00Z', degraded: false, degraded_reason: '',
    }) });
    assert.deepEqual(await look(), { hidden: true, reason: '', glyph: 'bi bi-check-circle-fill', warn: false, ok: true });
    assert.deepEqual(errors, []);
    await closePage();
  });
});

// The server finishes the check `takes` ms after it was queued, and from then on
// every endpoint says so; `runFails` makes the run endpoint answer 503 after its
// first reply, as a proxy can while web restarts.
const SETTLE_SCRIPT = `
  const s = window.__server;
  const run = (status, active) => ({ token: 't1', action: 'check', status, active });
  const finished = Boolean(s.queuedAt) && Date.now() - s.queuedAt >= (s.takes || 2000);
  const current = !s.queuedAt ? null : (finished ? run('completed', false) : run('checking', true));
  const state = finished ? { ...s.state, ...s.after } : (s.queuedAt ? { ...s.state, active_run_token: 't1' } : s.state);
  if (url === '/u/check') {
    s.queuedAt = Date.now();
    return { ok: true, run: run('queued', true), run_url: '/u/runs/t1/', state: { ...s.state, active_run_token: 't1' } };
  }
  if (url === '/u/state') return { ok: true, state, run: current, image_update: null };
  if (url === '/u/runs/t1/') return s.runFails && n > 1 ? { __status: 503 } : { ok: true, run: current };
  return { ok: true };`;

const FOUND = { latest_version: '1.10.1', latest_compatible: true, last_checked_at: '2026-10-30T06:14:36Z' };

const settled = () => page.evaluate(() => {
  const check = document.querySelector('[data-dlux-update-check]');
  return {
    spinning: check.classList.contains('dlux-btn--loading'),
    checkHidden: check.hidden,
    reviewHidden: document.querySelector('[data-dlux-update-review]').hidden,
  };
});

describe('a check settles on its result without a reload', () => {
  test('when the run poll stops answering, the state still ends the spinner', async () => {
    const errors = await open('/updater', SETTLE_SCRIPT, { state: UPDATER_STATE(), after: FOUND, runFails: true });
    await page.locator('[data-dlux-update-check]').click();
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-check]').classList.contains('dlux-btn--loading'),
      null, { timeout: 12000 });
    assert.deepEqual(await settled(), { spinning: false, checkHidden: true, reviewHidden: false },
      'the review icon replaces the spinner once the state reports the finished check');
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('a tab that was in the background settles as soon as it is visible again', async () => {
    // Chrome's intensive throttling: a hidden page's chained timers wake at most
    // once a minute, so the run poll alone may not look again for a long while.
    const background = `
      window.__hidden = false;
      Object.defineProperty(Document.prototype, 'hidden', { configurable: true, get: () => window.__hidden });
      Object.defineProperty(Document.prototype, 'visibilityState', { configurable: true, get: () => (window.__hidden ? 'hidden' : 'visible') });
      const realSetTimeout = window.setTimeout.bind(window);
      window.setTimeout = (fn, ms, ...args) => realSetTimeout(fn, window.__hidden ? Math.max(ms || 0, 60000) : ms, ...args);`;
    const errors = await open('/updater', SETTLE_SCRIPT, { state: UPDATER_STATE(), after: FOUND, takes: 2500 }, background);
    await page.locator('[data-dlux-update-check]').click();
    await page.evaluate(() => { window.__hidden = true; });
    await page.waitForTimeout(4000);
    assert.equal((await settled()).spinning, true, 'still in the background: nothing has looked yet');

    await page.evaluate(() => { window.__hidden = false; document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-check]').classList.contains('dlux-btn--loading'),
      null, { timeout: 3000 });
    assert.deepEqual(await settled(), { spinning: false, checkHidden: true, reviewHidden: false });
    assert.deepEqual(errors, []);
    await closePage();
  });
});

const REVIEW_SCRIPT = `
  const s = window.__server;
  if (url === '/u/state') return { ok: true, state: s.state, run: s.run || null, image_update: null };
  if (url === '/u/apply') {
    s.queuedAt = Date.now();
    s.run = { token: 'a1', action: 'apply', status: 'queued', active: true };
    return { ok: true, run: s.run, run_url: '/u/runs/a1/', state: { ...s.state, active_run_token: 'a1' } };
  }
  if (url === '/u/runs/a1/') {
    const done = Date.now() - s.queuedAt >= 2500;
    s.run = done
      ? { token: 'a1', action: 'apply', status: s.outcome, active: false, error: s.outcome === 'failed' ? 'Composer could not apply the release (exit 1).' : '' }
      : { token: 'a1', action: 'apply', status: 'applying', active: true };
    if (done && s.outcome === 'completed') s.state = { ...s.state, active_version: '1.10.1', latest_compatible: false };
    return { ok: true, run: { ...s.run, progress_log: 'Started apply request.' } };
  }
  return { ok: true };`;

const OFFER = (manifest) => UPDATER_STATE({ last_checked_at: '2026-10-30T06:14:36Z', latest_version: '1.10.1', latest_compatible: true, latest_manifest: manifest });

const reviewNotes = () => page.locator('[data-dlux-update-summary] li').allTextContents();

describe('the review dialog shows the release it offers', () => {
  test('a release with highlights lists them, the generic line last', async () => {
    await open('/updater', REVIEW_SCRIPT, { state: OFFER({
      version: '1.10.1', summary: 'Patch beta: forms save once.', highlights: ['Save submits once.', 'The PDF viewer downloads once.'],
    }) });
    await page.locator('[data-dlux-update-review]').click();
    assert.deepEqual(await reviewNotes(), ['Save submits once.', 'The PDF viewer downloads once.', 'Bug fixes and improvements']);
    await closePage();
  });

  test('a release with only a summary shows the summary, not just "Bug fixes and improvements"', async () => {
    await open('/updater', REVIEW_SCRIPT, { state: OFFER({ version: '1.10.1', summary: 'Patch beta: forms save once.', highlights: [] }) });
    await page.locator('[data-dlux-update-review]').click();
    assert.deepEqual(await reviewNotes(), ['Patch beta: forms save once.', 'Bug fixes and improvements']);
    await closePage();
  });
});

// What reconcile records from each release's own package: the installed one
// (`active_manifest`) and the rollback target (`previous_manifest`).
const NOTES = (version, highlights) => ({
  version, summary: `DjangoLux ${version}.`, highlights,
  release_url: `https://github.com/debeski/django-lux/releases/tag/v${version}`,
});

describe('the installed release and the rollback target show their own notes', () => {
  test('a release without recorded notes offers no notes button', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({ active_manifest: {} }) });
    assert.equal(await page.locator('[data-dlux-release-notes]').isVisible(), false);
    await closePage();
  });

  test('the notes button opens what the installed release says about itself', async () => {
    const errors = await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      active_manifest: NOTES('1.10.0', ['Rows, not buttons.', 'Faster PDF opening.']),
    }) });
    const button = page.locator('[data-dlux-release-notes]');
    assert.equal(await button.isVisible(), true);
    await button.click();
    const modal = page.locator('#dluxReleaseNotesModal');
    assert.equal(await modal.getAttribute('data-open'), 'true');
    assert.equal(await modal.locator('[data-dlux-notes-title]').textContent(), 'Release notes for the installed version — v1.10.0');
    assert.equal(await modal.locator('[data-dlux-notes-summary]').textContent(), 'DjangoLux 1.10.0.');
    assert.deepEqual(await modal.locator('[data-dlux-notes-highlights] li').allTextContents(),
      ['Rows, not buttons.', 'Faster PDF opening.', 'Bug fixes and improvements']);
    assert.equal(await modal.locator('[data-dlux-notes-link]').getAttribute('href'),
      'https://github.com/debeski/django-lux/releases/tag/v1.10.0');
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('English notes on an Arabic page keep their full stop at the end', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({ active_manifest: NOTES('1.10.0', ['Rows, not buttons.']) }) });
    const ends = await page.evaluate(() => {
      document.documentElement.dir = 'rtl';
      document.querySelector('[data-dlux-release-notes]').click();
      return ['[data-dlux-notes-summary]', '[data-dlux-notes-highlights] li'].map((selector) => {
        const walker = document.createTreeWalker(document.querySelector(selector), NodeFilter.SHOW_TEXT);
        const text = walker.nextNode();
        const box = (from) => { const range = document.createRange(); range.setStart(text, from); range.setEnd(text, from + 1); return range.getBoundingClientRect(); };
        return { text: text.data, after: box(text.length - 1).left >= box(0).right };
      });
    });
    assert.deepEqual(ends, [{ text: 'DjangoLux 1.10.0.', after: true }, { text: 'Rows, not buttons.', after: true }]);
    await closePage();
  });

  for (const [needsRevert, note, tone] of [[true, 'revert the key first', 'alert-danger'], [false, 'code only', 'alert-warning']]) {
    test(`a rollback below 1.19 ${needsRevert ? 'says what to run first' : 'is offered'} when its secrets ${needsRevert ? 'need' : 'do not need'} the earlier key`, async () => {
      const errors = await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
        active_version: '1.19.0', previous_version: '1.18.10', last_checked_at: '2026-09-30T10:00:00Z',
        rollback_blocked_by: '', rollback_schema_warning: true, rollback_needs_key_revert: needsRevert,
      }) });
      await page.locator('[data-dlux-update-rollback]').click();
      const seen = await page.evaluate(() => {
        const el = document.querySelector('[data-dlux-update-schema-note]');
        return { text: el.textContent, shown: !el.classList.contains('d-none'), classes: el.className };
      });
      assert.deepEqual([seen.text, seen.shown, seen.classes.includes(tone)], [note, true, true]);
      assert.equal(await page.locator('[data-dlux-update-submit]').isDisabled(), needsRevert);
      assert.deepEqual(errors, []);
      await closePage();
    });
  }

  test('the rollback review lists what the release it brings back contains', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      previous_version: '1.9.5', previous_manifest: NOTES('1.9.5', ['The older release.']),
    }) });
    await page.locator('[data-dlux-update-rollback]').click();
    assert.equal(await page.locator('[data-dlux-update-target]').textContent(), '1.9.5');
    assert.deepEqual(await reviewNotes(), ['The older release.', 'Bug fixes and improvements']);
    await closePage();
  });
});

async function applyUpdate(outcome) {
  const errors = await open('/updater', REVIEW_SCRIPT, { state: OFFER({}), outcome });
  await page.locator('[data-dlux-update-review]').click();
  await page.locator('input[name="current_password"]').fill('pw');
  await page.locator('[data-dlux-update-submit]').click();
  await page.waitForFunction(() => !document.querySelector('[data-dlux-update-dismiss]').disabled
    && document.querySelector('[data-dlux-update-progress-panel]').hidden === false
    && window.__server.run && !window.__server.run.active, null, { timeout: 15000 });
  return errors;
}

describe('the review dialog and a password typed a moment ago', () => {
  const field = () => page.locator('[data-dlux-update-password-wrap]');
  const submit = () => page.locator('[data-dlux-update-submit]').click();

  test('nothing is asked, and nothing is sent', async () => {
    const errors = await open('/updater', REVIEW_SCRIPT, { state: OFFER({}), outcome: 'completed' },
      "window.dluxConfirmPassword = { typedLately: () => true };");
    await page.locator('[data-dlux-update-review]').click();
    assert.equal(await field().isVisible(), false);
    await submit();
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-progress-panel]').hidden);
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('a refusal brings the field back, and it must be filled in', async () => {
    const REFUSES = REVIEW_SCRIPT.replace("if (url === '/u/apply') {",
      "if (url === '/u/apply' && !s.asked) { s.asked = true; return { __status: 400, status: 'error', message: 'Please enter your current password.' }; }\n  if (url === '/u/apply') {");
    await open('/updater', REFUSES, { state: OFFER({}), outcome: 'completed' },
      "window.dluxConfirmPassword = { typedLately: () => true };");
    await page.locator('[data-dlux-update-review]').click();
    await submit();
    await field().waitFor({ state: 'visible' });
    assert.equal(await page.locator('[data-dlux-update-error]').textContent(), 'Please enter your current password.');
    assert.equal(await page.evaluate(() => document.activeElement?.name), 'current_password');
    await submit();
    assert.equal(await page.evaluate(() => Boolean(window.__server.run)), false, 'an empty field is not sent');
    await page.locator('input[name="current_password"]').fill('pw');
    await submit();
    await page.waitForFunction(() => !document.querySelector('[data-dlux-update-progress-panel]').hidden);
    await closePage();
  });

  test('without the note the field is there from the start', async () => {
    await open('/updater', REVIEW_SCRIPT, { state: OFFER({}), outcome: 'completed' },
      "window.dluxConfirmPassword = { typedLately: () => false };");
    await page.locator('[data-dlux-update-review]').click();
    assert.equal(await field().isVisible(), true);
    await closePage();
  });
});

describe('closing the dialog after an inline update', () => {
  test('Finish reloads the page, so every row and asset shows the new release', async () => {
    const errors = await applyUpdate('completed');
    const dismiss = page.locator('[data-dlux-update-dismiss]');
    await page.waitForFunction(() => document.querySelector('[data-dlux-update-dismiss]').textContent === 'Finish', null, { timeout: 5000 });
    assert.equal(loads['/updater'], 1, 'Finish waits for the operator');
    await dismiss.click();
    await page.waitForFunction(() => document.readyState === 'complete' && !window.__server.run, null, { timeout: 10000 });
    assert.equal(loads['/updater'], 2, 'the page is reloaded onto the new release');
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('closing after a failed update leaves the page as it is', async () => {
    await applyUpdate('failed');
    const dismiss = page.locator('[data-dlux-update-dismiss]');
    assert.equal(await dismiss.textContent(), 'Cancel');
    await dismiss.click();
    await page.waitForTimeout(500);
    assert.equal(loads['/updater'], 1);
    await closePage();
  });

  test('the window of a failed update stays closed when the page asks for news', async () => {
    await applyUpdate('failed');
    await page.locator('[data-dlux-update-dismiss]').click();
    const asked = await page.evaluate(() => {
      const now = Date.now.bind(Date);
      Date.now = () => now() + 120000;
      const before = window.__calls['/u/state'];
      document.dispatchEvent(new Event('visibilitychange'));
      return before;
    });
    await page.waitForFunction((before) => window.__calls['/u/state'] > before, asked, { timeout: 5000 });
    await page.waitForTimeout(300);
    assert.equal(await page.evaluate(() => document.getElementById('dluxUpdateReviewModal').dataset.open), 'false');
    await closePage();
  });
});

describe('the application image row', () => {
  test('a locally built image is not offered the registry image as an update', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      last_checked_at: '2026-09-30T10:00:00Z',
      image: { image: 'example/shop:latest', app_version: '0.9.0', running_digest: '', local_build: true, checked_at: '' },
    }) });
    assert.equal(await page.locator('[data-dlux-update-image]').isVisible(), false);
    const ok = page.locator('[data-dlux-image-ok]');
    assert.equal(await ok.evaluate((el) => el.hidden), false, 'the row still says something');
    assert.match(await ok.getAttribute('title'), /Local build/);
    assert.doesNotMatch(await ok.getAttribute('class'), /is-ok\b/, 'a local build is not "up to date" either');
    await closePage();
  });

  // The check button of those who may update, and the icon of those who only read.
  const looks = () => page.evaluate(() => ['check', 'ok'].map((name) => {
    const el = document.querySelector(`[data-dlux-image-${name}]`);
    const glyph = el.querySelector('i') || el;
    return el.hidden ? 'hidden' : {
      glyph: [...glyph.classList].filter((c) => c.startsWith('bi-')).join(' '), green: el.classList.contains('is-ok'),
      off: el.classList.contains('is-off') && el.getAttribute('aria-disabled') === 'true' && !el.disabled && el.tabIndex === 0,
      says: el.dataset.dluxTooltip ?? el.title, title: el.title, name: el.getAttribute('aria-label'),
    };
  }));
  const CHECKED = '2026-09-30T10:00:00Z';
  const imageState = ({ paths = ['inline', 'image', 'composer'], policy = {}, image = {}, ...over } = {}) => {
    const value = paths.length === 3 ? 'all' : (paths.join(',') || 'none');
    return UPDATER_STATE({
      last_checked_at: CHECKED, image_update_available: true, image_update_target: '0.9.1',
      image: { image: 'example/shop:latest', running_digest: 'sha256:aaaaaaaaaaaaaaaa', checked_at: CHECKED, ...image },
      update_policy: {
        policy: value, configured: value, configured_valid: true, resident: value, mismatch: false,
        allows_inline: paths.includes('inline'), allows_image: paths.includes('image'), allows_composer: paths.includes('composer'), ...policy,
      }, ...over,
    });
  };
  const BLOCKED = { image_update_blocked_code: 'stack_schema', image_update_blocked_params: { required: 7, deployed: 6 } };
  const OFF = [
    ['inline only', { paths: ['inline'] }, 'inline only'],
    ['no updates', { paths: [] }, 'all off'],
    ['Composer only', { paths: ['composer'] }, 'some only. image from server.'],
    ['a mistyped policy', { paths: [], policy: { configured_valid: false } }, 'unknown value. all off'],
    ['two different policies', { paths: ['inline'], policy: { configured: 'all', mismatch: true } }, 'inline only app all, pair inline.'],
    ['newer stack files needed', BLOCKED, 'needs 7, has 6.'],
    ['refused and newer stack files needed', { paths: ['inline'], ...BLOCKED }, 'inline only needs 7, has 6.'],
    ['a block this card does not know', { image_update_blocked_code: 'another' }, 'image from server.'],
    ['refused while another update runs', { paths: ['inline'], active_run_token: 'x' }, 'inline only'],
  ];
  for (const [name, over, reason] of OFF) {
    test(`an update that cannot start here is grey and says why: ${name}`, async () => {
      const errors = await open('/updater', UPDATER_SCRIPT, { state: imageState(over) });
      for (const look of await looks()) {
        assert.ok(look.says.startsWith(`Application update available. ${reason} Last check: `), look.says);
        assert.deepEqual([look.glyph, look.green, look.off, look.title, look.name], ['bi-arrow-down-circle-fill', false, true, '', look.says]);
      }
      assert.equal(await page.locator('[data-dlux-update-image]').isVisible(), false);
      assert.equal(await page.locator('[data-dlux-image-target]').textContent(), '→ v0.9.1');
      await page.locator('[data-dlux-image-check]').click({ force: true });
      assert.equal(await page.evaluate(() => window.__calls['/u/check'] || 0), 0);
      assert.deepEqual(errors, []);
      await closePage();
    });
  }

  const none = { image_update_available: false, image_update_target: '' };
  const OTHERS = [
    ['up to date', none, 'bi-check-circle-fill', true, /^Check for an application update — Last check: /, /^The application image is up to date — Last check: /],
    ['up to date where the policy refuses images', { ...none, paths: ['inline'] }, 'bi-check-circle-fill', true, /^Check for/, /^The application image is up to date/],
    ['a registry nobody can read', { ...none, image: { remote_reason: 'unreachable' } }, 'bi-exclamation-triangle-fill', false, /^Registry unreadable/, /^Registry unreadable/],
    ['a local build', { ...none, image: { local_build: true } }, 'bi-hdd', false, /^Local build/, /^Local build/],
  ];
  for (const [name, over, glyph, green, check, reader] of OTHERS) {
    test(`without an update: ${name}`, async () => {
      await open('/updater', UPDATER_SCRIPT, { state: imageState(over) });
      const seen = await looks();
      assert.deepEqual(seen.map((look) => [look.glyph, look.green, look.off]), [[glyph, green, false], [glyph, green, false]]);
      assert.match(seen[0].says, check);
      assert.match(seen[1].says, reader);
      assert.equal(await page.locator('[data-dlux-image-ok]').getAttribute('tabindex'), null);
      await closePage();
    });
  }

  test('without Composer nothing claims to be up to date', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: imageState({ ...none, image: { checked_at: '' } }) });
    const [check, reader] = await looks();
    assert.deepEqual([check.glyph, check.green, check.says], ['bi-arrow-clockwise', false, 'Check for an application update']);
    assert.deepEqual([reader.glyph, reader.green, reader.says], ['bi-box-seam', false, 'Not checked yet']);
    await closePage();
  });

  test('an update that may start here has its button', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: imageState() });
    assert.deepEqual(await looks(), ['hidden', 'hidden']);
    assert.equal(await page.locator('[data-dlux-update-image]').isVisible(), true);
    await closePage();
  });

  test('a check that finds a refused update ends grey, and the next one starts from the DjangoLux row', async () => {
    const SCRIPT = UPDATER_SCRIPT.replace('last_checked_at: new Date().toISOString()', 'last_checked_at: new Date().toISOString(), ...s.after');
    const errors = await open('/updater', SCRIPT, { state: imageState({ ...none, paths: ['inline'] }), after: { image_update_available: true, image_update_target: '0.9.1' } });
    const idle = (name) => page.waitForFunction((of) => !document.querySelector(`[data-dlux-${of}]`).classList.contains('dlux-btn--loading'), name, { timeout: 12000 });
    await page.locator('[data-dlux-image-check]').click();
    await idle('image-check');
    const [look] = await looks();
    assert.deepEqual([look.glyph, look.green, look.off], ['bi-arrow-down-circle-fill', false, true]);
    await page.locator('[data-dlux-update-check]').click();
    assert.deepEqual((await looks())[0].off, true, 'the reason can be read while the other row checks');
    await idle('update-check');
    assert.equal(await page.evaluate(() => window.__calls['/u/check']), 2);
    await page.evaluate(() => { window.__server.state.image_update_available = false; const now = Date.now; Date.now = () => now() + 60000; document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForFunction(() => document.querySelector('[data-dlux-image-check]').classList.contains('is-ok'));
    const [after] = await looks();
    assert.deepEqual([after.off, after.glyph, after.title.startsWith('Check for an application update — ')], [false, 'bi-check-circle-fill', true]);
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('there is a way to check again in every case, and the DjangoLux row says why it offers nothing', async () => {
    const wheel = { latest_version: '1.10.1', latest_compatible: true };
    for (const [over, reason] of [
      [{ paths: ['inline'] }, ''], [{ paths: [] }, 'all off'], [{ paths: ['image'] }, 'some only. dlux with image.'],
      [{ paths: ['composer'] }, 'some only. dlux from server.'], [{ ...BLOCKED }, ''],
    ]) {
      for (const newer of [{}, wheel]) {
        await open('/updater', UPDATER_SCRIPT, { state: imageState({ ...over, ...newer }) });
        const row = page.locator('[data-dlux-update-check]');
        const review = page.locator('[data-dlux-update-review]');
        const target = await page.locator('[data-dlux-wheel-target]').evaluate((el) => (el.hidden ? '' : el.textContent));
        assert.equal(target, reason && newer === wheel ? '→ v1.10.1' : '');
        assert.equal(await row.isVisible(), !(await review.isVisible()));
        if (await row.isVisible()) {
          assert.equal(await row.isEnabled(), true);
          const said = await row.getAttribute(reason ? 'data-dlux-tooltip' : 'title');
          const news = newer === wheel ? 'DjangoLux v1.10.1 is available. ' : '';
          assert.ok(said.startsWith(reason ? `Check for updates. ${news}${reason} Last check: ` : 'Check for updates — Last check: '), said);
          assert.equal(await row.getAttribute('aria-label'), said);
        } else {
          await review.click();
          assert.doesNotMatch(await page.locator('[data-dlux-update-recheck]').getAttribute('class'), /d-none/);
        }
        await closePage();
      }
    }
  });

  test('an available update names its own build, and DjangoLux is labelled as DjangoLux', async () => {
    await open('/updater', UPDATER_SCRIPT, { state: UPDATER_STATE({
      last_checked_at: '2026-09-30T10:00:00Z',
      image_update_available: true, image_update_target: 'sha256:9c4b81108b54', image_update_baked_dlux: '1.10.0',
    }) });
    assert.equal(await page.locator('[data-dlux-image-target]').textContent(), '→ sha256:9c4b81108b54');
    await page.locator('[data-dlux-update-image]').click();
    assert.equal(await page.locator('[data-dlux-update-target]').textContent(), 'sha256:9c4b81108b54');
    const baked = page.locator('[data-dlux-update-baked]');
    assert.equal(await baked.isVisible(), true);
    assert.equal(await baked.textContent(), 'baked dlux v1.10.0');
    await closePage();
  });
});

const OPS_STATE = (over = {}) => ({
  operations: OPERATIONS, run: null, check: null, has_preview: false, composer_version: '1.6.0',
  resident: { version: '1.6.0', checked: false, update_available: false }, ...over,
});

const OPS_SCRIPT = `
  const s = window.__server;
  if (url === '/o/run') { s.started = true; return { ok: true, run: { operation: s.operation, status: 'running', active: true } }; }
  if (url === '/o/state') {
    if (s.started && n >= 2) { s.started = false; s.finished = true; return { ...s.state, ...s.after, run: { operation: s.operation, status: 'completed', active: false } }; }
    if (s.started) return { ...s.state, run: { operation: s.operation, status: 'running', active: true } };
    return s.finished ? { ...s.state, ...s.after } : s.state;
  }
  return { ok: true };`;

async function runOps(operation, before, after) {
  const errors = await open('/ops', OPS_SCRIPT, { state: before, after, operation });
  await page.locator(`[data-dlux-ops-check="${operation}"]`).click();
  await page.waitForFunction((name) => window.__server.finished
    && !document.querySelector(`[data-dlux-ops-check="${name}"]`).classList.contains('dlux-btn--loading'), operation, { timeout: 15000 });
  return errors;
}

const glyph = (row) => page.locator(`[data-dlux-ops-glyph="${row}"]`).getAttribute('class');

describe('the resident Composer row through a real check', () => {
  test('a check that finds the pair current ends on a tick', async () => {
    const errors = await runOps('agent-check', OPS_STATE(),
      { resident: { version: '1.6.0', checked: true, update_available: false, published_version: '1.6.0', checked_at: '2026-09-30T10:00:00Z' } });
    assert.match(await glyph('agent-check'), /bi-check-circle-fill/);
    assert.deepEqual(errors, []);
    await closePage();
  });

  test('a check that could not read the registry says so instead of going quiet', async () => {
    await runOps('agent-check', OPS_STATE(),
      { resident: { version: '1.6.0', checked: false, update_available: false, checked_at: '2026-09-30T10:00:00Z',
        detail: 'The published version of debeski/composer:latest could not be read.' } });
    const notice = page.locator('[data-dlux-ops-composer-notice]');
    assert.equal(await notice.isVisible(), true);
    assert.match(await notice.textContent(), /Could not check for a Composer update: The published version of debeski\/composer:latest could not be read\./);
    const icon = await glyph('agent-check');
    assert.doesNotMatch(icon, /bi-check-circle-fill/, 'unknown is not "current"');
    assert.match(icon, /bi-exclamation-triangle/, 'and it is not an invitation to check again as if nothing happened');
    await closePage();
  });
});

