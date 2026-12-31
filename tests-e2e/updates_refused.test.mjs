// An application update that the site's update policy or its stack files refuse, on the real
// Updates card: grey and switched off, and its reason by mouse, finger, keyboard and name, in
// English and Arabic, in every theme and in high contrast.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { chmodSync, mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { faintText } from './faint_text.mjs';
import { themes } from './theme_sheets.mjs';

const RUNTIME = mkdtempSync(path.join(tmpdir(), 'dlux-updates-'));
const STATE = path.join(RUNTIME, 'state');
const IMAGE = '[data-dlux-image-check]', READER = '[data-dlux-image-ok]', TIP = '.dlux-tooltip.show';
const WORDS = {
  en: ['Application update available. ', 'allows DjangoLux updates only', 'needs stack schema 99', 'Last check: ', 'Update DjangoLux from the server.', 'DjangoLux v99.0.0 is available. '],
  ar: ['يتوفر تحديث للتطبيق. ', 'بتحديثات DjangoLux فقط', 'مخطط الحزمة 99', 'آخر فحص: ', 'حدّث DjangoLux من الخادم.', 'يتوفر DjangoLux v99.0.0. '],
};
let server, browser;

before(async () => {
  mkdirSync(STATE);
  writeFileSync(path.join(STATE, 'image-available.json'), JSON.stringify({
    available: true, checked_at: '2026-12-29T10:00:00Z',
    images: [{
      image: 'example/harbour-office:latest', local_digest: `sha256:${'a'.repeat(64)}`, remote_digest: `sha256:${'b'.repeat(64)}`,
      update_available: true, stack_schema: 99, manifest: { schema_version: 1, version: '2.5.0' },
    }],
  }));
  server = await startServer({ environment: {
    DLUX_E2E_UPDATES: '1', DLUX_E2E_RUNTIME_ROOT: RUNTIME, DLUX_UPDATE_POLICY: 'inline', DLUX_STACK_SCHEMA: '6',
  } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { chmodSync(RUNTIME, 0o755); chmodSync(STATE, 0o755); await browser?.close(); await server?.stop(); });

const shoot = (page, name) => (process.env.E2E_SHOTS ? page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png` }) : null);

/** The Options page, `patch` applied to the state that the server answers with. */
async function open({ lang = 'en', width = 1280, height = 900, touch = false, patch = null } = {}) {
  const first = await loggedInPage(browser);
  await first.page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await first.page.evaluate((value) => fetch('/sys/api/preferences/update/', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language: value }),
  }), lang);
  const ctx = await browser.newContext({
    viewport: { width, height }, hasTouch: touch, storageState: await first.ctx.storageState(), timezoneId: 'UTC', locale: 'en-US',
  });
  await first.ctx.close();
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  if (patch) {
    await page.route('**/dlux-update/state/', async (route) => {
      const answer = await (await route.fetch()).json();
      Object.assign(answer.state, patch);
      await route.fulfill({ json: answer });
    });
  }
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  assert.equal(await page.getAttribute('html', 'lang'), lang);
  // The cards come in, and anything that scrolls or resizes meanwhile closes a tooltip.
  await page.waitForFunction(() => document.fonts.status === 'loaded'
    && document.getAnimations().every((a) => a.playState !== 'running' || a.effect.getComputedTiming().iterations === Infinity));
  return { ctx, page, errors };
}

const shown = async (page) => {
  await page.waitForSelector(TIP);
  return page.locator(TIP).textContent();
};
const hidden = (page) => page.waitForFunction((tip) => !document.querySelector(tip), TIP);
const inside = (page) => page.locator(TIP).evaluate((tip) => {
  const box = tip.getBoundingClientRect();
  return box.left >= 0 && box.right <= window.innerWidth && box.top >= 0 && box.bottom <= window.innerHeight;
});

for (const lang of ['en', 'ar']) {
  test(`the refused update says why by mouse, keyboard and name (${lang})`, async () => {
    const { ctx, page, errors } = await open({ lang });
    const button = page.locator(IMAGE);
    const text = await button.getAttribute('aria-label');
    const [available, policy, stack, checked] = WORDS[lang];
    assert.ok(text.startsWith(available), text);
    for (const part of [policy, stack, checked]) assert.ok(text.includes(part), text);
    assert.equal(await button.getAttribute('title'), null);
    assert.equal(await button.getAttribute('aria-disabled'), 'true');
    assert.match(await button.locator('i').getAttribute('class'), /bi-arrow-down-circle-fill/);
    assert.match(await page.locator('[data-dlux-image-target]').textContent(), /v2\.5\.0/);

    await button.hover();
    assert.equal(await shown(page), text);
    await page.waitForTimeout(400);
    await shoot(page, `mouse_${lang}`);
    await page.mouse.move(0, 0);
    await hidden(page);

    await page.locator('[data-dlux-update-check]').focus();
    while (!(await button.evaluate((el) => el === document.activeElement))) await page.keyboard.press('Tab');
    assert.equal(await shown(page), text);
    let checks = 0;
    page.on('request', (request) => { if (request.method() === 'POST') checks += 1; });
    await page.keyboard.press('Enter');
    await page.waitForTimeout(300);
    assert.equal(checks, 0);
    assert.equal(await shown(page), text, 'a press that does nothing leaves the reason');
    await page.keyboard.press('Escape');
    await hidden(page);
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test(`the refused update says why under a finger, inside the screen (${lang})`, async () => {
    for (const width of [320, 390]) {
      const { ctx, page, errors } = await open({ lang, width, touch: true });
      await page.locator(IMAGE).tap({ force: true });  // Playwright waits for aria-disabled to go.
      assert.equal(await shown(page), await page.locator(IMAGE).getAttribute('aria-label'));
      await page.waitForTimeout(400);
      assert.equal(await shown(page), await page.locator(IMAGE).getAttribute('aria-label'), 'it stays after the finger left');
      assert.equal(await inside(page), true);
      await shoot(page, `finger_${lang}_${width}`);
      await page.locator('.dlux-admin-tile--update h5').tap();
      await hidden(page);
      assert.deepEqual(errors, []);
      await ctx.close();
    }
  });

  test(`the DjangoLux row says why it offers nothing and still checks (${lang})`, async () => {
    const { ctx, page, errors } = await open({ lang, patch: {
      latest_version: '99.0.0', latest_compatible: true, last_checked_at: '2026-12-29T10:00:00Z',
      update_policy: { policy: 'composer', configured_valid: true, allows_inline: false, allows_image: false, allows_composer: true },
    } });
    const row = page.locator('[data-dlux-update-check]');
    assert.equal(await page.locator('[data-dlux-update-review]').isVisible(), false);
    await row.hover();
    const said = await shown(page);
    assert.ok(said.includes(WORDS[lang][4]) && said.includes(WORDS[lang][5]), said);
    assert.equal(await row.getAttribute('aria-label'), said);
    assert.equal(await page.locator('[data-dlux-wheel-target]').textContent(), '→ v99.0.0');
    assert.equal(await page.locator('[data-dlux-wheel-target]').isVisible(), true);
    await page.waitForTimeout(400);
    await shoot(page, `djangolux_${lang}`);
    await page.route('**/dlux-update/check/', (route) => route.fulfill({ json: { ok: true, state: null, run: null } }));
    await Promise.all([page.waitForRequest((request) => request.url().endsWith('/dlux-update/check/')), row.click()]);
    assert.deepEqual(errors, []);
    await ctx.close();
  });
}

for (const [lang, says, close] of [['en', 'the task worker is not running', 'Close'], ['ar', 'عامل المهام لا يعمل', 'إغلاق']]) {
  test(`an update without a worker says what to do, and its window closes (${lang})`, async () => {
    const { ctx, page, errors } = await open({ lang });
    const run = { token: 'r1', action: 'apply', status: 'backing_up', active: true, error: '', report: {}, progress_log: '' };
    let stopped = true;
    await page.route('**/dlux-update/state/', async (route) => {
      const answer = await (await route.fetch()).json();
      Object.assign(answer, { run });
      Object.assign(answer.state, { can_manage: true, worker_stopped: stopped });
      await route.fulfill({ json: answer });
    });
    await page.route('**/dlux-update/runs/r1/', (route) => route.fulfill({ json: { ok: true, run, worker_stopped: stopped } }));
    await page.reload({ waitUntil: 'load' });
    const dialog = page.locator('#dluxUpdateReviewModal.show');
    await dialog.waitFor();
    const line = dialog.locator('[data-dlux-update-error]');
    const text = await line.textContent();
    assert.ok(text.includes(says) && text.includes('./start.sh'), text);
    assert.equal(await dialog.locator('[data-dlux-update-dismiss]').textContent(), close);
    await page.waitForTimeout(500);
    await shoot(page, `no_worker_${lang}`);
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'detached' });
    await page.waitForTimeout(3500);
    assert.equal(await dialog.count(), 0, 'it does not open again while nothing changed');
    stopped = false;
    await dialog.waitFor();
    assert.equal(await line.isVisible(), false);
    await page.waitForTimeout(500);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(500);
    assert.equal(await dialog.count(), 1, 'a running update keeps its window');
    assert.deepEqual(errors, []);
    await ctx.close();
  });
}

test('Tab gives the reason where it has to scroll the page to the icon', async () => {
  for (const [width, height] of [[1280, 500], [390, 420], [320, 256]]) {
    const { ctx, page } = await open({ width, height });
    const button = page.locator(IMAGE);
    const text = await button.getAttribute('aria-label');
    const boxes = () => page.evaluate(([icon, tip]) => [icon, tip].map((one) => document.querySelector(one).getBoundingClientRect().top), [IMAGE, TIP]);
    for (const [from, key] of [['[data-dlux-update-check]', 'Tab'], ['[data-dlux-ops-check="agent-check"], .dlux-upd-row a[href]', 'Shift+Tab']]) {
      const at = `${width}x${height} ${key}`;
      await page.locator(from).first().focus();
      await page.evaluate((forward) => window.scrollTo(0, forward ? 0 : document.body.scrollHeight), key === 'Tab');
      await page.waitForTimeout(200);
      const start = await page.evaluate(() => window.scrollY);
      for (let i = 0; i < 6 && !(await button.evaluate((el) => el === document.activeElement)); i += 1) await page.keyboard.press(key);
      await page.waitForTimeout(500);
      if (width === 390) assert.notEqual(await page.evaluate(() => window.scrollY), start, `${at}: the page scrolled`);
      assert.equal(await page.locator(TIP).count(), 1, at);
      assert.equal(await page.locator(TIP).textContent(), text, at);
      assert.equal(await inside(page), true, at);
      await shoot(page, `keyboard_${width}x${height}_${key === 'Tab' ? 'down' : 'up'}`);
    }
    if (width === 390) {
      await button.evaluate((el) => el.scrollIntoView({ block: 'center' }));
      await page.waitForTimeout(200);
      const before = await boxes();
      await page.evaluate(() => window.scrollBy(0, 40));
      await page.waitForTimeout(200);
      const after = await boxes();
      assert.ok(Math.abs((before[0] - after[0]) - 40) < 2 && Math.abs((before[1] - after[1]) - 40) < 2, 'it moves with its icon');
      await page.evaluate(() => window.scrollTo(0, 0));
      await button.evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().bottom + window.scrollY + 40));
      await hidden(page);
      await button.evaluate((el) => el.scrollIntoView({ block: 'center' }));
      assert.equal(await shown(page), text, 'and comes back with it');
      await page.keyboard.press('Escape');
      await hidden(page);
      await page.evaluate(() => window.scrollBy(0, 10));
      await page.waitForTimeout(200);
      assert.equal(await page.locator(TIP).count(), 0, 'Escape closes it for good');
      await button.evaluate((el) => { el.blur(); el.scrollIntoView({ block: 'center' }); });
      await page.waitForTimeout(200);
      await button.hover();
      await shown(page);
      await page.evaluate(() => window.scrollBy(0, 200));
      await hidden(page);
    }
    await ctx.close();
  }
});

test('who may only read gets the same reason', async () => {
  chmodSync(STATE, 0o555);
  chmodSync(RUNTIME, 0o555); // DjangoLux cannot write there, so nobody may update from the page.
  try {
    const { ctx, page, errors } = await open({ touch: true });
    const icon = page.locator(READER);
    assert.equal(await page.locator(IMAGE).count(), 0);
    const text = await icon.getAttribute('aria-label');
    assert.ok(text.startsWith(WORDS.en[0]) && text.includes(WORDS.en[1]), text);
    assert.equal(await icon.getAttribute('role'), 'img');
    await icon.focus();
    assert.equal(await shown(page), text);
    await page.keyboard.press('Escape');
    await hidden(page);
    await icon.tap({ force: true });
    await page.waitForTimeout(400);
    assert.equal(await shown(page), text);
    await shoot(page, 'reader');
    assert.deepEqual(errors, []);
    await ctx.close();
  } finally { chmodSync(RUNTIME, 0o755); chmodSync(STATE, 0o755); }
});

test('it is grey, not green, and can be seen in every theme and in high contrast', async () => {
  const { ctx, page } = await open();
  const wrong = [];
  // An icon is drawn by ::before, which faintText cannot see: a letter in it is measured instead.
  const letter = (text) => page.locator(`${IMAGE} i`).evaluate((icon, value) => { icon.textContent = value; }, text);
  for (const contrast of [false, true]) {
    for (const theme of themes) {
      await page.evaluate(([name, on]) => {
        document.documentElement.classList.add('accessibility-no-animations');
        document.documentElement.classList.toggle('accessibility-high-contrast', on);
        window.setTheme(name);
      }, [theme, contrast]);
      await page.waitForFunction((name) => document.documentElement.classList.contains(`theme-${name}`)
        && !document.documentElement.classList.contains('dlux-theme-switching'), theme);
      await page.waitForTimeout(150);
      await letter('x');
      const faint = await page.evaluate(faintText, IMAGE);
      await letter('');
      if (Object.keys(faint).length) wrong.push({ theme, contrast, faint });
      const look = await page.locator(IMAGE).evaluate((el) => [el.classList.contains('is-ok'), getComputedStyle(el).opacity]);
      if (look[0] || look[1] !== '0.65') wrong.push({ theme, contrast, look });
      await page.locator(IMAGE).hover();
      await page.waitForSelector(TIP);
      await page.waitForTimeout(250);
      const reason = await page.evaluate(faintText, TIP);
      if (Object.keys(reason).length) wrong.push({ theme, contrast, reason });
      if (['light', 'dark'].includes(theme)) await shoot(page, `${theme}${contrast ? '_contrast' : ''}`);
      await page.mouse.move(0, 0);
      await hidden(page);
    }
  }
  assert.deepEqual(wrong, [], JSON.stringify(wrong, null, 1));
  await ctx.close();
});
