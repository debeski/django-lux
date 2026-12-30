// While a list scrolls: the ribbon's row of tools stays under the titlebar (ribbon/js/ribbon_sticky.js),
// and the header of the table under it (tables/css/main.css), on a phone as on a wide screen.

import { describe, test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, storedSettings, BASE } from './server.mjs';
import { phoneOf, prefer, finger } from './drag.mjs';
import { THEMES } from './routes.mjs';
import { faintText } from './faint_text.mjs';

const PAGE = '/e2e-letters/';
const PHONE = { width: 390, height: 780 };
const LAPTOP = { width: 1280, height: 800 };
let server, browser, ctx;

const starts = (environment = {}) => async () => {
  server = await startServer({ manyLogs: 60, environment: { DLUX_E2E_INPLACE_PAGES: '1', ...environment } });
  browser = await chromium.launch();
  ({ ctx } = await loggedInPage(browser));
};
const stops = async () => { await ctx?.close(); await browser?.close(); await server?.stop(); };

async function on(size, address, run, { language = 'en', theme = 'light' } = {}) {
  const own = size.width < 992 ? await phoneOf(browser, ctx)
    : await browser.newContext({ viewport: size, storageState: await ctx.storageState() });
  try {
    const page = await own.newPage();
    page.setDefaultTimeout(10000);
    await page.setViewportSize(size);
    const errors = [];
    page.on('pageerror', (error) => errors.push(String(error)));
    page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
    await page.goto(BASE + address, { waitUntil: 'networkidle' });
    if (language !== 'en' || theme !== 'light') {
      assert.equal(await prefer(page, { language, theme }), 200);
      await page.reload({ waitUntil: 'networkidle' });
    }
    await run(page);
    assert.deepEqual(errors, []);
    if (language !== 'en' || theme !== 'light') await prefer(page, { language: 'en', theme: 'light' });
  } finally { await own.close(); }
}

const scrollTo = async (page, top) => {
  await page.evaluate((value) => { window.DluxDom.scroller().scrollTop = value; }, top);
  await page.waitForTimeout(150);
};
const scrolled = (page) => page.evaluate(() => window.DluxDom.scroller().scrollTop);
const stuck = (page) => page.locator('.dlux-ribbon-header').first().evaluate((ribbon) => ribbon.classList.contains('is-stuck'));

