// Backup and restore page layout.
//
// `.dlux-backup-page` is a CSS grid, so ANY element added as a direct child
// becomes a new row — plus the 1.35rem grid gap. Adding a Back link as a
// top-level wrapper did exactly that: it pushed the whole page down, overflowed
// the viewport and shoved the footer up over the content while scrolling.
//
// The lesson is structural, so the test is structural: the link belongs inside
// an existing cell. Since 1.8.3 it is the page's Ribbon action (a
// `.dlux-back-link` to Options), not a `.dlux-backup-back` element of its own. The grid also needs a layout boundary: without one, its
// overflow can make the document scroller taller while `body.scrollHeight`
// remains viewport-sized. A final wheel gesture then scrolls the whole shell.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

let server;
let browser;

before(async () => {
  server = await startServer({ configured: true });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

const BACK_LINK = '.dlux-backup-page .dlux-back-link[href$="/options/"]';

async function backupPage(dir = 'ltr') {
  const { ctx, page } = await loggedInPage(browser);
  await page.setViewportSize({ width: 1400, height: 900 });
  await page.goto(`${BASE}/sys/backup/`, { waitUntil: 'networkidle' });
  await page.evaluate((d) => document.documentElement.setAttribute('dir', d), dir);
  return { ctx, page };
}

describe('backup page layout', { concurrency: 1 }, () => {
  test('a backup from another server asks for that key, and a key typed for one is not kept for the next', async () => {
    const { ctx, page } = await backupPage();
    const useLanguage = (language) => page.evaluate(async (value) => (await fetch('/sys/api/preferences/update/', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value },
      body: JSON.stringify({ language: value, theme: 'light' }),
    })).status, language);
    try {
      const form = page.locator('#sysbackup-create-form');
      const csrf = await form.locator('[name=csrfmiddlewaretoken]').inputValue();
      const made = await (await page.request.post(`${BASE}${await form.getAttribute('data-create-url')}`, { form: {
        csrfmiddlewaretoken: csrf, backup_kind: 'full', backup_encryption: 'none', backup_scope: 'data',
      } })).json();
      assert.equal(made.status, 'completed', JSON.stringify(made));
      await page.reload({ waitUntil: 'networkidle' });
      const token = await page.locator('[data-system-backup-row]').first().getAttribute('data-backup-token');
      const download = await page.request.get(`${BASE}/sys/backup/${token}/download/`);
      assert.equal(download.status(), 200);
      const file = Buffer.from(await download.body());
      // The header is cleartext: name another server's keys in it, as its own backup would.
      const length = file.readUInt32BE(4);
      const header = JSON.parse(file.subarray(8, 8 + length).toString());
      header.keys = { dlux_key: 'd'.repeat(32), secret_key: 's'.repeat(32), locks: 'dlux_key' };
      const json = Buffer.from(JSON.stringify(header));
      const size = Buffer.alloc(4);
      size.writeUInt32BE(json.length);
      const foreign = Buffer.concat([file.subarray(0, 4), size, json, file.subarray(8 + length)]);
      for (const [name, buffer] of [['ours.dlb', file], ['theirs.dlb', foreign]]) {
        await page.setInputFiles('.dlux-backup-upload-form input[type=file]', { name, mimeType: 'application/octet-stream', buffer });
        await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.locator('.dlux-backup-upload-form [type=submit]').click()]);
      }
      const theirs = page.locator('.sysrestore-open[data-backup-other-key="true"]');
      const ours = page.locator('.sysrestore-open:not([data-backup-other-key])');
      assert.equal(await theirs.count(), 1, 'only the file with other keys is marked');
      const look = () => page.evaluate(() => ({
        open: document.getElementById('sysrestore-other-server').open,
        key: document.getElementById('sysrestore-other-key').value,
        clear: document.getElementById('sysrestore-clear-secrets').checked,
      }));
      await theirs.click();
      assert.deepEqual(await look(), { open: true, key: '', clear: false });
      await page.fill('#sysrestore-other-key', 'typed-for-theirs');
      await page.check('#sysrestore-clear-secrets');
      await ours.first().click();
      assert.deepEqual(await look(), { open: false, key: '', clear: false });

      await theirs.click();
      await page.fill('#sysrestore-password', CREDENTIALS.password);
      await page.check('#sysrestore-confirm');
      await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.locator('#sysrestore-panel [type=submit]').click()]);
      assert.match(await page.locator('body').innerText(), /locked with another DLUX_KEY/);
      assert.equal(await page.locator('[data-system-restore-row]').count(), 0, 'nothing was started');

      for (const [language, width] of [['en', 1400], ['ar', 390]]) {
        assert.equal(await useLanguage(language), 200);
        await page.setViewportSize({ width, height: 1300 });
        await page.goto(`${BASE}/sys/backup/`, { waitUntil: 'networkidle' });
        await theirs.click();
        await page.waitForTimeout(500); // the smooth scroll to the panel
        const seen = await page.evaluate(() => {
          const root = document.documentElement;
          // Each tick of the panel stands beside the first line of its label, never over or above it.
          const beside = ['sysrestore-confirm', 'sysrestore-ignore', 'sysrestore-clear-secrets'].every((id) => {
            const box = document.getElementById(id).getBoundingClientRect();
            const text = document.createRange();
            text.selectNodeContents(document.querySelector(`label[for=${id}]`));
            const line = text.getClientRects()[0];
            const apart = root.dir === 'rtl' ? line.right <= box.left + 1 : line.left >= box.right - 1;
            return apart && line.top < box.bottom && line.bottom > box.top;
          });
          return { dir: root.dir, beside, wide: root.scrollWidth > root.clientWidth };
        });
        assert.deepEqual(seen, { dir: language === 'ar' ? 'rtl' : 'ltr', beside: true, wide: false }, language);
        if (process.env.DLUX_E2E_SHOTS) {
          await page.locator('#sysrestore-panel').screenshot({ path: `${process.env.DLUX_E2E_SHOTS}/restore-other-key-${language}-${width}.png` });
        }
      }
    } finally {
      await useLanguage('en').catch(() => {});
      await ctx.close();
    }
  });

  test('manual parent selection refreshes and continues the chosen chain', async () => {
    const { ctx, page } = await backupPage();
    try {
      const url = await page.locator('#sysbackup-create-form').getAttribute('data-create-url');
      const csrf = await page.locator('#sysbackup-create-form [name=csrfmiddlewaretoken]').inputValue();
      const full = async (scope) => {
        const response = await page.request.post(`${BASE}${url}`, { form: {
          csrfmiddlewaretoken: csrf, backup_kind: 'full', backup_encryption: 'none', backup_scope: scope,
        } });
        assert.equal(response.status(), 200, await response.text());
        const result = await response.json();
        assert.equal(result.status, 'completed', JSON.stringify(result));
        return result;
      };
      const first = await full('data');
      await full('full');
      await page.reload({ waitUntil: 'networkidle' });
      const createLabel = () => page.locator('#sysbackup-create-btn [data-sysbackup-create-label]').textContent();
      assert.equal(await createLabel(), 'Create Full Backup');
      await page.locator('#sysbackup-kind').selectOption('incremental');
      assert.equal(await page.locator('#sysbackup-parent-field').isVisible(), true);
      assert.equal(await createLabel(), 'Create Incremental Backup');
      const refresh = page.waitForResponse((response) =>
        response.url().includes('backup_parent=' + first.token));
      await page.locator('#sysbackup-parent').selectOption(first.token);
      assert.equal((await (await refresh).json()).chain.available, true);
      await page.waitForFunction(() => !document.getElementById('sysbackup-create-btn').disabled);
      assert.equal(await page.locator('#sysbackup-parent').inputValue(), first.token);
      const submitted = page.waitForResponse((response) => response.url() === `${BASE}${url}` &&
        response.request().method() === 'POST');
      await page.locator('#sysbackup-create-btn').click();
      const response = await submitted;
      assert.equal(response.status(), 200, await response.text());
      assert.equal((await response.json()).status, 'completed');
      await page.waitForFunction((token) =>
        document.querySelector('#sysbackup-parent option:checked')?.value === token &&
        document.getElementById('sysbackup-create-btn').disabled, first.token);
    } finally { await ctx.close(); }
  });

  for (const dir of ['ltr', 'rtl']) {
    for (const width of [1400, 390]) {
      test(`Details closes above its backdrop at ${width}px in ${dir}`, async () => {
        const { ctx, page } = await backupPage(dir);
        try {
          await page.setViewportSize({ width, height: 900 });
          await page.evaluate(() => bootstrap.Modal.getOrCreateInstance(
            document.getElementById('sysbackup-details-modal'),
          ).show());
          const close = page.locator('#sysbackup-details-modal .btn-close');
          await close.click();
          await page.waitForFunction(() => !document.querySelector('.modal-backdrop'));
          assert.equal(await page.locator('#sysbackup-details-modal').isVisible(), false);
        } finally { await ctx.close(); }
      });
    }
  }

  test('the Back link lives inside an existing grid cell', async () => {
    // The regression, stated exactly. Checking the link's own parent is not
    // enough — wrapping it in a div moves it one level down while still adding
    // a grid row. What matters is that it sits inside the Ribbon cell.
    const { ctx, page } = await backupPage();
    try {
      const placement = await page.evaluate((selector) => {
        const link = document.querySelector(selector);
        const grid = document.querySelector('.dlux-backup-page');
        if (!link || !grid) return { missing: true };
        // Which direct child of the grid contains it?
        const cell = [...grid.children].find((child) => child.contains(link));
        return {
          insideRibbon: !!link.closest('.dlux-ribbon-header'),
          cellIsRibbon: !!cell && cell.classList.contains('dlux-ribbon-header'),
          gridRows: grid.children.length,
        };
      }, BACK_LINK);
      assert.equal(placement.missing, undefined, 'the Back link is not on the page');
      assert.equal(placement.insideRibbon, true, 'the Back link is outside the Ribbon');
      assert.equal(
        placement.cellIsRibbon, true,
        'the Back link introduced its own grid row instead of using the Ribbon cell',
      );
    } finally { await ctx.close(); }
  });

  test('the inner page scroll never escapes to the document shell', async () => {
    const { ctx, page } = await backupPage();
    try {
      const size = await page.evaluate(() => {
        const main = document.querySelector('#mainContent');
        const root = document.scrollingElement;
        main.scrollTop = main.scrollHeight;
        return {
          documentOverflow: root.scrollHeight - root.clientHeight,
          mainAtEnd: main.scrollTop === main.scrollHeight - main.clientHeight,
        };
      });
      assert.ok(
        size.documentOverflow <= 1,
        `the document gained ${size.documentOverflow}px of scroll range outside #mainContent`,
      );
      assert.equal(size.mainAtEnd, true, 'the backup page did not scroll to its inner end');

      await page.mouse.move(1000, 700);
      await page.mouse.wheel(0, 1600);
      await page.waitForTimeout(50);
      const afterWheel = await page.evaluate(() => {
        const sidebar = document.querySelector('.sidebar');
        return {
          documentTop: document.scrollingElement.scrollTop,
          sidebarTop: sidebar?.getBoundingClientRect().top,
          titlebarBottom: document.querySelector('.titlebar').getBoundingClientRect().bottom,
        };
      });
      assert.equal(afterWheel.documentTop, 0, 'a final wheel gesture scrolled the document shell');
      assert.ok(
        Math.abs(afterWheel.sidebarTop - afterWheel.titlebarBottom) <= 1,
        'the sidebar moved away from the titlebar after the inner pane ended',
      );
    } finally { await ctx.close(); }
  });

  for (const dir of ['ltr', 'rtl']) {
    test(`the Back link sits at the inline end in ${dir}`, async () => {
      const { ctx, page } = await backupPage(dir);
      try {
        const side = await page.evaluate((selector) => {
          const box = document.querySelector(selector).getBoundingClientRect();
          return (box.left + box.width / 2) < window.innerWidth / 2 ? 'left' : 'right';
        }, BACK_LINK);
        assert.equal(side, dir === 'rtl' ? 'left' : 'right', `wrong side in ${dir}`);
      } finally { await ctx.close(); }
    });
  }

  // The grid had no column template, so its one implicit track grew to the
  // widest child's min-content — the history tables, wider than the page once
  // the sidebar took its share. The page then hung off its start edge (found on
  // testbed-dlux in Arabic with the sidebar open). The tables already scroll in
  // their own `.dlux-table-scroll`; the track must never outgrow the page.
  for (const dir of ['ltr', 'rtl']) {
    for (const width of [1024, 800, 576]) {
      test(`no section hangs outside the page at ${width}px in ${dir}`, async () => {
        const { ctx, page } = await loggedInPage(browser);
        try {
          await page.setViewportSize({ width, height: 900 });
          await page.goto(`${BASE}/sys/backup/`, { waitUntil: 'networkidle' });
          await page.evaluate((d) => document.documentElement.setAttribute('dir', d), dir);
          const outside = await page.evaluate(() => {
            // This server has no backups, so its tables are short. Give one the
            // width a real history reaches (testbed: ~1070px of rows).
            document.querySelector('.dlux-backup-page .dlux-table-scroll table').style.minWidth = '1400px';
            const grid = document.querySelector('.dlux-backup-page');
            const box = grid.getBoundingClientRect();
            // A Bootstrap `.row` and its columns' gutter padding hang out by half
            // a gutter on purpose; the cards inside the columns must stay inside.
            return [...grid.children]
              .flatMap((child) => (child.classList.contains('row')
                ? [...child.children].flatMap((col) => [...col.children])
                : [child]))
              .filter((child) => child.getBoundingClientRect().width > 0)
              .map((child) => ({ name: String(child.className).slice(0, 40), r: child.getBoundingClientRect() }))
              .filter(({ r }) => r.left < box.left - 1 || r.right > box.right + 1)
              .map(({ name, r }) => `${name} [${Math.round(r.left)}, ${Math.round(r.right)}] in [${Math.round(box.left)}, ${Math.round(box.right)}]`);
          });
          assert.deepEqual(outside, [], 'sections stick out of the page');
        } finally { await ctx.close(); }
      });
    }
  }

  // Sticky headers (a per-user layout option, on by default) set `overflow:
  // visible` on every table shell and scroller above 992px so the header can pin
  // to the page — and a history table wider than its card then painted straight
  // out of it (found on testbed-dlux below ~1480px). On this page the tables
  // scroll inside their cards and the header sticks to the table's own pane.
  for (const width of [1024, 1200]) {
    test(`with sticky headers a wide history table stays in its card at ${width}px`, async () => {
      const { ctx, page } = await loggedInPage(browser);
      try {
        await page.setViewportSize({ width, height: 900 });
        await page.goto(`${BASE}/sys/backup/`, { waitUntil: 'networkidle' });
        const result = await page.evaluate(async () => {
          document.body.dataset.dluxStickyHeader = 'on';
          document.documentElement.setAttribute('dir', 'rtl');
          const card = document.querySelector('.dlux-backup-page .dlux-backup-card');
          const scroller = card.querySelector('.dlux-table-scroll');
          const table = scroller.querySelector('table');
          table.style.minWidth = '1600px';
          const body = table.tBodies[0] || table.createTBody();
          for (let i = 0; i < 40; i += 1) body.insertRow().insertCell().textContent = `row ${i}`;
          await new Promise((resolve) => requestAnimationFrame(resolve));
          const c = card.getBoundingClientRect();
          const s = scroller.getBoundingClientRect();
          const style = getComputedStyle(scroller);
          scroller.scrollTop = 400;
          await new Promise((resolve) => requestAnimationFrame(resolve));
          const th = table.querySelector('thead th').getBoundingClientRect();
          return {
            overflowX: style.overflowX,
            scrollsSideways: scroller.scrollWidth > scroller.clientWidth,
            insideCard: s.left >= c.left - 1 && s.right <= c.right + 1,
            headerPinnedToPane: Math.abs(th.top - scroller.getBoundingClientRect().top) <= 2,
          };
        });
        assert.notEqual(result.overflowX, 'visible', 'the scroller lets the table paint outside the card');
        assert.equal(result.scrollsSideways, true);
        assert.equal(result.insideCard, true, 'the scroller left the card');
        assert.equal(result.headerPinnedToPane, true, 'the sticky header does not pin to the table pane');
      } finally { await ctx.close(); }
    });
  }
});
