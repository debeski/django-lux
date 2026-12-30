// The Compact style of Options (dlux/system/_options_compact.html, css/options_compact.css): every
// setting is a row in a panel, as in the System Settings forms, and a project's card is one too.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { movedButtons } from './button_sides.mjs';
import { faintText } from './faint_text.mjs';
import { whiteBoxes } from './white_boxes.mjs';

const THEMES = ['light', 'blue', 'gold', 'green', 'red', 'mono', 'dark', 'gothic', 'retro', 'neon', 'prism', 'aether'];
let server;
let browser;
before(async () => {
  server = await startServer({ everyChoice: true, scanlink: true, environment: { DLUX_E2E_OPTION_CARDS: 'all' } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const row = (slug) => `.dlux-option-row[data-options-card="${slug}"]`;
const options = (page, hash = '') => page.goto(`${BASE}/sys/options/${hash}`, { waitUntil: 'networkidle' });

async function inPage(run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.route(/:(5443|5000)\//, (route) => route.abort());
  await page.addInitScript(() => document.addEventListener('dlux:options-ready', (event) => { window.e2eReady = event.detail.cardIds; }));
  try {
    await options(page);
    await run(page);
    assert.deepEqual(errors.filter((error) => !/ERR_FAILED/.test(error)), []);
  } finally { await ctx.close(); }
}

const prefer = (page, preferences) => page.evaluate((body) => fetch('/sys/api/preferences/update/', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
  body: JSON.stringify(body),
}).then((answer) => answer.ok), preferences);

async function saves(page, act) {
  const posts = [];
  const note = (request) => { if (request.method() === 'POST' && /preferences/.test(request.url())) posts.push(request.postDataJSON()); };
  page.on('request', note);
  await act();
  await page.waitForTimeout(500);
  page.off('request', note);
  return posts;
}

// Where the label and the control of every row stand, and the line above it.
const drawn = (page) => page.evaluate(() => {
  const rtl = document.documentElement.dir === 'rtl';
  const box = (element) => element.getBoundingClientRect();
  const problems = [];
  const lines = [];
  document.querySelectorAll('.dlux-option-rows').forEach((rows) => {
    const inner = box(rows);
    const top = Math.min(...[...rows.children].map((item) => box(item).top));
    [...rows.children].forEach((item) => {
      const name = item.dataset.optionsCard || item.dataset.optionUnit;
      const own = box(item);
      if (own.left < inner.left - 1 || own.right > inner.right + 1) problems.push(`${name} is wider than its panel`);
      // The gutters of a Bootstrap row reach over the edge of whatever holds it.
      if (item.scrollWidth > item.clientWidth + 1 && !item.querySelector('.row')) problems.push(`${name} cuts something off`);
      const style = getComputedStyle(item);
      if (name !== 'option:scanlink') {
        if (!style.backgroundImage.includes('linear-gradient')) problems.push(`${name} has no stitches`);
        if (parseFloat(style.borderTopLeftRadius) || parseFloat(style.borderTopWidth)) problems.push(`${name} is a box`);
      }
      const title = item.querySelector('.dlux-option-row__title, .dlux-options-toggle-text, label');
      const control = item.querySelector('.dlux-option-row__control, .form-switch');
      if (!title || !control) return;
      const [a, b] = [box(title), box(control)];
      const beside = b.top < a.bottom && b.bottom > a.top;
      const atTheEnd = Math.abs(rtl ? b.left - own.left : b.right - own.right) < 2;
      lines.push([name, beside, beside ? atTheEnd : Math.abs(rtl ? b.right - own.right : b.left - own.left) < 2, own.top === top]);
    });
  });
  if (document.documentElement.scrollWidth > innerWidth) problems.push('the page scrolls sideways');
  return { problems, lines };
});

test('every setting is a row whose control stands beside its label, below it on a phone', () => inPage(async (page) => {
  for (const language of ['en', 'ar']) {
    assert.ok(await prefer(page, { language }));
    for (const width of [1440, 1024, 820, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await options(page);
      const { problems, lines } = await drawn(page);
      assert.deepEqual(problems, [], `${language} ${width}`);
      assert.ok(lines.length >= 15, `${lines.length} rows`);
      const wrong = lines.filter(([name, beside, aligned]) => {
        const alwaysBelow = name === 'theme';
        const isSwitch = name.startsWith('option:');
        return !aligned || beside !== (isSwitch || (width >= 768 && !alwaysBelow));
      });
      assert.deepEqual(wrong, [], `${language} ${width}`);
    }
  }
  await prefer(page, { language: 'en' });
}));

test('two short settings share a line where there is room', () => inPage(async (page) => {
  const together = (a, b) => page.evaluate(([one, two]) => Math.abs(
    document.querySelector(one).getBoundingClientRect().top - document.querySelector(two).getBoundingClientRect().top) < 1, [a, b]);
  await page.setViewportSize({ width: 1440, height: 900 });
  assert.ok(await together(row('table-density'), row('form-density')));
  await page.setViewportSize({ width: 900, height: 900 });
  assert.ok(!await together(row('table-density'), row('form-density')));
}));

test('every choice works from its row, saves once and says which one is on', () => inPage(async (page) => {
  for (const [slug, choice, stored] of [
    ['theme', 'button[data-theme="blue"]', { theme: 'blue' }],
    ['typography', '[data-font="readex_pro"]', { font: 'readex_pro' }],
    ['table-density', '[data-table-density="roomy"]', { table_density: 'roomy' }],
    ['form-density', '[data-form-density="dense"]', { form_density: 'dense' }],
    ['modal-size', '[data-modal-size="wide"]', { modal_size: 'wide' }],
    ['sidebar-density', '[data-sidebar-density="dense"]', { sidebar_density: 'dense' }],
    ['navbar-mode', '[data-navbar-mode="history"]', { navbar_mode: 'history' }],
  ]) {
    assert.deepEqual(await saves(page, () => page.click(`${row(slug)} ${choice}`)), [stored], slug);
    const on = `${row(slug)} [aria-pressed="true"]`;
    assert.equal(await page.locator(on).count(), 1, slug);
    assert.ok(await page.locator(`${row(slug)} ${choice}`).evaluate((element) => element.getAttribute('aria-pressed') === 'true'), slug);
    await options(page);
    assert.equal(await page.locator(on).count(), 1, `${slug} after a load`);
    assert.ok(await page.locator(`${row(slug)} ${choice}`).evaluate((element) => element.getAttribute('aria-pressed') === 'true'), `${slug} after a load`);
  }
  const list = page.locator(`${row('landing-page')} select`);
  const address = await list.locator('option').nth(1).getAttribute('value');
  assert.deepEqual(await saves(page, () => list.selectOption(address)), [{ user_home_url: address }]);
  await options(page);
  assert.equal(await list.inputValue(), address);
  assert.deepEqual(await saves(page, () => page.click('#assistStickyToggle')), [{ sticky_forms: true }]);
  await page.click('label[for="options-accessibility-large-text"]');
  assert.ok(await page.evaluate(() => document.documentElement.classList.contains('accessibility-large-text')));
  await page.click('label[for="options-accessibility-large-text"]');
}));

test('a theme is reached and chosen with the keys', () => inPage(async (page) => {
  await page.locator(`${row('theme')} button[data-theme="blue"]`).focus();
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.dataset.theme), 'gold');
  assert.deepEqual(await saves(page, () => page.keyboard.press('Enter')), [{ theme: 'gold' }]);
  await page.waitForFunction(() => document.documentElement.classList.contains('theme-gold'));
  await prefer(page, { theme: 'light' });
}));

test('cards of a project are rows as they are, and their scripts run once', () => inPage(async (page) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const placed = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.dlux-option-row--project')].map((item) => {
    const title = item.querySelector('.dlux-option-row__title').getBoundingClientRect();
    const control = [...item.querySelectorAll('a, button, fieldset, [id^="div_id_"]')].pop().getBoundingClientRect();
    return [item.dataset.optionsCard, control.top < title.bottom + 8 && Math.abs(control.right - item.getBoundingClientRect().right) < 2];
  })));
  assert.deepEqual(placed, {
    'shop.layout': false, 'shapes.link': true, 'shapes.group': true, 'shapes.field': true, 'shapes.list': false, 'shapes.two': false,
    'shapes.bare': false,
  });
  const { moved } = await movedButtons(page);
  // The bare card sets its own columns.
  assert.deepEqual(moved.filter((line) => !line.endsWith('"Save"')), []);
  await page.setViewportSize({ width: 1280, height: 900 });
  assert.deepEqual(await page.evaluate(() => [window.shopCardRuns, window.shopFieldRuns]), [1, 1]);
  const ids = await page.evaluate(() => window.e2eReady);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['theme', 'accessibility', 'autofill', 'scanlink', 'shop.layout', 'shapes.field']) assert.ok(ids.includes(id), id);
  assert.equal((await saves(page, () => page.selectOption(`${row('shop.layout')} select`, '20'))).length, 1);
  assert.equal((await saves(page, () => page.click('label[for="e2e-view-b"]'))).length, 1);
}));