/** Where things stand on the screen. */
const places = (page, nth = 0) => page.evaluate((index) => {
  const box = (element) => {
    if (!element?.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return null;
    const { left, top, right, bottom } = element.getBoundingClientRect();
    return { left, top, right, bottom };
  };
  const ribbon = document.querySelectorAll('.dlux-ribbon-header')[index];
  const main = document.getElementById('mainContent').getBoundingClientRect();
  const { zoom } = window.DluxDom;
  return {
    titlebar: Math.max(document.querySelector('.titlebar').getBoundingClientRect().bottom, /auto/.test(getComputedStyle(document.getElementById('mainContent')).overflowY) ? main.top : 0),
    ribbon: box(ribbon), title: box(ribbon?.querySelector('h1')), tabs: box(ribbon?.querySelector('.dlux-ribbon-tabs')),
    search: box(ribbon?.querySelector('.dlux-ribbon-search input')), add: box(ribbon?.querySelector('.dlux-ribbon-actions .btn-primary')),
    header: box(document.querySelectorAll('.dlux-data-table')[index].querySelector('thead th')), row: document.querySelectorAll('.dlux-data-table')[index].querySelector('tbody tr:nth-child(30)')?.getBoundingClientRect().top,
    top: window.DluxDom.scroller().scrollTop, long: window.DluxDom.scroller().scrollHeight, zoom: zoom(),
  };
}, nth);

/** The tools are under the titlebar, the header of the table under them, and nothing else is there. */
function assertInView(now, where) {
  assert.ok(Math.abs(now.search.top - now.titlebar - 8 * now.zoom) < 1.5 * now.zoom, `the search stands at ${now.search.top} under ${now.titlebar}, ${where}`);
  // With Large Text the button has a line of its own, which goes with the page.
  assert.ok(now.zoom > 1 || (now.add && now.add.top > now.search.top - 5 && now.add.bottom < now.ribbon.bottom), `the main button is not in the row: ${JSON.stringify(now.add)}, ${where}`);
  assert.ok(Math.abs(now.header.top - now.ribbon.bottom) < 1.6 * now.zoom, `the header stands at ${now.header.top} under ${now.ribbon.bottom}, ${where}`);
  assert.equal(now.title, null, `title, ${where}`);
  assert.equal(now.tabs, null, `tabs, ${where}`);
}

describe('the page', () => {
before(starts(), { timeout: 120000 });
after(stops);

for (const size of [PHONE, { width: 320, height: 640 }, { width: 800, height: 1100 }, LAPTOP]) {
  test(`tools and header stay, and nothing jumps, ${size.width}px`, async () => {
    for (const [query, language] of [['', 'en'], ['?ribbon_layout=stacked', 'ar'], ['?ribbon_layout=compact', 'en'], ['?ribbon_style=panel', 'ar'], ['?ribbon_style=flat&shape=boxed', 'en'], ['?shape=many', 'en']]) {
      await on(size, PAGE + query, async (page) => {
        const where = `${query} ${language}`;
        const rest = await places(page);
        assert.equal(await stuck(page), false);
        for (const top of [20, 100, 160, 260, 900, 60, 0]) {
          await scrollTo(page, top);
          const now = await places(page);
          assert.ok(Math.abs(now.row + now.top - rest.row - rest.top) < 0.6, `the rows moved by ${now.row + now.top - rest.row - rest.top} at ${top}, ${where}`);
          assert.ok(Math.abs(now.long - rest.long) <= 1, `the page is ${now.long} and was ${rest.long} at ${top}, ${where}`);
          if (now.search.top - now.titlebar > 12) assert.ok(Math.abs(now.search.top + now.top - rest.search.top - rest.top) < 0.6, `the search at ${top}, ${where}`);
        }
        await scrollTo(page, 900);
        const now = await places(page);
        assertInView(now, where);
        assert.ok(now.header.bottom <= size.height * 0.25, `${now.header.bottom} of ${size.height}, ${where}`);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), size.width);
        await scrollTo(page, rest.top);
        assert.deepEqual(await places(page), rest);
      }, { language });
    }
  });
}

test('the header scrolls sideways with its columns, a frozen one stays, and it ends with its table', async () => {
  for (const language of ['en', 'ar']) {
    await on(PHONE, `${PAGE}?shape=frozen`, async (page) => {
      const lined = () => page.evaluate(() => {
        const [head, row] = ['thead th', 'tbody tr:nth-child(15) td'].map((cells) => Array.from(document.querySelectorAll(`.dlux-data-table ${cells}`), (cell) => cell.getBoundingClientRect()));
        return { off: Math.max(...head.map((cell, index) => Math.abs(cell.left - row[index].left) + Math.abs(cell.width - row[index].width))), first: head[0].left, second: head[1].left, heads: document.querySelectorAll('thead').length };
      });
      const rest = await lined();
      await scrollTo(page, 900);
      for (const [way, left] of [['to the end', 9999], ['back', 190], ['on', 60]]) {
        await page.evaluate((value) => { const box = document.querySelector('.dlux-table-scroll'); box.scrollLeft = getComputedStyle(box).direction === 'rtl' ? -value : value; }, left);
        await page.waitForTimeout(150);
        const now = await lined();
        assert.ok(now.off < 0.6, `${way}: ${now.off}, ${language}`);
        assert.equal(now.first, rest.first, `${way}, ${language}`);
        assert.notEqual(now.second, rest.second);
        assert.equal(now.heads, 1);
        // The frozen one lies over the others, in the header as in the rows.
        assert.deepEqual(await page.evaluate(() => {
          const at = (x, y) => document.elementFromPoint(x, y).closest('th, td').cellIndex;
          const [head, row] = ['thead th', 'tbody tr:nth-child(15) td'].map((cell) => document.querySelector(`.dlux-data-table ${cell}`).getBoundingClientRect());
          const x = head.left + head.width / 2;
          // Nor does the handle of a column that passes show.
          const over = Array.from(document.querySelectorAll('thead th:not(:first-child) .dlux-table-resize-handle'), (handle) => handle.getBoundingClientRect())
            .filter((box) => box.left > head.left && box.right < head.right - 8).filter((box) => at(box.left + box.width / 2, box.top + box.height / 2) !== 0);
          return [at(x, head.top + head.height / 2), at(x, row.top + row.height / 2), over.length];
        }), [0, 0, 0]);
      }
      await scrollTo(page, await page.evaluate(() => document.querySelector('.dlux-table-scroll').getBoundingClientRect().bottom + window.scrollY - 130));
      const end = await page.evaluate(() => [document.querySelector('thead').getBoundingClientRect().bottom, document.querySelector('.dlux-table-scroll').getBoundingClientRect().bottom]);
      assert.ok(end[0] <= end[1] + 0.6, `${end}`);
    }, { language });
  }
});

test('a table in a box of the project: its header follows the page, or stays at the top of its table', async () => {
  for (const width of [390, 800, 1280]) {
    for (const [box, follows] of [['table-responsive-lg', true], ['card-body p-0 table-responsive', width < 992], ['overflow-hidden', false], ['mt-2', true]]) {
      await on({ width, height: 800 }, `${PAGE}?box=${encodeURIComponent(box)}`, async (page) => {
        const where = `${box} ${width}`;
        const stands = () => page.evaluate(() => {
          const [head, row, ribbon] = ['thead th', 'tbody tr', '.dlux-ribbon-header'].map((part) => document.querySelector(part).getBoundingClientRect());
          return { top: head.top, over: head.bottom - row.top, ribbon: ribbon.bottom };
        });
        assert.ok(Math.abs((await stands()).over) < 1.1, `at the top: ${JSON.stringify(await stands())}, ${where}`);
        await scrollTo(page, 900);
        const now = await stands();
        if (follows) assert.ok(Math.abs(now.top - now.ribbon) < 1.6, `${JSON.stringify(now)}, ${where}`);
        else assert.ok(Math.abs(now.over) < 1.1, `${JSON.stringify(now)}, ${where}`);
      });
    }
  }
});

test('its links sort by finger and by keyboard, and its name is read once', async () => {
  await on(PHONE, PAGE, async (page) => {
    await scrollTo(page, 900);
    const link = page.locator('thead [data-dlux-table-col="city"] .dlux-table-sort-link');
    const box = await link.boundingBox();
    await page.touchscreen.tap(box.x + 6, box.y + box.height / 2);
    await page.waitForURL(/sort=city/);
    await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
    await page.waitForTimeout(200);
    assertInView(await places(page), 'after sorting');
    assert.equal(await scrolled(page), 900);
    assert.equal(await page.getByRole('columnheader', { name: 'City' }).count(), 1);
    // Back from the rows with Shift and Tab.
    await page.locator('#mainContent tbody a').nth(0).evaluate((element) => element.focus({ preventScroll: true }));
    for (let step = 0; step < 6; step += 1) await page.keyboard.press('Shift+Tab');
    const focused = await page.evaluate(() => { const own = document.activeElement.getBoundingClientRect(); return { name: document.activeElement.className, top: own.top, bottom: own.bottom, ribbon: document.querySelector('.dlux-ribbon-header').getBoundingClientRect().bottom }; });
    assert.match(focused.name, /dlux-table-sort-link/);
    assert.ok(focused.top >= focused.ribbon - 1, JSON.stringify(focused));
    await page.keyboard.press('Enter');
    await page.waitForURL((url) => !/sort=city/.test(url.search));
  });
});

test('open filters close when the row starts to hold, open over the list, and are open again at the top', async () => {
  for (const [size, button, field] of [[PHONE, '[data-dlux-ribbon-filters]', '[name="city"]'], [LAPTOP, '.dlux-ribbon-toggle', '[name="city"]']]) {
    await on(size, PAGE, async (page) => {
      const press = async () => { await page.locator(button).click(); await page.waitForTimeout(500); };
      const open = async () => [await page.locator(field).isVisible(), await page.locator(button).getAttribute('aria-expanded')];
      await press();
      assert.deepEqual(await open(), [true, 'true']);
      const rest = await places(page);
      for (const top of [150, 250, 400, 900]) {
        await scrollTo(page, top);
        const now = await places(page);
        assert.ok(Math.abs(now.row + now.top - rest.row - rest.top) < 0.6, `the rows moved by ${now.row + now.top - rest.row - rest.top} at ${top}`);
      }
      assert.deepEqual(await open(), [false, 'false']);
      assertInView(await places(page), 'with filters');
      await press();
      assert.deepEqual(await open(), [true, 'true']);
      let now = await places(page);
      assert.ok(Math.abs(now.row + now.top - rest.row - rest.top) < 0.6, 'the rows moved under the open filters');
      assert.equal(now.top, 900);
      assert.equal(await page.locator(field).evaluate((element) => { const { left, top, width, height } = element.getBoundingClientRect(); return element.contains(document.elementFromPoint(left + width / 2, top + height / 2)); }), true, 'the filters lie under the list');
      await press();
      assert.deepEqual(await open(), [false, 'false']);
      await scrollTo(page, 0);
      assert.deepEqual(await open(), [true, 'true']);
      assert.deepEqual(await places(page), rest);
      // Opened down the list only: closed at the top, so the list does not move there either.
      await press();
      const closed = await places(page);
      await scrollTo(page, 900);
      await press();
      await scrollTo(page, 0);
      assert.deepEqual(await open(), [false, 'false']);
      assert.deepEqual(await places(page), closed);
      // Somebody who fills them in goes on.
      await press();
      await page.locator(field).focus();
      // Measured anew with the focus there.
      await page.setViewportSize({ ...size, height: size.height + 7 });
      await page.waitForTimeout(300);
      assert.deepEqual(await places(page), rest);
      await scrollTo(page, 900);
      assert.deepEqual(await open(), [true, 'true']);
      assert.equal(await page.evaluate(() => document.activeElement.name), 'city');
      now = await places(page);
      assert.ok(now.search.top >= now.titlebar);
      assert.equal(now.top, 900);
      assert.ok(Math.abs(now.row + now.top - rest.row - rest.top) < 0.6);
    });
  }
});

test('filters higher than the screen scroll in the ribbon', async () => {
  await on({ width: 320, height: 600 }, PAGE, async (page) => {
    await scrollTo(page, 900);
    await page.evaluate(() => { document.querySelector('.dlux-ribbon-filter .collapse, .dlux-ribbon-filter .m-0:not(.row)').style.minHeight = '700px'; });
    await page.locator('[data-dlux-ribbon-filters]').tap();
    await page.waitForTimeout(300);
    const now = await page.evaluate(() => {
      const ribbon = document.querySelector('.dlux-ribbon-header');
      ribbon.scrollTop = 9999;
      return { bottom: ribbon.getBoundingClientRect().bottom, inside: ribbon.scrollTop, scrolls: getComputedStyle(ribbon).overflowY, city: document.querySelector('[name="sent__lte"]').getBoundingClientRect().bottom };
    });
    assert.ok(now.bottom < 600 && now.inside > 100 && now.scrolls === 'auto', JSON.stringify(now));
    assert.equal(await scrolled(page), 900);
  });
});

test('the menu of the three dots opens over the list and its buttons can be pressed', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, `${PAGE}?shape=many`, async (page) => {
      await scrollTo(page, 900);
      await page.locator('[data-dlux-ribbon-more]').click();
      const items = page.locator('.dlux-ribbon-menu [role="menuitem"]');
      assert.equal(await items.count(), 4);
      for (const item of await items.all()) {
        assert.equal(await item.evaluate((element) => { const { left, top, width, height } = element.getBoundingClientRect(); return element.contains(document.elementFromPoint(left + width / 2, top + height / 2)); }), true);
      }
      await items.last().click();
      assert.match(page.url(), /#bi-check$/);
    });
  }
});

