// OCR's options wait on Enable OCR, like every other dependent section: greyed
// out with the shared tooltip naming the switch while it is off, live again as
// soon as it is on. The password and the Operations panel stay usable.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));

let server, browser;
before(async () => {
  server = await startServer();
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

// The weather widget keeps asking for an answer, so a page showing it never goes idle.
async function openExtras({ arabic = false, waitUntil = 'networkidle' } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (message) => {
    // The live preview refuses a wrong address while the test types it, if it gets to ask before the save.
    const refusedPreview = message.location().url.includes('/sys/settings/preview/') && message.text().includes('status of 400');
    if (message.type() === 'error' && !refusedPreview) errors.push(`console: ${message.text()}`);
  });
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('[name="username"]', CREDENTIALS.username);
  await page.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([page.waitForURL((url) => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
  await page.goto(`${BASE}/sys/options/`, { waitUntil });
  if (arabic) {
    const status = await page.evaluate(async () => {
      const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
      const response = await fetch('/sys/api/preferences/update/', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify({ language: 'ar' }),
      });
      return response.status;
    });
    assert.equal(status, 200);
    await page.goto(`${BASE}/sys/options/`, { waitUntil });
  }
  await page.locator('[data-dlux-settings-step="extras"]').click();
  await page.locator('[data-ocr-dependent]').waitFor({ state: 'visible' });
  return { ctx, page, errors };
}

function state(page) {
  return page.evaluate(() => {
    const dependent = document.querySelector('[data-ocr-dependent]');
    const controls = [...dependent.querySelectorAll('input, select, textarea, button')].filter((c) => c.type !== 'hidden');
    const label = document.querySelector('[data-dlux-settings-toggle-field="ocr_enabled"] .dlux-settings-toggle-field__label');
    return {
      greyed: dependent.classList.contains('is-disabled'),
      disabled: controls.filter((c) => c.disabled).length,
      total: controls.length,
      tooltip: dependent.getAttribute('data-dlux-tooltip') || '',
      switchName: label ? label.textContent.trim() : '',
      password: document.querySelector('[name="ocr_current_password"]').disabled,
    };
  });
}

test('OCR options are greyed out with a tooltip until Enable OCR is on', async () => {
  const { ctx, page, errors } = await openExtras();
  try {
    const off = await state(page);
    assert.equal(off.greyed, true);
    assert.equal(off.disabled, off.total, JSON.stringify(off));
    assert.ok(off.total >= 10, JSON.stringify(off));
    assert.ok(off.switchName && off.tooltip.includes(off.switchName), JSON.stringify(off));
    assert.equal(off.password, false, 'the password stays usable');
    await page.locator('[data-ocr-dependent]').scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SHOTS}ocr-settings-off.png` });

    const enable = page.locator('[name="ocr_enabled"]');
    await enable.check({ force: true });
    const on = await state(page);
    assert.equal(on.greyed, false);
    assert.equal(on.disabled, 0, JSON.stringify(on));
    assert.equal(on.tooltip, '');
    await page.screenshot({ path: `${SHOTS}ocr-settings-on.png` });

    await enable.uncheck({ force: true });
    const again = await state(page);
    assert.equal(again.greyed, true);
    assert.equal(again.disabled, again.total);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('Arabic: the tooltip names the Arabic switch', async () => {
  const { ctx, page, errors } = await openExtras({ arabic: true });
  try {
    const off = await state(page);
    assert.equal(off.greyed, true);
    assert.ok(off.switchName && off.tooltip.includes(off.switchName), JSON.stringify(off));
    const toggle = page.locator('[data-ocr-dependent] [data-dlux-settings-toggle-field="ocr_auto_on_save"]');
    await toggle.scrollIntoViewIfNeeded();
    await toggle.hover();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${SHOTS}ocr-settings-off-ar-tooltip.png` });
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('without the OCR engine the options are disabled and the service address stays usable', async () => {
  await server.stop();
  server = await startServer({ ocrEngine: false });
  const { ctx, page, errors } = await openExtras();
  try {
    const locked = await state(page);
    assert.equal(locked.greyed, true);
    assert.equal(locked.disabled, locked.total, JSON.stringify(locked));
    assert.ok(locked.total >= 9, JSON.stringify(locked));
    assert.ok(locked.tooltip.includes('django-lux[ocr]'), locked.tooltip);
    assert.equal(await page.locator('[name="ocr_enabled"]').isDisabled(), true);
    const address = page.locator('[name="ocr_service_url"]');
    assert.equal(await address.isEnabled(), true);
    await address.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SHOTS}ocr-settings-no-engine.png` });

    // An engine at another address unlocks the switch once it is saved.
    await address.fill('http://ocr-elsewhere:8080');
    const saved = page.waitForResponse((response) => response.request().method() === 'POST'
      && new URL(response.url()).pathname.includes('/sys/modals/manager/'));
    await page.locator('#universalDynamicModal .dlux-btn-submit').click();
    assert.equal((await saved).status(), 200);
  } finally { await ctx.close(); }

  const again = await openExtras();
  try {
    assert.equal(await again.page.locator('[name="ocr_service_url"]').inputValue(), 'http://ocr-elsewhere:8080');
    const enable = again.page.locator('[name="ocr_enabled"]');
    assert.equal(await enable.isEnabled(), true);
    await enable.check({ force: true });
    assert.equal((await state(again.page)).disabled, 0);
    assert.deepEqual([...errors, ...again.errors], []);
  } finally { await again.ctx.close(); }
});

test('a refused save keeps the greyed options, and a wrong address is corrected with OCR off', async () => {
  await server.stop();
  server = await startServer({ ocrEngine: false, weather: true });
  const errors = [];
  const shown = (page) => page.evaluate(() => {
    const value = (name) => {
      const controls = [...document.querySelectorAll(`#universalDynamicModal [name="${name}"]`)];
      const picked = controls.filter((c) => !['checkbox', 'radio'].includes(c.type) || c.checked);
      return picked.map((c) => c.value).join(',');
    };
    return Object.fromEntries(['ocr_auto_on_save', 'ocr_search', 'ocr_mode', 'ocr_threads', 'ocr_timeout',
      'weather_units', 'weather_placement', 'weather_locations'].map((name) => [name, value(name)]));
  });
  const save = async (page, address) => {
    await page.locator('[name="ocr_service_url"]').fill(address);
    const answer = page.waitForResponse((response) => response.request().method() === 'POST'
      && new URL(response.url()).pathname.includes('/sys/modals/manager/'));
    await page.locator('#universalDynamicModal .dlux-btn-submit').click();
    // An accepted save reloads the page; the next openExtras() reads what was stored.
    assert.equal((await answer).status(), 200);
  };

  const first = await openExtras({ waitUntil: 'load' });
  let stored;
  try {
    await first.page.locator('[name="weather_enabled"]').uncheck({ force: true });
    stored = await shown(first.page);
    assert.ok(stored.ocr_search && stored.ocr_threads && stored.weather_locations.includes('Tripoli'), JSON.stringify(stored));

    await save(first.page, 'http://public.example.com');
    await first.page.locator('.invalid-feedback', { hasText: /internal service name/i }).waitFor({ state: 'visible' });
    assert.deepEqual(await shown(first.page), stored, 'greyed options keep their stored values');
    await first.page.locator('[name="ocr_service_url"]').scrollIntoViewIfNeeded();
    await first.page.screenshot({ path: `${SHOTS}ocr-settings-refused.png` });

    // Switching a section on after the refusal stores what it shows.
    await first.page.locator('[name="weather_enabled"]').check({ force: true });
    await save(first.page, 'http://ocr-typo:8080');
    errors.push(...first.errors);
  } finally { await first.ctx.close(); }

  const second = await openExtras({ waitUntil: 'load' });
  try {
    assert.deepEqual(await shown(second.page), stored);
    assert.equal(await second.page.locator('[name="ocr_enabled"]').isChecked(), false);
    const address = second.page.locator('[name="ocr_service_url"]');
    assert.equal(await address.inputValue(), 'http://ocr-typo:8080');
    assert.equal(await address.isEnabled(), true, 'the address does not wait on Enable OCR');
    await save(second.page, 'http://ocr:8080');
    errors.push(...second.errors);
  } finally { await second.ctx.close(); }

  const third = await openExtras({ waitUntil: 'load' });
  try {
    assert.equal(await third.page.locator('[name="ocr_service_url"]').inputValue(), 'http://ocr:8080');
    assert.equal(await third.page.locator('[name="ocr_enabled"]').isDisabled(), true);
    // The weather widget has no relay behind it here and answers 503.
    assert.deepEqual([...errors, ...third.errors].filter((error) => !error.includes('status of 503')), []);
  } finally { await third.ctx.close(); }
});
