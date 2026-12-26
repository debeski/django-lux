// A public page without Bootstrap (the `lean_page` block of dlux/public_base.html): its
// header, menu, modal and footer are the ones of a page with it, and Bootstrap is not fetched.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, BASE, chromium } from './server.mjs';

const PARTS = [
  '.dlux-public-skip', '.dlux-public-header', '.dlux-public-header__inner', '.dlux-public-brand', '.dlux-public-brand__logo',
  '.dlux-public-brand__name', '.dlux-public-nav__toggle', '.dlux-public-nav__toggle i', '.dlux-public-nav__links',
  '.dlux-public-nav__links a', '.dlux-public-nav__links button', '.dlux-public-modal', '.dlux-public-modal__header',
  '.dlux-public-modal__title', '.dlux-public-modal__close', '.dlux-public-modal__close i', '.dlux-public-modal__body',
  '.dlux-footer', '.dlux-footer__text',
];
const LOOKS = ['display', 'color', 'backgroundColor', 'fontSize', 'fontWeight', 'lineHeight', 'fontFamily', 'textDecorationLine', 'borderTopWidth', 'opacity'];

let server;
let browser;

before(async () => {
  server = await startServer({ publicTitlebar: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

const measure = (page) => page.evaluate(([parts, looks]) => Object.fromEntries(parts.flatMap((selector) => {
  const element = document.querySelector(selector);
  if (!element) return [[selector, 'missing']];
  const { left, top, width, height } = element.getBoundingClientRect();
  const style = getComputedStyle(element);
  // An icon of the font stands in a line box of its own.
  if (element.localName === 'i') return [[selector, [Math.round(left + width / 2), Math.round(width)].join()]];
  return [[selector, [...[left, top, width, height].map((value) => Math.round(value * 2) / 2), ...looks.map((name) => style[name])].join(' | ')]];
})), [PARTS, LOOKS]);

for (const [language, width, height] of [['en', 1280, 860], ['ar', 1280, 860], ['en', 390, 780], ['ar', 390, 780]]) {
  test(`header, menu, modal and footer look as with Bootstrap (${language}, ${width}px)`, async () => {
    const ctx = await browser.newContext({ viewport: { width, height }, locale: 'en-US', reducedMotion: 'reduce' });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', (error) => errors.push(String(error)));
    page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
    const files = [];
    page.on('response', (response) => files.push(new URL(response.url()).pathname));
    try {
      await page.goto(`${BASE}/e2e-public/lang/${language}/`, { waitUntil: 'networkidle' });
      const seen = [];
      for (const query of ['', '?lean=1']) {
        files.length = 0;
        const stages = {};
        await page.goto(`${BASE}/e2e-public/nav/few/${query}`, { waitUntil: 'networkidle' });
        stages.page = await measure(page);
        const toggle = page.locator('.dlux-public-nav__toggle');
        if (await toggle.isVisible()) {
          await toggle.click();
          stages.menu = await measure(page);
          await toggle.click();
        }
        await page.evaluate(() => document.querySelector('.dlux-public-nav__links a[data-dlux-public-modal]').click());
        await page.locator('[data-dlux-public-modal-dialog][open] [data-e2e-item]').waitFor();
        await page.waitForTimeout(200);
        stages.modal = await measure(page);
        // The body is as high as the project's own content in it.
        for (const name of ['.dlux-public-modal', '.dlux-public-modal__header', '.dlux-public-modal__title', '.dlux-public-modal__close', '.dlux-public-modal__body']) {
          if (width > 575) stages.modal[name] = stages.modal[name].split(' | ').filter((_, index) => ![1, 3].includes(index)).join(' | ');
        }
        await page.locator('[data-dlux-public-modal-close]').focus();
        stages.sideways = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        seen.push(stages);
        const bootstrap = files.filter((file) => file.includes('/bootstrap/'));
        if (query) assert.deepEqual(bootstrap, []);
        else assert.ok(bootstrap.length > 1);
      }
      assert.deepEqual(seen[1], seen[0]);
      assert.deepEqual(errors, []);
    } finally {
      await ctx.close();
    }
  });
}

test('the skip link shows on focus, and the loading sign turns', async () => {
  const page = await browser.newPage();
  await page.goto(`${BASE}/e2e-public/nav/few/?lean=1`, { waitUntil: 'networkidle' });
  const width = () => page.locator('.dlux-public-skip').evaluate((element) => element.getBoundingClientRect().width);
  assert.ok(await width() <= 1);
  await page.keyboard.press('Tab');
  assert.ok(await width() > 40);
  const spinner = await page.evaluate(() => {
    const element = document.querySelector('[data-dlux-public-modal-loading]').content.querySelector('.spinner-border').cloneNode(true);
    document.body.append(element);
    const { width: size } = element.getBoundingClientRect();
    return [size, element.getAnimations().length];
  });
  assert.ok(spinner[0] >= 32);
  assert.equal(spinner[1], 1);
  await page.close();
});