test('a field in the row takes the focus and what is typed without moving the page, and its answer starts at the top', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, PAGE, async (page) => {
      await scrollTo(page, 900);
      await page.locator('[name="keyword"]').click();
      await page.keyboard.type('1');
      await page.waitForTimeout(100);
      assert.equal(await scrolled(page), 900);
      await page.keyboard.press('Enter');
      await page.waitForURL(/keyword=1/);
      await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
      await page.waitForTimeout(200);
      const now = await page.evaluate(() => [document.querySelector('tbody tr').getBoundingClientRect().top, document.querySelector('thead th').getBoundingClientRect().bottom, document.activeElement.name, document.querySelector('.dlux-ribbon-header').getBoundingClientRect().top]);
      assert.ok(now[0] >= now[1] - 1 && now[3] >= 50, `the first record of the answer: ${now}`);
      // On a phone the keyboard goes with the answer.
      assert.equal(now[2], size === PHONE ? undefined : 'keyword');
    });
  }
});

test('what gets the focus and what a link leads to is not under the rows that stay', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, `${PAGE}#letter-20`, async (page) => {
      const free = (selector) => page.evaluate((one) => document.querySelector(one).getBoundingClientRect().top - document.querySelector('thead th').getBoundingClientRect().bottom, selector);
      await page.waitForTimeout(300);
      await scrollTo(page, 0);
      await page.evaluate(() => document.querySelector('#letter-20 a').click());
      await page.waitForTimeout(200);
      let gap = await free('#letter-20');
      assert.ok(gap > -1.5 && gap < 40, `a link: ${gap}`);
      await page.locator('#letter-18 a').focus();
      gap = await free('#letter-18 a');
      assert.ok(gap > -1.5, `the focus: ${gap}`);
      // From the search back to the tabs, which have gone with the page.
      await page.locator('[name="keyword"]').evaluate((element) => element.focus({ preventScroll: true }));
      for (let step = 0; step < 3 && !await page.evaluate(() => !!document.activeElement.closest('.dlux-ribbon-tabs')); step += 1) await page.keyboard.press('Shift+Tab');
      await page.waitForTimeout(200);
      const tab = await page.evaluate(() => { const own = document.activeElement.getBoundingClientRect(); return { tab: !!document.activeElement.closest('.dlux-ribbon-tabs'), shown: document.activeElement.contains(document.elementFromPoint(own.left + own.width / 2, own.top + own.height / 2)) }; });
      assert.deepEqual(tab, { tab: true, shown: true });
    });
  }
});

