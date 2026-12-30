// The strip above the pages of a person's Options (dlux/account_tabs.py): it switches the
// pages in place, slides on a phone with the open tab in view, and is not sticky.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const PAGES = ['/accounts/overview/', '/accounts/profile/', '/sys/options/', '/sys/users/', '/sys/reports/', '/sys/logs/'];
const STRIP = '.dlux-account-tabs__list';
const TABS = '.dlux-account-tabs__tab';

let server;
let browser;
let storageState;

before(async () => {
  server = await startServer({});
  browser = await chromium.launch();
  const first = await loggedInPage(browser);
  storageState = await first.ctx.storageState();
  await first.ctx.close();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function withPage(options, run) {
  const ctx = await browser.newContext({ storageState, locale: 'en-US', viewport: { width: 1280, height: 800 }, ...options });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });
  try {
    await run(page);
    assert.deepEqual(errors, []);
  } finally {
    await ctx.close();
  }
}

const phone = (width) => ({ viewport: { width, height: 780 }, hasTouch: true, isMobile: true });
const open = (page, address) => page.goto(BASE + address, { waitUntil: 'networkidle' });
const settled = (page, address) => page.waitForFunction((path) => window.location.pathname === path
  && !document.documentElement.hasAttribute('data-dlux-inplace-busy'), address);

async function prefer(page, values) {
  await open(page, '/sys/options/');
  const status = await page.evaluate(async (body) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify(body),
  })).status, values);
  assert.equal(status, 200);
}

const openTab = (page) => page.evaluate(({ strip, tab }) => {
  const list = document.querySelector(strip);
  const view = list.getBoundingClientRect();
  const current = Array.from(document.querySelectorAll(`${tab}[aria-current="page"]`));
  const box = current[0].getBoundingClientRect();
  return {
    count: current.length,
    href: current[0].getAttribute('href'),
    whole: box.left >= view.left - 1 && box.right <= view.right + 1,
    slides: list.scrollWidth > list.clientWidth + 1,
    height: view.height,
    pageWide: document.documentElement.scrollWidth > window.innerWidth,
  };
}, { strip: STRIP, tab: TABS });

test('a tab switches the page in place, and Back returns', () => withPage({}, async (page) => {
  await open(page, PAGES[0]);
  await page.evaluate(() => { window.e2eKept = true; });
  for (const address of [...PAGES.slice(1), PAGES[0]]) {
    await page.click(`${TABS}[href="${address}"]`);
    await settled(page, address);
    const seen = await openTab(page);
    assert.deepEqual([seen.count, seen.href], [1, address]);
  }
  assert.equal(await page.evaluate(() => window.e2eKept === true), true, 'a page was loaded');
  await page.goBack();
  await settled(page, '/sys/logs/');
  assert.equal((await openTab(page)).href, '/sys/logs/');
}));

test('a page without the strip takes it away, and Back draws it as before', () => withPage({}, async (page) => {
  const look = () => page.locator(`${TABS}[aria-current]`).evaluate((tab) => {
    const { borderBottomWidth, borderBottomColor, color, minHeight } = getComputedStyle(tab);
    return [borderBottomWidth, borderBottomColor === color, minHeight];
  });
  await open(page, '/sys/options/');
  const before = await look();
  assert.equal(before[0], '3px');
  await page.evaluate(() => {
    window.e2eKept = true;
    const link = document.createElement('a');
    link.href = '/sys/backup/';
    document.getElementById('mainContent').append(link);
    link.click();
  });
  await settled(page, '/sys/backup/');
  assert.equal(await page.locator(TABS).count(), 0);
  await page.goBack();
  await settled(page, '/sys/options/');
  await page.waitForTimeout(300);
  assert.deepEqual(await look(), before);
  assert.equal(await page.evaluate(() => window.e2eKept === true), true, 'a page was loaded');
}));

test('the tabs are reached and opened by keyboard, in their order', () => withPage({}, async (page) => {
  await open(page, '/sys/options/');
  await page.locator(TABS).first().focus();
  for (let i = 1; i < PAGES.length; i += 1) await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.getAttribute('href')), '/sys/logs/');
  await page.keyboard.press('Enter');
  await settled(page, '/sys/logs/');
  const nav = page.getByRole('navigation', { name: 'Options' });
  assert.equal(await nav.getByRole('link').count(), PAGES.length);
  assert.equal(await nav.getByRole('listitem').count(), PAGES.length);
}));

for (const language of ['en', 'ar']) {
  test(`on a phone the open tab is in view (${language})`, () => withPage(phone(390), async (page) => {
    await prefer(page, { language });
    for (const width of [360, 390, 430]) {
      await page.setViewportSize({ width, height: 780 });
      for (const address of PAGES) {
        await open(page, address);
        const seen = await openTab(page);
        assert.deepEqual([seen.href, seen.whole, seen.pageWide], [address, true, false], `${width}: ${address}`);
        assert.ok(seen.slides && seen.height < 60, `${width}: one row that slides, ${JSON.stringify(seen)}`);
      }
      for (const address of PAGES) {
        await page.locator(`${TABS}[href="${address}"]`).tap();
        await settled(page, address);
        await page.waitForTimeout(150);
        assert.equal((await openTab(page)).whole, true, `${width}, in place: ${address}`);
      }
    }
    await page.setViewportSize({ width: 780, height: 360 });
    await page.setViewportSize({ width: 360, height: 780 });
    await page.waitForTimeout(150);
    assert.equal((await openTab(page)).whole, true, 'after the phone was turned');
    await prefer(page, { language: 'en' });
  }));
}

test('with large text the open tab is in the middle of the strip', () => withPage(phone(390), async (page) => {
  await page.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
  for (const language of ['en', 'ar']) {
    await prefer(page, { language });
    for (const width of [320, 390]) {
      await page.setViewportSize({ width, height: 780 });
      for (const address of ['/sys/options/', '/sys/users/', '/sys/reports/']) {
        await open(page, address);
        const off = await page.evaluate(({ strip, tab }) => {
          const middle = (box) => box.left + box.width / 2;
          return Math.abs(middle(document.querySelector(strip).getBoundingClientRect())
            - middle(document.querySelector(`${tab}[aria-current="page"]`).getBoundingClientRect()));
        }, { strip: STRIP, tab: TABS });
        assert.ok(off < 2, `${language} ${width} ${address}: ${off}px away`);
      }
    }
  }
  await prefer(page, { language: 'en' });
}));

test('the strip scrolls away with the page', () => withPage(phone(390), async (page) => {
  await open(page, '/sys/options/');
  const top = () => page.locator('.dlux-account-tabs').evaluate((strip) => strip.getBoundingClientRect().top);
  const before = await top();
  await page.evaluate(() => { window.DluxDom.scroller().scrollTop = 200; });
  await page.waitForTimeout(100);
  assert.ok(Math.abs(before - 200 - await top()) < 2);
}));
