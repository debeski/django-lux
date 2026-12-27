// A list page's header on narrow screens: a long row of categories continues on
// the next line, and nothing in the header passes the edge of its card. On a phone
// the header is drawn smaller, and what a finger can press is not.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const WIDTHS = [320, 375, 590, 768, 1280];
const SEGMENT = '.dlux-ribbon-segment';

let server, browser, state;
before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('[name="username"]', CREDENTIALS.username);
  await page.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([page.waitForURL((url) => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
  state = await ctx.storageState();
  await ctx.close();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function open(query, width, language = 'en') {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 }, storageState: state, hasTouch: width < 768 });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  await page.goto(`${BASE}/e2e-ribbon/?${query}`, { waitUntil: 'networkidle' });
  if (await page.getAttribute('html', 'lang') !== language) {
    await page.evaluate((value) => fetch('/sys/api/preferences/update/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
      body: JSON.stringify({ language: value }),
    }), language);
    await page.reload({ waitUntil: 'networkidle' });
  }
  assert.equal(await page.getAttribute('html', 'dir'), language === 'ar' ? 'rtl' : 'ltr');
  return { ctx, page };
}

/** What passes the card's edge, or cannot be pressed where it is drawn. */
const faults = (page) => page.evaluate(() => {
  const card = document.querySelector('.dlux-ribbon-header');
  const edge = card.getBoundingClientRect();
  const found = [];
  if (document.documentElement.scrollWidth > window.innerWidth) found.push(`the page scrolls sideways: ${document.documentElement.scrollWidth}`);
  card.querySelectorAll('*').forEach((node) => {
    const box = node.getBoundingClientRect();
    if (box.width && (box.left < edge.left - 0.5 || box.right > edge.right + 0.5)) found.push(`outside: ${node.localName}.${node.className} ${Math.round(box.left)}-${Math.round(box.right)}`);
  });
  card.querySelectorAll('a, button, input:not([type="hidden"]), select').forEach((node) => {
    const box = node.getBoundingClientRect();
    if (!box.width) return;
    node.scrollIntoView({ block: 'center' });
    const at = node.getBoundingClientRect();
    const hit = document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2);
    if (!hit || !(node === hit || node.contains(hit) || hit.contains(node))) found.push(`covered: ${node.localName}.${node.className}`);
  });
  return found;
});

for (const language of ['en', 'ar']) {
  test(`a long row of categories stays inside the card at every width (${language})`, async () => {
    for (const width of WIDTHS) {
      const { ctx, page } = await open('many=12', width, language);
      try {
        assert.equal(await page.locator(SEGMENT).count(), 12);
        assert.deepEqual(await faults(page), [], `at ${width}px`);
      } finally { await ctx.close(); }
    }
  });
}

for (const query of ['many=12&nesting=rail', 'many=12&nesting=tiered', 'many=12&layout=stacked', 'many=12&layout=compact', 'many=0']) {
  test(`tabs and buttons fit a phone (${query})`, async () => {
    for (const width of [320, 590, 768]) {
      const { ctx, page } = await open(query, width);
      try {
        assert.deepEqual(await faults(page), [], `at ${width}px`);
      } finally { await ctx.close(); }
    }
  });
}

test('the actions of a compact ribbon stand level with Search', async () => {
  for (const language of ['en', 'ar']) {
    const { ctx, page } = await open('layout=compact', 1400, language);
    try {
      const boxes = await page.evaluate(() => [...document.querySelectorAll('.dlux-filter-submit, .dlux-ribbon-toggle, .dlux-ribbon-actions .btn')]
        .map((node) => node.getBoundingClientRect()).map((box) => [Math.round(box.top), Math.round(box.bottom)]));
      assert.equal(boxes.length, 4);
      boxes.forEach((box) => assert.deepEqual(box, boxes[0], language));
    } finally { await ctx.close(); }
  }
});