test('a bar of a project stays under the row, whatever the height of the titlebar', async () => {
  await on(PHONE, `${PAGE}?shape=framed#letter-40`, async (page) => {
    for (const height of ['dense', 'balanced', 'roomy']) {
      await page.evaluate((value) => { document.querySelector('.titlebar').dataset.titlebarHeight = value; window.dispatchEvent(new Event('resize')); }, height);
      await page.setViewportSize({ width: 390, height: 780 + (height === 'dense') });
      await page.waitForTimeout(300);
      await page.evaluate(() => document.querySelector('#letter-40 a').click());
      await scrollTo(page, 1500);
      const now = await page.evaluate(() => ['.titlebar', '.dlux-ribbon-header', '.e2e-bar'].map((part) => { const { top, bottom } = document.querySelector(part).getBoundingClientRect(); return { top, bottom }; }));
      assert.ok(Math.abs(now[2].top - now[1].bottom) < 1.1, `${height}: ${JSON.stringify(now)}`);
      const search = await page.evaluate(() => document.querySelector('.dlux-ribbon-search input').getBoundingClientRect().top);
      assert.ok(Math.abs(search - now[0].bottom - 8) < 1.6, `${height}: ${search} under ${now[0].bottom}`);
    }
  });
});

test('a choice in the filters over the list is sent at once, and what is typed meanwhile stays', async () => {
  for (const [size, button] of [[PHONE, '[data-dlux-ribbon-filters]'], [LAPTOP, '.dlux-ribbon-toggle']]) {
    await on(size, PAGE, async (page) => {
      let answer;
      const held = new Promise((resolve) => { answer = resolve; });
      await page.route(/city=rome/, async (route) => { await held; await route.continue(); });
      await page.evaluate(() => { window.e2eKept = true; });
      await scrollTo(page, 900);
      await page.fill('[name="keyword"]', '1');
      // On a phone Filters is back once the finger has left the search.
      if (size === PHONE) await page.locator('tbody td').nth(60).tap();
      await page.locator(button).click();
      await page.waitForTimeout(500);
      const sent = page.waitForRequest(/city=rome/);
      await page.selectOption('[name="city"]', 'rome');
      await sent;
      await page.locator('[name="sent__lte"]').evaluate((field) => { field.value = '2026-03-10'; });
      await page.fill('[name="keyword"]', '12');
      answer();
      await page.waitForURL(/city=rome/);
      await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
      await page.waitForTimeout(300);
      const now = await page.evaluate(() => [...['keyword', 'sent__lte', 'city', 'year'].map((name) => document.querySelector(`[name="${name}"]`).value), document.activeElement.name, window.e2eKept,
        document.querySelector('tbody tr').getBoundingClientRect().top >= document.querySelector('thead th').getBoundingClientRect().bottom - 1]);
      assert.deepEqual(now, ['12', '2026-03-10', 'rome', '', 'keyword', true, true]);
      // A second choice does not wait for the answer to the first.
      await page.evaluate(() => {
        for (const [name, value] of [['city', 'oslo'], ['year', '2026']]) {
          const field = document.querySelector(`[name="${name}"]`);
          field.value = value;
          field.dispatchEvent(new Event('change', { bubbles: true }));
        }
      });
      await page.waitForURL(/year=2026.*city=oslo/);
    });
  }
});

test('a calendar opens whole in the filters over the list', async () => {
  for (const [size, button, language] of [[PHONE, '[data-dlux-ribbon-filters]', 'en'], [{ width: 320, height: 640 }, '[data-dlux-ribbon-filters]', 'ar'], [LAPTOP, '.dlux-ribbon-toggle', 'en']]) {
    await on(size, PAGE, async (page) => {
      await scrollTo(page, 900);
      await page.locator(button).click();
      await page.waitForTimeout(500);
      await page.locator('[name="sent__lte"]').click();
      const calendar = page.locator('.datepicker.active .datepicker-picker');
      await calendar.waitFor();
      await calendar.scrollIntoViewIfNeeded();
      const [box, field] = [await calendar.boundingBox(), await page.locator('[name="sent__lte"]').boundingBox()];
      const where = `${size.width} ${JSON.stringify(box)}`;
      assert.ok(box.x >= 0 && box.x + box.width <= size.width && box.y >= 0 && box.y + box.height <= size.height, where);
      const zoom = await page.evaluate(() => window.DluxDom.zoom());
      assert.ok(Math.min(Math.abs(box.y - field.y - field.height), Math.abs(box.y + box.height - field.y)) < 12 * zoom, `beside its field: ${where} ${JSON.stringify(field)}`);
      await calendar.locator('.datepicker-cell.day:not(.prev):not(.next)', { hasText: /^10$/ }).click();
      assert.match(await page.inputValue('[name="sent__lte"]'), /-10$/);
      assert.equal(await stuck(page), true, where);
    }, { language });
  }
});

