// Texts in the other languages in the layout of phones, where everything is drawn at 90 %: the pill, the profile form
// and the Tables and data step at 320 and 390 pixels, with Large Display too, and on pages that are switched in place.
// `window.e2eKept` is lost with a load.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/second_labels_phone.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { listArrows } from './list_arrows.mjs';
import { smallFields } from './small_fields.mjs';
import { countWhatRuns } from './inplace_tools.mjs';

const MODAL = '#universalDynamicModal';
const SHOTS = process.env.E2E_SHOTS;
let server, browser, ctx, page;

before(async () => {
  server = await startServer({ secondLabels: true, environment: { DLUX_E2E_SECOND_LABELS: '1' } });
  browser = await chromium.launch();
  ({ ctx, page } = await loggedInPage(browser));
  await page.evaluate(() => fetch('/labels/mode/suggest/'));
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

async function onPhone(run, { width = 390, language = 'en', large = false } = {}) {
  await prefer(page, { language });
  const phone = await phoneOf(browser, ctx);
  if (large) await phone.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
  try {
    const on = await phone.newPage();
    await on.setViewportSize({ width, height: 780 });
    const errors = [];
    on.on('pageerror', (error) => errors.push(String(error)));
    on.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
    await run(on);
    assert.deepEqual(errors, []);
  } finally {
    await phone.close();
    await prefer(page, { language: 'en' });
  }
}

const shoot = async (on, name) => { if (SHOTS) { await on.waitForTimeout(400); await on.screenshot({ path: `${SHOTS}/${name}.png` }); } };
const field = (on, name) => on.locator(`[name="${name}"]`);
const box = (on, name) => field(on, name).locator('xpath=following-sibling::*[contains(@class, "dlux-second")][1]');

/** What a finger cannot hit, what stands outside the screen, and what is cut off. With Large Display 44 pixels are more. */
const faults = (on, selector) => on.evaluate((all) => {
  const zoom = window.DluxDom.zoom();
  return [...document.querySelectorAll(all)].filter((node) => node.checkVisibility()).flatMap((node) => {
    const { left, right, height } = node.getBoundingClientRect();
    const more = getComputedStyle(node, '::after');
    const reach = height / zoom - (more.content !== 'none' && more.position === 'absolute' ? parseFloat(more.top) + parseFloat(more.bottom) : 0);
    const name = `${node.localName}.${node.className} ${node.textContent.trim().slice(0, 20)}`;
    return [
      ...(reach < 43.5 ? [`${Math.round(reach)}px high: ${name}`] : []),
      ...(left < -0.5 || right > window.innerWidth + 0.5 ? [`outside: ${name}`] : []),
    ];
  });
}, selector);

for (const [language, width, large] of [['en', 390, false], ['ar', 320, false], ['ar', 390, true], ['en', 320, true]]) {
  const how = `${language}, ${width} pixels${large ? ', Large Display' : ''}`;

  test(`the pill fits and is large enough (${how})`, () => onPhone(async (on) => {
    await on.goto(`${BASE}/labels/`, { waitUntil: 'networkidle' });
    await field(on, 'form-5-title').fill('Passport');
    await box(on, 'form-5-title').locator('.is-offered').waitFor();
    await field(on, 'form-6-title').fill('My red folder');
    await box(on, 'form-6-title').locator('.is-add').waitFor();
    assert.deepEqual(await faults(on, '.dlux-second__line button'), []);
    await box(on, 'form-5-title').locator('.is-edit').tap();
    await box(on, 'form-5-title').locator('.dlux-second__input').waitFor();
    assert.deepEqual((await smallFields(on)).small, []);
    await box(on, 'form-5-title').scrollIntoViewIfNeeded();
    await shoot(on, `pill-${language}-${width}${large ? '-large' : ''}`);
    assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  }, { language, width, large }));

  test(`the settings of the fields fit (${how})`, () => onPhone(async (on) => {
    await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await on.locator('[data-dlux-settings-step="tables"]').tap();
    await on.waitForSelector(`${MODAL}.show [data-table-column-builder][data-table-columns-ready="1"]`);
    await on.locator('[data-label-fields-show]').selectOption('all');
    const signature = on.locator('[data-second-label="dlux.profile.tagline"]');
    await signature.locator('input').first().tap();
    await on.locator('[data-bar="more"]').tap();
    await on.locator('[data-bar="mode"]').selectOption('auto');
    await on.locator('[data-site-choice="mode"]').selectOption('auto');
    const lists = await listArrows(on, '[data-label-fields]');
    assert.equal(lists.length, 5);
    assert.deepEqual(lists.filter((list) => !list.clear || (large && !list.whole)), []);
    await signature.locator('[data-records]').tap();
    await on.locator('[data-label-words]').scrollIntoViewIfNeeded();
    assert.deepEqual(await faults(on, `[data-label-fields] :is(select, summary, button, input[type="search"]),
      [data-label-words] :is(input, button)`), []);
    assert.deepEqual((await smallFields(on)).small.filter((one) => /second|label|words|texts/.test(one)), []);
    await shoot(on, `words-${language}-${width}${large ? '-large' : ''}`);
    await signature.scrollIntoViewIfNeeded();
    await shoot(on, `settings-${language}-${width}${large ? '-large' : ''}`);
  }, { language, width, large }));
}

test('on pages that are switched in place each field has one pill, and nothing of it stays behind', () => onPhone(async (on) => {
  await on.addInitScript(countWhatRuns);
  await on.goto(`${BASE}/sys/logs/`, { waitUntil: 'networkidle' });
  const go = async (address) => {
    await on.evaluate((path) => {
      const link = Object.assign(document.createElement('a'), { href: path, textContent: 'go' });
      document.querySelector('#mainContent').append(link);
      link.click();
    }, address);
    await on.waitForURL(`**${address}`);
    await on.waitForLoadState('networkidle');
  };
  await on.evaluate(() => { window.e2eKept = true; });
  const seen = [];
  for (let round = 0; round < 3; round += 1) {
    await go('/labels/');
    await box(on, 'form-0-title').locator('.dlux-second__text').waitFor();
    assert.equal(await box(on, 'form-0-title').locator('.dlux-second__text').innerText(), 'خرائط');
    assert.deepEqual(await on.evaluate(() => [...document.querySelectorAll('#labels [data-dlux-second-labels]')].map((input) => input.parentElement.querySelectorAll('.dlux-second').length)
      .filter((many) => many !== 1)), []);
    await field(on, 'form-6-title').fill('Passport');
    await box(on, 'form-6-title').locator('.is-offered').waitFor();
    await field(on, 'form-6-title').fill('');
    await go('/sys/logs/');
    seen.push(await on.evaluate(() => window.e2eRunning()));
  }
  assert.equal(await on.evaluate(() => window.e2eKept), true, 'the pages were loaded');
  assert.deepEqual(seen[2], seen[1]);
  await on.goBack();
  await box(on, 'form-0-title').locator('.dlux-second__text').waitFor();
}));
