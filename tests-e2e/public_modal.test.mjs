// The public modal (dlux/public/modal.html + dlux/public/js/public_modal.js) on
// dlux/public_base.html, under the strict public policy the e2e urls set for
// these pages: `script-src 'self'; style-src 'self'`, no nonce.
//
// It opens a marked link, follows a marked link inside the modal, goes Back and
// Forward, closes with the button, Escape and the backdrop, and returns focus to
// the card, in English (LTR) and Arabic (RTL), with no console error and no CSP
// violation. Screenshots go to tests-e2e/shots/public_modal/.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/public_modal.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, BASE, chromium } from './server.mjs';

const SHOTS = path.join(path.dirname(fileURLToPath(import.meta.url)), 'shots', 'public_modal');
const WATCH = () => {
  window.__cspViolations = [];
  document.addEventListener('securitypolicyviolation', (event) => {
    window.__cspViolations.push(`${event.effectiveDirective} ${event.blockedURI} ${event.sample || ''}`.trim());
  });
};
const violations = (page) => page.evaluate(() => window.__cspViolations || []);
const settled = (page) => page.waitForFunction(() => document.querySelector('[data-dlux-public-modal-dialog]').getAnimations().length === 0);

async function visitorPage(browser, { language, viewport = { width: 1280, height: 860 } }) {
  const ctx = await browser.newContext({ viewport, locale: language === 'ar' ? 'ar' : 'en-US', timezoneId: 'UTC' });
  await ctx.addInitScript(WATCH);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });
  await page.goto(`${BASE}/e2e-public/lang/${language}/`, { waitUntil: 'networkidle' });
  return { ctx, page, errors };
}