test('the buttons in the row work: a window over the list, and one that sends the form it names', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, `${PAGE}?shape=framed`, async (page) => {
      await scrollTo(page, 900);
      await page.locator('.dlux-ribbon-main').click();
      await page.waitForSelector('#universalDynamicModal.show form');
      await page.waitForTimeout(400);
      await page.evaluate(() => window.bootstrap.Modal.getInstance(document.getElementById('universalDynamicModal')).hide());
      await page.waitForFunction(() => !document.querySelector('.modal.show, .modal-backdrop'));
      assert.deepEqual([await scrolled(page), await stuck(page)], [900, true]);
      const send = page.locator('.dlux-ribbon-actions .btn', { hasText: 'Send on' });
      if (!await send.isVisible()) {
        await page.locator('[data-dlux-ribbon-more]').click();
        await page.locator('.dlux-ribbon-menu [role="menuitem"]', { hasText: 'Send on' }).click();
      } else await send.click();
      await page.waitForURL(/other=yes/);
    });
  }
});

test('a ribbon in a window goes with the window', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, '/sys/users/', async (page) => {
      await page.evaluate(() => document.getElementById('btn-manage-groups').click());
      const inside = page.locator('.modal.show .dlux-ribbon-header');
      await inside.waitFor();
      await page.waitForTimeout(400);
      assert.deepEqual(await inside.evaluate((ribbon) => [getComputedStyle(ribbon).position === 'sticky', !!ribbon.closest('[data-dlux-ribbon-holds]')]), [false, false]);
    });
  }
});

test('the header of a long table in a window stands at the top of the window', async () => {
  for (const size of [PHONE, { width: 800, height: 1100 }, LAPTOP]) {
    await on(size, '/sys/users/', async (page) => {
      await page.evaluate(() => document.getElementById('btn-manage-groups').click());
      await page.locator('.modal.show tbody tr').first().waitFor();
      await page.waitForTimeout(400);
      const now = await page.evaluate(async () => {
        const rows = document.querySelector('.modal.show tbody');
        for (let copy = 0; copy < 60; copy += 1) rows.append(rows.firstElementChild.cloneNode(true));
        let box = rows.parentElement;
        while (!(box.scrollHeight > box.clientHeight + 5 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
        box.scrollTop = 1200;
        await new Promise((resolve) => { setTimeout(resolve, 200); });
        return { inside: document.getElementById('mainContent').contains(box), box: box.getBoundingClientRect().top, header: document.querySelector('.modal.show thead th').getBoundingClientRect().top };
      });
      assert.equal(now.inside, true);
      assert.ok(now.header - now.box < 1.6 && now.header - now.box > -12, `${size.width}: ${JSON.stringify(now)}`);
    });
  }
});

test('a page left alone does nothing', async () => {
  for (const [size, address] of [[PHONE, `${PAGE}?shape=framed`], [PHONE, `${PAGE}?shape=again`], [LAPTOP, `${PAGE}?shape=many`], [LAPTOP, '/sys/logs/?per_page=50'], [LAPTOP, `${PAGE}?shape=beside`]]) {
    await on(size, address, async (page) => {
      const changes = () => page.evaluate(async () => {
        let count = 0;
        const observer = new MutationObserver((records) => { count += records.length; });
        observer.observe(document.getElementById('mainContent'), { subtree: true, childList: true, attributes: true, characterData: true });
        await new Promise((resolve) => { setTimeout(resolve, 800); });
        observer.disconnect();
        return count;
      });
      await page.waitForTimeout(500);
      assert.equal(await changes(), 0, address);
      await scrollTo(page, 900);
      assert.equal(await changes(), 0, `${address}, scrolled`);
      await page.locator(size === PHONE ? '[data-dlux-ribbon-filters]' : '.dlux-ribbon-toggle').last().click();
      await page.waitForTimeout(600);
      assert.equal(await changes(), 0, `${address}, with filters`);
    });
  }
});

test('from a phone to a wide screen and back it is measured anew', async () => {
  await on(PHONE, `${PAGE}?shape=framed`, async (page) => {
    const [narrow, wide] = [PHONE, LAPTOP].map(({ width, height }) => ({ width, height }));
    const rest = await places(page);
    for (const top of [0, 900]) {
      await scrollTo(page, top);
      for (const size of [wide, narrow, wide, narrow]) {
        await page.setViewportSize(size);
        await page.waitForTimeout(300);
        await scrollTo(page, 900);
        const now = await places(page);
        assert.ok(Math.abs(now.search.top - now.titlebar - 8) < 1.6, `${size.width}: ${JSON.stringify(now)}`);
        assert.ok(now.add.top > now.search.top - 5 && now.add.bottom < now.ribbon.bottom, `${size.width}: ${JSON.stringify(now)}`);
        await scrollTo(page, top);
      }
    }
    await scrollTo(page, 0);
    assert.deepEqual(await places(page), rest);
  });
});

test('a script that replaces the ribbon or takes it away', async () => {
  await on(PHONE, PAGE, async (page) => {
    await scrollTo(page, 900);
    assert.equal(await page.evaluate(() => window.DluxInplace.refresh('.dlux-ribbon-actions')), true);
    await page.waitForTimeout(300);
    assertInView(await places(page), 'after the buttons were drawn anew');
    await page.evaluate(() => {
      const own = document.querySelector('.dlux-ribbon-header');
      const other = own.cloneNode(true);
      other.classList.remove('is-stuck');
      own.replaceWith(other);
    });
    await page.waitForTimeout(300);
    assertInView(await places(page), 'another ribbon');
    await page.evaluate(() => document.querySelector('.dlux-ribbon-header').remove());
    await page.waitForTimeout(300);
    const [titlebar, header] = await page.evaluate(() => ['.titlebar', 'thead th'].map((part) => document.querySelector(part).getBoundingClientRect()));
    assert.ok(Math.abs(header.top - titlebar.bottom) < 1.6, `${header.top} under ${titlebar.bottom}`);
  });
});

async function inTheme(page, theme) {
  await page.evaluate(async (name) => {
    await window.dluxLoadThemeStylesheet(name);
    const root = document.documentElement;
    for (const cls of [...root.classList]) if (cls.startsWith('theme-')) root.classList.remove(cls);
    root.classList.add(`theme-${name}`);
  }, theme);
  await page.waitForTimeout(500);
}

test('what stays lets nothing through in any theme, and a frozen column looks like its row', async () => {
  await on(PHONE, `${PAGE}?shape=frozen`, async (page) => {
    await page.evaluate(() => Object.entries({ 17: 'row-deleted', 18: 'row-deleted', 19: 'table-danger', 20: 'table-danger' })
      .forEach(([nth, kind]) => document.querySelector(`.dlux-data-table tbody tr:nth-child(${nth})`).classList.add(kind)));
    await scrollTo(page, 900);
    const seeThrough = [];
    const look = (rows) => page.evaluate((nths) => {
      const alpha = (color) => { const [, , , own = '1'] = color.replace(/^.*?\(|\).*$/g, '').split(/[\s,/]+/).filter((part) => /^[\d.]/.test(part)); return Number(own); };
      return ['thead th', 'thead th.sticky-col', ...nths.map((nth) => `tbody tr:nth-child(${nth}) .sticky-col`)]
        .filter((cell) => alpha(getComputedStyle(document.querySelector(`.dlux-data-table ${cell}`)).backgroundColor) < 1)
        // And looks like its row: the colour of the other cells, laid over the ground where that one is not opaque.
        .concat(nths.filter((nth) => {
          const [own, next] = [1, 2].map((cell) => getComputedStyle(document.querySelector(`.dlux-data-table tbody tr:nth-child(${nth}) td:nth-child(${cell})`)));
          if (own.position !== 'sticky') return true;
          return own.backgroundImage === 'none' ? own.backgroundColor !== next.backgroundColor : !own.backgroundImage.includes(next.backgroundColor);
        }))
        .concat(getComputedStyle(document.querySelector('.dlux-ribbon-header')).borderImageSource.includes('rgba(') ? ['ribbon'] : []);
    }, rows);
    for (const theme of THEMES) {
      await inTheme(page, theme);
      await page.mouse.move(5, 5);
      const found = await look([15, 16, 17, 18, 19, 20]);
      for (const nth of [15, 17, 19]) {
        await page.locator(`.dlux-data-table tbody tr:nth-child(${nth}) td:nth-child(2)`).hover();
        await page.waitForTimeout(250);
        found.push(...(await look([nth])).map((part) => `${part} hovered`));
      }
      if (found.length) seeThrough.push(`${theme}: ${found}`);
    }
    assert.deepEqual(seeThrough, []);
  });
});

test('every text in the rows that stay can be read in every theme', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, `${PAGE}?shape=many&keyword=1&city=rome`, async (page) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await scrollTo(page, 400);
      assert.equal(await stuck(page), true);
      const failures = [];
      for (const theme of THEMES) {
        await inTheme(page, theme);
        for (const part of ['.dlux-ribbon-header', '.dlux-data-table thead']) {
          Object.entries(await page.evaluate(faintText, part)).forEach(([element, found]) => failures.push(`${size.width} ${theme} ${element} ${JSON.stringify(found)}`));
        }
      }
      assert.deepEqual(failures, []);
    });
  }
});

