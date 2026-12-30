// A list page's header on narrow screens: a long row of categories continues on
// the next line, and nothing in the header passes the edge of its card. On a phone the
// tools stand on one line, the tabs slide, and what a finger can press is not smaller.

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

async function open(query, width, language = 'en', path = '/e2e-ribbon/') {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 }, storageState: state, hasTouch: width < 768 });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  await page.goto(`${BASE}${path}?${query}`, { waitUntil: 'networkidle' });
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
    // Tabs slide in their strip on a phone; the strip itself has to fit.
    if (node.parentElement.closest('.dlux-ribbon-tabs') && getComputedStyle(node.closest('ul')).overflowX === 'auto') return;
    if (box.width && (box.left < edge.left - 0.5 || box.right > edge.right + 0.5)) found.push(`outside: ${node.localName}.${node.className} ${Math.round(box.left)}-${Math.round(box.right)}`);
  });
  card.querySelectorAll('a, button, input:not([type="hidden"]), select').forEach((node) => {
    const box = node.getBoundingClientRect();
    // "Words / Exact text" beside Clear is not drawn before the field has the focus.
    if (!box.width || getComputedStyle(node).opacity === '0') return;
    node.scrollIntoView({ block: 'center' });
    const at = node.getBoundingClientRect();
    // The search holds its buttons at its end: its text side has to answer.
    const part = node.closest('.dlux-ribbon-search') ? (document.dir === 'rtl' ? 0.8 : 0.2) : 0.5;
    const hit = document.elementFromPoint(at.left + at.width * part, at.top + at.height / 2);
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
        .filter((node) => node.checkVisibility()).map((node) => node.getBoundingClientRect()).map((box) => [Math.round(box.top), Math.round(box.bottom)]));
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

/** Takes the phone rules away, so that the same page shows what a wider screen gets. */
const wide = (page) => page.evaluate(() => {
  let taken = 0;
  for (const sheet of document.styleSheets) {
    if (!sheet.href?.includes('ribbon/css/ribbon.css')) continue;
    // From the last one on: a rule that is taken out moves those after it.
    for (let index = sheet.cssRules.length - 1; index >= 0; index -= 1) {
      if (sheet.cssRules[index].media?.mediaText.startsWith('screen')) { sheet.deleteRule(index); taken += 1; }
    }
  }
  if (taken !== 2) throw new Error(`phone blocks: ${taken}`);
});

const styled = (page, css) => page.evaluate((text) => {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(text);
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
}, css);

const ribbonHeight = (page) => page.evaluate(() => {
  const card = document.querySelector('.dlux-ribbon-header');
  return card.getBoundingClientRect().height + parseFloat(getComputedStyle(card).marginBlockEnd);
});

// The last number is the most the header may take on a phone held upright.
for (const [name, path, query, most, fields] of [
  ['tabs, filters and buttons', '/e2e-ribbon/', 'many=0', 190], ['three filters', '/e2e-ribbon/', 'many=0', 190, 3],
  ['stacked', '/e2e-ribbon/', 'many=0&layout=stacked', 190], ['compact', '/e2e-ribbon/', 'many=0&layout=compact', 190],
  ['the activity log', '/sys/logs/', '', 110], ['the users page', '/sys/users/', '', 75],
]) {
  test(`a phone's header is low, held upright or sideways (${name})`, async () => {
    const { ctx, page } = await open(query, 767, 'en', path);
    try {
      if (fields) await page.evaluate(() => { const year = document.querySelectorAll('.dlux-ribbon .form-group')[1]; year.after(year.cloneNode(true)); });
      const widths = [390, 576, 640, 700, 767];
      const heights = async () => {
        const found = {};
        for (const width of widths) { await page.setViewportSize({ width, height: 1000 }); found[width] = await ribbonHeight(page); }
        return found;
      };
      const phone = await heights();
      await wide(page);
      const other = await heights();
      assert.ok(phone[390] <= most, `390px: ${phone[390]}`);
      for (const width of widths.slice(1)) assert.ok(phone[width] < other[width], `${width}px: ${other[width]} > ${phone[width]}`);
    } finally { await ctx.close(); }
  });
}

for (const layout of ['default', 'stacked', 'compact']) for (const language of ['en', 'ar']) {
  test(`the tools of a phone stand on one line, with room for a finger (${layout}, ${language})`, async () => {
    for (const width of [320, 390, 767]) {
      const { ctx, page } = await open(`many=4&is_staff=true&keyword=a&layout=${layout}`, width, language);
      try {
        assert.deepEqual(await faults(page), [], `${width}px`);
        const lines = await page.evaluate(() => ['.dlux-ribbon-search input', '.dlux-ribbon .dlux-filter-clear', '.dlux-ribbon-filters', '.dlux-ribbon-more', '.dlux-ribbon-main']
          .flatMap((tool) => Array.from(document.querySelectorAll(tool), (node) => node.getBoundingClientRect())).map((box) => Math.round(box.top + box.height / 2)));
        assert.equal(lines.length, 5);
        assert.ok(Math.max(...lines) - Math.min(...lines) <= 1, `${width}px: ${lines}`);
        const room = await page.$eval('.dlux-ribbon-search input', (node) => node.getBoundingClientRect().width);
        assert.ok(room >= 90, `${width}px leaves the search ${room}`);
        for (const tool of await reach(page, '.dlux-ribbon-filters, .dlux-ribbon-more')) assert.ok(tool.pressed >= 43.5, JSON.stringify(tool));
        for (const main of await reach(page, '.dlux-ribbon-main')) assert.ok(main.pressed >= 39, JSON.stringify(main));
        for (const tab of await reach(page, '.dlux-ribbon-tabs:not(.dlux-ribbon-tabs--child) .nav-link')) assert.ok(tab.width >= 43.5, JSON.stringify(tab));
      } finally { await ctx.close(); }
    }
  });
}

test('the other filters open below the line, with their number on the button', async () => {
  const { ctx, page } = await open('many=0&is_staff=true', 390);
  try {
    const others = page.locator('.dlux-ribbon .form-group:not(.dlux-ribbon-search)').first();
    assert.equal(await others.isVisible(), false);
    assert.equal(await page.locator('.dlux-ribbon-filters__count').innerText(), '1');
    await page.click('[data-dlux-ribbon-filters]');
    assert.equal(await others.isVisible(), true);
    assert.equal(await page.getAttribute('[data-dlux-ribbon-filters]', 'aria-expanded'), 'true');
    assert.deepEqual(await faults(page), []);
    await page.click('[data-dlux-ribbon-filters]');
    assert.equal(await others.isVisible(), false);
  } finally { await ctx.close(); }
});

test('the three dots name the other buttons and press them', async () => {
  const { ctx, page } = await open('', 390, 'en', '/sys/users/');
  try {
    assert.equal(await page.locator('.dlux-ribbon-main').innerText(), 'Add');
    assert.equal(await page.locator('.titlebar__page').innerText(), 'User Management');
    assert.equal(await page.locator('.dlux-ribbon-heading').isVisible(), false);
    await page.click('[data-dlux-ribbon-more]');
    const items = page.locator('.dlux-ribbon-menu [role="menuitem"]');
    assert.match((await items.allInnerTexts()).join('|'), /Manage Groups/);
    assert.equal(await items.first().evaluate((node) => node === document.activeElement), true);
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.dlux-ribbon-menu').count(), 0);
    assert.equal(await page.evaluate(() => document.activeElement.matches('[data-dlux-ribbon-more]')), true);
    // A press on plain content closes it, and so does the button itself.
    for (const away of ['.dlux-data-table tbody td:nth-child(2)', '[data-dlux-ribbon-more]']) {
      await page.click('[data-dlux-ribbon-more]');
      assert.equal(await page.locator('.dlux-ribbon-menu').count(), 1);
      if (away.startsWith('.')) await page.locator(away).first().dispatchEvent('pointerdown');
      else await page.click(away);
      assert.equal(await page.locator('.dlux-ribbon-menu').count(), 0, away);
    }
    await page.click('[data-dlux-ribbon-more]');
    await items.filter({ hasText: 'Manage Groups' }).click();
    await page.waitForSelector('.modal.show');
    assert.equal(await page.locator('.dlux-ribbon-menu').count(), 0);
  } finally { await ctx.close(); }
});

test('a press in a filtered ribbon opens nothing else, one menu is open at a time, and Back closes it', async () => {
  const { ctx, page } = await open('is_staff=true&keyword=a', 390);
  try {
    const search = page.locator('.dlux-ribbon-search input');
    const wide = (await search.boundingBox()).width;
    const open = () => page.locator('.dlux-ribbon-header.is-filtering').count();
    await search.click({ position: { x: 20, y: 15 } });
    await page.keyboard.press('Tab');
    await page.keyboard.press('Tab');
    await page.click('[data-dlux-ribbon-more]');
    assert.equal(await open(), 0, 'only its own button opens the filters');
    await page.goBack();
    await page.waitForFunction(() => !document.querySelector('.dlux-ribbon-menu'));
    assert.match(page.url(), /e2e-ribbon/);
    await page.waitForTimeout(200);
    await page.click('[data-dlux-ribbon-more]');
    await page.click('.dlux-user-trigger');
    await page.waitForTimeout(200);
    assert.equal(await page.locator('.dlux-ribbon-menu').count(), 0);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
    await page.click('[data-dlux-ribbon-filters]');
    assert.equal(await open(), 1);
    assert.equal((await search.boundingBox()).width, wide, 'the search keeps its width');
  } finally { await ctx.close(); }
});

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

test('a subtitle that runs the other way from the page keeps its first word and its place', async () => {
  const texts = { en: ['All records', 'The records of every district, with their decisions, their amendments and their files'],
    ar: ['كل السجلات', 'نسخة كاملة مشفرة لكل بيانات وملفات النظام مع إمكانية الاستعادة الكاملة في أي وقت يحتاجها المدير'] };
  for (const language of ['en', 'ar']) {
    const { ctx, page } = await open('own=1', 390, language);
    try {
      for (const text of [...texts.en, ...texts.ar]) {
        const drawn = await page.evaluate((words) => {
          const line = document.querySelector('.dlux-ribbon-heading p');
          line.textContent = words;
          const range = document.createRange();
          range.setStart(line.firstChild, 0);
          range.setEnd(line.firstChild, words.indexOf(' '));
          const word = range.getBoundingClientRect();
          range.selectNodeContents(line);
          const all = range.getBoundingClientRect();
          const box = line.getBoundingClientRect();
          return { word: word.left >= box.left - 1 && word.right <= box.right + 1, cut: line.scrollWidth > line.clientWidth,
            start: document.dir === 'rtl' ? Math.abs(all.right - box.right) : Math.abs(all.left - box.left) };
        }, text);
        assert.ok(drawn.word, `${language}: ${text}`);
        assert.equal(drawn.cut, text.length > 20);
        if (!drawn.cut) assert.ok(drawn.start < 1, `${language}: ${text} ${drawn.start}`);
      }
    } finally { await ctx.close(); }
  }
});

test('a tab with one letter is as wide as a finger needs', async () => {
  const { ctx, page } = await open('many=0', 390);
  try {
    await page.$$eval('.dlux-ribbon-tabs .nav-link', (tabs) => tabs.forEach((tab, index) => { tab.textContent = ['All', '1', 'A', 'كل', 'B'][index]; }));
    const tabs = await reach(page, '.dlux-ribbon-tabs .nav-link');
    assert.equal(tabs.length, 5);
    for (const tab of tabs) assert.ok(tab.width >= 43.5, JSON.stringify(tab));
  } finally { await ctx.close(); }
});

test('an action that is only text shows, and no action takes no room', async () => {
  for (const [query, shown] of [['actions=Updated+at+3+pm', true], ['actions=', false]]) {
    const { ctx, page } = await open(query, 390);
    try { assert.equal((await page.locator('.dlux-ribbon-header').innerText()).includes('Updated at 3 pm'), shown, query); } finally { await ctx.close(); }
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

test("a project's mark on a button or a tab stays in the line of its text", async () => {
  for (const mark of ['after', 'before']) {
    const { ctx, page } = await open('many=0', 390);
    const read = () => page.$$eval('.dlux-ribbon-actions .btn, .dlux-ribbon-tabs .active', (nodes, side) => nodes.filter((node) => node.checkVisibility() && !node.matches('.dlux-ribbon-more')).map((node) => ({
      width: node.getBoundingClientRect().width, position: getComputedStyle(node, `::${side}`).position })), mark);
    try {
      const plain = await read();
      await styled(page, `.dlux-ribbon-actions .btn::${mark}, .dlux-ribbon-tabs .active::${mark} { content: " \\2192  \\2192"; }`);
      const marked = await read();
      assert.equal(marked.length, 3);
      marked.forEach((node, index) => assert.ok(node.position === 'static' && node.width > plain[index].width, JSON.stringify([plain[index], node])));
    } finally { await ctx.close(); }
  }
});

test('a strip that a project lets slide sideways does not slide up and down', async () => {
  for (const path of ['/e2e-ribbon/']) {
    const { ctx, page } = await open('many=0', 390, 'en', path);
    try {
      await styled(page, '.dlux-ribbon-tabs { flex-wrap: nowrap; overflow-x: auto; max-width: 6rem; } .dlux-ribbon-tabs .nav-item { flex: none; }');
      const room = await page.$$eval('.dlux-ribbon-tabs', (strips) => strips.map((strip) => ({
        down: strip.scrollHeight - strip.clientHeight, across: strip.scrollWidth > strip.clientWidth })));
      assert.ok(room.length && room.every((strip) => strip.across), path);
      for (const strip of room) assert.equal(strip.down, 0, path);
    } finally { await ctx.close(); }
  }
});

test('after a search the tools stay on their one line, and a longer main button goes to its inline end', async () => {
  for (const language of ['en', 'ar']) {
    for (const [path, query] of [['/sys/users/', 'keyword=visual'], ['/e2e-ribbon/', 'many=0&keyword=visual&is_staff=true']]) {
      const { ctx, page } = await open(query, 320, language, path);
      try {
        const seen = () => page.evaluate(() => {
          const [search, main, ribbon] = ['.dlux-ribbon-search', '.dlux-ribbon-main', '.dlux-ribbon-header'].map((one) => document.querySelector(one).getBoundingClientRect());
          return { below: Math.round(main.top - search.top), end: Math.round(document.dir === 'rtl' ? main.left - ribbon.left : ribbon.right - main.right) };
        });
        const where = `${language} ${path}`;
        const { below, end } = await seen();
        assert.ok(Math.abs(below) <= 6 && end <= 24, `${where}: ${below}, ${end}`);
        await page.evaluate(() => { document.querySelector('.dlux-ribbon-main').textContent = 'A much longer name'; });
        const long = await seen();
        // Beside Filters and the three dots there is no room for it, beside the search alone there is.
        assert.ok(path === '/sys/users/' ? Math.abs(long.below) <= 6 : long.below > 30, `${where}: ${JSON.stringify(long)}`);
        assert.equal(long.end, end, where);
      } finally { await ctx.close(); }
    }
  }
});

test('the filters stay open, with the focus, while choices in them draw the page again', async () => {
  const { ctx, page } = await open('', 390);
  const year = page.locator('#id_year');
  try {
    const opened = () => page.getAttribute('[data-dlux-ribbon-filters]', 'aria-expanded');
    await page.click('[data-dlux-ribbon-filters]');
    await year.focus();
    await year.selectOption({ index: 1 });
    await page.waitForURL(/year=/);
    await page.waitForFunction(() => document.activeElement.id === 'id_year');
    assert.equal(await year.isVisible(), true);
    assert.equal(await opened(), 'true');
    // Closed by hand they stay closed, also on a page that loads.
    await page.reload({ waitUntil: 'networkidle' });
    assert.equal(await year.isVisible(), true);
    await page.click('[data-dlux-ribbon-filters]');
    await page.reload({ waitUntil: 'networkidle' });
    assert.deepEqual([await year.isVisible(), await opened()], [false, 'false']);
  } finally { await ctx.close(); }
});

test("a project's older copy of the template, without the Filters button, keeps every filter in sight", async () => {
  const { ctx, page } = await open('many=0', 390);
  try {
    assert.equal(await page.locator('#id_year').isVisible(), false);
    await page.evaluate(() => document.querySelector('.dlux-ribbon-filters').remove());
    assert.equal(await page.locator('#id_year').isVisible(), true);
    await page.evaluate(() => document.querySelector('.dlux-ribbon-search').classList.remove('dlux-ribbon-search', 'dlux-search-field'));
    assert.deepEqual([await page.locator('#id_keyword').isVisible(), await page.locator('#id_year').isVisible()], [true, true]);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  } finally { await ctx.close(); }
});

test('the menu of the three dots is not on a wide screen', async () => {
  const { ctx, page } = await open('', 390, 'en', '/sys/users/');
  try {
    await page.click('[data-dlux-ribbon-more]');
    assert.equal(await page.locator('.dlux-ribbon-menu').isVisible(), true);
    await page.setViewportSize({ width: 1000, height: 780 });
    await page.waitForTimeout(200);
    assert.equal(await page.locator('.dlux-ribbon-menu').isVisible(), false);
  } finally { await ctx.close(); }
});

test('the account tabs and the switch of a plain filter bar answer on 44px', async () => {
  for (const [path, control] of [['/sys/users/', '.dlux-account-tabs__tab'], ['/e2e-filters/plain/', '.dlux-search-match']]) {
    const { ctx, page } = await open('', 390, 'en', path);
    try {
      const heights = await page.$$eval(control, (nodes) => nodes.filter((node) => node.checkVisibility()).map((node) => node.getBoundingClientRect().height));
      assert.ok(heights.length && heights.every((height) => height >= 43.9), `${path}: ${heights}`);
    } finally { await ctx.close(); }
  }
});
