// The sign-in card holds everything it shows.
//
// It once had a fixed height, sized for two fields and a button. With Google,
// "Forgot password?" and "Create an account" switched on, the username label
// stuck out above the card and the links fell out below it. These tests switch
// every part on and measure the page in each style, language and screen size.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const STYLES = ['split', 'centered', 'minimal', 'fullpage'];
const SCREENS = [{ width: 1440, height: 900 }, { width: 1280, height: 600 }, { width: 768, height: 1024 }, { width: 390, height: 844 }];
const PAGES = [
  '/accounts/login/', '/accounts/register/', '/accounts/register/sent/',
  '/accounts/password-reset/', '/accounts/password-reset/sent/',
];

let server;
let browser;

before(async () => {
  server = await startServer({ everySignIn: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function open(path, viewport, lang = 'en') {
  const ctx = await browser.newContext({ viewport, locale: 'en-US', reducedMotion: 'reduce' });
  const page = await ctx.newPage();
  await page.goto(`${BASE}${path}?lang=${lang}`, { waitUntil: 'networkidle' });
  return { ctx, page };
}

async function useStyle(page, style) {
  await page.evaluate((name) => {
    const { classList } = document.querySelector('.page');
    for (const cls of [...classList]) if (cls.startsWith('dlux-login--')) classList.remove(cls);
    classList.add(`dlux-login--${name}`);
  }, style);
}

/** Everything on the card that leaves it, is cut off by it or is covered by something else. */
function misplaced() {
  const card = document.querySelector('.page .left');
  const edge = card.getBoundingClientRect();
  const found = [];
  const name = (el) => (el.innerText || el.name || el.className).trim().slice(0, 30);
  if (card.scrollHeight > card.clientHeight + 1) found.push('the card scrolls inside itself');
  if (document.scrollingElement.scrollWidth > window.innerWidth) found.push('the page scrolls sideways');
  if (edge.top + window.scrollY < 0) found.push('the card starts above the page');
  const parts = card.querySelectorAll('h1, p, label, input:not([type=hidden]), button, a, .dlux-login-error');
  for (const el of parts) {
    if (!el.checkVisibility({ visibilityProperty: true }) || el.closest('[aria-hidden=true]')) continue;
    const box = el.getBoundingClientRect();
    if (box.top < edge.top || box.bottom > edge.bottom + 0.5 || box.left < edge.left || box.right > edge.right + 0.5) {
      found.push(`outside the card: ${name(el)}`);
    }
    el.scrollIntoView({ block: 'center', behavior: 'instant' });
    const seen = el.getBoundingClientRect();
    const top = document.elementFromPoint(seen.left + seen.width / 2, seen.top + seen.height / 2);
    if (!card.contains(top)) found.push(`covered: ${name(el)}`);
  }
  window.scrollTo(0, 0);
  return found;
}

describe('the sign-in card with every option on', { concurrency: 1 }, () => {
  for (const lang of ['en', 'ar']) {
    for (const viewport of SCREENS) {
      test(`${lang} at ${viewport.width}x${viewport.height} keeps every part on the card`, async () => {
        for (const path of PAGES) {
          const { ctx, page } = await open(path, viewport, lang);
          try {
            for (const style of STYLES) {
              await useStyle(page, style);
              assert.deepEqual(await page.evaluate(misplaced), [], `${path} in the ${style} style`);
            }
          } finally { await ctx.close(); }
        }
      });
    }
  }

  test('its parts follow the order of a sign-in window', async () => {
    const { ctx, page } = await open('/accounts/login/', SCREENS[0]);
    try {
      const order = await page.evaluate(() => [
        '.dlux-login-heading', '#username', '#password', '.dlux-login-forgot-link', '#submit',
        '.dlux-social-signin__button--google', '.dlux-social-signin__button--apple',
        '.dlux-login-signup a', '.dlux-auth-privacy',
      ].map((selector) => [selector, document.querySelector(selector).getBoundingClientRect().top]));
      const sorted = [...order].sort((a, b) => a[1] - b[1]);
      assert.deepEqual(order.map(([selector]) => selector), sorted.map(([selector]) => selector));
    } finally { await ctx.close(); }
  });

  test('a wrong password is explained on the card, and the right one signs in', async () => {
    const { ctx, page } = await open('/accounts/login/', SCREENS[0]);
    try {
      await page.fill('#username', CREDENTIALS.username);
      await page.fill('#password', 'not the password');
      await page.click('#submit');
      await page.waitForSelector('.dlux-login-error');
      assert.deepEqual(await page.evaluate(misplaced), []);
      await page.fill('#password', CREDENTIALS.password);
      await page.click('#submit');
      await page.waitForURL((url) => !url.pathname.startsWith('/accounts/login/'), { timeout: 10000 });
    } finally { await ctx.close(); }
  });

  test('the two-factor page keeps every part on the card', async () => {
    for (const viewport of SCREENS) {
      const { ctx, page } = await open('/accounts/login/', viewport);
      try {
        await page.fill('#username', 'member');
        await page.fill('#password', CREDENTIALS.password);
        await page.click('#submit');
        await page.waitForSelector('#otp_code');
        for (const style of STYLES) {
          await useStyle(page, style);
          assert.deepEqual(await page.evaluate(misplaced), [], `${viewport.width}px in the ${style} style`);
        }
      } finally { await ctx.close(); }
    }
  });

  test('"Forgot password?" and "Create an account" lead where they say', async () => {
    const { ctx, page } = await open('/accounts/login/', SCREENS[0]);
    try {
      await page.click('.dlux-login-forgot-link');
      await page.waitForURL(/\/accounts\/password-reset\/$/);
      await page.click('.login-register-link');
      await page.waitForURL(/\/accounts\/login\/$/);
      await page.click('.dlux-login-signup a');
      await page.waitForURL(/\/accounts\/register\/$/);
    } finally { await ctx.close(); }
  });
});

test('while too many people sign in, the next try waits a moment', async () => {
  const ctx = await browser.newContext({ locale: 'en-US' });
  const page = await ctx.newPage();
  await page.route('**/accounts/login/', async (route) => {
    const answer = await route.fetch();
    const body = (await answer.text()).replace('</form>', '<div class="dlux-login-lockout" data-dlux-signin-busy="2"></div></form>');
    return route.fulfill({ response: answer, body });
  });
  await page.goto(`${BASE}/accounts/login/`);
  await page.waitForFunction(() => document.getElementById('submit').disabled);
  assert.equal(await page.locator('#password').isEnabled(), true);
  await page.waitForFunction(() => !document.getElementById('submit').disabled, null, { timeout: 5000 });
  await ctx.close();
});