test('two tables under one ribbon, and a second ribbon that takes the place of the first', async () => {
  for (const size of [PHONE, LAPTOP]) {
    for (const [shape, nth] of [['two', 0], ['again', 1], ['beside', 1]]) {
      await on(size, `${PAGE}?shape=${shape}`, async (page) => {
        await scrollTo(page, await page.evaluate(() => document.querySelectorAll('.dlux-data-table')[1].getBoundingClientRect().top + window.DluxDom.scroller().scrollTop + 600));
        const now = await places(page, 1);
        const tools = nth ? now : { ...now, ...(({ ribbon, search, add, title, tabs }) => ({ ribbon, search, add, title, tabs }))(await places(page, 0)) };
        if (shape !== 'beside') assertInView(tools, `${shape} ${size.width}`);
        else {
          // The lower row of the second is for its own table only.
          assert.ok(Math.abs(now.header.top - now.ribbon.bottom) < 1.6, `${size.width} ${JSON.stringify(now)}`);
          await scrollTo(page, 900);
          const first = await places(page, 0);
          assert.ok(Math.abs(first.ribbon.bottom - first.header.top) < 1.6, `${size.width} ${JSON.stringify(first)}`);
          if (size === LAPTOP) assert.ok(first.ribbon.bottom - now.ribbon.bottom > 4, 'the rows are of one height');
          await scrollTo(page, now.top);
        }
        if (nth) assert.equal((await places(page, 0)).search, null, 'the first ribbon is still there');
      });
    }
  }
});

test('a ribbon with buttons only, one written by hand, a page without one, and a table without rows', async () => {
  for (const size of [PHONE, LAPTOP]) {
    for (const shape of ['plain', 'own']) {
      await on(size, `${PAGE}?shape=${shape}`, async (page) => {
        const rest = await places(page);
        await scrollTo(page, 900);
        const now = await places(page);
        assert.equal(await stuck(page), true);
        assert.ok(now.add.top >= now.titlebar && now.add.bottom <= now.titlebar + 70, `${shape} ${JSON.stringify(now)}`);
        assert.ok(Math.abs(now.header.top - now.ribbon.bottom) < 1.6);
        assert.ok(Math.abs(now.row + now.top - rest.row - rest.top) < 0.6);
      });
    }
    await on(size, `${PAGE}?shape=bare`, async (page) => {
      await scrollTo(page, 900);
      const now = await places(page);
      assert.ok(Math.abs(now.header.top - now.titlebar) < 1.6, JSON.stringify(now));
    });
    await on(size, `${PAGE}?shape=empty`, async (page) => {
      await scrollTo(page, 900);
      assert.equal(await page.locator('.dlux-table-empty-state').isVisible(), true);
    });
  }
});

