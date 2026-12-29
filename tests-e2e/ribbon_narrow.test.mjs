// A list page's header on narrow screens: a long row of categories continues on
// the next line, and nothing in the header passes the edge of its card.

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
