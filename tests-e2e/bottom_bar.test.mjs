// Room for a bar at the bottom of the screen (base/css/main.css): with `--dlux-bottom-bar` set on
// the root, the parts of a page move up by that much and dialogs stay. Without it nothing moves.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, locale: 'en-US' };
const TABLET = { ...PHONE, viewport: { width: 820, height: 1180 } };
const WIDE = { viewport: { width: 1280, height: 800 }, locale: 'en-US' };
const LOGS = '/sys/logs/';
const HOME_BAR = 21;
const BAR = 56;

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

function signedIn() {
  let state;
  return async (screen, address, run, language = 'en') => {
    if (!state) {
      const first = await loggedInPage(browser);
      state = await first.ctx.storageState();
      await first.ctx.close();
    }
    const ctx = await browser.newContext({ ...screen, storageState: state });
    const page = await ctx.newPage();
    page.setDefaultTimeout(10000);
    try {
      const cdp = await ctx.newCDPSession(page);
      await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets: { bottom: HOME_BAR } });
      await page.goto(BASE + LOGS, { waitUntil: 'load' });
      await page.evaluate((body) => window.updatePreferences(body), { language });
      await page.goto(BASE + address, { waitUntil: 'load' });
      await run(page);
    } finally {
      await ctx.close();
    }
  };
}

const setBar = (page, height) => page.evaluate((value) => {
  const { style } = document.documentElement;
  if (value) style.setProperty('--dlux-bottom-bar', `${value}px`);
  else style.removeProperty('--dlux-bottom-bar');
}, height);

/** How far the end of the page is above the bottom of the screen, scrolled all the way down. */
const endOfPage = (page) => page.evaluate(async () => {
  window.DluxDom.scroller().scrollTop = 999999;
  await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  return Math.round(window.innerHeight - document.getElementById('mainContent').getBoundingClientRect().bottom);
});

/** Fixed parts that not every page has, put on this one with the stylesheets they use. */
const addParts = (page) => page.evaluate(async () => {
  await Promise.all(['weather/css/main.css', 'system/css/signature.css', 'system/css/options.css'].map((sheet) => new Promise((done, failed) => {
    const link = document.createElement('link');
    Object.assign(link, { rel: 'stylesheet', href: `/static/dlux/${sheet}`, onload: done, onerror: failed });
    document.head.append(link);
  })));
  for (const [id, className, data] of [
    ['notice', 'dlux-flash-container', { dluxFlashPosition: 'bottom_end' }],
    ['note', 'dlux-pin-note', {}],
    ['signature', 'dlux-signature-pop dlux-signature-pop--visible', {}],
    ['weather', 'dlux-weather dlux-weather--floating', { weatherCorner: 'bottom-end' }],
  ]) {
    const part = document.createElement('div');
    Object.assign(part, { id: `e2e-${id}`, className, textContent: id });
    Object.assign(part.dataset, data);
    document.body.append(part);
  }
});

const partsAbove = (page) => page.evaluate(() => {
  const above = (element) => Math.round(window.innerHeight - element.getBoundingClientRect().bottom);
  const strip = document.querySelector('.dlux-footer');
  const found = Object.fromEntries(['notice', 'note', 'signature', 'weather'].map((id) => [id, above(document.getElementById(`e2e-${id}`))]));
  return { ...found, strip: above(strip), stripText: Math.round(parseFloat(getComputedStyle(strip).paddingBottom)) };
});

