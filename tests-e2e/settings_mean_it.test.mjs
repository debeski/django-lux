// Email switched off says what stops, stays off, and keeps its connection; a "Full" notice lists every change.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { startSmtp } from './smtp.mjs';

let server, browser, smtp;
before(async () => {
  smtp = await startSmtp();
  server = await startServer({ configured: true, relayPort: smtp.port });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); smtp?.close(); });

const MODAL = '#universalDynamicModal.show';
const SHOTS = process.env.E2E_SHOTS;

async function setLanguage(page, language) {
  await page.evaluate(async (value) => fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language: value }),
  }), language);
}

async function openEmailStep(page) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click('.dlux-system-settings-tile[data-dlux-settings-step="email"]');
  await page.waitForSelector(`${MODAL} [data-email-service-reason]`);
  await page.waitForTimeout(500);
  return page.locator(MODAL);
}

const save = async (page, modal) => {
  await modal.locator('button[type="submit"]:visible').first().click();
  await page.waitForSelector(MODAL, { state: 'detached', timeout: 15000 });
};

test('email off names what stops, and stays off until it is turned on', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    let modal = await openEmailStep(page);
    const enabled = () => modal.locator('[name="email_config_enabled"]');
    const notice = () => modal.locator('[data-email-off-notice]');
    if (!await enabled().isChecked()) await enabled().click();
    assert.equal(await notice().isVisible(), false);
    await modal.locator('label').filter({ has: page.locator('[name="email_config_transport"][value="relay"]') }).first().click();
    await modal.locator('[name="email_config_default_from_email"]').fill('sender@example.com');
    await modal.locator('[data-email-apply]').click();
    await modal.locator('[data-email-apply-result].text-success').waitFor();
    await modal.locator('[data-email-test-recipient]').fill('someone@example.com');
    await modal.locator('[data-email-send-test]').click();
    await modal.locator('[data-email-send-test-result].text-success').waitFor();

    await enabled().click();
    assert.equal(await notice().isVisible(), true);
    await save(page, modal);
    for (const language of ['en', 'ar']) {
      await setLanguage(page, language);
      modal = await openEmailStep(page);
      assert.equal(await enabled().isChecked(), false);
      assert.equal(await notice().isVisible(), true);
      assert.match(await notice().innerText(), language === 'en' ? /sends no mail at all/ : /لا يرسل هذا الموقع أي بريد/);
      assert.equal(await modal.locator('[data-email-service-reason]').innerText(), language === 'en' ? 'switched off' : 'متوقف');
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/email-off-${language}.png` });
    }
    await enabled().click();
    assert.equal(await notice().isVisible(), false);
    assert.equal(await modal.locator('[name="email_config_default_from_email"]').inputValue(), 'sender@example.com');
    await save(page, modal);
    modal = await openEmailStep(page);
    assert.equal(await enabled().isChecked(), true);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a full notice lists the old and the new value of every field', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    const item = (id, changes) => ({
      id, title: '', message: 'Updated Contract: 14 (title, state)', level: 'info', category: 'crud', action: 'update', source_model: 'Contract',
      metadata: {}, read: true, changes, origin: id === 1 ? 'Contract · Update' : '',
    });
    const changes = [
      { label: 'Title', old: 'North <b>school</b>', new: 'مدرسة الشمال' }, { label: 'State', old: '—', new: 'Signed' },
      { label: 'Notes', old: 'short', new: 'a long note '.repeat(16) },
    ];
    await page.route(/\/sys\/api\/notifications\/(\?.*)?$/, (route) => (route.request().method() === 'GET'
      ? route.fulfill({ json: { items: [item(1, changes), item(2, [])], unread_count: 0, unread_level: 'info', section_counts: {} } })
      : route.continue()));
    for (const [language, width] of [['en', 1280], ['ar', 1280], ['ar', 390]]) {
      await page.setViewportSize({ width, height: 860 });
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await setLanguage(page, language);
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      const rail = page.locator('[data-dlux-titlebar-rail-toggle]');
      if (await rail.isVisible()) await rail.click();
      await page.locator('[data-dlux-notifications-toggle]:visible').first().click();
      const box = page.locator('[data-dlux-notifications-detail-changes]');
      const open = (id) => page.locator(`[data-dlux-notification-item][data-id="${id}"]`).click();
      const line = (id) => page.locator(`[data-dlux-notification-item][data-id="${id}"] .dlux-notifications__item-meta`);
      assert.equal(await line(1).innerText(), 'Contract · Update');
      assert.equal(await line(2).count(), 0, 'a code is not printed when it has no name');
      await open(1);
      assert.equal(await page.locator('[data-dlux-notifications-detail-origin]').innerText(), 'Contract · Update');
      assert.deepEqual(await box.locator('dt').allInnerTexts(), changes.map((c) => c.label));
      assert.deepEqual(await box.locator('del').allTextContents(), changes.map((c) => c.old));
      assert.deepEqual(await box.locator('ins').allTextContents(), changes.map((c) => c.new));
      const wide = await box.evaluate((node) => node.scrollWidth - node.clientWidth);
      assert.ok(wide <= 0, `${language} ${width}: ${wide}`);
      const panel = await page.locator('[data-dlux-notifications-panel]').boundingBox();
      assert.ok(panel.width >= Math.min(355, width - 40) && panel.x >= 0 && panel.x + panel.width <= width, `${language} ${width}: ${JSON.stringify(panel)}`);
      const starts = await box.evaluate((node) => [...node.querySelectorAll('dd')].map((dd) => [...dd.children].map((value) => {
        const range = document.createRange(); range.selectNodeContents(value); const [text, own] = [range.getBoundingClientRect(), dd.getBoundingClientRect()];
        return Math.round(document.documentElement.dir === 'rtl' ? own.right - text.right : text.left - own.left);
      })));
      starts.flat().forEach((gap) => assert.ok(gap < 40, `${language} ${width}: ${JSON.stringify(starts)}`));
      if (SHOTS) { await page.waitForTimeout(500); await page.screenshot({ path: `${SHOTS}/full-${language}-${width}.png` }); }
      await page.locator('[data-dlux-notifications-back]').click();
      await open(2);
      assert.equal(await box.evaluate((node) => node.hidden), true);
    }
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
