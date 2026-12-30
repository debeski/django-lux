// The chosen places of the weather settings (dlux/weather/js/settings.js) put in order: a real
// mouse, an emulated finger, the keyboard and the buttons of the inspector, in English and
// Arabic, light and dark, at desktop and phone width; read back from the hidden field and a save.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { centre, CLEAN, drag, finger, hold, nothingLeft, phoneOf, prefer, said } from './drag.mjs';

const PLACES = ['Tripoli', 'Benghazi', 'Sabha', 'Misrata'].map((name, at) => ({
  id: `3${at}.00000,1${at}.00000`, name, lat: 30 + at, lon: 10 + at,
}));

let server;
let browser;
let ctx;
let page;
let errors;

/** The widget of the page would ask for a reading again and again. */
const noWeather = (context) => context.route('**/sys/api/weather/?*', (route) => route.fulfill({ json: {
  temperature: 28, feels_like: 30, unit: '°C', icon: 'sun', description: 'clear sky', location: 'Tripoli',
  location_id: '32.88720,13.19130', observed_at: 1790683200, stale: false,
} }));

before(async () => {
  server = await startServer({ configured: true, weather: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await noWeather(ctx);
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const SHOTS = process.env.E2E_SHOTS;
const shoot = (on, name) => (SHOTS ? on.screenshot({ path: `${SHOTS}/${name}.png` }) : null);
const MODAL = '#universalDynamicModal';
const ROWS = `${MODAL} [data-weather-chosen] [data-weather-location-id]`;

const field = (name, on = page) => on.locator(`${MODAL} [name="weather_${name}"]`);
const stored = async (on = page) => JSON.parse(await field('locations', on).inputValue());
const names = async (on = page) => (await stored(on)).map((place) => place.name);
const shown = (on = page) => on.$$eval(`${ROWS} .dlux-builder-item-label`, (all) => all.map((label) => label.textContent));
const row = (name, on = page) => on.locator(ROWS, { hasText: name });
const action = (id, on = page) => on.locator(`${MODAL} [data-weather-inspector-shell] [data-inspector-action="weather-${id}"]`);
const focused = () => page.evaluate(() => document.activeElement.querySelector('.dlux-builder-item-label')?.textContent);

async function openStep(on = page, places = PLACES) {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.locator('[data-dlux-settings-step="extras"]').click();
  await on.locator(`${MODAL} [data-weather-settings]`).waitFor({ state: 'visible' });
  await field('enabled', on).check({ force: true });
  if (places) {
    // As an imported settings file does it.
    await field('locations', on).evaluate((input, value) => {
      input.value = JSON.stringify(value);
      input.form.querySelector('[name="weather_default_location"]').value = value[1].id;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    }, places);
  }
  await on.waitForSelector(`${ROWS}.dlux-sortable-whole`);
  await on.locator(ROWS).first().evaluate((one) => one.scrollIntoView({ block: 'center' }));
  await on.waitForTimeout(400);
}

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  const rtl = language === 'ar';

  test(`mouse, keys and the up and down buttons (${language}, ${theme})`, async () => {
    await page.setViewportSize({ width: 1300, height: 900 });
    assert.equal(await prefer(page, { language, theme }), 200);
    await openStep();
    await hold(page, row('Tripoli'), row('Sabha'), [0.5, 0.8]);
    await shoot(page, `weather-places-${language}-${theme}-drag`);
    await page.keyboard.press('Escape');
    await page.mouse.up();
    assert.deepEqual(await names(), ['Tripoli', 'Benghazi', 'Sabha', 'Misrata']);
    assert.equal(await page.locator(`${MODAL}.show`).count(), 1);
    assert.equal(await page.locator(`${ROWS}.is-active`).count(), 0, 'a drag selects nothing');

    await drag(page, row('Tripoli'), row('Sabha'), [0.5, 0.8]);
    assert.deepEqual(await stored(), [PLACES[1], PLACES[2], PLACES[0], PLACES[3]], 'the format stays');
    assert.deepEqual(await shown(), await names());
    assert.equal(await field('default_location').inputValue(), PLACES[1].id, 'the default stays');
    assert.deepEqual(await nothingLeft(page), CLEAN);
    await said(page, rtl ? 'Tripoli: الموضع 3 من 4' : 'Tripoli: position 3 of 4');

    await row('Misrata').focus();
    await page.keyboard.press('ArrowUp');
    assert.deepEqual(await names(), ['Benghazi', 'Sabha', 'Misrata', 'Tripoli']);
    assert.equal(await focused(), 'Misrata');
    await page.keyboard.press('Home');
    assert.deepEqual(await names(), ['Misrata', 'Benghazi', 'Sabha', 'Tripoli']);

    await page.keyboard.press('Enter');
    assert.equal(await row('Misrata').getAttribute('class').then((classes) => classes.includes('is-active')), true);
    assert.equal(await action('up').isDisabled(), true);
    await action('down').click();
    assert.deepEqual(await names(), ['Benghazi', 'Misrata', 'Sabha', 'Tripoli']);
    await action('up').click();
    assert.deepEqual(await names(), ['Misrata', 'Benghazi', 'Sabha', 'Tripoli']);
    assert.deepEqual(errors, []);
  });

  test(`a finger holds a place and drags it, a quick slide scrolls (${language}, ${theme})`, async () => {
    const phone = await phoneOf(browser, ctx);
    try {
      await noWeather(phone);
      const on = await phone.newPage();
      const failures = [];
      on.on('pageerror', (error) => failures.push(String(error)));
      await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      assert.equal(await prefer(on, { language, theme }), 200);
      await openStep(on);
      const touch = await finger(on);
      const from = await centre(row('Sabha', on));
      await touch.slide(from, { x: from.x, y: from.y - 120 });
      await on.waitForTimeout(400);
      assert.ok((await centre(row('Sabha', on))).y < from.y - 40, 'it scrolls');
      assert.deepEqual(await names(on), ['Tripoli', 'Benghazi', 'Sabha', 'Misrata']);

      await row('Benghazi', on).evaluate((one) => one.scrollIntoView({ block: 'center' }));
      await on.waitForTimeout(200);
      await touch.slide(await centre(row('Misrata', on)), await centre(row('Benghazi', on), 0.2), { rest: 500, lift: false });
      await shoot(on, `weather-places-${language}-${theme}-phone`);
      await touch.lift();
      assert.deepEqual(await names(on), ['Tripoli', 'Misrata', 'Benghazi', 'Sabha']);
      assert.deepEqual(failures, []);
    } finally {
      await phone.close();
    }
  });
}

test('nothing moves while weather is off, and the order is saved', async () => {
  await page.setViewportSize({ width: 1300, height: 900 });
  assert.equal(await prefer(page, { language: 'en', theme: 'light' }), 200);
  await openStep();
  await field('enabled').uncheck({ force: true });
  await drag(page, row('Tripoli'), row('Sabha'), [0.5, 0.8]);
  assert.deepEqual(await names(), ['Tripoli', 'Benghazi', 'Sabha', 'Misrata']);
  await field('enabled').check({ force: true });
  await row('Tripoli').focus();
  await page.keyboard.press('End');
  const wanted = await stored();
  assert.deepEqual(await names(), ['Benghazi', 'Sabha', 'Misrata', 'Tripoli']);
  await Promise.all([
    page.waitForEvent('load'),
    page.locator('.modal.show button[type="submit"]').last().click(),
  ]);
  await openStep(page, null);
  assert.deepEqual(await stored(), wanted);
  assert.deepEqual(errors, []);
});
