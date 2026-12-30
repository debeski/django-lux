// A list whose order waits for "Save order" (dlux/helpers/sortable/js/save_order.js): cards of a
// project's page that DjangoLux's own address saves. Mouse, finger and keyboard, English and
// Arabic, Cancel, refusals, somebody else's order, and every way of leaving with an unsaved one.
//
// DLUX_E2E_SHOTS=<folder> also keeps pictures of the bar.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { CREDENTIALS, THEMES } from './routes.mjs';
import { centre, drag, finger, phoneOf, prefer, said } from './drag.mjs';
import { faintText } from './faint_text.mjs';

const BAR = '.dlux-sortable-bar';
const PROMPT = '#dluxUnsavedModal';
let server;
let browser;
let ctx;
let page;
let errors;
let posts;

before(async () => {
  server = await startServer({ environment: { DLUX_E2E_SAVE_ORDER: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

beforeEach(async () => {
  if (ctx) await ctx.close();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await fetch(`${BASE}/cards/new/6/`);
  posts = [];
  page.on('request', (request) => { if (request.method() === 'POST' && request.url().includes('/order/')) posts.push(request.postData()); });
  await open();
});

const ready = (on, id = 'cards') => on.waitForFunction((list) => window.DluxSortable?.get(document.getElementById(list))
  && window.DluxSaveOrder && !document.querySelector(`#${list} [aria-disabled="true"]`), id);
async function open(address = '/cards/', on = page) {
  await on.goto(BASE + address, { waitUntil: 'load' });
  await ready(on);
  await on.evaluate(() => { window.e2eKept = true; });
}
const order = (on = page, id = 'cards') => on.$$eval(`#${id} [data-number]`, (cards) => cards.map((card) => card.dataset.number).join());
const stored = async (change = '') => (await (await fetch(`${BASE}/cards/stored/?order=${change}`)).json()).order.join();
const card = (number, on = page, id = 'cards') => on.locator(`#${id} [data-number="${number}"]`);
const grip = (number, on = page, id = 'cards') => card(number, on, id).locator('button');
const bar = (on = page) => on.locator(BAR);
const press = (name, on = page) => bar(on).getByRole('button', { name, exact: true }).click();
const barGone = (on = page) => bar(on).waitFor({ state: 'detached' });
const focused = (on = page) => on.evaluate(() => document.activeElement.closest('[data-number]')?.dataset.number || '');
const kept = () => page.evaluate(() => window.e2eKept === true);
const answer = async (name, on = page) => {
  await on.locator(`${PROMPT}.show`).waitFor();
  await on.waitForTimeout(350);
  await on.locator(`${PROMPT} [data-dlux-unsaved-${name}]`).last().click();
  await on.locator(PROMPT).waitFor({ state: 'hidden' });
};
const move = async (number, key = 'ArrowRight', on = page) => {
  await grip(number, on).focus();
  await on.keyboard.press(key);
};
const clean = () => assert.deepEqual(errors, []);
const shoot = async (name, on = page) => {
  if (process.env.DLUX_E2E_SHOTS) await on.screenshot({ path: path.join(process.env.DLUX_E2E_SHOTS, `${name}.png`) });
};

test('dragging with the mouse sends nothing before Save order', async () => {
  assert.equal(await bar().count(), 0);
  await drag(page, grip(1), card(3), [0.9, 0.5]);
  assert.equal(await order(), '2,3,1,4,5,6');
  await said(page, 'Card 1: position 3 of 6. The new order is not saved yet.');
  await drag(page, grip(6), card(2), [0.1, 0.5]);
  assert.equal(await order(), '6,2,3,1,4,5');
  assert.equal(await bar().count(), 1);
  assert.deepEqual(posts, []);
  assert.equal(await stored(), '1,2,3,4,5,6');
  await shoot('bar_en');
  await press('Save order');
  await barGone();
  await said(page, 'Order saved.');
  assert.equal(posts.length, 1);
  assert.equal(await stored(), '6,2,3,1,4,5');
  assert.equal(await focused(), '6', 'the focus goes to what was moved last');
  await open();
  assert.equal(await order(), '6,2,3,1,4,5');
  clean();
});

test('the keyboard alone: move, reach the bar with Tab, cancel, move again and save', async () => {
  await move(2);
  assert.equal(await order(), '1,3,2,4,5,6');
  for (let step = 0; step < 4; step += 1) await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Cancel', 'the bar comes after the list');
  await page.keyboard.press('Enter');
  await barGone();
  await said(page, 'The order is as it was.');
  assert.equal(await order(), '1,2,3,4,5,6');
  assert.equal(await focused(), '2');
  await page.keyboard.press('End');
  await grip(6).focus();
  await page.keyboard.press('Tab');
  assert.equal(await focused(), '2');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Space');
  await barGone();
  assert.equal(await stored(), '1,3,4,5,6,2');
  assert.equal(await focused(), '2');
  clean();
});

test('moved back by hand, there is nothing to save', async () => {
  await move(2);
  assert.equal(await bar().count(), 1);
  await page.keyboard.press('ArrowLeft');
  await barGone();
  await said(page, 'Card 2: position 2 of 6');
  assert.equal(await focused(), '2');
  await page.click('a[href="/cards/other/"]:not([target])');
  await page.locator('[data-e2e-cards="other"]').waitFor();
  clean();
});

test('a finger on a phone, in Arabic: the bar stays in view while the page scrolls', async () => {
  await fetch(`${BASE}/cards/new/24/`);
  await prefer(page, { language: 'ar' });
  const phone = await phoneOf(browser, ctx);
  const on = await phone.newPage();
  try {
    await open('/cards/', on);
    const touch = await finger(on);
    await touch.slide(await centre(grip(1, on)), await centre(card(3, on), 0.9), { rest: 50 });
    assert.equal((await order(on)).slice(0, 7), '2,3,1,4');
    await bar(on).waitFor();
    const inView = async () => {
      const box = await bar(on).boundingBox();
      const footer = await on.locator('.dlux-footer').boundingBox();
      return box.y >= 60 && box.y + box.height <= footer.y && box.x >= 0 && box.x + box.width <= 390;
    };
    assert.equal(await inView(), true);
    await shoot('bar_ar_phone', on);
    for (const at of [900, 1800, 0]) {
      await on.evaluate((top) => window.scrollTo(0, top), at);
      await on.waitForTimeout(100);
      assert.equal(await inView(), true, `scrolled to ${at}`);
    }
    const bottomBar = (height) => on.evaluate((value) => document.documentElement.style.setProperty('--dlux-bottom-bar', value), height);
    await bottomBar('56px');
    const above = await bar(on).boundingBox();
    assert.ok(above.y + above.height <= (await on.evaluate(() => window.innerHeight)) - 56, 'above the bottom bar');
    await bottomBar('0px');
    const [cancel, save] = await bar(on).locator('button').all();
    for (const button of [cancel, save]) assert.ok((await button.boundingBox()).height >= 44);
    assert.ok((await save.boundingBox()).x < (await cancel.boundingBox()).x, 'Save at the inline end');
    assert.ok((await save.boundingBox()).x < 40);
    assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
    assert.equal(await save.textContent(), 'حفظ الترتيب');
    await save.tap();
    await barGone(on);
    assert.match(await stored(), /^2,3,1,4,/);
  } finally {
    await phone.close();
    await prefer(page, { language: 'en' });
  }
  clean();
});

test('in view on a desktop too, and an entry moved by the keys does not end under it', async () => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await fetch(`${BASE}/cards/new/60/`);
  await open();
  await move(1, 'ArrowDown');
  for (let step = 0; step < 3; step += 1) await page.keyboard.press('ArrowDown');
  const inView = async () => {
    const box = await bar().boundingBox();
    return box.y >= 60 && box.y + box.height <= (await page.locator('.dlux-footer').boundingBox()).y;
  };
  assert.equal(await inView(), true);
  await shoot('bar_desktop_scrolled');
  for (let step = 0; step < 10; step += 1) await page.keyboard.press('ArrowRight');
  const own = await grip(1).boundingBox();
  assert.ok(own.y + own.height <= (await bar().boundingBox()).y + 1, 'the handle is above the bar');
  for (const at of [0, 700, 1400, 99999]) {
    await page.evaluate((top) => { document.getElementById('mainContent').scrollTop = top; }, at);
    assert.equal(await inView(), true, `scrolled to ${at}`);
  }
  await press('Cancel');
  await page.evaluate(() => { window.e2eKept = true; });
  assert.equal(await focused(), '1');
  assert.ok((await grip(1).boundingBox()).y >= 0, 'the entry is in view again');
  clean();
});

test('a phone, large text too: an entry moved by the keys comes above all lines of the bar', async () => {
  await fetch(`${BASE}/cards/new/60/`);
  for (const [language, width, large, below] of [['en', 390, false, 0], ['ar', 320, false, 56], ['en', 390, true, 56]]) {
    await prefer(page, { language });
    const phone = await phoneOf(browser, ctx);
    if (large) await phone.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
    try {
      const on = await phone.newPage();
      await on.setViewportSize({ width, height: 700 });
      await open('/cards/', on);
      // The bar at the bottom of the screen says its height like this.
      await on.evaluate((height) => document.documentElement.style.setProperty('--dlux-bottom-bar', `${height}px`), below);
      await move(1, 'End', on);
      const seen = () => on.evaluate((bars) => {
        const [own, over] = [document.activeElement, document.querySelector(bars)].map((one) => one.getBoundingClientRect());
        return { apart: over.top - own.bottom, top: own.top, high: over.height };
      }, BAR);
      await on.waitForFunction(() => { const { top } = document.activeElement.getBoundingClientRect(); return top > 0 && top < window.innerHeight; });
      await on.waitForTimeout(300);
      const { apart, top, high } = await seen();
      assert.ok(high > 80, `${language} ${width}: the bar takes two lines, ${high}`);
      assert.ok(apart >= 0 && top > 60, `${language} ${width} ${large}: ${apart} above the bar, ${top} from the top`);
      await press(language === 'ar' ? 'إلغاء' : 'Cancel', on);
      await barGone(on);
      assert.equal(await on.evaluate(() => document.getElementById('cards').style.getPropertyValue('--dlux-sortable-bar')), '');
    } finally {
      await phone.close();
    }
  }
  await prefer(page, { language: 'en' });
});

test('a filtered list exchanges only the places of what it shows', async () => {
  await fetch(`${BASE}/cards/stored/?order=1,2,3,4,5,6`);
  await open('/cards/?only=odd');
  await move(5, 'Home');
  await press('Save order');
  await barGone();
  assert.equal(await stored(), '5,2,1,4,3,6');
  clean();
});

test('a refused, an unanswered and a wrong answer keep the order on screen and say so', async () => {
  await move(1, 'End');
  const cases = [
    [{ status: 400, contentType: 'application/json', body: '{"success": false, "message": "Not today."}' }, 'Not today.'],
    [{ status: 500, contentType: 'text/html', body: '<h1>Error</h1>' }, 'The order was not saved. Try again.'],
    [{ status: 200, contentType: 'text/html', body: '<h1>A page</h1>' }, 'The order was not saved. Try again.'],
    [{ status: 200, contentType: 'application/json', body: '{"success": false}' }, 'The order was not saved. Try again.'],
    [null, 'The server did not answer, so the order may not be saved. Try again.'],
  ];
  for (const [reply, words] of cases) {
    await page.route('**/order/**', (route) => (reply ? route.fulfill(reply) : route.abort()), { times: 1 });
    await press('Save order');
    await bar().getByText(words).waitFor();
    await said(page, words);
    assert.equal(await order(), '2,3,4,5,6,1');
    assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Save order', 'the focus stays');
  }
  await shoot('refused_en');
  assert.equal(await stored(), '1,2,3,4,5,6');
  await press('Save order');
  await barGone();
  assert.equal(await stored(), '2,3,4,5,6,1');
  errors = errors.filter((line) => !/Failed to load resource/.test(line));
  clean();
});

test('signed out meanwhile: nothing is lost and the reason is said', async () => {
  await move(1);
  await ctx.clearCookies({ name: 'sessionid' });
  await press('Save order');
  await bar().getByText('You are signed out').waitFor();
  assert.equal(await order(), '2,1,3,4,5,6');
  const tab = await ctx.newPage();
  await tab.goto(`${BASE}/accounts/login/`, { waitUntil: 'load' });
  await tab.fill('input[name="username"]', CREDENTIALS.username);
  await tab.fill('input[name="password"]', CREDENTIALS.password);
  await Promise.all([tab.waitForURL((url) => !url.pathname.includes('/login/')), tab.click('button[type="submit"]')]);
  await tab.close();
  const user = await page.evaluate(() => {
    const { dataset } = document.querySelector('script[data-clipboard-user]');
    const own = dataset.clipboardUser;
    dataset.clipboardUser = 'somebody else';
    return own;
  });
  posts = [];
  await press('Save order');
  await page.waitForFunction((own) => document.querySelector(own).getAttribute('aria-busy') === 'false', BAR);
  await bar().getByText('You are signed out').waitFor();
  assert.equal(posts.length, 1, 'not saved in the name of another person');
  await page.evaluate((own) => { document.querySelector('script[data-clipboard-user]').dataset.clipboardUser = own; }, user);
  posts = [];
  await press('Save order');
  await barGone();
  assert.equal(posts.length, 2, 'once more, with the form token of the new sign-in');
  assert.equal(await stored(), '2,1,3,4,5,6');
  await move(3);
  await press('Save order');
  await barGone();
  assert.equal(posts.length, 3);
});

test('a refusal is not asked again, and a form token that stays wrong only once', async () => {
  await move(1);
  let asked = 0;
  const refuse = (reply) => page.route('**/order/**', (route) => { asked += 1; return route.fulfill({ status: 403, ...reply }); });
  await refuse({ contentType: 'application/json', body: '{"success": false}' });
  await press('Save order');
  await bar().getByText('The order was not saved').waitFor();
  assert.equal(asked, 1);
  await page.unroute('**/order/**');
  await refuse({ contentType: 'text/html', body: '<h1>Forbidden</h1>' });
  await press('Save order');
  await page.waitForFunction((bar_) => document.querySelector(bar_).getAttribute('aria-busy') === 'false', BAR);
  assert.equal(asked, 3);
  assert.equal(await order(), '2,1,3,4,5,6');
});

test('a save whose answer was lost is not taken for somebody else\'s', async () => {
  await move(1);
  await page.route('**/order/**', async (route) => { await route.fetch(); await route.abort(); }, { times: 1 });
  await press('Save order');
  await bar().getByText('did not answer').waitFor();
  assert.equal(await stored(), '2,1,3,4,5,6');
  await move(6, 'Home');
  await press('Save order');
  await barGone();
  await said(page, 'Order saved.');
  assert.equal(await stored(), '6,2,1,3,4,5');
});

test('an order somebody else saved is told: Cancel shows theirs, Save order puts this one in its place', async () => {
  await move(1);
  await stored('6,5,4,3,2,1');
  await press('Save order');
  await bar().getByText('Someone else saved another order').waitFor();
  assert.equal(await order(), '2,1,3,4,5,6');
  assert.equal(await stored(), '6,5,4,3,2,1', 'theirs is not overwritten');
  await press('Cancel');
  await barGone();
  assert.equal(await order(), '6,5,4,3,2,1');

  await move(6);
  await stored('1,2,3,4,5,6');
  await press('Save order');
  await bar().getByText('Someone else saved another order').waitFor();
  await press('Save order');
  await barGone();
  assert.equal(await stored(), '5,6,4,3,2,1');
  errors = errors.filter((line) => !/409/.test(line));
  clean();
});

test('one request at a time, and what is moved during it still waits', async () => {
  let release;
  const held = new Promise((done) => { release = done; });
  await page.route('**/order/**', async (route) => { await held; await route.continue(); }, { times: 1 });
  await move(1);
  await press('Save order');
  for (const button of await bar().locator('button[aria-disabled="true"]').all()) await button.dispatchEvent('click');
  assert.equal(await order(), '2,1,3,4,5,6', 'Cancel waits for the answer');
  await move(6, 'Home');
  release();
  await said(page, 'Order saved. The new order is not saved yet.');
  assert.equal(posts.length, 1);
  assert.equal(await stored(), '2,1,3,4,5,6');
  assert.equal(await bar().count(), 1);
  await press('Save order');
  await barGone();
  assert.equal(await stored(), '6,2,1,3,4,5');
  clean();
});

test('a page shown in place asks first: go back, discard, save', async () => {
  const other = 'a[href="/cards/other/"]:not([target])';
  await move(1);
  await page.click(other);
  await shoot('question_en');
  await answer('stay');
  assert.equal(await order(), '2,1,3,4,5,6');
  assert.equal(new URL(page.url()).pathname, '/cards/');
  assert.equal(await bar().count(), 1);

  await page.click(other);
  await answer('discard');
  await page.locator('[data-e2e-cards="other"]').waitFor();
  assert.equal(await kept(), true, 'shown in place');
  assert.equal(await stored(), '1,2,3,4,5,6');
  assert.equal(await bar().count(), 0);

  await page.goBack();
  await ready(page);
  assert.equal(await order(), '1,2,3,4,5,6');
  await move(1);
  await page.click(other);
  await answer('save');
  await page.locator('[data-e2e-cards="other"]').waitFor();
  assert.equal(await stored(), '2,1,3,4,5,6');
  clean();
});

test('a filter, a page that loads and a save that fails on the way out', async () => {
  await move(1);
  await page.click('button:text-is("Filter")');
  await answer('stay');
  await page.click('a[href="/cards/plain/"]');
  await answer('stay');
  assert.equal(await order(), '2,1,3,4,5,6');

  await page.route('**/order/**', (route) => route.abort(), { times: 1 });
  await page.click('a[href="/cards/plain/"]');
  await answer('save');
  await bar().getByText('did not answer').waitFor();
  assert.equal(new URL(page.url()).pathname, '/cards/');
  await page.waitForFunction(() => document.activeElement.textContent === 'Save order', null, { timeout: 3000 });

  await page.evaluate(() => document.querySelector('a[href="#end"]').insertAdjacentHTML('afterend', '<a href="#">Top</a>'));
  for (const place of ['#end', '#']) {
    await page.click(`#mainContent a[href="${place}"]`);
    await page.waitForTimeout(400);
    assert.equal(await page.locator(PROMPT).isVisible(), false, `${place} is no leaving`);
  }
  await page.click('a[href="/cards/plain/"]');
  await answer('discard');
  await page.locator('[data-e2e-cards="plain"]').waitFor();
  assert.equal(await stored(), '1,2,3,4,5,6');
});

test('Back asks, and the page that stays keeps its address', async () => {
  await page.goto(`${BASE}/cards/other/`, { waitUntil: 'load' });
  await page.click('a[href="/cards/"]');
  await page.locator('[data-e2e-cards="cards"]').waitFor();
  await ready(page);
  await move(1);
  await page.goBack({ waitUntil: 'commit' }).catch(() => {});
  await answer('stay');
  await page.waitForFunction(() => window.location.pathname === '/cards/');
  assert.equal(await order(), '2,1,3,4,5,6');
  await page.goBack({ waitUntil: 'commit' }).catch(() => {});
  await answer('discard');
  await page.locator('[data-e2e-cards="other"]').waitFor();
  assert.equal(new URL(page.url()).pathname, '/cards/other/');
  clean();
});

test('Back again while the question is open: the address and the page stay together', async () => {
  for (const [name, part, address] of [['stay', 'cards', '/cards/'], ['discard', 'other', '/cards/other/']]) {
    await open('/cards/?only=odd');
    await page.click('a[href="/cards/other/"]:not([target])');
    await page.locator('[data-e2e-cards="other"]').waitFor();
    await page.click('a[href="/cards/"]');
    await page.locator('[data-e2e-cards="cards"]').waitFor();
    await ready(page);
    await move(1);
    for (let step = 0; step < 2; step += 1) {
      await page.evaluate(() => window.history.back());
      await page.locator(`${PROMPT}.show`).waitFor();
      await page.waitForTimeout(200);
    }
    await answer(name);
    await page.locator(`[data-e2e-cards="${part}"]`).waitFor();
    await page.waitForFunction((own) => window.location.pathname + window.location.search === own, address);
    await page.waitForTimeout(200);
    assert.equal(await page.locator('h1').getAttribute('data-e2e-cards'), part);
    assert.equal(await page.locator(PROMPT).isVisible(), false);
    if (name === 'stay') await press('Cancel');
  }
  clean();
});

test('the browser asks before a reload, and only while an order waits', async () => {
  let asked = 0;
  page.on('dialog', async (dialog) => { asked += 1; assert.equal(dialog.type(), 'beforeunload'); await dialog.dismiss(); });
  await move(1);
  await page.evaluate(() => window.location.reload());
  await page.waitForTimeout(500);
  assert.equal(asked, 1);
  assert.equal(await order(), '2,1,3,4,5,6');
  await press('Cancel');
  await page.reload();
  assert.equal(asked, 1);
  clean();
});

test('the same page shown again keeps the order that waits', async () => {
  await move(1);
  await page.evaluate(() => { document.getElementById('cards').dataset.old = '1'; return window.DluxInplace.refresh(); });
  await page.waitForFunction(() => !document.getElementById('cards').dataset.old);
  await bar().waitFor();
  assert.equal(await kept(), true);
  assert.equal(await order(), '2,1,3,4,5,6');
  assert.equal(await bar().count(), 1);
  await press('Cancel');
  assert.equal(await order(), '1,2,3,4,5,6');
  await move(1);
  await page.evaluate(() => { document.getElementById('cards').dataset.old = '1'; return window.DluxInplace.refresh('#cards'); });
  await page.waitForFunction(() => !document.getElementById('cards').dataset.old);
  await bar().waitFor();
  assert.equal(await bar().count(), 1);
  await press('Save order');
  await barGone();
  assert.equal(await stored(), '2,1,3,4,5,6');
  clean();
});

test('the page shown again with an order that somebody else saved says so before it is overwritten', async () => {
  for (const selector of [undefined, '#cards']) {
    await stored('1,2,3,4,5,6');
    await open();
    await move(1);
    await stored('6,5,4,3,2,1');
    for (let time = 0; time < 2; time += 1) {
      await page.evaluate((part) => { document.getElementById('cards').dataset.old = '1'; return window.DluxInplace.refresh(part); }, selector);
      await page.waitForFunction(() => !document.getElementById('cards').dataset.old);
      await bar().getByText('Someone else saved another order').waitFor();
    }
    await said(page, 'Someone else saved another order meanwhile, so yours was not saved. Cancel shows theirs, Save order puts yours in its place.');
    assert.equal(await order(), '2,1,3,4,5,6');
    await press('Cancel');
    assert.equal(await order(), '6,5,4,3,2,1');
  }
  await move(6);
  await page.route('**/order/**', async (route) => { await route.fetch(); await route.abort(); }, { times: 1 });
  await press('Save order');
  await bar().getByText('did not answer').waitFor();
  await move(1, 'Home');
  await page.evaluate(() => { document.getElementById('cards').dataset.old = '1'; return window.DluxInplace.refresh(); });
  await page.waitForFunction(() => !document.getElementById('cards').dataset.old);
  await bar().getByText('The new order is not saved yet.').waitFor();
  await press('Save order');
  await barGone();
  assert.equal(await stored(), '1,5,6,4,3,2');
});

test('a list in the dynamic modal: closing it and moving on in it ask', async () => {
  const MODAL = '#universalDynamicModal';
  await page.click('button:text-is("Window")');
  await page.locator('#windowCards').waitFor();
  await ready(page, 'windowCards');
  await page.waitForTimeout(400);
  await grip(1, page, 'windowCards').focus();
  await page.keyboard.press('ArrowRight');
  assert.equal(await page.locator(`${MODAL} ${BAR}`).count(), 1);
  await shoot('window_en');
  await page.keyboard.press('Escape');
  await answer('stay');
  assert.equal(await order(page, 'windowCards'), '2,1,3,4,5,6');
  await page.click('button:text-is("Odd ones")');
  await answer('discard');
  await page.waitForFunction(() => document.querySelectorAll('#windowCards [data-number]').length === 3);
  await ready(page, 'windowCards');
  await grip(1, page, 'windowCards').focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Escape');
  await answer('save');
  await page.locator(MODAL).waitFor({ state: 'hidden' });
  assert.equal(await stored(), '3,2,1,4,5,6');
  clean();
});

test('"always discard" leaves without a question and without a trace', async () => {
  await move(1);
  await page.evaluate(() => { window.USER_PREFS.skip_unsaved_settings_prompt = true; });
  await page.click('a[href="/cards/other/"]:not([target])');
  await page.locator('[data-e2e-cards="other"]').waitFor();
  assert.equal(await page.locator(`${PROMPT}.show`).count(), 0);
  assert.equal(await kept(), true);
  await page.click('a[href="/cards/"]');
  await ready(page);
  assert.equal(await order(), '1,2,3,4,5,6');
  assert.equal(await bar().count(), 0);
  clean();
});

test('a list started by a script: events, a stored order given to it, and its end', async () => {
  const said_ = await page.evaluate(async () => {
    const list = document.getElementById('cards');
    const keys = () => Array.from(list.children, (one) => one.dataset.number).join();
    const events = [];
    ['dlux:sorted', 'dlux:order-saved', 'dlux:order-cancelled'].forEach((type) => document.addEventListener(type, () => events.push(type)));
    const bars = () => document.querySelectorAll('.dlux-sortable-bar').length;
    const seen = [];
    let made = DluxSortable.create(list, { axis: 'grid', handle: '[data-dlux-sortable-handle]', save: '/sys/api/order/document_files_app/volume/', group: 'x' });
    const first = made.order();
    made.move(first[0], 3);
    seen.push([keys(), bars()]);
    made = DluxSortable.create(list, { axis: 'grid', handle: '[data-dlux-sortable-handle]', save: '/sys/api/order/document_files_app/volume/' });
    seen.push([keys(), bars()]);
    Array.from(document.querySelectorAll('.dlux-sortable-bar button')).find((one) => one.textContent === 'Cancel').click();
    seen.push([keys(), bars()]);
    made.move(first[0], 1);
    made.order([...first].reverse());
    seen.push([keys(), bars()]);
    made.move(first[0], 1);
    made.destroy();
    seen.push([keys(), bars()]);
    return { seen, events };
  });
  assert.deepEqual(said_.seen, [['2,3,4,1,5,6', 1], ['2,3,4,1,5,6', 1], ['1,2,3,4,5,6', 0], ['6,5,4,3,2,1', 0], ['6,1,5,4,3,2', 0]]);
  assert.deepEqual(said_.events, ['dlux:order-cancelled']);
  clean();
});

test('a list without it does not fetch it, and nothing moves where it cannot be fetched', async () => {
  const fetched = [];
  page.on('request', (request) => { if (request.url().includes('save_order.js')) fetched.push(request.url()); });
  await page.goto(`${BASE}/e2e-sortable/`, { waitUntil: 'networkidle' });
  await page.waitForSelector('html[data-e2e-sortable="ready"]');
  assert.deepEqual(fetched, []);
  await page.route('**/save_order.js*', (route) => route.abort());
  await page.goto(`${BASE}/cards/`, { waitUntil: 'networkidle' });
  await page.waitForFunction(() => window.DluxSortable?.get(document.getElementById('cards')));
  assert.ok(fetched.length > 0);
  await move(1);
  assert.equal(await order(), '1,2,3,4,5,6');
  assert.equal(await grip(1).getAttribute('aria-disabled'), 'true');
});

test('readable in every theme, light on layout', async () => {
  await move(1);
  for (const theme of THEMES) {
    await page.evaluate((name) => window.setTheme(name), theme);
    await page.waitForTimeout(250);
    assert.deepEqual(await page.evaluate(faintText, BAR), {}, theme);
    if (['dark', 'neon', 'prism'].includes(theme)) await shoot(`theme_${theme}`);
  }
  await page.evaluate(() => window.setTheme('light'));
  clean();
});