describe('room for a bar at the bottom', { concurrency: 1 }, () => {
  let server;
  const on = signedIn();
  before(async () => { server = await startServer({ manyLogs: 60, weather: true }); }, { timeout: 120000 });
  after(async () => { if (server) await server.stop(); });

  for (const [name, screen, language] of [['phone, en', PHONE, 'en'], ['phone, ar', PHONE, 'ar'], ['tablet', TABLET, 'en']]) {
    test(`the page ends above it, and a control that gets the focus too (${name})`, () => on(screen, LOGS, async (page) => {
      assert.equal(await endOfPage(page), HOME_BAR);
      assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).scrollPaddingBottom), '0px');
      await setBar(page, BAR);
      assert.equal(await endOfPage(page), BAR + HOME_BAR);
      const link = await page.evaluate(() => {
        window.scrollTo(0, 0);
        const row = Array.from(document.querySelectorAll('#mainContent .dlux-table-shell tbody tr'))
          .find((one) => one.getBoundingClientRect().bottom > window.innerHeight + 40);
        row.scrollIntoView({ block: 'nearest' });
        return Math.round(window.innerHeight - row.getBoundingClientRect().bottom);
      });
      assert.ok(Math.abs(link - BAR - HOME_BAR) <= 1, `${link}px above the bottom`);
      await setBar(page, 0);
      assert.equal(await endOfPage(page), HOME_BAR);
    }, language));
  }

  test('a short page still fills the screen and does not scroll', () => on(PHONE, LOGS, async (page) => {
    await page.evaluate(() => { document.getElementById('mainContent').replaceChildren('Short'); });
    for (const bar of [0, BAR]) {
      await setBar(page, bar);
      assert.equal(await endOfPage(page), bar + HOME_BAR);
      assert.equal(await page.evaluate(() => document.scrollingElement.scrollHeight - window.innerHeight), 0);
    }
  }));

  test('notices, notes, the weather and the strip of the footer move up by its height', () => on(PHONE, LOGS, async (page) => {
    await addParts(page);
    const without = await partsAbove(page);
    assert.deepEqual(without, { notice: 14 + HOME_BAR, note: 18 + HOME_BAR, signature: 7 + HOME_BAR, weather: 65 + HOME_BAR, strip: 0, stripText: 2 + HOME_BAR });
    await setBar(page, BAR);
    const moved = await partsAbove(page);
    for (const [part, at] of Object.entries(without)) assert.equal(moved[part], part === 'strip' ? 0 : at + BAR, part);
  }));

  test('a weather bubble that a person dragged down stops above it', () => on(PHONE, LOGS, async (page) => {
    for (const [bar, room] of [[0, 0], [BAR, BAR + HOME_BAR]]) {
      await page.evaluate((body) => window.updatePreferences(body), { weather_float_position: { side: 'right', y: 1 } });
      await page.addInitScript((height) => {
        document.addEventListener('readystatechange', () => {
          if (height) document.documentElement.style.setProperty('--dlux-bottom-bar', `${height}px`);
        });
      }, bar);
      await page.goto(BASE + LOGS, { waitUntil: 'load' });
      const bubble = page.locator('.dlux-weather--floating.is-placed');
      await bubble.waitFor();
      const above = await bubble.evaluate((element) => Math.round(window.innerHeight - element.getBoundingClientRect().bottom));
      assert.ok(Math.abs(above - 12 - room) <= 1, `${above}px with a bar of ${bar}`);
    }
  }));

  test('a dialog keeps its place', () => on(PHONE, '/sys/options/', async (page) => {
    await page.evaluate(() => document.querySelector('[data-dlux-settings-step="branding"]').click());
    await page.locator('#universalDynamicModal.show .dlux-btn-submit').waitFor();
    await page.waitForTimeout(500);
    const place = () => page.evaluate(() => {
      const at = document.querySelector('#universalDynamicModal .modal-content').getBoundingClientRect();
      return [at.top, window.innerHeight - at.bottom].map(Math.round);
    });
    const without = await place();
    assert.equal(without[1], HOME_BAR);
    await setBar(page, BAR);
    assert.deepEqual(await place(), without);
  }));

  test('on a wide screen the box that scrolls ends above it', () => on(WIDE, LOGS, async (page) => {
    assert.equal(await endOfPage(page), 0);
    await setBar(page, BAR);
    assert.equal(await endOfPage(page), BAR + HOME_BAR);
  }));
});

test('DLUX_PHONE_PAGE_SCROLL = False: the box ends above it on a phone', async () => {
  const server = await startServer({ manyLogs: 60, environment: { DLUX_E2E_PHONE_BOX: '1' } });
  try {
    await signedIn()(PHONE, LOGS, async (page) => {
      assert.equal(await endOfPage(page), 0);
      await setBar(page, BAR);
      assert.equal(await endOfPage(page), BAR + HOME_BAR);
      assert.equal(await page.evaluate(() => {
        const box = document.getElementById('mainContent');
        return box.scrollTop + box.clientHeight >= box.scrollHeight - 1;
      }), true);
    });
  } finally {
    await server.stop();
  }
}, { timeout: 120000 });
