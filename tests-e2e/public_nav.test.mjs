// Links in the public header: the `nav` block of dlux/public_base.html with
// dlux/public/js/public_nav.js, under the strict public policy the e2e urls set
// (`script-src 'self'; style-src 'self'`, no nonce).
//
// Run:  node --test --test-concurrency=1 'tests-e2e/public_nav.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { startServer, BASE, chromium } from './server.mjs';

const PHONE = { width: 390, height: 780 };
const DESKTOP = { width: 1280, height: 860 };
const WATCH = () => {
  window.__cspViolations = [];
  window.__moved = [];
  document.addEventListener('securitypolicyviolation', (event) => {
    window.__cspViolations.push(`${event.effectiveDirective} ${event.blockedURI}`);
  });
  // The icon in the button takes its own width when the icon font arrives.
  new PerformanceObserver((list) => list.getEntries().flatMap((entry) => entry.sources).forEach(({ node }) => {
    const element = node && (node.closest ? node : node.parentElement);
    if (element && element.closest('.dlux-public-header') && element.localName !== 'i') {
      window.__moved.push(element.className || element.textContent.trim());
    }
  })).observe({ type: 'layout-shift', buffered: true });
  // Frames that show the header before it has settled.
  window.__unready = 0;
  const look = () => {
    window.__unready += document.querySelectorAll('.dlux-public-header--nav:not(.is-measured)').length;
    if (performance.now() < 3000) requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
};
/** Rules of the project's own stylesheet, after DjangoLux's. */
const style = (page, css) => page.evaluate((rules) => {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(rules);
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
}, css);
const frames = (page) => page.evaluate(() => new Promise((resolve) => {
  let left = 4;
  const next = () => { left -= 1; if (left) requestAnimationFrame(next); else resolve(); };
  requestAnimationFrame(next);
}));
const state = (page) => page.evaluate(() => {
  const header = document.querySelector('.dlux-public-header');
  const box = (selector) => {
    const { left, right, top, bottom, width, height } = header.querySelector(selector).getBoundingClientRect();
    return { left, right, top, bottom, width, height };
  };
  const row = header.querySelector('.dlux-public-header__inner');
  const { paddingLeft, paddingRight } = getComputedStyle(row);
  return {
    collapsed: header.classList.contains('is-collapsed'),
    open: header.classList.contains('is-open'),
    expanded: header.querySelector('[data-dlux-public-nav-toggle]').getAttribute('aria-expanded'),
    brand: box('.dlux-public-brand'),
    name: box('.dlux-public-brand__name'),
    links: box('.dlux-public-nav__links'),
    toggle: box('.dlux-public-nav__toggle'),
    room: row.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight),
    height: header.getBoundingClientRect().height,
    sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    focused: document.activeElement.textContent.trim() || document.activeElement.className || document.activeElement.localName,
  };
});