describe('public modal', { concurrency: 1 }, () => {
  let server;
  let browser;

  before(async () => {
    mkdirSync(SHOTS, { recursive: true });
    server = await startServer({ configured: true });
    browser = await chromium.launch();
  }, { timeout: 120000 });

  after(async () => {
    if (browser) await browser.close();
    if (server) await server.stop();
  });

  test('the public pages send the strict policy', async () => {
    for (const url of ['/e2e-public/', '/e2e-public/item/1/']) {
      const response = await fetch(`${BASE}${url}`);
      const policy = (response.headers.get('content-security-policy') || '').split(';').map((part) => part.trim());
      assert.ok(policy.includes("script-src 'self'"), policy.join('; '));
      assert.ok(policy.includes("style-src 'self'"), policy.join('; '));
    }
  });

  for (const language of ['en', 'ar']) {
    const dir = language === 'ar' ? 'rtl' : 'ltr';

    test(`open, navigate, Back, Forward and close (${dir})`, { timeout: 90000 }, async () => {
      const { ctx, page, errors } = await visitorPage(browser, { language });
      try {
        assert.equal(await page.getAttribute('html', 'dir'), dir);
        const listTitle = await page.title();
        const card = page.locator('a[data-dlux-public-modal]', { hasText: /Service 1$/ });

        await card.click();
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
        assert.equal(new URL(page.url()).pathname, '/e2e-public/item/1/');
        assert.equal(await page.title(), 'Service 1');
        assert.equal((await page.textContent('#dluxPublicModalTitle')).trim(), 'Service 1');
        assert.equal(await page.evaluate(() => document.activeElement.id), 'dluxPublicModalTitle');
        assert.equal(await page.evaluate(() => document.querySelector('[data-dlux-public-modal-content] [data-dlux-public-modal-title]')), null);
        await settled(page);
        const box = await page.locator('[data-dlux-public-modal-dialog]').boundingBox();
        assert.equal(Math.round(box.width), 1140);
        await page.screenshot({ path: path.join(SHOTS, `open-${dir}.png`) });

        // Marked link inside the modal: same modal, new history entry, fragment cleaned.
        await page.click('[data-dlux-public-modal-content] [data-e2e-next]');
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="2"]');
        assert.equal(new URL(page.url()).pathname, '/e2e-public/item/2/');
        const hostile = await page.evaluate(() => {
          const p = document.querySelector('[data-dlux-public-modal-content] [data-e2e-hostile]');
          return { onclick: p.hasAttribute('onclick'), scripts: document.querySelectorAll('[data-dlux-public-modal-content] script').length, ran: !!window.__e2eFragmentRan };
        });
        assert.deepEqual(hostile, { onclick: false, scripts: 0, ran: false });
        await page.screenshot({ path: path.join(SHOTS, `navigated-${dir}.png`) });

        await page.goBack();
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
        assert.equal(new URL(page.url()).pathname, '/e2e-public/item/1/');
        await page.goBack();
        await page.waitForFunction(() => !document.querySelector('[data-dlux-public-modal-dialog]').open);
        assert.equal(new URL(page.url()).pathname, '/e2e-public/');
        assert.equal(await page.title(), listTitle);
        await page.goForward();
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');

        // Close button: back to the list, history unwound.
        await page.click('[data-dlux-public-modal-close]');
        await page.waitForFunction(() => !document.querySelector('[data-dlux-public-modal-dialog]').open);
        await page.waitForFunction(() => location.pathname === '/e2e-public/');
        assert.equal(await page.title(), listTitle);

        // Escape returns focus to the card that opened it.
        await card.focus();
        await page.keyboard.press('Enter');
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
        for (let i = 0; i < 8; i += 1) {
          await page.keyboard.press('Tab');
          // Past the last control the browser's own controls have the focus, never the page behind.
          assert.equal(await page.evaluate(() => document.activeElement === document.body || !!document.activeElement.closest('[data-dlux-public-modal-dialog]')), true, `Tab ${i} reached the page behind`);
        }
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !document.querySelector('[data-dlux-public-modal-dialog]').open);
        await page.waitForFunction(() => location.pathname === '/e2e-public/');
        assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), 'Service 1');

        // A click on the backdrop closes it.
        await card.click();
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
        await page.mouse.click(10, 10);
        await page.waitForFunction(() => !document.querySelector('[data-dlux-public-modal-dialog]').open);
        await page.waitForFunction(() => location.pathname === '/e2e-public/');

        // A reload shows the full page; Back from it loads the list, also two items deep.
        await page.click('a[data-dlux-public-modal]:has-text("Service 3")');
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="3"]');
        await page.click('[data-dlux-public-modal-content] [data-e2e-next]');
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
        await page.reload({ waitUntil: 'load' });
        await page.waitForSelector('main [data-e2e-item="1"]');
        await page.evaluate(() => history.back());
        await page.waitForSelector('main [data-e2e-item="3"]');
        assert.equal(new URL(page.url()).pathname, '/e2e-public/item/3/');
        assert.equal(await page.evaluate(() => document.querySelector('[data-dlux-public-modal-dialog]').open), false);
        await page.evaluate(() => history.back());
        await page.waitForSelector('main [data-e2e-public-list]');
        assert.equal(new URL(page.url()).pathname, '/e2e-public/');
        await page.waitForLoadState('load');

        // Unmarked links navigate normally.
        await Promise.all([page.waitForURL('**/e2e-public/item/9/'), page.click('text=Plain link')]);
        assert.equal(await page.$('[data-dlux-public-modal-dialog]'), null);

        assert.deepEqual(await violations(page), []);
        assert.deepEqual(errors, []);
      } finally { await ctx.close(); }
    });

    test(`full screen on a phone (${dir})`, { timeout: 60000 }, async () => {
      const { ctx, page, errors } = await visitorPage(browser, { language, viewport: { width: 390, height: 780 } });
      try {
        await page.click('a[data-dlux-public-modal] >> nth=0');
        await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
        await settled(page);
        const box = await page.locator('[data-dlux-public-modal-dialog]').boundingBox();
        assert.deepEqual([Math.round(box.x), Math.round(box.y), Math.round(box.width), Math.round(box.height)], [0, 0, 390, 780]);
        // An open keyboard moves the dialog up: the page must not show below it. Safari
        // paints the strip behind the clock in the backdrop's colour.
        const look = () => page.evaluate(() => {
          const dialog = document.querySelector('[data-dlux-public-modal-dialog]');
          const header = getComputedStyle(dialog.querySelector('.dlux-public-modal__header')).backgroundColor;
          return {
            page: Array.from(document.body.children, (e) => (e.contains(document.querySelector('main')) ? getComputedStyle(e).opacity : '')).join(''),
            strip: getComputedStyle(dialog, '::backdrop').backgroundColor === header,
          };
        });
        assert.deepEqual(await look(), { page: '0', strip: true });
        await page.screenshot({ path: path.join(SHOTS, `phone-${dir}.png`) });
        await page.click('[data-dlux-public-modal-close]');
        await page.waitForFunction(() => location.pathname === '/e2e-public/');
        assert.equal((await look()).page, '1');
        assert.deepEqual(await violations(page), []);
        assert.deepEqual(errors, []);
      } finally { await ctx.close(); }
    });
  }

  test('a direct visit renders the full page', async () => {
    const { ctx, page, errors } = await visitorPage(browser, { language: 'en' });
    try {
      await page.goto(`${BASE}/e2e-public/item/1/`, { waitUntil: 'networkidle' });
      assert.equal(await page.isVisible('main [data-e2e-item="1"] h1'), true);
      assert.equal(await page.evaluate(() => document.querySelector('[data-dlux-public-modal-dialog]').open), false);
      // A marked link on the item's own page opens the modal over it, and Back closes it.
      await page.click('main [data-e2e-next]');
      await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="2"]');
      await page.goBack();
      await page.waitForFunction(() => !document.querySelector('[data-dlux-public-modal-dialog]').open);
      assert.equal(new URL(page.url()).pathname, '/e2e-public/item/1/');
      assert.deepEqual(await violations(page), []);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('an item page without the include opens as a page', async () => {
    const { ctx, page, errors } = await visitorPage(browser, { language: 'en' });
    try {
      await Promise.all([page.waitForURL('**/e2e-public/item/8/'), page.click('text=Item page without the include')]);
      await page.waitForSelector('main [data-e2e-item="8"]');
      await page.goBack();
      await page.waitForSelector('main [data-e2e-public-list]');
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('a failed fetch falls back to plain navigation', async () => {
    const { ctx, page, errors } = await visitorPage(browser, { language: 'en' });
    try {
      await page.route('**/e2e-public/item/3/', (route) => (
        route.request().resourceType() === 'fetch' ? route.abort() : route.continue()
      ));
      await Promise.all([page.waitForURL('**/e2e-public/item/3/'), page.click('text=Service 3')]);
      await page.waitForLoadState('networkidle');
      assert.equal(await page.isVisible('main [data-e2e-item="3"] h1'), true);
      assert.deepEqual(await violations(page), []);
      assert.deepEqual(errors.filter((e) => !e.includes('net::ERR_FAILED')), []);
    } finally { await ctx.close(); }
  });

  // What a visitor runs into, on /e2e-public/cases/ (templates/e2e/public_case.html).
  const DIALOG = '[data-dlux-public-modal-dialog]';
  const isOpen = (page) => page.evaluate((selector) => document.querySelector(selector).open, DIALOG);
  const shown = (page, name) => page.waitForSelector(`${DIALOG}[open] [data-e2e-case="${name}"]`);
  const closed = (page) => page.waitForFunction((selector) => !document.querySelector(selector).open && location.pathname === '/e2e-public/cases/', DIALOG);
  const slow = (page, url, delay) => page.route(url, async (route) => {
    if (route.request().resourceType() === 'fetch') await new Promise((done) => { setTimeout(done, delay); });
    await route.continue().catch(() => {});
  });
  async function onCases(run, { from = browser, viewport } = {}) {
    const { ctx, page, errors } = await visitorPage(from, { language: 'en', viewport });
    try {
      await page.goto(`${BASE}/e2e-public/cases/`, { waitUntil: 'load' });
      await run(page, errors);
    } finally { await ctx.close(); }
  }
  const card = (page, name) => page.getByRole('link', { name, exact: true });

  test('a #section link scrolls inside the modal', { timeout: 60000 }, () => onCases(async (page, errors) => {
    const top = () => page.evaluate(() => document.querySelector('[data-dlux-public-modal-content]').scrollTop);
    await card(page, 'contents').click();
    await shown(page, 'contents');
    const entries = await page.evaluate(() => history.length);
    await page.click(`${DIALOG} a[href="#fees"]`);
    assert.ok(await top() > 500);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'fees');
    await page.locator(`${DIALOG} a[href="#"]`).click();
    assert.equal(await top(), 0);
    assert.equal(await isOpen(page), true);
    assert.equal(await page.evaluate(() => history.length), entries);
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);
    await card(page, 'contents at fees').click();
    await shown(page, 'contents');
    assert.ok(await top() > 500);
    assert.equal(new URL(page.url()).hash, '#fees');
    assert.deepEqual(errors, []);
  }));

  test('the keyboard scrolls a long item and reaches a <summary>', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'contents').click();
    await shown(page, 'contents');
    const seen = new Set();
    let scrolled = 0;
    for (let i = 0; i < 6; i += 1) {
      await page.keyboard.press('Tab');
      const at = await page.evaluate(() => document.activeElement.tagName + (document.activeElement.hasAttribute('data-dlux-public-modal-content') ? '.body' : ''));
      seen.add(at);
      if (at === 'DIV.body') {
        await page.keyboard.press('PageDown');
        await page.waitForFunction(() => document.querySelector('[data-dlux-public-modal-content]').scrollTop > 0);
        scrolled += 1;
      }
    }
    assert.ok(scrolled > 0, [...seen].join());
    assert.ok(seen.has('SUMMARY'), [...seen].join());
  }));

  test('a drag out of the modal or a double-click does not close it', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'form').click();
    await shown(page, 'form');
    await settled(page);
    const field = await page.locator(`${DIALOG} [name="name"]`).boundingBox();
    const box = await page.locator(DIALOG).boundingBox();
    await page.mouse.move(field.x + 60, field.y + field.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x - 30, field.y + field.height / 2, { steps: 5 });
    await page.mouse.up();
    assert.equal(await isOpen(page), true);
    await page.mouse.click(box.x - 30, box.y + 40);
    await closed(page);

    await slow(page, '**/e2e-public/case/contents/', 500);
    await card(page, 'contents').dblclick({ delay: 20 });
    await shown(page, 'contents');
    assert.equal(await isOpen(page), true);
  }));

  test('Back while an item loads closes the modal or returns to the one before', { timeout: 60000 }, () => onCases(async (page) => {
    const busy = `${DIALOG}[open] [data-dlux-public-modal-content][aria-busy="true"]`;
    await slow(page, '**/e2e-public/case/title/', 1500);
    await card(page, 'title').click();
    await page.waitForSelector(busy);
    assert.deepEqual(await page.evaluate(() => [document.querySelector('#dluxPublicModalTitle').textContent, document.activeElement.hasAttribute('data-dlux-public-modal-content')]), ['Loading…', true]);
    await page.evaluate(() => history.back());
    await closed(page);

    await card(page, 'form').click();
    await shown(page, 'form');
    await page.click(`${DIALOG} a:has-text("title inside")`);
    await page.waitForSelector(busy);
    await page.evaluate(() => history.back());
    await shown(page, 'form');
    assert.equal(new URL(page.url()).pathname, '/e2e-public/case/form/');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'dluxPublicModalTitle');
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);

    // A reload while it loads: the page stays the list, and the next item opens and closes as usual.
    await card(page, 'title').click();
    await page.waitForSelector(busy);
    await page.reload({ waitUntil: 'load' });
    assert.equal(await isOpen(page), false);
    await card(page, 'form').click();
    await shown(page, 'form');
    await page.evaluate(() => history.back());
    await closed(page);
  }));

  test('a download leaves nothing open and is not shown', { timeout: 60000 }, () => onCases(async (page) => {
    let [download] = await Promise.all([page.waitForEvent('download'), card(page, 'download').click()]);
    assert.equal(download.suggestedFilename(), 'page.html');
    await closed(page);
    await card(page, 'form').click();
    await shown(page, 'form');
    [download] = await Promise.all([page.waitForEvent('download'), page.click(`${DIALOG} a:has-text("download inside")`)]);
    await shown(page, 'form');
    assert.equal(await page.$('[data-e2e-case="download"]'), null);
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);
  }));

  test('labels in the modal act on its own fields, not on the page behind', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'form').click();
    await shown(page, 'form');
    await page.click(`${DIALOG} label:has-text("I agree")`);
    await page.click(`${DIALOG} label:has-text("Your name")`);
    assert.deepEqual(await page.evaluate(() => {
      const inside = document.querySelector('[data-dlux-public-modal-content]');
      const name = inside.querySelector('[name="name"]');
      return {
        inside: inside.querySelector('[name="agree"]').checked,
        behind: document.querySelector('main [name="agree"], #id_agree').checked,
        focused: document.activeElement === name,
        help: document.getElementById(name.getAttribute('aria-describedby')).textContent,
        kept: !!inside.querySelector('#id_name_help'),
      };
    }), { inside: true, behind: false, focused: true, help: 'As on your card.', kept: true });
  }));

  test('hidden names and animations do not get code past the cleaning', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'hostile').click();
    await shown(page, 'hostile');
    assert.deepEqual(await page.evaluate(() => {
      const inside = document.querySelector('[data-dlux-public-modal-content]');
      const form = inside.querySelector('[data-e2e-shadow]');
      return [form.hasAttribute('onclick'), form.hasAttribute('action'), inside.querySelectorAll('animate').length, window.__ran];
    }), [false, false, 0, undefined]);
    await page.keyboard.press('Escape');
    await closed(page);
    assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).overflow !== 'hidden' && !document.querySelector('.dlux-public-modal-open')), true);
  }));

  test('Forward to an item that fails now opens its page, and Back the list', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'contents at fees').click();
    await shown(page, 'contents');
    await page.goBack();
    await closed(page);
    await page.route('**/e2e-public/case/contents/**', (route) => route.fulfill({ status: 503, contentType: 'text/html', body: '<h1 data-e2e-down>Down</h1>' }));
    await page.evaluate(() => history.forward());
    await page.waitForSelector('[data-e2e-down]');
    assert.equal(new URL(page.url()).pathname, '/e2e-public/case/contents/');
    await page.evaluate(() => history.back());
    await page.waitForSelector('[data-e2e-cases]');
    assert.equal(new URL(page.url()).pathname, '/e2e-public/cases/');
  }));

  test('two reloads with a #section between them still lead back to the list', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'contents').click();
    await shown(page, 'contents');
    await page.reload({ waitUntil: 'load' });
    await page.click('main a[href="#fees"]');
    await page.reload({ waitUntil: 'load' });
    await page.evaluate(() => history.back());
    await page.waitForFunction(() => location.hash === '');
    assert.equal(await isOpen(page), false);
    await page.evaluate(() => history.back());
    await page.waitForSelector('[data-e2e-cases]');

    // The same in one jump of two entries (the Back button's menu).
    await card(page, 'contents').click();
    await shown(page, 'contents');
    await page.reload({ waitUntil: 'load' });
    await page.click('main a[href="#fees"]');
    await page.reload({ waitUntil: 'load' });
    await page.evaluate(() => history.go(-2));
    await page.waitForSelector('[data-e2e-cases]');
    assert.equal(new URL(page.url()).pathname, '/e2e-public/cases/');
  }));

  test('close returns to the list from an item opened over a reloaded one', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'form').click();
    await shown(page, 'form');
    await page.reload({ waitUntil: 'load' });
    await page.click('main a:has-text("title inside")');
    await shown(page, 'title');
    await page.evaluate(() => history.back());
    await page.waitForFunction((selector) => !document.querySelector(selector).open, DIALOG);
    await page.evaluate(() => history.back());
    await page.waitForSelector('[data-e2e-cases]');
    await page.waitForLoadState('load');
    await page.evaluate(() => history.forward());
    await shown(page, 'form');
    await page.evaluate(() => history.forward());
    await shown(page, 'title');
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);
    await page.waitForTimeout(300);
    assert.equal(await isOpen(page), false);
  }));

  test('a jump back over a loading item reaches the list where it was', { timeout: 60000 }, async () => {
    for (const status of [200, 503]) {
      await onCases(async (page) => {
        await page.evaluate(() => window.scrollTo(0, 300));
        await card(page, 'form').evaluate((link) => link.click());
        await shown(page, 'form');
        await page.reload({ waitUntil: 'load' });
        // The item answers while the list is still on its way.
        await page.route('**/e2e-public/case/title/', async (route) => {
          await new Promise((done) => { setTimeout(done, 400); });
          if (status === 200) await route.continue().catch(() => {});
          else await route.fulfill({ status, contentType: 'text/html', body: 'Down' }).catch(() => {});
        });
        await page.route('**/e2e-public/cases/', async (route) => {
          await new Promise((done) => { setTimeout(done, 1200); });
          await route.continue().catch(() => {});
        });
        await page.click('main a:has-text("title inside")');
        await page.waitForSelector(`${DIALOG}[open]`);
        await page.evaluate(() => {
          history.go(-2);
          setTimeout(() => document.querySelector('[data-dlux-public-modal-close]').click(), 700);
        });
        await page.waitForSelector('[data-e2e-cases]', { timeout: 10000 });
        await page.waitForFunction(() => Math.abs(window.scrollY - 300) < 5, null, { timeout: 5000 });
        assert.equal(new URL(page.url()).pathname, '/e2e-public/cases/', String(status));
      });
    }
  });

  test('Back from a full page finds the list, not a modal still loading', { timeout: 60000 }, async (t) => {
    // The browser's back/forward cache, which Playwright switches off and the headless shell lacks.
    const full = await chromium.launch({ channel: 'chromium', ignoreDefaultArgs: ['--disable-back-forward-cache'] }).catch(() => null);
    if (!full) { t.skip('full Chromium is not installed'); return; }
    try {
      await onCases(async (page) => {
        await page.evaluate(() => window.addEventListener('pageshow', (event) => { window.__kept = event.persisted; }));
        await card(page, 'page without the include').click();
        await page.waitForSelector('main [data-e2e-item="8"]');
        await page.evaluate(() => history.back());
        await page.waitForSelector('[data-e2e-cases]');
        await page.waitForTimeout(300);
        assert.equal(await page.evaluate(() => window.__kept), true, 'the page did not come from the cache');
        await closed(page);
        await card(page, 'form').click();
        await shown(page, 'form');
        await page.click(`${DIALOG} a:has-text("plain page inside")`);
        await page.waitForSelector('main [data-e2e-item="8"]');
        await page.evaluate(() => history.back());
        await shown(page, 'form');
        await page.click('[data-dlux-public-modal-close]');
        await closed(page);
      }, { from: full });
    } finally { await full.close(); }
  });

  test('the page behind does not show through in any theme', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'form').click();
    await shown(page, 'form');
    await settled(page);
    await page.addStyleTag({ url: `${BASE}/static/dlux/themes/css/light.css` });
    const themes = readdirSync(new URL('../dlux/static/dlux/themes/css/', import.meta.url))
      .filter((name) => name.endsWith('.css') && name !== 'previews.css').map((name) => name.slice(0, -4));
    assert.ok(themes.length > 10);
    const box = await page.locator(DIALOG).boundingBox();
    const clip = { x: box.x + 20, y: box.y + 20, width: box.width - 40, height: box.height - 40 };
    for (const theme of themes) {
      await page.addStyleTag({ url: `${BASE}/static/dlux/themes/css/${theme}.css` });
      await page.evaluate((name) => { document.documentElement.className = `theme-${name} dlux-public-modal-open`; }, theme);
      await page.waitForFunction(() => !document.getAnimations().some((animation) => animation instanceof CSSTransition));
      const looks = [];
      for (const colour of ['black', 'white']) {
        await page.evaluate((value) => { document.body.style.setProperty('background', value, 'important'); }, colour);
        looks.push(await page.screenshot({ clip }));
      }
      assert.ok(looks[0].equals(looks[1]), `${theme} lets the page show through`);
      await page.evaluate(() => { document.body.style.removeProperty('background'); });
      if (['blue', 'green', 'dark'].includes(theme)) await page.screenshot({ path: path.join(SHOTS, `theme-${theme}.png`) });
    }
  }));

  test('a long title wraps and leaves room for the text', { timeout: 60000 }, async () => {
    for (const viewport of [{ width: 390, height: 780 }, { width: 320, height: 256 }]) {
      await onCases(async (page) => {
        await card(page, 'title').click();
        await shown(page, 'title');
        await settled(page);
        assert.deepEqual(await page.evaluate((selector) => {
          const dialog = document.querySelector(selector);
          return [dialog.scrollWidth <= dialog.clientWidth, dialog.querySelector('[data-dlux-public-modal-content]').clientHeight >= 100];
        }, DIALOG), [true, true]);
      }, { viewport });
    }
  });

  test('printing shows the whole item without the list', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'contents').click();
    await shown(page, 'contents');
    await page.emulateMedia({ media: 'print' });
    assert.deepEqual(await page.evaluate((selector) => {
      const dialog = document.querySelector(selector);
      const body = dialog.querySelector('[data-dlux-public-modal-content]');
      return [
        document.querySelector('[data-e2e-cases]').getClientRects().length, body.scrollHeight - body.clientHeight,
        dialog.getBoundingClientRect().height > 2000, getComputedStyle(dialog, '::backdrop').display,
      ];
    }, DIALOG), [0, 0, true, 'none']);
  }));

  // An item page with this content, as the server sends it (policy and shell included).
  const item = (page, name, body, title = name) => page.route(`**/e2e-public/case/${name}/`, async (route) => {
    const response = await route.fetch();
    const html = (await response.text()).replace(/(<h1 data-dlux-public-modal-title>)[^]*?(<\/h1>)/, (_all, open, close) => open + title + close);
    await route.fulfill({ response, body: html.replace('<p>Details.</p>', () => body) });
  });
  const addCard = (page, name) => page.evaluate((value) => {
    const link = document.createElement('a');
    link.href = `/e2e-public/case/${value}/`;
    link.textContent = `card ${value}`;
    link.setAttribute('data-dlux-public-modal', '');
    document.querySelector('main .container').append(link);
  }, name);
  const PARAGRAPHS = '<p>A line of the item, long enough to fill the modal.</p>'.repeat(60);

  test('a hidden field in a long item scrolls into view and the header stays', { timeout: 60000 }, async () => {
    for (const viewport of [{ width: 1280, height: 860 }, { width: 390, height: 780 }]) {
      await onCases(async (page) => {
        await item(page, 'choice', `${PARAGRAPHS}<input type="radio" class="btn-check" name="kind" id="kind-a"><label class="btn btn-outline-primary" for="kind-a">Choice A</label><span class="visually-hidden">hidden text</span>${PARAGRAPHS}`);
        await addCard(page, 'choice');
        await card(page, 'card choice').click();
        await shown(page, 'choice');
        await settled(page);
        await page.locator(`${DIALOG} .btn-check`).focus();
        assert.deepEqual(await page.evaluate((selector) => {
          const dialog = document.querySelector(selector);
          const close = dialog.querySelector('[data-dlux-public-modal-close]').getBoundingClientRect();
          return [dialog.scrollTop, dialog.scrollHeight - dialog.clientHeight, dialog.querySelector('[data-dlux-public-modal-content]').scrollTop > 500,
            !!document.elementFromPoint(close.x + close.width / 2, close.y + close.height / 2).closest('[data-dlux-public-modal-close]')];
        }, DIALOG), [0, 0, true, true]);
      }, { viewport });
    }
  });

  test('the focus frame shows for the keyboard only', { timeout: 60000 }, () => onCases(async (page) => {
    // Safari on a phone draws it after a tap too, unless the focus is moved with focusVisible: false.
    await page.evaluate(() => {
      const original = HTMLElement.prototype.focus;
      window.__frames = [];
      HTMLElement.prototype.focus = function focus(options = {}) {
        window.__frames.push(options.focusVisible !== false);
        return original.call(this, options);
      };
    });
    const frames = () => page.evaluate(() => { const found = [...new Set(window.__frames)]; window.__frames = []; return found; });
    const framed = () => page.evaluate(() => document.activeElement.matches(':focus-visible'));
    await card(page, 'contents').click();
    await shown(page, 'contents');
    assert.equal(await framed(), false);
    await page.locator(`${DIALOG} a`, { hasText: 'Fees' }).first().click();
    const before = await page.evaluate(() => window.__frames.length);
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);
    // The focus goes back at once, and once more when the browser has gone back.
    await page.waitForFunction((count) => window.__frames.length >= count + 2, before);
    assert.deepEqual(await frames(), [false]);
    await card(page, 'contents').focus();
    await frames();
    await page.keyboard.press('Enter');
    await shown(page, 'contents');
    assert.equal(await framed(), true);
    await page.keyboard.press('Escape');
    await closed(page);
    assert.deepEqual(await frames(), [true]);
  }));

  test('a field reached by a #section link stays in the Tab order', { timeout: 60000 }, () => onCases(async (page) => {
    await item(page, 'field', `<a href="#wanted">to the field</a>${PARAGRAPHS}<input id="wanted" aria-label="Wanted"><p id="text">Text</p><a href="#text">to the text</a>`);
    await addCard(page, 'field');
    await card(page, 'card field').click();
    await shown(page, 'field');
    const focused = () => page.evaluate(() => [document.activeElement.id, document.activeElement.getAttribute('tabindex')]);
    await page.click(`${DIALOG} a:text("to the field")`);
    assert.deepEqual(await focused(), ['wanted', null]);
    assert.equal(await page.evaluate(() => document.activeElement.matches(':focus-visible')), true, 'a field shows its frame after a click too');
    await page.click(`${DIALOG} a:text("to the text")`);
    assert.deepEqual(await focused(), ['text', '-1']);
  }));

  test('the page transparent behind the modal of a phone keeps its own dialogs, popovers, icons and focus', { timeout: 60000 }, async () => {
    const parts = `
      <dialog id="own-flat"><button>OK flat</button></dialog>
      <div popover id="own-popover">Popover text</div>
      <div><dialog id="own-nested"><button>OK nested</button></dialog></div>
      <svg style="position:absolute" width="0" height="0"><defs><clipPath id="own-clip"><rect width="40" height="40"/></clipPath></defs></svg>`;
    await onCases(async (page) => {
      await item(page, 'own', '<svg width="40" height="40"><rect data-e2e-clipped width="40" height="40" fill="rgb(255,0,0)" clip-path="url(#own-clip)"/></svg>');
      await addCard(page, 'own');
      await page.evaluate((html) => {
        document.body.insertAdjacentHTML('beforeend', html.replace(' style="position:absolute"', ''));
        const sheet = new CSSStyleSheet();
        sheet.replaceSync('* { transition: all .2s }');
        document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
      }, parts);
      await card(page, 'card own').focus();
      await page.keyboard.press('Enter');
      await shown(page, 'own');
      await settled(page);
      const inherits = await page.evaluate(() => getComputedStyle(document.querySelector('#own-clip rect')).visibility);
      assert.equal(inherits, 'visible');
      for (const name of ['flat', 'nested']) {
        await page.evaluate((id) => document.getElementById(id).showModal(), `own-${name}`);
        await page.waitForTimeout(250);
        assert.equal(await page.evaluate((id) => getComputedStyle(document.getElementById(id)).opacity, `own-${name}`), '1', name);
        await page.click(`#own-${name} button`, { timeout: 3000 });
        await page.evaluate((id) => document.getElementById(id).close(), `own-${name}`);
      }
      await page.evaluate(() => document.getElementById('own-popover').showPopover());
      assert.equal(await page.evaluate(() => getComputedStyle(document.getElementById('own-popover')).opacity), '1');
      await page.evaluate(() => document.getElementById('own-popover').hidePopover());
      await page.evaluate(() => history.back());
      await closed(page);
      assert.equal(await page.evaluate(() => document.activeElement.textContent), 'card own');
    }, { viewport: { width: 390, height: 780 } });
  });

  test('a request that breaks is sent again, three times at most', { timeout: 60000 }, async () => {
    // Safari drops the running request when a reload starts, before the page hears of it.
    for (const [part, breaks] of [['request', 1], ['body', 1], ['request', 2]]) {
      await onCases(async (page, errors) => {
        await page.evaluate(([broken, times]) => {
          const original = window.fetch;
          window.__requests = 0;
          window.fetch = async (...args) => {
            window.__requests += 1;
            if (window.__requests > times) return original(...args);
            if (broken === 'request') throw new TypeError('Load failed');
            const response = await original(...args);
            response.text = () => Promise.reject(new TypeError('Load failed'));
            return response;
          };
        }, [part, breaks]);
        await card(page, 'form').click();
        await page.waitForTimeout(100);
        assert.equal(await isOpen(page), true, `${part}: still loading`);
        await shown(page, 'form');
        assert.equal(await page.evaluate(() => window.__requests), breaks + 1, part);
        await page.goBack();
        await closed(page);
        assert.deepEqual(errors, []);
      });
    }
    await onCases(async (page) => {
      await page.evaluate(() => {
        window.fetch = () => {
          sessionStorage.setItem('requests', Number(sessionStorage.getItem('requests')) + 1);
          return Promise.reject(new TypeError('Load failed'));
        };
      });
      await card(page, 'form').click();
      await page.waitForURL('**/e2e-public/case/form/');
      await page.waitForSelector('main form');
      assert.equal(await isOpen(page), false);
      assert.equal(await page.evaluate(() => sessionStorage.getItem('requests')), '3');
    });
  });

  test('Back between two requests closes the modal for good', { timeout: 60000 }, () => onCases(async (page) => {
    await page.evaluate(() => {
      window.__requests = 0;
      window.fetch = () => { window.__requests += 1; return Promise.reject(new TypeError('Load failed')); };
    });
    await card(page, 'form').click();
    await page.waitForTimeout(100);
    await page.evaluate(() => history.back());
    await closed(page);
    await page.waitForTimeout(800);
    assert.equal(await isOpen(page), false);
    assert.equal(new URL(page.url()).pathname, '/e2e-public/cases/');
  }));

  test('the item opened last wins over a slow page still on its way', { timeout: 60000 }, () => onCases(async (page) => {
    await page.route('**/e2e-public/case/title/', async (route) => {
      if (route.request().resourceType() !== 'fetch') await new Promise((done) => { setTimeout(done, 1200); });
      await route.fulfill({ status: 503, contentType: 'text/html', body: '<h1 data-e2e-down>Down</h1>' }).catch(() => {});
    });
    // From inside the page: Playwright waits for the page on its way before it does anything.
    await page.evaluate((selector) => {
      const dialog = document.querySelector(selector);
      const link = (name) => Array.from(document.querySelectorAll('main a')).find((element) => element.textContent === name);
      link('title').click();
      const timer = setInterval(() => {
        if (dialog.open) return;
        clearInterval(timer);
        setTimeout(() => { window.__second = true; link('form').click(); }, 100);
      }, 20);
    }, DIALOG);
    await page.waitForTimeout(600);
    await shown(page, 'form');
    assert.equal(await page.evaluate(() => window.__second), true);
    await page.waitForTimeout(1600);
    assert.equal(await page.$('[data-e2e-down]'), null);
    assert.equal(await isOpen(page), true);
    await page.evaluate(() => history.back());
    await closed(page);
  }));

  test('closing keeps the place and the focus on a list with a #hash address', { timeout: 60000 }, async () => {
    for (const how of ['button', 'Escape', 'Back']) {
      await onCases(async (page) => {
        await addCard(page, 'title');
        await page.evaluate(() => { document.querySelectorAll('main p')[2].id = 'rows'; location.hash = 'rows'; });
        await card(page, 'card title').scrollIntoViewIfNeeded();
        await page.waitForTimeout(300);
        const place = await page.evaluate(() => window.scrollY);
        await card(page, 'card title').click();
        await shown(page, 'title');
        if (how === 'button') await page.click('[data-dlux-public-modal-close]');
        else if (how === 'Escape') await page.keyboard.press('Escape');
        else await page.evaluate(() => history.back());
        await closed(page);
        await page.waitForTimeout(300);
        assert.deepEqual(await page.evaluate(() => [window.scrollY, document.activeElement.textContent]), [place, 'card title'], how);
      });
    }
  });

  test('Forward after a download leaves nothing open', { timeout: 60000 }, () => onCases(async (page) => {
    await Promise.all([page.waitForEvent('download'), card(page, 'download').click()]);
    await closed(page);
    for (const reload of [false, true]) {
      if (reload) await page.reload({ waitUntil: 'load' });
      await Promise.all([page.waitForEvent('download'), page.evaluate(() => history.forward())]);
      await closed(page);
    }
  }));

  test('Back from a reloaded item finds the list where it was', { timeout: 60000 }, () => onCases(async (page) => {
    await addCard(page, 'title');
    await card(page, 'card title').scrollIntoViewIfNeeded();
    const place = await page.evaluate(() => window.scrollY);
    assert.ok(place > 300);
    await card(page, 'card title').click();
    await shown(page, 'title');
    await page.reload({ waitUntil: 'load' });
    await page.evaluate(() => history.back());
    await page.waitForSelector('[data-e2e-cases]');
    // The added link is gone after the load, so the page is one line shorter.
    await page.waitForFunction((value) => Math.abs(window.scrollY - value) < 60, place, { timeout: 5000 });
    assert.deepEqual(await page.evaluate(() => [history.state, history.scrollRestoration]), [null, 'auto']);
  }));

  test('a page that changes its own address is not loaded again', { timeout: 60000 }, () => onCases(async (page) => {
    await card(page, 'form').click();
    await shown(page, 'form');
    await page.reload({ waitUntil: 'load' });
    await page.evaluate(() => history.replaceState(history.state, '', '?tab=2'));
    await page.fill('main [name="name"]', 'typed');
    await page.click('main a:has-text("title inside")');
    await shown(page, 'title');
    await page.click('[data-dlux-public-modal-close]');
    await page.waitForFunction(() => location.search === '?tab=2');
    await page.waitForTimeout(300);
    assert.equal(await page.inputValue('main [name="name"]'), 'typed');
  }));

  test('a reload in a circle of items leads back item by item', { timeout: 60000 }, () => onCases(async (page) => {
    await page.goto(`${BASE}/e2e-public/item/1/`, { waitUntil: 'load' });
    await page.click('main [data-e2e-next]');
    for (const next of [3, 1]) {
      await page.waitForSelector(`${DIALOG}[open] [data-e2e-item="${next === 3 ? 2 : 3}"]`);
      await page.click(`${DIALOG} [data-e2e-next]`);
    }
    await page.waitForSelector(`${DIALOG}[open] [data-e2e-item="1"]`);
    await page.reload({ waitUntil: 'load' });
    for (const previous of [3, 2, 1]) {
      await page.evaluate(() => history.back());
      await page.waitForSelector(`main [data-e2e-item="${previous}"]`);
      await page.waitForLoadState('load');
      assert.equal(await isOpen(page), false);
      assert.equal(new URL(page.url()).pathname, `/e2e-public/item/${previous}/`);
    }
  }));

  test('a second Enter does not cancel an item that loads', { timeout: 60000 }, () => onCases(async (page) => {
    await slow(page, '**/e2e-public/case/title/', 700);
    await card(page, 'title').focus();
    await page.keyboard.press('Enter');
    await page.waitForTimeout(150);
    await page.keyboard.press('Enter');
    await shown(page, 'title');
    assert.equal(await isOpen(page), true);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'dluxPublicModalTitle');
  }));

  test('the second click of a double-click presses nothing in the item', { timeout: 60000 }, () => onCases(async (page) => {
    const posts = [];
    page.on('request', (request) => { if (request.method() === 'POST') posts.push(request.url()); });
    await item(page, 'send', '<form method="post" action="/e2e-public/case/send/"><button type="submit">Send it</button></form>');
    await addCard(page, 'send');
    await card(page, 'card send').click();
    await shown(page, 'send');
    await settled(page);
    const button = await page.locator(`${DIALOG} form button`).boundingBox();
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);
    const at = [button.x + button.width / 2, button.y + button.height / 2];
    await page.evaluate(([x, y]) => {
      const link = Array.from(document.querySelectorAll('main a')).pop();
      Object.assign(link.style, { position: 'fixed', left: `${x - 20}px`, top: `${y - 10}px` });
    }, at);
    await page.mouse.click(...at);
    await shown(page, 'send');
    await page.mouse.down({ clickCount: 2 });
    await page.mouse.up({ clickCount: 2 });
    await page.waitForTimeout(700);
    assert.deepEqual([posts.length, await isOpen(page)], [0, true]);
    await Promise.all([page.waitForRequest((request) => request.method() === 'POST'), page.mouse.click(...at)]);
  }));

  test('a frame in the item does not change where closing leads', { timeout: 60000 }, () => onCases(async (page) => {
    await page.route('**/e2e-public/frame/**', (route) => route.fulfill({ contentType: 'text/html', body: '<a href="/e2e-public/frame/next/">next</a>' }));
    await item(page, 'frame', '<iframe name="viewer" src="/e2e-public/frame/1/"></iframe><a href="/e2e-public/frame/5/" target="viewer">other view</a>');
    await addCard(page, 'frame');
    await card(page, 'card frame').click();
    await shown(page, 'frame');
    await Promise.all([page.waitForResponse('**/e2e-public/frame/5/'), page.click(`${DIALOG} a:has-text("other view")`)]);
    await Promise.all([page.waitForResponse('**/e2e-public/frame/next/'), page.frameLocator(`${DIALOG} iframe`).locator('a').click()]);
    await page.waitForTimeout(200);
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);
    await card(page, 'form').click();
    await shown(page, 'form');
    await page.click('[data-dlux-public-modal-close]');
    await closed(page);
    await page.waitForTimeout(300);
    assert.equal(await isOpen(page), false);
  }));

  test('sections in <details>, old anchors, image maps and drawings', { timeout: 60000 }, () => onCases(async (page) => {
    await item(page, 'sections', `<a href="#q3">in details</a> <a href="#old">old anchor</a>
      <svg width="90" height="20"><a href="#sec"><text y="15">drawing</text></a></svg>
      <img usemap="#toc" alt="Map" width="60" height="60"><map name="toc"><area href="#sec" shape="rect" coords="0,0,60,60" alt="section"></map>
      ${PARAGRAPHS}<details><summary>Fees</summary><h3 id="q3">Third</h3></details>${PARAGRAPHS}<a name="old">Old</a><p id="sec">Section</p>${PARAGRAPHS}`);
    await addCard(page, 'sections');
    await card(page, 'card sections').click();
    await shown(page, 'sections');
    await settled(page);
    const address = page.url();
    const inView = (selector) => page.evaluate(([dialog, wanted]) => {
      const body = document.querySelector(`${dialog} [data-dlux-public-modal-content]`);
      const target = body.querySelector(wanted);
      const [a, b] = [body.getBoundingClientRect(), target.getBoundingClientRect()];
      return b.top >= a.top - 1 && b.bottom <= a.bottom && body.scrollTop > 300 && document.activeElement === target;
    }, [DIALOG, selector]);
    const top = () => page.evaluate((dialog) => { document.querySelector(`${dialog} [data-dlux-public-modal-content]`).scrollTop = 0; }, DIALOG);
    await page.click(`${DIALOG} a:has-text("in details")`);
    assert.equal(await inView('#q3'), true, 'details');
    await top();
    await page.click(`${DIALOG} a:has-text("old anchor")`);
    assert.equal(await inView('a[name="old"]'), true, 'old anchor');
    await top();
    await page.click(`${DIALOG} svg text`);
    assert.equal(await inView('#sec'), true, 'drawing');
    await top();
    const image = await page.locator(`${DIALOG} img`).boundingBox();
    await page.mouse.click(image.x + image.width / 2, image.y + image.height / 2);
    assert.equal(await inView('#sec'), true, 'image map');
    assert.deepEqual([await isOpen(page), page.url()], [true, address]);
  }));

  test('an item shares no ids, names or popovers with the page behind, and keeps the link in an <object>', { timeout: 60000 }, () => onCases(async (page) => {
    const parts = (who) => `<button type="button" popovertarget="help">help</button><div id="help" popover>${who} help</div>
      <input aria-label="field" aria-errormessage="err" aria-details="det"><p id="err">${who} error</p><p id="det">${who} details</p>
      <svg width="40" height="40"><clipPath id="clip"><rect width="40" height="${who === 'item' ? 40 : 0}"/></clipPath><rect class="clipped" width="40" height="40" clip-path="url('#clip')"/></svg>
      <input type="radio" name="kind" value="a" ${who === 'item' ? '' : 'checked'}><input type="radio" name="kind" value="b" ${who === 'item' ? 'checked' : ''}>
      <details name="faq" open><summary>${who}</summary>${who} answer</details>
      <map name="plan"><area href="/${who}/" shape="rect" coords="0,0,9,9" alt=""></map>`;
    await item(page, 'shared', `${parts('item')}<img usemap="#plan" alt=""><object data="/missing.pdf" type="application/pdf"><a href="/files/form.pdf" onclick="1">Download the form</a></object>`, 'Renewal of<br>licence<span class="d-block">for <b>sh</b>ops</span>');
    await addCard(page, 'shared');
    await page.evaluate((html) => {
      const box = document.createElement('div');
      box.setAttribute('data-e2e-behind', '');
      box.append(...new DOMParser().parseFromString(html, 'text/html').body.childNodes);
      document.querySelector('main .container').append(box);
    }, parts('list'));
    await card(page, 'card shared').click();
    await shown(page, 'shared');
    await settled(page);
    await page.click(`${DIALOG} [popovertarget]`);
    assert.deepEqual(await page.evaluate((selector) => {
      const inside = document.querySelector(`${selector} [data-dlux-public-modal-content]`);
      const behind = document.querySelector('[data-e2e-behind]');
      const field = inside.querySelector('[aria-errormessage]');
      const rect = inside.querySelector('.clipped').getBoundingClientRect();
      const download = inside.querySelector('a[href="/files/form.pdf"]');
      return {
        title: document.querySelector('#dluxPublicModalTitle').textContent,
        popover: [inside.querySelector('[popover]').matches(':popover-open'), behind.querySelector('[popover]').matches(':popover-open')],
        texts: ['aria-errormessage', 'aria-details'].map((name) => document.getElementById(field.getAttribute(name)).textContent),
        drawn: document.elementsFromPoint(rect.x + 20, rect.y + 20).some((element) => element.classList.contains('clipped')),
        chosen: [behind.querySelector('[value="a"]').checked, inside.querySelector('[value="b"]').checked],
        sections: [behind.querySelector('details').open, inside.querySelector('details').open],
        map: document.querySelector(`map[name="${inside.querySelector('img').getAttribute('usemap').slice(1)}"] area`).getAttribute('href'),
        download: [!!download, download && download.hasAttribute('onclick')],
      };
    }, DIALOG), {
      title: 'Renewal of licence for shops', popover: [true, false], texts: ['item error', 'item details'], drawn: true,
      chosen: [true, true], sections: [true, true], map: '/item/', download: [true, false],
    });
  }));
});
