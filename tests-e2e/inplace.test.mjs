// In-place navigation (dlux/base/js/inplace.js), on sample pages
// (inplace_pages.test.mjs has DjangoLux's own). `window.e2eKept` tells a switch in
// place from a full load, which would lose it.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;

before(async () => {
  server = await startServer({ environment: { DLUX_E2E_INPLACE: '1', DLUX_E2E_MODAL_SAVES: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function onPage(slug, run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/inplace/${slug}/`, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.e2eKept = true; });
    await run(page, errors);
  } finally {
    await ctx.close();
  }
}

const follow = async (page, link, slug = link) => {
  await page.click(`[data-e2e-link="${link}"]`);
  await page.waitForSelector(`[data-e2e-slug="${slug}"]`);
  await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
};
const kept = (page) => page.evaluate(() => window.e2eKept === true);
const scrollTop = (page) => page.evaluate(() => document.getElementById('mainContent').scrollTop);

test('a link switches the page without a load', () => onPage('a', async (page, errors) => {
  await follow(page, 'b');
  await page.waitForFunction(() => window.e2eInplace?.ticks > 2);
  const state = await page.evaluate(() => ({
    kept: window.e2eKept,
    path: location.pathname,
    title: document.title,
    focus: document.activeElement.id,
    told: Array.from(document.querySelectorAll('[role="status"]')).some((e) => e.textContent === document.title),
    active: Array.from(document.querySelectorAll('[data-e2e-link].active[aria-current]'), (e) => e.dataset.e2eLink),
    windows: Array.from(document.querySelectorAll('[id^="e2eModal-"]'), (e) => e.id),
    spacing: getComputedStyle(document.querySelector('[data-e2e-slug]')).letterSpacing,
    scripts: document.querySelectorAll('[data-dlux-inplace-region="scripts"] script').length,
  }));
  assert.match(state.title, /In place b/);
  assert.deepEqual({ ...state, title: '' }, {
    kept: true, path: '/inplace/b/', title: '', focus: 'mainContent', told: true, active: ['b'],
    windows: ['e2eModal-b'], spacing: '7px', scripts: 0,
  });
  assert.deepEqual(errors, []);
}));

test('leaving a page ends its timers and listeners, and a file runs once', () => onPage('b', async (page, errors) => {
  for (let round = 0; round < 10; round += 1) {
    await follow(page, 'a');
    await follow(page, 'b');
  }
  await page.evaluate(() => document.dispatchEvent(new Event('e2e:ping')));
  assert.deepEqual(await page.evaluate(() => {
    const { loads, started, stopped, pings } = window.e2eInplace;
    return { loads, started, stopped, pings };
  }), { loads: 1, started: 11, stopped: 10, pings: 1 });

  await follow(page, 'a');
  const left = await page.evaluate(() => {
    document.dispatchEvent(new Event('e2e:ping'));
    return { ticks: window.e2eInplace.ticks, pings: window.e2eInplace.pings };
  });
  await page.waitForTimeout(200);
  assert.deepEqual(await page.evaluate(() => ({ ticks: window.e2eInplace.ticks, pings: window.e2eInplace.pings })), left);
  assert.equal(left.pings, 1);
  assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('[data-e2e-slug]')).letterSpacing), 'normal');
  assert.equal(await kept(page), true);
  assert.deepEqual(errors, []);
}));

test('Back and Forward return to the page and the place on it', () => onPage('a', async (page, errors) => {
  await page.evaluate(() => { document.getElementById('mainContent').scrollTop = 600; });
  await follow(page, 'b');
  assert.equal(await scrollTop(page), 0);
  await page.goBack();
  await page.waitForSelector('[data-e2e-slug="a"]');
  await page.waitForFunction(() => document.getElementById('mainContent').scrollTop === 600);
  assert.match(await page.title(), /In place a/);
  await page.goForward();
  await page.waitForSelector('[data-e2e-slug="b"]');
  assert.equal(await kept(page), true);
  await page.reload({ waitUntil: 'networkidle' });
  assert.equal(await page.getAttribute('[data-e2e-slug]', 'data-e2e-slug'), 'b');
  assert.deepEqual(errors, []);
}));

test('an address with a fragment opens at that place', () => onPage('a', async (page) => {
  await follow(page, 'b-end', 'b');
  assert.equal(new URL(page.url()).hash, '#end-of-page');
  assert.ok(await scrollTop(page) > 600);
  assert.equal(await kept(page), true);
}));

test('the last link clicked wins over a slow page', () => onPage('a', async (page) => {
  await page.click('[data-e2e-link="slow"]');
  await page.waitForFunction(() => document.documentElement.hasAttribute('data-dlux-inplace-busy'));
  await follow(page, 'b');
  await page.waitForTimeout(1500);
  assert.equal(await page.getAttribute('[data-e2e-slug]', 'data-e2e-slug'), 'b');
  assert.equal(new URL(page.url()).pathname, '/inplace/b/');
  assert.equal(await kept(page), true);
}));

test('a page the browser loads meanwhile wins over one that needs a full load', () => onPage('a', async (page) => {
  await page.route('**/inplace/inline/', async (route) => {
    await new Promise((done) => { setTimeout(done, 500); });
    await route.continue().catch(() => {});
  });
  await page.route('**/inplace/b/', async (route) => {
    await new Promise((done) => { setTimeout(done, 1500); });
    await route.continue();
  });
  await page.click('[data-e2e-link="inline"]');
  await page.waitForFunction(() => document.documentElement.hasAttribute('data-dlux-inplace-busy'));
  await page.evaluate(() => {
    const link = document.createElement('a');
    link.href = '/inplace/b/';
    document.body.append(link); // Beside the page and the menus, so the browser follows it.
    link.click();
  });
  await page.waitForTimeout(3000);
  assert.equal(new URL(page.url()).pathname, '/inplace/b/');
  assert.equal(await kept(page), false);
}));

test('whatever is not certain is a full load of the same address', async (t) => {
  const cases = {
    plain: '/inplace/plain/', // a page without the mark
    inline: '/inplace/inline/', // inline script
    menu: '/inplace/menu/', // another menu
    broken: '/inplace/broken/', // a script that does not load
    moved: '/accounts/profile/', // a redirect
    error: '/inplace/error/',
  };
  for (const [slug, path] of Object.entries(cases)) {
    await t.test(slug, () => onPage('a', async (page) => {
      await Promise.all([
        page.waitForEvent('load'),
        page.click(`[data-e2e-link="${slug}"]`),
      ]);
      assert.equal(new URL(page.url()).pathname, path);
      assert.equal(await kept(page), false);
      if (slug === 'inline') assert.equal(await page.evaluate(() => window.e2eInlineRan), true);
      // And Back still works from there.
      await page.goBack({ waitUntil: 'networkidle' });
      assert.equal(await page.getAttribute('[data-e2e-slug]', 'data-e2e-slug'), 'a');
    }));
  }
});

test('a refused leave and an open window are full loads', () => onPage('a', async (page) => {
  await page.evaluate(() => document.addEventListener('dlux:page-leave', (event) => event.preventDefault(), { once: true }));
  await Promise.all([page.waitForEvent('load'), page.click('[data-e2e-link="b"]')]);
  assert.equal(await kept(page), false);

  await page.evaluate(() => {
    window.e2eKept = true;
    window.bootstrap.Modal.getOrCreateInstance(document.getElementById('e2eModal-b')).show();
  });
  await page.waitForSelector('#e2eModal-b.show');
  await Promise.all([
    page.waitForEvent('load'),
    page.evaluate(() => document.querySelector('[data-e2e-link="a"]').click()),
  ]);
  assert.equal(await kept(page), false);
}));

test('a changed setting around the page is a full load', () => onPage('a', async (page) => {
  await page.route('**/inplace/b/', async (route) => {
    const response = await route.fetch();
    const body = (await response.text()).replace('data-dlux-zebra="', 'data-dlux-zebra="changed-');
    await route.fulfill({ response, body });
  });
  await Promise.all([page.waitForEvent('load'), page.click('[data-e2e-link="b"]')]);
  assert.equal(await kept(page), false);
}));

test('a link opened in a new tab is left to the browser', () => onPage('a', async (page) => {
  const modifier = process.platform === 'darwin' ? 'Meta' : 'Control';
  // Now and then Chromium opens no tab for a click right after the load, though the page left it alone.
  let tab = null;
  for (let tries = 0; tries < 3 && !tab; tries += 1) {
    [tab] = await Promise.all([
      page.context().waitForEvent('page', { timeout: 4000 }).catch(() => null),
      page.click('[data-e2e-link="b"]', { modifiers: [modifier] }),
    ]);
  }
  await tab.waitForSelector('[data-e2e-slug="b"]');
  assert.equal(await page.getAttribute('[data-e2e-slug]', 'data-e2e-slug'), 'a');
}));

test('a table reached in place is redrawn after a save', () => onPage('a', async (page, errors) => {
  await follow(page, 'table');
  for (const name of ['Reached one', 'Reached two']) {
    await page.click('#add');
    await page.fill('#universalDynamicModal.show form [name="name"]', name);
    await page.click('#universalDynamicModal [type="submit"]');
    await page.waitForFunction((text) => document.querySelector('#mainContent .dlux-data-table')?.textContent.includes(text), name);
    await page.waitForFunction(() => !document.querySelector('.modal-backdrop'));
    assert.equal(await kept(page), true);
  }
  await follow(page, 'b');
  assert.equal(await kept(page), true);
  assert.deepEqual(errors, []);
}));