test('categories that fit stay on one line, without a second border', async () => {
  const { ctx, page } = await open('many=4', 1280);
  try {
    const drawn = await page.evaluate((segment) => {
      const strip = document.querySelector('.dlux-ribbon-segmented').getBoundingClientRect();
      const boxes = [...document.querySelectorAll(segment)].map((node) => node.getBoundingClientRect());
      return {
        lines: new Set(boxes.map((box) => box.top)).size,
        first: boxes[0].left - strip.left,
        above: boxes[0].top - strip.top,
        end: strip.right - boxes.at(-1).right,
        between: boxes.slice(1).map((box, index) => Math.round((box.left - boxes[index].right) * 100) / 100),
      };
    }, SEGMENT);
    assert.equal(drawn.lines, 1);
    // The first lines of the segments lie under the strip's own border.
    assert.deepEqual([drawn.first, drawn.above], [0, 0]);
    assert.ok(Math.abs(drawn.end - 1) < 0.1, `${drawn.end}`);
    assert.deepEqual(drawn.between, [0, 0, 0]);
  } finally { await ctx.close(); }
});

test('the keyboard reaches a category on a later line and shows where it is', async () => {
  const { ctx, page } = await open('many=12', 375);
  try {
    await page.locator(SEGMENT).nth(10).focus();
    await page.keyboard.press('Tab');
    const last = page.locator(SEGMENT).last();
    assert.equal(await last.evaluate((node) => node === document.activeElement && node.matches(':focus-visible')), true);
    // The strip clips what lies outside it, so the focus line is drawn inside.
    const ring = await last.evaluate((node) => {
      const style = getComputedStyle(node);
      return { style: style.outlineStyle, reach: parseFloat(style.outlineOffset) + parseFloat(style.outlineWidth) };
    });
    assert.notEqual(ring.style, 'none');
    assert.ok(ring.reach <= 0, JSON.stringify(ring));
    await page.keyboard.press('Enter');
    await page.waitForURL(/category=12/);
  } finally { await ctx.close(); }
});

/** Where a press still lands on each control: the height around its middle, in pixels. */
const reach = (page, selector) => page.evaluate((controls) => [...document.querySelectorAll(controls)].filter((node) => node.checkVisibility()).map((node) => {
  node.scrollIntoView({ block: 'center' });
  const box = node.getBoundingClientRect();
  const x = box.left + box.width / 2;
  const middle = box.top + box.height / 2;
  const lands = (y) => node.contains(document.elementFromPoint(x, y));
  const far = (step) => { let y = middle; while (lands(y + step) && Math.abs(y - middle) < 100) y += step; return Math.abs(y - middle); };
  return { name: node.textContent.trim() || node.getAttribute('aria-label'), drawn: box.height, width: box.width, pressed: far(-0.5) + far(0.5) };
}), selector);

for (const layout of ['default', 'stacked', 'compact']) for (const language of ['en', 'ar']) {
  test(`a phone draws the header smaller and keeps the room for a finger (${layout}, ${language})`, async () => {
    const { ctx, page } = await open(`own=1&many=4&is_staff=true&layout=${layout}`, 390, language);
    try {
      assert.deepEqual(await faults(page), []);
      const buttons = await reach(page, '.dlux-ribbon-actions > .btn, .dlux-ribbon-actions .btn-group .btn, .dlux-ribbon-actions .dropdown-toggle');
      assert.equal(buttons.length, 5);
      for (const button of buttons) {
        assert.ok(button.drawn <= 36.5, JSON.stringify(button));
        assert.ok(button.pressed >= 43 && button.width >= 44, JSON.stringify(button));
      }
      const tabs = await reach(page, '.dlux-ribbon-tabs .nav-link');
      for (const tab of tabs) assert.ok(tab.pressed - tab.drawn >= 5 && tab.pressed >= 31, JSON.stringify(tab));
      const fields = await page.$$eval('.dlux-ribbon .form-control, .dlux-ribbon .form-select, .dlux-ribbon .dlux-filter-chip', (nodes) => nodes.map((node) => ({
        height: node.getBoundingClientRect().height, text: parseFloat(getComputedStyle(node).fontSize), field: !node.matches('.btn') })));
      assert.ok(fields.length >= 6);
      for (const field of fields) assert.ok(field.height >= 43.5 && (!field.field || field.text >= 16), JSON.stringify(field));
    } finally { await ctx.close(); }
  });
}

