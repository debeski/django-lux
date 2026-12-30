// A closed menu is gone: no click lands on it and the keyboard does not enter it.
//
// The titlebar rail, the user menu and the Options command rail were hidden with
// opacity alone, so an empty-looking spot under the titlebar could sign the user out.

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { unseenFocus } from './unseen_focus.mjs';

const PAGES = ['/sys/users/', '/sys/options/', '/sys/reports/', '/accounts/overview/', '/accounts/profile/', '/accounts/profile/?section=security'];
const SIZES = [{ width: 1280, height: 900 }, { width: 390, height: 844 }];
const RAIL = '[data-dlux-titlebar-rail]';

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

async function open(page, url, size = SIZES[0]) {
  await page.setViewportSize(size);
  await page.goto(`${BASE}${url}`, { waitUntil: 'load' });
  await page.waitForTimeout(500);
}

/** Buttons and links of a closed panel that a click would still reach. */
const reachable = (page, panel) => page.evaluate((selector) => {
  const hit = [];
  for (const el of document.querySelectorAll(`${selector} :is(a, button, input)`)) {
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) continue;
    if (el.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2))) {
      hit.push(el.getAttribute('aria-label') || el.title || el.textContent.trim());
    }
  }
  return hit;
}, panel);

// Every option on puts the user's shortcuts in the titlebar; without it they are in the user menu.
for (const everyOption of [false, true]) {
  describe(`Closed menus, ${everyOption ? 'titlebar actions' : 'user menu'}`, { concurrency: 1 }, () => {
    let server;
    let session;

    before(async () => {
      server = await startServer({ configured: true, everyOption });
      session = await loggedInPage(browser);
      session.page.setDefaultTimeout(10000);
    }, { timeout: 120000 });

    after(async () => {
      if (session) await session.ctx.close();
      if (server) await server.stop();
    });

    for (const size of SIZES) {
      test(`nothing unseen takes a click or the focus at ${size.width} px`, async () => {
        const { page } = session;
        const found = {};
        for (const url of PAGES) {
          await open(page, url, size);
          const clicks = [...await reachable(page, RAIL), ...await reachable(page, '#dlux-user-dropdown-card'), ...await reachable(page, '.dlux-admin-command-rail')];
          const { stops, unseen } = await unseenFocus(page);
          assert.ok(stops > 5, `${url}: ${stops} stops`);
          if (clicks.length || unseen.length) found[url] = { clicks, unseen };
        }
        assert.deepEqual(found, {});
      });
    }

    test('the titlebar rail opens, works and closes', async () => {
      const { page } = session;
      await open(page, '/sys/users/', SIZES[1]);
      const toggle = page.locator('[data-dlux-titlebar-rail-toggle]');
      await toggle.click();
      await page.waitForTimeout(300);
      assert.ok((await reachable(page, RAIL)).length >= 2);
      await page.locator(`${RAIL} :is(a, button):visible`).first().focus();
      await page.keyboard.press('Escape');
      await page.waitForTimeout(300);
      assert.deepEqual(await reachable(page, RAIL), []);
      assert.equal(await toggle.evaluate((el) => el === document.activeElement), true, 'the focus goes back to the caret');
    });

    test('the avatar is a button only where it opens a menu', async () => {
      const { page } = session;
      await open(page, '/sys/users/');
      assert.equal(await page.locator('#dlux-user-dropdown-trigger').getAttribute('role'), everyOption ? null : 'button');
      assert.equal(await page.locator('#dlux-user-dropdown-card').count(), everyOption ? 0 : 1);
    });

    test('the search shortcut opens the rail that holds the search box', async () => {
      const { page } = session;
      await open(page, '/sys/users/', SIZES[1]);
      await page.keyboard.press('Control+k');
      await page.waitForTimeout(400);
      const field = page.locator('.dlux-global-search__input');
      assert.equal(await field.evaluate((el) => el === document.activeElement), true);
      assert.equal(await page.locator(RAIL).evaluate((el) => getComputedStyle(el).opacity), '1', 'the rail shows');
      await page.keyboard.press('Escape');
    });
  });
}

describe('The user menu and the Options commands from the keyboard', { concurrency: 1 }, () => {
  let server;
  let session;

  before(async () => {
    server = await startServer({ configured: true });
    session = await loggedInPage(browser);
  }, { timeout: 120000 });

  after(async () => {
    if (session) await session.ctx.close();
    if (server) await server.stop();
  });

  test('the user menu', async () => {
    const { page } = session;
    await open(page, '/sys/users/');
    const trigger = page.locator('#dlux-user-dropdown-trigger');
    const card = page.locator('#dlux-user-dropdown-card');
    assert.match(await trigger.getAttribute('aria-label'), /^User Menu: /);
    for (const key of ['Enter', ' ']) {
      await trigger.focus();
      await page.keyboard.press(key);
      await page.waitForTimeout(500);
      assert.equal(await trigger.getAttribute('aria-expanded'), 'true');
      await card.locator('a:visible').first().focus();
      await page.keyboard.press('Escape');
      await page.waitForTimeout(500);
      assert.equal(await card.isVisible(), false);
      assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
      assert.equal(await trigger.evaluate((el) => el === document.activeElement), true);
    }
  });

  test('the Options commands', async () => {
    const { page, errors } = session;
    await open(page, '/sys/options/');
    const toggle = page.locator('[data-admin-command-toggle]');
    await toggle.focus();
    await page.keyboard.press('Enter');
    await page.waitForTimeout(300);
    await page.locator('.dlux-admin-command-chip:visible').first().focus();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(300);
    assert.equal(await page.locator('.dlux-admin-command-chip:visible').count(), 0);
    assert.equal(await toggle.evaluate((el) => el === document.activeElement), true);
    assert.deepEqual(errors, []);
  });
});