test('a search result opens at its row', () => inPage(async (page) => {
  await page.setViewportSize({ width: 1280, height: 500 });
  await options(page, '#dlux-option-shapes.two');
  await page.waitForSelector(`${row('shapes.two')}.dlux-options-card--flash`);
  await page.evaluate(() => { window.location.hash = '#dlux-option-accessibility'; });
  await page.waitForSelector('.dlux-option-panel[data-options-card="accessibility"].dlux-options-card--flash');
}));

test('the rows can be read in every theme', () => inPage(async (page) => {
  const failures = [];
  for (const theme of THEMES) {
    await prefer(page, { theme });
    await options(page);
    for (const [index] of (await page.$$('.dlux-option-panel')).entries()) {
      const panel = `.dlux-option-panel:nth-of-type(${index + 1})`;
      for (const [text, found] of Object.entries(await page.evaluate(faintText, panel))) failures.push(`${theme} ${text}: ${JSON.stringify(found)}`);
    }
    for (const white of await page.evaluate(whiteBoxes, '.dlux-option-rows')) {
      if (!/dlux-theme-preview/.test(JSON.stringify(white))) failures.push(`${theme} ${JSON.stringify(white)}`);
    }
  }
  await prefer(page, { theme: 'light' });
  assert.deepEqual(failures, []);
}));

