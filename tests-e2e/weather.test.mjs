import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

// Beside this file, whichever directory the suite runs from.
const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));

let server, browser;
before(async () => {
  server = await startServer({ weather: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function pageWithWeather(width = 1440) {
  // Fixtures stop all external calls. The Django form, templates and JS are real.
  const ctx = await browser.newContext({ viewport: { width, height: 900 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  page.setDefaultNavigationTimeout(15000);
  const errors = [];
  page.on('pageerror', error => errors.push(String(error)));
  let calls = 0;
  await page.route('**/sys/api/weather/?*', route => {
    calls++;
    return route.fulfill({ json: { temperature: 28, feels_like: 30, unit: '°C', icon: 'sun', description: 'clear sky',
      location: 'Tripoli, LY', location_id: '32.88720,13.19130', observed_at: 1790683200, stale: false } });
  });
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('[name="username"]', 'visual');
  await page.fill('[name="password"]', 'visual-harness-pw');
  await Promise.all([page.waitForURL(url => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
  return { ctx, page, errors, calls: () => calls };
}

for (const width of [1440, 390]) {
  test(`floating and dashboard share a request, fit ${width}px, and close on Escape`, async () => {
    const { ctx, page, errors, calls } = await pageWithWeather(width);
    try {
      const before = calls();
      await page.goto(`${BASE}/weather-dashboard/`, { waitUntil: 'networkidle' });
      assert.equal(await page.locator('[data-weather-widget]').count(), 2);
      assert.equal(calls() - before, 1);
      assert.equal(await page.locator('.dlux-weather--card [data-weather-temperature]').innerText(), '28°C');
      const trigger = page.locator('.dlux-weather--floating [data-weather-toggle]');
      await trigger.click();
      assert.equal(await trigger.getAttribute('aria-expanded'), 'true');
      const box = await page.locator('.dlux-weather--floating [data-weather-panel]').boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= width, JSON.stringify(box));
      await page.keyboard.press('Escape');
      assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await page.screenshot({ path: `${SHOTS}weather-${width}.png`, fullPage: true });
      await page.evaluate(() => { document.documentElement.dir = 'rtl'; });
      const floating = await page.locator('.dlux-weather--floating').boundingBox();
      assert.ok(floating.x < width / 2, 'RTL end floats on the left');
      await trigger.click();
      const rtlBox = await page.locator('.dlux-weather--floating [data-weather-panel]').boundingBox();
      assert.ok(rtlBox.x >= 0 && rtlBox.x + rtlBox.width <= width);
      await page.screenshot({ path: `${SHOTS}weather-${width}-rtl.png`, fullPage: true });
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}

test('the floating bubble drags, snaps to a side and remembers where it was left', async () => {
  const { ctx, page, errors } = await pageWithWeather(1440);
  try {
    const saves = [];
    page.on('request', (request) => {
      if (request.method() === 'POST' && request.url().includes('/sys/api/preferences/update/')) saves.push(request.postData());
    });
    await page.goto(`${BASE}/weather-dashboard/`, { waitUntil: 'networkidle' });
    const bubble = page.locator('.dlux-weather--floating [data-weather-toggle]');
    const from = await bubble.boundingBox();
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    await page.mouse.move(300, 400, { steps: 8 });
    await page.mouse.up();
    await page.waitForTimeout(300);
    const snapped = await page.locator('.dlux-weather--floating').boundingBox();
    assert.ok(snapped.x <= 20, `snapped to the left edge: ${JSON.stringify(snapped)}`);
    assert.equal(await bubble.getAttribute('aria-expanded'), 'false', 'a drag does not open the panel');
    assert.ok(saves.some((body) => body && body.includes('weather_float_position')), 'the position is saved');
    await page.reload({ waitUntil: 'networkidle' });
    const again = await page.locator('.dlux-weather--floating').boundingBox();
    assert.ok(again.x <= 20 && Math.abs(again.y - snapped.y) < 30, `kept after reload: ${JSON.stringify(again)}`);
    await bubble.click();
    const panel = await page.locator('.dlux-weather--floating [data-weather-panel]').boundingBox();
    assert.ok(panel.x >= 0 && panel.x + panel.width <= 1440, `the panel opens away from the edge: ${JSON.stringify(panel)}`);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('Extra Features uses disabled tooltips, location search and the real save path', async () => {
  const { ctx, page, errors } = await pageWithWeather();
  try {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    const tile = page.locator('[data-dlux-settings-step="extras"]');
    await tile.click();
    const root = page.locator('[data-weather-settings]');
    await root.waitFor({ state: 'visible' });
    const toggle = root.locator('[name="weather_enabled"]');
    await toggle.uncheck({ force: true });
    assert.equal(await root.locator('[name="weather_api_key"]').isDisabled(), true);
    assert.ok(await root.locator('[data-weather-dependent]').getAttribute('data-dlux-tooltip'));
    await toggle.check({ force: true });
    assert.equal(await root.locator('[name="weather_api_key"]').isDisabled(), false);
    // Switching weather on must un-grey the choice tiles, not only the section:
    // server-disabled choices kept their tiles at 0.62 opacity.
    assert.equal(await root.locator('[name="weather_placement"][value="user_hub"]').evaluate(input =>
      getComputedStyle(input.closest('.dlux-choice-option').querySelector('.dlux-choice-option__surface')).opacity), '1');
    await root.locator('[name="weather_placement"][value="titlebar"]').check({ force: true });
    assert.equal(await root.locator('[name="weather_corner"]').first().isDisabled(), true);
    // The worker answers later: web hands back a token, the page polls it.
    await page.route('**/sys/api/weather/locations/', route => route.fulfill({ status: 202, json: {
      status: 'pending', token: 'e2e-search', result_url: '/sys/api/weather/locations/e2e-search/',
    } }));
    let polls = 0;
    await page.route('**/sys/api/weather/locations/e2e-search/', route => {
      polls += 1;
      return polls < 2
        ? route.fulfill({ status: 202, json: { status: 'pending' } })
        : route.fulfill({ json: { locations: [{ id: '32.11670,20.06670', name: 'Benghazi, LY', lat: 32.1167, lon: 20.0667 }] } });
    });
    await root.locator('[data-weather-query]').fill('Benghazi');
    await root.locator('[data-weather-search]').click();
    // Dlux builder parts: rows are `dlux-builder-item`, actions live on the
    // inspector shell's action row, and the selected location renames in its panel.
    const result = root.locator('[data-weather-results] .dlux-builder-item');
    await result.click();
    assert.equal(polls, 2);
    assert.equal(await root.locator('[data-weather-inspector-shell].dlux-inspector-shell').count(), 1);
    await root.locator('[data-inspector-action="weather-add"]').click();
    assert.match(await root.locator('[data-weather-chosen]').innerText(), /Benghazi, LY/);
    const rename = root.locator('[data-inspector-field="weather-display-name"] input');
    await rename.fill('Benghazi');
    await rename.press('Tab');
    await root.locator('[data-inspector-action="weather-default"]').click();
    assert.match(await root.locator('[data-weather-chosen] .dlux-builder-item', { hasText: 'Benghazi' }).innerText(), /Default/);
    await root.locator('[name="weather_placement"][value="embed"]').check({ force: true });
    const navigation = page.waitForNavigation({ waitUntil: 'networkidle' });
    const responsePromise = page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes('/sys/settings/step/'));
    await page.locator('.modal.show button[type="submit"]').last().click();
    const response = await responsePromise;
    assert.equal(response.status(), 200);
    await navigation;
    await page.goto(`${BASE}/weather-dashboard/`, { waitUntil: 'networkidle' });
    assert.equal(await page.locator('[data-weather-widget]').count(), 1, 'embed-only removes floating chrome');
    // The location picker is a Dlux selector: one radio per location.
    assert.equal(await page.locator('[data-weather-select] [data-dlux-selector] input[type="radio"]').count(), 2);
    assert.equal((await page.locator('[data-weather-select] [data-dlux-selector-option]:has(input:checked)').innerText()).trim(), 'Benghazi',
      'the rename and the new default were saved');
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('titlebar and user hub placements open inside the mobile viewport', async () => {
  const { ctx, page, errors } = await pageWithWeather(390);
  try {
    for (const placement of ['titlebar', 'user_hub']) {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await page.locator('[data-dlux-settings-step="extras"]').click();
      const root = page.locator('[data-weather-settings]');
      await root.waitFor({ state: 'visible' });
      await root.locator(`[name="weather_placement"][value="${placement}"]`).check({ force: true });
      const navigation = page.waitForNavigation({ waitUntil: 'networkidle' });
      await page.locator('.modal.show button[type="submit"]').last().click();
      await navigation;
      await page.goto(`${BASE}/weather-dashboard/`, { waitUntil: 'networkidle' });
      const host = placement === 'titlebar' ? ':is(.titlebar, .dlux-titlebar-rail)' : '#dlux-user-dropdown-card';
      if (placement === 'titlebar' && await page.locator('.dlux-titlebar-rail [data-weather-toggle]').count()) {
        await page.locator('[data-dlux-titlebar-rail-toggle]').click();
      }
      if (placement === 'user_hub') await page.locator('#dlux-user-dropdown-trigger').click();
      const trigger = page.locator(`${host} [data-weather-toggle]`);
      assert.ok(await trigger.count(), JSON.stringify(await page.locator('[data-weather-widget]').evaluateAll(nodes => nodes.map(node => ({ parent: node.parentElement.className, html: node.outerHTML.slice(0, 350) })))));
      await trigger.click();
      const box = await page.locator(`${host} [data-weather-panel]`).boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= 390 && box.y >= 0 && box.y + box.height <= 900, JSON.stringify(box));
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await page.screenshot({ path: `${SHOTS}weather-${placement}-390.png`, fullPage: true });
    }
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});
