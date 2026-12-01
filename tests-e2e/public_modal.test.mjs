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
import { mkdirSync } from 'node:fs';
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
          assert.equal(await page.evaluate(() => !!document.activeElement.closest('[data-dlux-public-modal-dialog]')), true, `Tab ${i} left the modal`);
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
        await page.screenshot({ path: path.join(SHOTS, `phone-${dir}.png`) });
        await page.click('[data-dlux-public-modal-close]');
        await page.waitForFunction(() => location.pathname === '/e2e-public/');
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
      assert.equal(await page.$('[data-dlux-public-modal-dialog]'), null);
      assert.deepEqual(await violations(page), []);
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
});