describe('links in the public header', { concurrency: 1 }, () => {
  let server;
  let browser;

  async function visit(links, { language = 'en', viewport = PHONE, blocked = false, ...options } = {}) {
    const ctx = await browser.newContext({ viewport, locale: 'en-US', timezoneId: 'UTC', ...options });
    await ctx.addInitScript(WATCH);
    const page = await ctx.newPage();
    if (blocked) await page.route('**/public_nav.js*', (route) => route.abort());
    const errors = [];
    page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
    page.on('console', (m) => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });
    if (language !== 'en') {
      await page.goto(`${BASE}/e2e-public/lang/${language}/`);
    }
    await page.goto(`${BASE}/e2e-public/nav/${links}/`, { waitUntil: 'networkidle' });
    return {
      ctx,
      page,
      async clean() {
        if (options.javaScriptEnabled !== false) {
          errors.push(...await page.evaluate(() => window.__cspViolations));
        }
        assert.deepEqual(errors, []);
      },
    };
  }

  before(async () => {
    server = await startServer({ configured: true, publicTitlebar: true });
    browser = await chromium.launch();
  }, { timeout: 120000 });

  after(async () => {
    if (browser) await browser.close();
    if (server) await server.stop();
  });

  for (const language of ['en', 'ar']) {
    test(`a row while the links fit, a menu button when they do not (${language})`, { timeout: 90000 }, async () => {
      const { ctx, page, clean } = await visit('many', { language, viewport: DESKTOP });
      try {
        const natural = await state(page);
        assert.equal(natural.collapsed, false, 'a wide page has room for the row');
        const needed = natural.brand.width + 16 + natural.links.width;
        const seen = new Set();
        const widths = [];
        for (let width = 1280; width >= 320; width -= 24) widths.push(width);
        for (const width of [...widths, ...widths.slice().reverse()]) {
          await page.setViewportSize({ width, height: 800 });
          await frames(page);
          const now = await state(page);
          seen.add(now.collapsed);
          assert.equal(now.collapsed, needed > now.room + 0.5, `${width}px: ${needed} in ${now.room}`);
          assert.ok(now.sideways <= 0, `${width}px scrolls sideways by ${now.sideways}`);
          assert.equal(now.height, natural.height, `${width}px changes the height of the header`);
          const [first, second] = language === 'ar' ? ['links', 'brand'] : ['brand', 'links'];
          if (now.collapsed) {
            assert.equal(now.links.width, 0);
            assert.ok(now.toggle.width >= 44 && now.toggle.height >= 44, 'a finger-sized button');
          } else {
            assert.equal(now.toggle.width, 0);
            assert.ok(now[first].right <= now[second].left, `${width}px: the links touch the name`);
          }
        }
        assert.equal(seen.size, 2, 'both forms were seen');
        await clean();
      } finally {
        await ctx.close();
      }
    });

    test(`the menu opens under the header and closes again (${language})`, { timeout: 90000 }, async () => {
      const { ctx, page, clean } = await visit('many', { language });
      try {
        const toggle = page.locator('[data-dlux-public-nav-toggle]');
        const shut = await state(page);
        assert.equal(shut.expanded, 'false');
        assert.equal(await toggle.getAttribute('aria-label'), language === 'ar' ? 'القائمة' : 'Menu');
        assert.ok(language === 'ar' ? shut.toggle.right < shut.brand.left : shut.toggle.left > shut.brand.right);

        await toggle.click();
        const open = await state(page);
        assert.equal(open.expanded, 'true');
        assert.ok(Math.abs(open.links.top - open.height) <= 1, 'right under the header');
        assert.equal(open.links.width, PHONE.width);
        assert.equal(open.height, shut.height, 'nothing on the page moves');
        const rows = await page.locator('.dlux-public-nav__links > *').evaluateAll((all) => all.map((link) => {
          const { top, bottom, height } = link.getBoundingClientRect();
          return { top, bottom, height };
        }));
        rows.forEach((row, index) => assert.ok(!index || row.top >= rows[index - 1].bottom, 'one under the other'));
        assert.ok(rows.slice(0, 5).every((row) => row.height >= 44));

        await toggle.click();
        assert.equal((await state(page)).open, false, 'the button closes it');

        await toggle.click();
        await page.keyboard.press('Escape');
        const escaped = await state(page);
        assert.equal(escaped.open, false, 'Escape closes it');
        assert.equal(escaped.focused, 'dlux-public-nav__toggle');

        await toggle.click();
        await page.mouse.click(200, 700);
        assert.equal((await state(page)).open, false, 'a click elsewhere closes it');

        await toggle.click();
        await page.mouse.click((language === 'ar' ? shut.toggle.right + shut.brand.left : shut.brand.right + shut.toggle.left) / 2, shut.toggle.top + 20);
        assert.equal((await state(page)).open, false, 'so does one beside the button, in the header');

        // Letting go of the page's scrollbar, which a long menu needs: headless browsers show none.
        await toggle.click();
        await page.evaluate(() => document.documentElement.dispatchEvent(new PointerEvent('pointerup', { bubbles: true })));
        assert.equal((await state(page)).open, true);

        await page.locator('[data-e2e-button]').click();
        assert.equal((await state(page)).open, false, 'a chosen button closes it');

        await toggle.click();
        await page.locator('.dlux-public-nav__links a[href="#contact"]').click();
        assert.equal((await state(page)).open, false, 'a chosen link closes it');
        assert.equal(new URL(page.url()).hash, '#contact');
        await clean();
      } finally {
        await ctx.close();
      }
    });
  }

  test('a tap outside closes the menu, a scroll outside does not', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('few', { hasTouch: true, isMobile: true });
    try {
      await page.locator('[data-dlux-public-nav-toggle]').tap();
      assert.equal((await state(page)).open, true);
      const touch = await ctx.newCDPSession(page);
      await touch.send('Input.synthesizeScrollGesture', { x: 200, y: 600, yDistance: -100, gestureSourceType: 'touch' });
      assert.ok(await page.evaluate(() => window.scrollY) > 0);
      assert.equal((await state(page)).open, true);
      await page.touchscreen.tap(200, 600);
      assert.equal((await state(page)).open, false);
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('a tap leaves no hover look on the menu button', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('few', { hasTouch: true, isMobile: true });
    try {
      const toggle = page.locator('[data-dlux-public-nav-toggle]');
      const fill = () => toggle.evaluate((button) => getComputedStyle(button).backgroundColor);
      const plain = await fill();
      await toggle.tap();
      assert.notEqual(await fill(), plain, 'filled while the menu is open');
      await toggle.tap();
      assert.equal(await toggle.evaluate((button) => button.matches(':hover')), true, 'the browser still counts it as hovered');
      assert.equal(await fill(), plain);
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('the Tab key walks through the open menu and closes it behind itself', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('few');
    try {
      await page.locator('[data-dlux-public-nav-toggle]').focus();
      await page.keyboard.press('Enter');
      const walked = [];
      for (let press = 0; press < 4; press += 1) {
        await page.keyboard.press('Tab');
        const now = await state(page);
        walked.push([now.focused, now.open]);
      }
      assert.deepEqual(walked, [['Home', true], ['Services', true], ['Contact', true], ['First link of the page', false]]);
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('the menu closes when the focus comes back into a page with nothing else to focus', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('few');
    try {
      await page.evaluate(() => document.querySelectorAll('main a').forEach((link) => link.removeAttribute('href')));
      await page.locator('[data-dlux-public-nav-toggle]').focus();
      await page.keyboard.press('Enter');
      for (let press = 0; press < 5; press += 1) await page.keyboard.press('Tab');
      const now = await state(page);
      assert.deepEqual([now.focused, now.open], ['Skip to content', false]);
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('a button chosen with the keyboard leaves the focus on the menu button', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('many');
    try {
      await page.evaluate(() => {
        const dialog = document.createElement('dialog');
        dialog.innerHTML = '<p>Larger text</p><button type="button">Done</button>';
        document.body.append(dialog);
        document.querySelector('[data-e2e-button]').addEventListener('click', () => dialog.showModal());
      });
      await page.locator('[data-dlux-public-nav-toggle]').focus();
      await page.keyboard.press('Enter');
      for (let press = 0; press < 5; press += 1) await page.keyboard.press('Tab');
      await page.keyboard.press('Enter');
      assert.equal((await state(page)).focused, 'Done');
      await page.keyboard.press('Escape');
      await frames(page);
      const after = await state(page);
      assert.deepEqual([after.focused, after.open], ['dlux-public-nav__toggle', false]);
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('a project class wins, also under the mouse and in the menu', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('many', { viewport: DESKTOP });
    try {
      await style(page, '.shop { background: rgb(176, 0, 32); color: rgb(255, 255, 255); min-height: 4rem; }');
      const link = page.locator('.dlux-public-nav__links a[href="#contact"]');
      const plain = page.locator('.dlux-public-nav__links a').first();
      const look = (element) => element.evaluate((node) => {
        const { backgroundColor, color } = getComputedStyle(node);
        return [backgroundColor, color, node.getBoundingClientRect().height];
      });
      await link.evaluate((node) => node.classList.add('shop'));
      const own = ['rgb(176, 0, 32)', 'rgb(255, 255, 255)', 64];
      const before = await look(plain);
      await plain.hover();
      assert.notEqual((await look(plain))[0], before[0], 'DjangoLux marks a plain link');
      await link.hover();
      assert.deepEqual(await look(link), own);
      await page.setViewportSize(PHONE);
      await frames(page);
      await page.locator('[data-dlux-public-nav-toggle]').click();
      await link.hover();
      assert.deepEqual(await look(link), own);
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('labels of several parts keep their words whole in the menu', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('word', { viewport: { width: 320, height: 780 } });
    try {
      await page.evaluate(() => {
        const [first, second] = document.querySelectorAll('.dlux-public-nav__links > *');
        first.innerHTML = 'Hotline <strong>1415</strong> for complaints about commercial registration';
        second.innerHTML = '<i class="bi bi-envelope"></i> customer.services.office@ministryofeconomyandtrade.example.org';
      });
      await frames(page);
      await page.locator('[data-dlux-public-nav-toggle]').click();
      const seen = await page.evaluate(() => {
        const [first, second] = document.querySelectorAll('.dlux-public-nav__links > *');
        const lines = (node) => { const range = document.createRange(); range.selectNodeContents(node); return new Set([...range.getClientRects()].map((box) => Math.round(box.top))).size; };
        return {
          number: lines(first.querySelector('strong')), hotline: lines(first.firstChild),
          widest: Math.max(...[...second.childNodes, document.querySelector('[data-e2e-word]')].map((node) => {
            const range = document.createRange(); range.selectNodeContents(node); return range.getBoundingClientRect().right;
          })),
        };
      });
      assert.deepEqual([seen.number, seen.hotline], [1, 1]);
      assert.ok(seen.widest <= 320, `a long word ends at ${seen.widest}`);
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('the menu stays on the screen with text twice as large', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('few', { viewport: { width: 576, height: 780 } });
    try {
      const devtools = await ctx.newCDPSession(page);
      await devtools.send('Page.setFontSizes', { fontSizes: { standard: 32 } });
      await page.evaluate(() => { document.querySelector('.dlux-public-nav__links a[href="#contact"]').textContent = 'Laws, decisions and executive regulations of the sector'; });
      await page.locator('[data-dlux-public-nav-toggle]').click();
      for (const width of [576, 640, 768]) {
        await page.setViewportSize({ width, height: 780 });
        await frames(page);
        const now = await state(page);
        assert.ok(now.open && now.links.left >= 0 && now.links.right <= width, `${width}px: ${now.links.left} to ${now.links.right}`);
      }
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('zooming in or out keeps the focus in the header', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('many', { viewport: DESKTOP });
    try {
      await page.locator('.dlux-public-nav__links a[href="#contact"]').focus();
      await page.setViewportSize(PHONE);
      await frames(page);
      assert.equal((await state(page)).focused, 'dlux-public-nav__toggle');

      await page.keyboard.press('Enter');
      await page.keyboard.press('Tab');
      await page.setViewportSize({ width: 420, height: 700 });
      await frames(page);
      const turned = await state(page);
      assert.equal(turned.open, true, 'an open menu stays open while it is still a menu');
      assert.equal(turned.focused, 'Home');

      await page.keyboard.press('Escape');
      await page.setViewportSize(DESKTOP);
      await frames(page);
      const wide = await state(page);
      assert.equal(wide.collapsed, false);
      assert.equal(wide.focused, 'Home');
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('it measures again when the room or a link changes without a new window size', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('many', { viewport: DESKTOP });
    try {
      await page.evaluate(() => { document.body.style.width = '500px'; });
      await frames(page);
      assert.equal((await state(page)).collapsed, true, 'less room');
      await page.evaluate(() => { document.body.style.width = ''; });
      await frames(page);
      assert.equal((await state(page)).collapsed, false, 'room again');
      await page.evaluate(() => { document.querySelector('[data-e2e-button]').textContent = 'A much longer name '.repeat(5); });
      await frames(page);
      assert.equal((await state(page)).collapsed, true, 'a longer link');
      await page.evaluate(() => { document.querySelector('[data-e2e-button]').textContent = 'Short'; });
      await frames(page);
      assert.equal((await state(page)).collapsed, false, 'a shorter one, behind the menu button');
      await page.setViewportSize({ width: 800, height: 700 });
      await frames(page);
      assert.equal((await state(page)).collapsed, true);
      await page.evaluate(() => document.querySelectorAll('.dlux-public-nav__links > :nth-child(n+4)').forEach((link) => link.classList.add('d-none')));
      await frames(page);
      assert.equal((await state(page)).collapsed, false, 'fewer links');
      await clean();
    } finally {
      await ctx.close();
    }
  });

  for (const viewport of [PHONE, DESKTOP]) {
    test(`the header is right from the first paint, while the page still arrives (${viewport.width}px)`, { timeout: 60000 }, async () => {
      // Sends the page up to the end of the header, and the rest once `release` is called.
      let release;
      const released = new Promise((resolve) => { release = resolve; });
      const slow = createServer(async (request, response) => {
        const answer = await fetch(`${BASE}${request.url}`, { headers: { cookie: request.headers.cookie || '' } });
        const { 'content-encoding': _packed, 'content-length': _length, ...headers } = Object.fromEntries(answer.headers);
        response.writeHead(answer.status, headers);
        const body = Buffer.from(await answer.arrayBuffer());
        const rest = request.url.includes('/nav/') ? body.indexOf('<main') : 0;
        response.write(body.subarray(0, rest));
        if (rest) await released;
        response.end(body.subarray(rest));
      });
      await new Promise((resolve) => { slow.listen(0, '127.0.0.1', resolve); });
      const ctx = await browser.newContext({ viewport });
      try {
        await ctx.addInitScript(WATCH);
        const page = await ctx.newPage();
        // The text font moves the name when it arrives, on every page.
        await page.route('**/fonts/*.css', (route) => route.fulfill({ contentType: 'text/css', body: '' }));
        // On a phone network the script comes later than the markup.
        await page.route('**/public_nav.js*', async (route) => { await new Promise((done) => { setTimeout(done, 400); }); await route.continue(); });
        await page.goto(`http://127.0.0.1:${slow.address().port}/e2e-public/nav/many/`, { waitUntil: 'commit' });
        await page.waitForSelector('.dlux-public-brand', { state: 'attached' });
        await page.waitForTimeout(500);
        assert.equal(await page.locator('main').count(), 0, 'the rest is still on its way');
        assert.equal((await state(page)).collapsed, viewport === PHONE);
        release();
        await page.waitForLoadState('networkidle');
        assert.deepEqual(await page.evaluate(() => [window.__moved, window.__unready]), [[], 0]);
      } finally {
        release();
        await ctx.close();
        slow.close();
      }
    });
  }

  test('a long name wraps and leaves the menu button on the screen', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('few', { viewport: DESKTOP });
    try {
      for (const name of ['The Department of Public Services and Citizen Affairs of the Northern Region', 'Donaudampfschifffahrtsgesellschaft'.repeat(3)]) {
        await page.evaluate((text) => { document.querySelector('.dlux-public-brand__name').textContent = text; }, name);
        await page.setViewportSize(PHONE);
        await frames(page);
        const now = await state(page);
        assert.equal(now.collapsed, true);
        assert.ok(now.sideways <= 0, `scrolls sideways by ${now.sideways}`);
        assert.ok(now.toggle.right <= PHONE.width && now.toggle.left >= now.name.right, 'the button keeps its place');
        assert.ok(now.name.height > 40, 'the name takes more lines');
        await page.setViewportSize(DESKTOP);
        await frames(page);
        assert.ok((await state(page)).name.height < 40, 'one line again on a wide page');
      }
      await clean();
    } finally {
      await ctx.close();
    }
  });

  for (const [why, blocked, language, width] of [
    ['without JavaScript', false, 'en', 390], ['without JavaScript', false, 'ar', 320], ['when the script does not arrive', true, 'en', 320],
  ]) test(`${why} every link shows and nothing runs over the edge (${language}, ${width}px)`, { timeout: 60000 }, async () => {
    const { ctx, page } = await visit('word', { language, javaScriptEnabled: blocked, viewport: { width, height: 780 }, blocked });
    try {
      const links = page.locator('.dlux-public-nav__links > *');
      for (let index = 0; index < await links.count(); index += 1) {
        const box = await links.nth(index).boundingBox();
        assert.ok(box && box.x >= 0 && box.x + box.width <= width, `link ${index}`);
      }
      assert.equal(await page.locator('[data-dlux-public-nav-toggle]').isVisible(), false);
    } finally {
      await ctx.close();
    }
  });

  test('a menu longer than the screen scrolls with the page, to its last link', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('long', { viewport: { width: 700, height: 360 } });
    try {
      await page.locator('[data-dlux-public-nav-toggle]').click();
      const last = page.locator('.dlux-public-nav__links a').last();
      await last.scrollIntoViewIfNeeded();
      await last.click({ trial: true });
      const open = await state(page);
      assert.ok(open.links.width <= 384 && open.links.width >= 224, 'a card from 576px');
      assert.ok(Math.abs(open.links.right - open.toggle.right) <= 1, 'under its button');
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('an item opened from the menu gives the focus back to the menu button', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('few');
    try {
      await page.locator('[data-dlux-public-nav-toggle]').click();
      // As in Safari, which gives a clicked button or link no focus.
      await page.locator('.dlux-public-nav__links a[data-dlux-public-modal]').evaluate((link) => {
        document.activeElement.blur();
        link.click();
      });
      await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
      assert.equal((await state(page)).open, false);
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('[data-dlux-public-modal-dialog]').open);
      await frames(page);
      assert.equal((await state(page)).focused, 'dlux-public-nav__toggle');
      assert.equal(new URL(page.url()).pathname, '/e2e-public/nav/few/');

      await page.setViewportSize(DESKTOP);
      await frames(page);
      const link = page.locator('.dlux-public-nav__links a[data-dlux-public-modal]');
      await link.click();
      await page.waitForSelector('[data-dlux-public-modal-dialog][open] [data-e2e-item="1"]');
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('[data-dlux-public-modal-dialog]').open);
      await frames(page);
      assert.equal((await state(page)).focused, 'Services', 'from the row it goes back to the link');
      await clean();
    } finally {
      await ctx.close();
    }
  });

  test('a header without links has no menu and loads no script for it', { timeout: 60000 }, async () => {
    const { ctx, page, clean } = await visit('none');
    try {
      assert.equal(await page.locator('.dlux-public-header').count(), 1);
      assert.equal(await page.locator('[data-dlux-public-nav], script[src*="public_nav"]').count(), 0);
      await clean();
    } finally {
      await ctx.close();
    }
  });
});
