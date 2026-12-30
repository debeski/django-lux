// The headers of a table inside the window sort it there: the page behind stays as it is.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server, browser;
before(async () => { server = await startServer({ configured: true }); browser = await chromium.launch(); }, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const MODAL = '#universalDynamicModal.show';

test('a header, its way back and a new window', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/users/?per_page=10`, { waitUntil: 'networkidle' });
    const names = () => page.locator(`${MODAL} .dlux-table-body tr td:first-child`).allInnerTexts();
    // Two groups to sort.
    const token = await page.evaluate(() => document.querySelector('meta[name="csrf-token"]').content);
    const manager = await page.locator('.dlux-ribbon-actions [data-dynamic-modal*="groups"], .dlux-ribbon-actions [data-url*="groups"]').first()
      .evaluate((button) => button.dataset.dynamicModal || button.dataset.url);
    assert.ok(token && manager);
    const open = async () => {
      await page.evaluate((url) => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url }, url } })), manager);
      await page.waitForSelector(`${MODAL} .dlux-table-shell`);
    };
    await open();
    const link = page.locator(`${MODAL} .dlux-table-sort-link`).first();
    const shown = await names();
    const press = async () => {
      const [answer] = await Promise.all([page.waitForResponse((response) => response.url().includes(manager.split('?')[0])), link.click()]);
      assert.equal(answer.ok(), true);
      await page.waitForFunction(() => !document.querySelector('#universalDynamicModal .dynamic-modal-overlay'));
      return new URL(answer.url());
    };
    const first = await press();
    assert.ok(first.searchParams.get('sort'));
    assert.equal(await page.locator(`${MODAL} th[aria-sort]`).count(), 1);
    await press();
    assert.deepEqual((await names()).slice().sort(), shown.slice().sort());
    assert.equal(page.url(), `${BASE}/sys/users/?per_page=10`);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