test('the tour goes through the rows', () => inPage(async (page) => {
  await page.evaluate(() => document.querySelector('[data-dlux-start-tour]').click());
  await page.waitForSelector('.driver-popover-title');
  const total = Number((await page.textContent('#tut-progress')).trim().split(' ').at(-1));
  const pointed = [];
  for (let step = 1; step <= total; step += 1) {
    await page.waitForFunction((n) => document.querySelector('#tut-progress')?.textContent.trim().startsWith(`${n} `), step);
    // The box moves to its next place before it says the next text.
    await page.waitForFunction((last) => document.querySelector('.driver-popover-title')?.textContent.trim() !== last, pointed.at(-1), { timeout: 3000 });
    pointed.push(await page.textContent('.driver-popover-title').then((title) => title.trim()));
    if (step < total) await page.click('#tut-next');
  }
  for (const title of ['Themes & Colors', 'Typography', 'Table Density', 'Landing Page', 'Accessibility', 'Assisted Entry', 'ScanLink']) {
    assert.ok(pointed.includes(title), `${title} is left out: ${pointed.join(' | ')}`);
  }
}));

// Last: it chooses another style for the site.
test('Components shows Compact, previews another style behind its window and stores it on a save', () => inPage(async (page) => {
  await page.click('[data-option-unit="step:layout"] [data-dynamic-modal]');
  await page.waitForSelector('#universalDynamicModal input[name="options_style"]', { state: 'attached' });
  assert.equal(await page.getAttribute('#universalDynamicModal input[name="options_style"]:checked', 'value'), 'compact');
  await page.click('#universalDynamicModal .dlux-choice-option:has(input[name="options_style"][value="cards"])');
  await page.waitForFunction(() => document.querySelector('.dlux-preview-backdrop:not([hidden]) iframe')
    ?.contentDocument?.querySelector('#dluxOptionsGrid[data-options-style="cards"]'));
  assert.equal(await page.getAttribute('#dluxOptionsGrid', 'data-options-style'), 'compact');
  await Promise.all([
    page.waitForSelector('#dluxOptionsGrid[data-options-style="cards"]'),
    page.click('#universalDynamicModalFooter .dlux-btn-submit'),
  ]);
  await options(page);
  assert.equal(await page.getAttribute('#dluxOptionsGrid', 'data-options-style'), 'cards');
}));
