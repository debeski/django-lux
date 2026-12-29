// The status line of the Email step tells the truth after a test email, without
// opening the step again. The relay has no login for its provider, so only a
// passed test makes it ready, and a refused one takes that back.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { startSmtp } from './smtp.mjs';

let server;
let browser;
let smtp;

before(async () => {
  smtp = await startSmtp();
  server = await startServer({ configured: true, relayPort: smtp.port });
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
  if (smtp) smtp.close();
});

const MODAL = '#universalDynamicModal.show';

async function openEmailStep(page) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click('.dlux-system-settings-tile[data-dlux-settings-step="email"]');
  await page.waitForSelector(`${MODAL} [data-email-service-reason]`);
  await page.waitForTimeout(500);
}

const statusLine = async (page) => (await page.locator(`${MODAL} [data-email-service-reason]`).innerText()).trim();

async function choose(page, name, value) {
  await page.locator(`${MODAL} label`).filter({ has: page.locator(`[name="${name}"][value="${value}"]`) }).first().click();
}

/** Send a test email the server accepts or refuses, and read the line right after. */
async function sendTest(page, { refuse }) {
  smtp.refuse = refuse;
  const modal = page.locator(MODAL);
  await modal.locator('[data-email-test-recipient]').fill('someone@example.com');
  await modal.locator('[data-email-send-test]').click();
  await modal.locator(`[data-email-send-test-result].${refuse ? 'text-danger' : 'text-success'}`).waitFor();
  return statusLine(page);
}

async function setLanguage(page, language) {
  const status = await page.evaluate(async (value) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language: value }),
  })).status, language);
  assert.equal(status, 200);
}

test('a test email refreshes the status line, passed or refused', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await openEmailStep(page);
    const modal = page.locator(MODAL);
    await modal.locator('[name="email_config_enabled"]').setChecked(true);
    await choose(page, 'email_config_transport', 'relay');
    await choose(page, 'email_config_secret_storage', 'env');
    await modal.locator('[name="email_config_default_from_email"]').fill('sender@example.com');
    await modal.locator('[data-email-apply]').click();
    await modal.locator('[data-email-apply-result].text-success').waitFor();

    const lines = {};
    for (const language of ['en', 'ar']) {
      await setLanguage(page, language);
      await openEmailStep(page);
      const ready = await sendTest(page, { refuse: false });
      await openEmailStep(page);
      assert.equal(await statusLine(page), ready, `${language}: the reopened step says the same`);
      const refused = await sendTest(page, { refuse: true });
      await openEmailStep(page);
      assert.equal(await statusLine(page), refused, `${language}: the reopened step says the same`);
      assert.notEqual(ready, refused, language);
      lines[language] = { ready, refused };
    }
    assert.equal(lines.en.ready, 'ready, through the internal relay');
    assert.match(lines.en.refused, /^the internal relay has no login for the mail provider/);
    assert.notEqual(lines.ar.ready, lines.en.ready);
    assert.notEqual(lines.ar.refused, lines.en.refused);
    assert.equal(smtp.received.length, 2);
    // Chromium logs the refused test's 502 answer; nothing else may appear.
    assert.deepEqual(errors.filter((line) => !line.includes('502')), []);
  } finally {
    await ctx.close();
  }
});