test('a phone shows no icon tile and one line of the subtitle, a desktop all of both', async () => {
  const seen = (page) => page.evaluate(() => {
    const line = document.querySelector('.dlux-ribbon-heading p');
    return { tile: document.querySelector('.dlux-ribbon-icon').checkVisibility(), cut: line.scrollWidth > line.clientWidth,
      lines: Math.round(line.clientHeight / parseFloat(getComputedStyle(line).lineHeight)), all: line.textContent.endsWith('files') };
  });
  for (const [width, expected] of [[390, { tile: false, cut: true, lines: 1, all: true }], [767, { tile: false, lines: 1, all: true }], [768, { tile: true, cut: false, all: true }], [1280, { tile: true, cut: false, all: true }]]) {
    const { ctx, page } = await open('own=1', width);
    try {
      const got = await seen(page);
      for (const [key, value] of Object.entries(expected)) assert.equal(got[key], value, `${key} at ${width}px`);
    } finally { await ctx.close(); }
  }
});

test('buttons stand beside a title that leaves them room, else on the next line, always at the end', async () => {
  for (const [language, side] of [['en', 'right'], ['ar', 'left']]) {
    for (const [query, width, beside] of [['many=0', 390, false], ['many=0', 560, true]]) {
      const { ctx, page } = await open(query, width, language);
      try {
        const drawn = await page.evaluate((edge) => {
          const row = document.querySelector('.dlux-ribbon-header-row').getBoundingClientRect();
          const title = document.querySelector('.dlux-ribbon-heading h1').getBoundingClientRect();
          const boxes = [...document.querySelectorAll('.dlux-ribbon-actions > .btn')].map((node) => node.getBoundingClientRect());
          return { beside: boxes[0].top < title.bottom, gap: Math.min(...boxes.map((box) => Math.abs(box[edge] - row[edge]))) };
        }, side);
        assert.equal(drawn.beside, beside, `${language} ${width}px`);
        assert.ok(drawn.gap < 1, JSON.stringify(drawn));
      } finally { await ctx.close(); }
    }
  }
});

test("a project's own buttons keep their marks and work", async () => {
  const { ctx, page } = await open('own=1', 390);
  try {
    const marks = await page.evaluate(() => {
      const caret = getComputedStyle(document.querySelector('.dlux-ribbon-actions .dropdown-toggle'), '::after');
      const glyph = getComputedStyle(document.querySelector('.dlux-ribbon-actions .bi-star'), '::before');
      return { caret: [caret.position, caret.borderTopStyle], glyph: [glyph.position, /[^\s"]/.test(glyph.content)] };
    });
    assert.deepEqual(marks, { caret: ['static', 'solid'], glyph: ['static', true] });
    await page.click('.dlux-ribbon-actions .dropdown-toggle');
    await page.click('.dlux-ribbon-actions a[href="#archive"]');
    assert.match(page.url(), /#archive$/);
  } finally { await ctx.close(); }
});

test('a strip that a project lets slide sideways does not slide up and down', async () => {
  const { ctx, page } = await open('many=0', 390);
  try {
    const room = await page.evaluate(() => [...document.querySelectorAll('.dlux-ribbon-tabs')].map((strip) => {
      strip.style.setProperty('flex-wrap', 'nowrap');
      strip.style.setProperty('overflow-x', 'auto');
      strip.querySelectorAll('.nav-item').forEach((tab) => tab.style.setProperty('flex', 'none'));
      return { down: strip.scrollHeight - strip.clientHeight, across: strip.scrollWidth > strip.clientWidth };
    }));
    assert.ok(room.some((strip) => strip.across));
    for (const strip of room) assert.equal(strip.down, 0);
  } finally { await ctx.close(); }
});