test('nothing stays on a phone held sideways, on a low window or on paper', async () => {
  await on({ width: 780, height: 390 }, PAGE, async (page) => {
    await scrollTo(page, 900);
    const now = await places(page);
    assert.ok(now.header.bottom < 0 && now.ribbon.bottom < 0, JSON.stringify(now));
    assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--dlux-ribbon-cover').trim()), '0px');
    await page.setViewportSize(PHONE);
    await page.waitForTimeout(400);
    await scrollTo(page, 900);
    assertInView(await places(page), 'after it was turned');
  });
  await on(LAPTOP, PAGE, async (page) => {
    await page.setViewportSize({ width: 1280, height: 420 });
    await page.waitForTimeout(300);
    await scrollTo(page, 900);
    assert.equal((await places(page)).search.bottom < 60, true);
  });
  await on(PHONE, PAGE, async (page) => {
    await scrollTo(page, 900);
    await page.emulateMedia({ media: 'print' });
    assert.deepEqual(await page.evaluate(() => [getComputedStyle(document.querySelector('.dlux-ribbon-header')).position, getComputedStyle(document.querySelector('thead')).transform, document.querySelector('h1').checkVisibility({ opacityProperty: true })]), ['static', 'none', true]);
  });
});

test('the administrator switches it off and on in the Ribbon step', async () => {
  for (const [value, holds] of [['false', false], ['true', true]]) {
    await on(LAPTOP, '/e2e-settings-steps/ribbon/', async (page) => {
      const own = page.locator('[name="ribbon_sticky"]');
      assert.equal(await own.isChecked(), !holds);
      await own.click();
      await own.evaluate((element) => element.closest('form').requestSubmit());
      for (let wait = 0; wait < 40 && storedSettings()['layout_config.ribbon_sticky'] !== value; wait += 1) await page.waitForTimeout(250);
      assert.equal(storedSettings()['layout_config.ribbon_sticky'], value);
    });
    await on(PHONE, PAGE, async (page) => {
      await scrollTo(page, 900);
      const now = await places(page);
      assert.equal(await stuck(page), holds);
      // The header has a switch of its own.
      assert.ok(Math.abs(now.header.top - (holds ? now.ribbon.bottom : now.titlebar)) < 1.6, JSON.stringify(now));
    });
  }
});

test('Large Text, no animations and reduced motion', async () => {
  await on({ width: 390, height: 844 }, PAGE, async (page) => {
    for (const name of ['accessibility-large-text', 'accessibility-no-animations']) {
      await page.evaluate((one) => { document.documentElement.classList.add(one); window.dispatchEvent(new Event('resize')); }, name);
      await page.waitForTimeout(300);
      const before = await places(page);
      await scrollTo(page, 1400);
      const now = await places(page);
      assertInView(now, name);
      assert.ok(Math.abs(now.row + now.top - before.row - before.top) < 1, name);
      await scrollTo(page, 0);
    }
  });
  await on(PHONE, PAGE, async (page) => {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await scrollTo(page, 900);
    assertInView(await places(page), 'reduced motion');
  });
});

test('it goes on after a page and a table are drawn anew in place', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, PAGE, async (page) => {
      await page.evaluate(() => { window.e2eKept = true; });
      await page.locator('.dlux-ribbon-tabs a', { hasText: 'Outgoing' }).click();
      await page.waitForURL(/kind=out/);
      await page.waitForFunction(() => !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
      await scrollTo(page, 900);
      assertInView(await places(page), 'after a tab');
      assert.equal(await page.evaluate(() => window.DluxInplace.refresh('.dlux-table-shell')), true);
      await page.waitForTimeout(300);
      assertInView(await places(page), 'after the table was drawn anew');
      assert.equal(await page.evaluate(() => window.DluxInplace.refresh('.dlux-ribbon-header')), true);
      await page.waitForTimeout(300);
      assertInView(await places(page), 'after the ribbon was drawn anew');
      assert.equal(await page.evaluate(() => window.e2eKept), true);
    });
  }
});

test('on a tablet held upright the main button and the three dots stay too, with filters on as without', async () => {
  for (const width of [768, 800]) {
    for (const language of ['en', 'ar']) {
      for (const query of ['', '?shape=many', '?ribbon_layout=stacked', '?shape=many&keyword=1&city=rome']) {
        await on({ width, height: 1024 }, PAGE + query, async (page) => {
          await scrollTo(page, 400);
          const where = `${width} ${language} ${query}`;
          assertInView(await places(page), where);
          assert.ok(await page.locator('.dlux-ribbon-search').evaluate((search) => search.offsetWidth) >= 120, where);
          assert.match(await page.locator('.dlux-ribbon-main').innerText(), language === 'en' ? /Add/ : /إضافة/);
          await page.locator('[data-dlux-ribbon-more]').click();
          assert.ok(await page.locator('.dlux-ribbon-menu [role="menuitem"]').count() >= 1, where);
        }, { language });
      }
    }
  }
});

test('the keyboard of a phone does not take the search away', async () => {
  await on({ width: 360, height: 640 }, PAGE, async (page) => {
    await scrollTo(page, 900);
    await page.locator('[name="keyword"]').tap();
    await page.keyboard.type('1');
    await page.setViewportSize({ width: 360, height: 340 });
    await page.waitForTimeout(300);
    await page.keyboard.type('2');
    await page.waitForTimeout(200);
    const now = await places(page);
    assert.equal(await stuck(page), true);
    assert.ok(Math.abs(now.search.top - now.titlebar - 8) < 1.6, JSON.stringify(now));
    assert.equal(now.top, 900);
    await page.fill('[name="keyword"]', '1');
    await page.keyboard.press('Enter');
    await page.waitForURL(/keyword=1/);
    // The keyboard goes with the search.
    assert.equal(await page.evaluate(() => document.activeElement.name), undefined);
    await page.setViewportSize({ width: 360, height: 640 });
    await page.waitForTimeout(700);
    await scrollTo(page, 900);
    assert.equal(await stuck(page), true, 'after the answer');
    await page.locator('[name="keyword"]').tap();
    await page.setViewportSize({ width: 360, height: 340 });
    await page.waitForTimeout(700);
    assert.equal(await stuck(page), true, 'in the field again');
    // Gone from the field, a page as low as this has no room for the row.
    await page.evaluate(() => document.activeElement.blur());
    await page.waitForTimeout(800);
    assert.equal(await stuck(page), false);
    await page.setViewportSize({ width: 360, height: 640 });
    await page.waitForTimeout(300);
    assertInView(await places(page), 'after the keyboard');
    assert.equal(await scrolled(page), 900);
  });
});

test('filters opened over the list stay open when the window changes and when the list is drawn anew', async () => {
  for (const [size, button] of [[PHONE, '[data-dlux-ribbon-filters]'], [LAPTOP, '.dlux-ribbon-toggle']]) {
    await on(size, PAGE, async (page) => {
      const open = async () => [await page.locator('[name="city"]').isVisible(), await page.locator(button).getAttribute('aria-expanded')];
      const rest = await places(page);
      await scrollTo(page, 900);
      await page.locator(button).click();
      await page.waitForTimeout(500);
      await page.setViewportSize({ ...size, height: size.height - 40 });
      await page.waitForTimeout(300);
      assert.deepEqual(await open(), [true, 'true'], `${size.width}, lower`);
      assert.equal(await page.evaluate(() => window.DluxInplace.refresh('.dlux-table-shell')), true);
      await page.waitForTimeout(300);
      assert.deepEqual(await open(), [true, 'true'], `${size.width}, drawn anew`);
      const now = await places(page);
      assert.ok(Math.abs(now.row + now.top - rest.row - rest.top) < 0.6, 'the rows moved');
      await scrollTo(page, 0);
      assert.deepEqual(await open(), [false, 'false'], `${size.width}, at the top`);
    });
  }
});

test('the tour goes back to the parts of a ribbon that went with the page', async () => {
  for (const size of [PHONE, LAPTOP]) {
    await on(size, '/sys/logs/?per_page=50', async (page) => {
      await page.evaluate(() => document.querySelector('[data-dlux-start-tour]').click());
      await page.waitForSelector('.driver-popover-title');
      await page.waitForTimeout(600);
      const lit = () => page.evaluate(() => {
        const element = document.querySelector('.driver-active-element');
        if (!element) return {};
        const { top, bottom } = element.getBoundingClientRect();
        return { tabs: !!element.closest('.dlux-ribbon-tabs') || !!element.querySelector('.dlux-ribbon-tabs'), top, bottom, shown: element.checkVisibility({ opacityProperty: true }), titlebar: document.querySelector('.titlebar').getBoundingClientRect().bottom };
      });
      const press = async (button) => { await page.locator(button).click(); await page.waitForTimeout(600); };
      while (!(await lit()).tabs) await press('#tut-next');
      await scrollTo(page, 1000);
      await press('#tut-next');
      await scrollTo(page, 1000);
      assert.equal(await stuck(page), true);
      await press('#tut-prev');
      const now = await lit();
      assert.ok(now.tabs && now.shown && now.top >= now.titlebar - 1 && now.bottom < size.height, `${size.width}: ${JSON.stringify(now)}`);
    });
  }
});

test('a finger scrolls the table sideways from its header, and the page from its rows', async () => {
  await on(PHONE, PAGE, async (page) => {
    await scrollTo(page, 900);
    const { header } = await places(page);
    const touch = await finger(page);
    await touch.slide({ x: 300, y: header.top + 20 }, { x: 120, y: header.top + 20 });
    await page.waitForTimeout(300);
    assert.ok(await page.evaluate(() => document.querySelector('.dlux-table-scroll').scrollLeft) > 60);
    await touch.slide({ x: 200, y: 600 }, { x: 200, y: 400 });
    await page.waitForTimeout(500);
    assert.ok(await scrolled(page) > 950);
    assertInView(await places(page), 'after the finger');
  });
});

for (const path of ['/sys/logs/?per_page=50', '/sys/users/', '/sys/sections/', '/sys/reports/', '/sys/backup/']) {
  test(`DjangoLux's own page ${path}`, async () => {
    for (const [size, language] of [[PHONE, 'en'], [PHONE, 'ar'], [LAPTOP, 'en']]) {
      await on(size, path, async (page) => {
        await page.evaluate(() => {
          // Short pages are made long enough to scroll, where their own list stands.
          const filler = Object.assign(document.createElement('div'), { id: 'e2e-filler' });
          filler.style.height = '1500px';
          document.querySelector('#mainContent .dlux-ribbon-header').parentElement.append(filler);
        });
        await page.waitForTimeout(200);
        const place = () => page.evaluate(() => document.getElementById('e2e-filler').getBoundingClientRect().top + window.DluxDom.scroller().scrollTop);
        const rest = await place();
        await scrollTo(page, 800);
        assert.equal(await stuck(page), true, `${size.width} ${language}`);
        assert.ok(Math.abs(await place() - rest) < 0.6, `${await place()} was ${rest}`);
        const now = await page.evaluate(() => { const own = document.querySelector('.dlux-ribbon-header'); return [own.getBoundingClientRect().bottom, document.documentElement.scrollWidth]; });
        assert.ok(now[0] > 90 && now[0] < 150, `${now}`);
        assert.equal(now[1], size.width);
      }, { language });
    }
  });
}
});

describe('the box under the titlebar scrolls (DLUX_PHONE_PAGE_SCROLL = False)', () => {
before(starts({ DLUX_E2E_PHONE_BOX: '1' }), { timeout: 120000 });
after(stops);

test('tools and header stay at the top of the box', async () => {
  await on(PHONE, PAGE, async (page) => {
    const rest = await places(page);
    await scrollTo(page, 900);
    const now = await places(page);
    assertInView(now, 'in the box');
    assert.ok(Math.abs(now.row + now.top - rest.row - rest.top) < 0.6);
  });
});
});
